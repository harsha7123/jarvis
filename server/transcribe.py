"""
Meeting Copilot v2 - Local Whisper transcription service (Windows + NVIDIA CUDA)
Captures SYSTEM audio (what the client says, via WASAPI loopback), transcribes
locally with faster-whisper, and streams the rolling transcript over WebSocket.
Zero per-minute cost. Audio never leaves your machine.

Run:  python transcribe.py
Needs:
  pip install faster-whisper pyaudiowpatch numpy websockets
  + NVIDIA driver + CUDA-capable GPU (CTranslate2 ships its own CUDA runtime via pip:
    pip install nvidia-cublas-cu12 nvidia-cudnn-cu12)

The transcript is also written to ~/MeetingCopilot/transcript_<project>.txt so the
/ask backend can read recent context.
"""
import asyncio
import json
import queue
import threading
import time
import pathlib
import datetime
import os
import sys
import glob


def _register_nvidia_dlls():
    """Add the pip-installed NVIDIA library folders to the Windows DLL search
    path so CTranslate2 can find cublas64_12.dll / cudnn .dlls. Without this,
    faster-whisper raises 'cublas64_12.dll is not found' even though the
    nvidia-cublas-cu12 / nvidia-cudnn-cu12 packages are installed."""
    if os.name != "nt":
        return
    try:
        import nvidia  # the namespace package the pip wheels install under
    except ImportError:
        return  # GPU libs not installed; CPU path will be used
    base = pathlib.Path(nvidia.__file__).parent
    for bindir in base.glob("*/bin"):       # e.g. nvidia/cublas/bin, nvidia/cudnn/bin
        if bindir.is_dir():
            os.add_dll_directory(str(bindir))
            os.environ["PATH"] = str(bindir) + os.pathsep + os.environ.get("PATH", "")


_register_nvidia_dlls()

import numpy as np
import pyaudiowpatch as pyaudio
import websockets
from faster_whisper import WhisperModel

# ---------- config ----------
PROJECT_ID = "demo"
MODEL_SIZE = "small"        # tiny < base < small < medium < large-v3 (accuracy vs speed)
DEVICE = "cuda"            # tries GPU; auto-falls back to CPU if libs can't load
COMPUTE_TYPE = "float16"    # float16 for cuda; auto-switches to int8 on CPU fallback
WINDOW_SECONDS = 4.0        # transcribe every N seconds of audio
WS_PORT = 8788
TARGET_RATE = 16000         # Whisper expects 16 kHz mono
DATA_DIR = pathlib.Path.home() / "MeetingCopilot"
DATA_DIR.mkdir(exist_ok=True)
TRANSCRIPT_FILE = DATA_DIR / f"transcript_{PROJECT_ID}.txt"
# ----------------------------

audio_q: "queue.Queue" = queue.Queue()   # items: (speaker, raw_bytes, rate, channels)
transcript_lines: list[str] = []
clients: set = set()


def find_loopback_device(pa: pyaudio.PyAudio):
    """Find the WASAPI loopback device for the default output (speakers)."""
    wasapi = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
    default_out = pa.get_device_info_by_index(wasapi["defaultOutputDevice"])
    for lb in pa.get_loopback_device_info_generator():
        if default_out["name"] in lb["name"]:
            return lb
    raise RuntimeError("No WASAPI loopback device found for default speakers.")


def find_mic_device(pa: pyaudio.PyAudio):
    """Find the default input device (your microphone)."""
    try:
        wasapi = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
        idx = wasapi["defaultInputDevice"]
        if idx is not None and idx >= 0:
            return pa.get_device_info_by_index(idx)
    except Exception:
        pass
    # fallback to PortAudio default input
    return pa.get_default_input_device_info()


def _capture_stream(speaker: str, dev, pa: pyaudio.PyAudio):
    """Read one device into audio_q, tagged with the speaker label."""
    rate = int(dev["defaultSampleRate"])
    channels = max(1, dev["maxInputChannels"])
    chunk = int(rate * 0.25)
    stream = pa.open(
        format=pyaudio.paInt16, channels=channels, rate=rate,
        frames_per_buffer=chunk, input=True, input_device_index=dev["index"],
    )
    print(f"[capture] {speaker}: {dev['name']} ({rate}Hz, {channels}ch)")
    buf = bytearray()
    bytes_per_window = int(rate * channels * 2 * WINDOW_SECONDS)
    try:
        while True:
            buf.extend(stream.read(chunk, exception_on_overflow=False))
            if len(buf) >= bytes_per_window:
                audio_q.put((speaker, bytes(buf), rate, channels))
                buf = bytearray()
    finally:
        stream.stop_stream(); stream.close()


def capture_loop():
    """Capture BOTH the client (system loopback) and you (mic) in parallel."""
    pa = pyaudio.PyAudio()
    # Client = system audio (their voice comes out of your speakers)
    try:
        lb = find_loopback_device(pa)
        threading.Thread(target=_capture_stream, args=("Client", lb, pa), daemon=True).start()
    except Exception as e:
        print(f"[capture] Client/loopback unavailable: {e}")
    # Me = microphone (your voice)
    try:
        mic = find_mic_device(pa)
        threading.Thread(target=_capture_stream, args=("Me", mic, pa), daemon=True).start()
    except Exception as e:
        print(f"[capture] Mic unavailable: {e}")


def to_mono_16k(raw: bytes, rate: int, channels: int) -> np.ndarray:
    """Convert int16 PCM to float32 mono @ 16kHz."""
    audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        audio = audio.reshape(-1, channels).mean(axis=1)
    if rate != TARGET_RATE:
        # simple linear resample
        n = int(len(audio) * TARGET_RATE / rate)
        audio = np.interp(np.linspace(0, len(audio), n, endpoint=False),
                          np.arange(len(audio)), audio).astype(np.float32)
    return audio


def transcribe_loop(broadcast):
    """Pull audio windows, transcribe, broadcast + append to file."""
    global DEVICE, COMPUTE_TYPE
    print(f"[whisper] Loading {MODEL_SIZE} on {DEVICE} ({COMPUTE_TYPE})...")
    try:
        model = WhisperModel(MODEL_SIZE, device=DEVICE, compute_type=COMPUTE_TYPE)
    except Exception as e:
        # CUDA libraries missing/unloadable -> fall back to CPU so it still works
        print(f"[whisper] GPU load failed ({e}).")
        print("[whisper] Falling back to CPU (int8). Slightly slower but reliable.")
        DEVICE, COMPUTE_TYPE = "cpu", "int8"
        model = WhisperModel(MODEL_SIZE, device="cpu", compute_type="int8")
    print("[whisper] Ready.")

    while True:
        speaker, raw, rate, channels = audio_q.get()
        audio = to_mono_16k(raw, rate, channels)
        # skip near-silence (also stops the mic transcribing client audio it faintly hears)
        if np.sqrt(np.mean(audio ** 2)) < 0.01:
            continue
        try:
            segments, _ = model.transcribe(audio, language=None, vad_filter=True,
                                           beam_size=1)
            text = " ".join(s.text.strip() for s in segments).strip()
        except Exception as e:
            print(f"[whisper] skipped a chunk ({type(e).__name__}); still running.")
            continue
        if not text:
            continue
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] ({speaker}) {text}"
        transcript_lines.append(line)
        with open(TRANSCRIPT_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
        print(line)
        broadcast(line)


# ---------- WebSocket server ----------
async def ws_handler(ws):
    clients.add(ws)
    try:
        # send backlog so a late-connecting panel sees recent context
        for ln in transcript_lines[-20:]:
            await ws.send(json.dumps({"line": ln}))
        async for _ in ws:
            pass
    except Exception as e:
        # panel closed/reloaded abruptly (e.g. npm start restart) — not fatal
        print(f"[ws] client disconnected ({type(e).__name__}); still running.")
    finally:
        clients.discard(ws)


async def main():
    loop = asyncio.get_running_loop()

    def broadcast(line: str):
        msg = json.dumps({"line": line})
        for ws in list(clients):
            try:
                asyncio.run_coroutine_threadsafe(ws.send(msg), loop)
            except Exception:
                clients.discard(ws)   # client gone; drop it, keep running

    threading.Thread(target=capture_loop, daemon=True).start()
    threading.Thread(target=transcribe_loop, args=(broadcast,), daemon=True).start()

    async with websockets.serve(ws_handler, "localhost", WS_PORT):
        print(f"[ws] Transcript stream on ws://localhost:{WS_PORT}")
        await asyncio.Future()  # run forever


if __name__ == "__main__":
    # fresh transcript file per session
    TRANSCRIPT_FILE.write_text("", encoding="utf-8")
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nStopped.")
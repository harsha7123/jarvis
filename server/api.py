"""
Meeting Copilot - FastAPI backend
Handles Claude vision calls + project file logging.
Run: uvicorn api:app --reload --port 8787
Needs: pip install fastapi uvicorn anthropic
Set:   export ANTHROPIC_API_KEY=sk-ant-...
"""
import os, json, base64, datetime, pathlib
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from anthropic import Anthropic

app = FastAPI()
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],          # tighten before sharing the app
    allow_methods=["*"],
    allow_headers=["*"],
)

client = Anthropic()              # reads ANTHROPIC_API_KEY from env
MODEL = "claude-opus-4-20250514"  # swap to a cheaper model for cost if needed

DATA_DIR = pathlib.Path.home() / "MeetingCopilot"
DATA_DIR.mkdir(exist_ok=True)


class AskRequest(BaseModel):
    project_id: str
    question: str
    screenshot_b64: str | None = None   # data URL or raw base64, optional
    history: list = []                   # [{role, content}] prior turns


def _paths(project_id: str):
    return (DATA_DIR / f"project_{project_id}.json",
            DATA_DIR / f"project_{project_id}.md")


def _load(project_id: str):
    jpath, _ = _paths(project_id)
    if jpath.exists():
        return json.loads(jpath.read_text())
    return {"project_id": project_id, "created": _now(), "entries": []}


def _now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def _recent_transcript(project_id: str, max_lines: int = 30) -> str:
    """Read the tail of the live Whisper transcript, if the service is running."""
    tpath = DATA_DIR / f"transcript_{project_id}.txt"
    if not tpath.exists():
        return ""
    lines = tpath.read_text(encoding="utf-8").splitlines()
    return "\n".join(lines[-max_lines:])


def _save(project_id: str, store: dict):
    jpath, mpath = _paths(project_id)
    jpath.write_text(json.dumps(store, indent=2))
    # regenerate readable markdown
    lines = [f"# Project {project_id}", f"_Created: {store['created']}_", ""]
    for e in store["entries"]:
        lines.append(f"## {e['time']}")
        lines.append(f"**Q:** {e['question']}")
        lines.append("")
        lines.append(f"**A:** {e['answer']}")
        if e.get("had_screenshot"):
            lines.append("\n_(screen was captured for this answer)_")
        lines.append("\n---\n")
    mpath.write_text("\n".join(lines))


@app.post("/ask")
def ask(req: AskRequest):
    content = []
    if req.screenshot_b64:
        raw = req.screenshot_b64.split(",")[-1]   # strip data-URL prefix
        content.append({
            "type": "image",
            "source": {"type": "base64", "media_type": "image/png", "data": raw},
        })
    content.append({"type": "text", "text": req.question})

    # pull recent meeting transcript (from local Whisper service) as context
    transcript = _recent_transcript(req.project_id)
    if transcript:
        content.append({
            "type": "text",
            "text": f"\n\n[Recent meeting transcript for context]\n{transcript}",
        })

    messages = req.history + [{"role": "user", "content": content}]

    resp = client.messages.create(
        model=MODEL,
        max_tokens=1024,
        system=("You are a private meeting copilot for a consultant on a client video call. "
                "The image (if present) is the consultant's shared screen. "
                "Answer concisely and practically. The client cannot see your output."),
        messages=messages,
    )
    answer = "".join(b.text for b in resp.content if b.type == "text")

    store = _load(req.project_id)
    store["entries"].append({
        "time": _now(),
        "question": req.question,
        "answer": answer,
        "had_screenshot": bool(req.screenshot_b64),
    })
    _save(req.project_id, store)

    return {"answer": answer, "file": str(_paths(req.project_id)[1])}


@app.get("/project/{project_id}")
def get_project(project_id: str):
    return _load(project_id)
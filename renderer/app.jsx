const { useState, useRef, useEffect } = React;

const API = "http://localhost:8787";
const PROJECT_ID = "demo";   // later: let user pick/create projects

function App() {
  const [messages, setMessages] = useState([]);   // {role, text}
  const [input, setInput] = useState("");
  const [useScreen, setUseScreen] = useState(true);
  const [busy, setBusy] = useState(false);
  const [transcript, setTranscript] = useState([]);   // live Whisper lines
  const [showTranscript, setShowTranscript] = useState(true);
  const endRef = useRef(null);

  useEffect(() => { endRef.current?.scrollIntoView({ behavior: "smooth" }); }, [messages]);

  // connect to local Whisper transcript stream
  useEffect(() => {
    let ws, retry;
    function connect() {
      ws = new WebSocket("ws://localhost:8788");
      ws.onmessage = e => {
        try {
          const { line } = JSON.parse(e.data);
          if (line) setTranscript(t => [...t.slice(-60), line]);
        } catch {}
      };
      ws.onclose = () => { retry = setTimeout(connect, 2000); };  // reconnect
    }
    connect();
    return () => { clearTimeout(retry); ws && ws.close(); };
  }, []);

  async function summarize() {
    if (busy) return;
    setBusy(true);
    setMessages(m => [...m, { role: "assistant", text: "📝 Generating detailed meeting document…" }]);
    try {
      const res = await fetch(`${API}/summary/${PROJECT_ID}`, { method: "POST" });
      const data = await res.json();
      // auto-open the document in the browser (lets user save / print-to-PDF)
      if (data.download_url) {
        try { window.open(data.download_url, "_blank"); } catch {}
      }
      setMessages(m => [...m, {
        role: "assistant",
        text: "✅ Meeting document ready — it just opened in your browser.\n"
            + "Use Ctrl+P → 'Save as PDF' to download it as a PDF.\n\n"
            + "Saved at: " + data.file + "\n\n--- Preview ---\n" + data.summary,
        downloadUrl: data.download_url,
      }]);
    } catch (e) {
      setMessages(m => [...m, { role: "assistant", text: "⚠️ Summary failed. Is the backend running?" }]);
    } finally {
      setBusy(false);
    }
  }

  async function send() {
    const q = input.trim();
    if (!q || busy) return;
    setInput("");
    setMessages(m => [...m, { role: "user", text: q }]);
    setBusy(true);

    let shot = null;
    if (useScreen) {
      try { shot = await window.copilot.captureScreen(); } catch (e) { console.error(e); }
    }

    // build prior history (text only) for context
    const history = messages.map(m => ({
      role: m.role,
      content: m.text,
    }));

    try {
      const res = await fetch(`${API}/ask`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          project_id: PROJECT_ID,
          question: q,
          screenshot_b64: shot,
          history,
        }),
      });
      const data = await res.json();
      setMessages(m => [...m, { role: "assistant", text: data.answer }]);
    } catch (e) {
      setMessages(m => [...m, { role: "assistant", text: "⚠️ Error reaching backend. Is FastAPI running on :8787?" }]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%" }}>
      <div style={{ padding: "10px 12px", borderBottom: "1px solid #232733", display: "flex", justifyContent: "space-between", alignItems: "center" }}>
        <strong>Meeting Copilot</strong>
        <span style={{ fontSize: 12, opacity: 0.8, display: "flex", gap: 10 }}>
          <label><input type="checkbox" checked={useScreen} onChange={e => setUseScreen(e.target.checked)} /> screen</label>
          <label><input type="checkbox" checked={showTranscript} onChange={e => setShowTranscript(e.target.checked)} /> transcript</label>
          <button onClick={summarize} disabled={busy} style={{ fontSize: 11, padding: "3px 8px", borderRadius: 6, border: "none", background: "#2a3040", color: "#e6e8ec", cursor: "pointer" }}>📝 Summary</button>
        </span>
      </div>

      <div style={{ flex: 1, overflowY: "auto", padding: 12 }}>
        {messages.length === 0 && (
          <p style={{ opacity: 0.5, fontSize: 13 }}>Ask anything. With "see screen" on, I'll look at your current screen to answer.</p>
        )}
        {messages.map((m, i) => (
          <div key={i} style={{ margin: "8px 0", textAlign: m.role === "user" ? "right" : "left" }}>
            <span style={{
              display: "inline-block", padding: "8px 11px", borderRadius: 10, fontSize: 13.5, lineHeight: 1.45,
              maxWidth: "85%", whiteSpace: "pre-wrap",
              background: m.role === "user" ? "#2b6df6" : "#1b2030",
              color: m.role === "user" ? "#fff" : "#e6e8ec",
            }}>{m.text}</span>
            {m.downloadUrl && (
              <div style={{ marginTop: 6 }}>
                <button onClick={() => window.open(m.downloadUrl, "_blank")}
                  style={{ fontSize: 12, padding: "6px 12px", borderRadius: 8, border: "none",
                           background: "#2b6df6", color: "#fff", cursor: "pointer", fontWeight: 600 }}>
                  ⬇ Open / Download document
                </button>
              </div>
            )}
          </div>
        ))}
        {busy && <div style={{ opacity: 0.5, fontSize: 12 }}>thinking…</div>}
        <div ref={endRef} />
      </div>

      {showTranscript && (
        <div style={{ maxHeight: 110, overflowY: "auto", padding: "8px 12px", borderTop: "1px solid #232733", background: "#0c0e13", fontSize: 11.5, lineHeight: 1.5, opacity: 0.85 }}>
          {transcript.length === 0
            ? <span style={{ opacity: 0.45 }}>Listening… (start transcribe.py)</span>
            : transcript.slice(-12).map((l, i) => <div key={i}>{l}</div>)}
        </div>
      )}

      <div style={{ padding: 10, borderTop: "1px solid #232733", display: "flex", gap: 6 }}>
        <input
          value={input}
          onChange={e => setInput(e.target.value)}
          onKeyDown={e => e.key === "Enter" && send()}
          placeholder="Ask the copilot…"
          style={{ flex: 1, padding: "9px 11px", borderRadius: 8, border: "1px solid #2a3040", background: "#10131a", color: "#e6e8ec", fontSize: 13.5 }}
        />
        <button onClick={send} disabled={busy}
          style={{ padding: "0 14px", borderRadius: 8, border: "none", background: "#2b6df6", color: "#fff", cursor: "pointer", fontWeight: 600 }}>
          Send
        </button>
      </div>
    </div>
  );
}

ReactDOM.createRoot(document.getElementById("root")).render(<App />);
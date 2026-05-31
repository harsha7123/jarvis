"""
Meeting Copilot - FastAPI backend (GEMINI version)
Same endpoints as api.py, but calls Google Gemini instead of Claude.
Run: uvicorn api_gemini:app --reload --port 8787
Needs: pip install fastapi uvicorn google-genai
Set:   set GEMINI_API_KEY=your-key   (get from https://aistudio.google.com/apikey)

NOTE: On Gemini's FREE tier, Google may use your inputs/outputs to improve their
models. Screenshots + transcripts of client meetings would be included. Consider
this before using on confidential client calls.
"""
import os, json, base64, datetime, pathlib
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from google import genai
from google.genai import types

app = FastAPI()
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],          # tighten before sharing the app
    allow_methods=["*"],
    allow_headers=["*"],
)

client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
MODEL = "gemini-2.5-flash-lite"        # free tier; use "gemini-2.5-pro" for harder reasoning (5 RPM)

DATA_DIR = pathlib.Path.home() / "MeetingCopilot"
DATA_DIR.mkdir(exist_ok=True)

SYSTEM = ("You are a private meeting copilot for a consultant on a client video call. "
          "The image (if present) is the consultant's shared screen. "
          "Answer concisely and practically. The client cannot see your output.")


class AskRequest(BaseModel):
    project_id: str
    question: str
    screenshot_b64: str | None = None
    history: list = []                   # [{role, content(text)}] prior turns


def _paths(project_id: str):
    return (DATA_DIR / f"project_{project_id}.json",
            DATA_DIR / f"project_{project_id}.md")


def _now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def _recent_transcript(project_id: str, max_lines: int = 30) -> str:
    tpath = DATA_DIR / f"transcript_{project_id}.txt"
    if not tpath.exists():
        return ""
    lines = tpath.read_text(encoding="utf-8").splitlines()
    return "\n".join(lines[-max_lines:])


def _load(project_id: str):
    jpath, _ = _paths(project_id)
    if jpath.exists():
        return json.loads(jpath.read_text())
    return {"project_id": project_id, "created": _now(), "entries": []}


def _save(project_id: str, store: dict):
    jpath, mpath = _paths(project_id)
    jpath.write_text(json.dumps(store, indent=2))
    lines = [f"# Project {project_id}", f"_Created: {store['created']}_", ""]
    for e in store["entries"]:
        lines.append(f"## {e['time']}")
        lines.append(f"**Q:** {e['question']}\n")
        lines.append(f"**A:** {e['answer']}")
        if e.get("had_screenshot"):
            lines.append("\n_(screen was captured for this answer)_")
        lines.append("\n---\n")
    mpath.write_text("\n".join(lines))


@app.post("/ask")
def ask(req: AskRequest):
    # Gemini takes a flat list of "contents"; we fold history into the prompt text.
    parts = []

    if req.screenshot_b64:
        raw = req.screenshot_b64.split(",")[-1]
        parts.append(types.Part.from_bytes(
            data=base64.b64decode(raw), mime_type="image/png"))

    prompt = req.question
    transcript = _recent_transcript(req.project_id)
    if transcript:
        prompt += f"\n\n[Recent meeting transcript for context]\n{transcript}"
    if req.history:
        hist = "\n".join(f"{h['role']}: {h['content']}" for h in req.history[-6:])
        prompt = f"[Earlier conversation]\n{hist}\n\n[Current question]\n{prompt}"

    parts.append(types.Part.from_text(text=prompt))

    resp = client.models.generate_content(
        model=MODEL,
        contents=parts,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM,
            max_output_tokens=1024,
        ),
    )
    answer = resp.text or "(no response)"

    store = _load(req.project_id)
    store["entries"].append({
        "time": _now(),
        "question": req.question,
        "answer": answer,
        "had_screenshot": bool(req.screenshot_b64),
    })
    _save(req.project_id, store)

    return {"answer": answer, "file": str(_paths(req.project_id)[1])}


def _md_to_html(md: str) -> str:
    """Minimal Markdown -> HTML (headings, bold, bullets, numbered lists, paragraphs).
    Avoids extra dependencies."""
    import re, html as _html
    out, in_ul, in_ol = [], False, False

    def close_lists():
        nonlocal in_ul, in_ol
        if in_ul: out.append("</ul>"); in_ul = False
        if in_ol: out.append("</ol>"); in_ol = False

    for raw in md.splitlines():
        line = raw.rstrip()
        esc = _html.escape(line)
        # inline bold **text**
        esc = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", esc)
        if not line.strip():
            close_lists(); continue
        if re.match(r"^#{1,6}\s", line):
            close_lists()
            level = len(line) - len(line.lstrip("#"))
            text = re.sub(r"^#{1,6}\s", "", esc)
            out.append(f"<h{level}>{text}</h{level}>")
        elif re.match(r"^\s*[-*]\s", line):
            if not in_ul: close_lists(); out.append("<ul>"); in_ul = True
            out.append(f"<li>{re.sub(r'^\s*[-*]\s', '', esc)}</li>")
        elif re.match(r"^\s*\d+\.\s", line):
            if not in_ol: close_lists(); out.append("<ol>"); in_ol = True
            out.append(f"<li>{re.sub(r'^\s*\d+\.\s', '', esc)}</li>")
        else:
            close_lists(); out.append(f"<p>{esc}</p>")
    close_lists()
    return "\n".join(out)


@app.post("/summary/{project_id}")
def summarize(project_id: str):
    """Read the full transcript + all Q&A, produce a DETAILED meeting document,
    and save it as a styled, downloadable HTML file (print-to-PDF ready)."""
    tpath = DATA_DIR / f"transcript_{project_id}.txt"
    transcript = tpath.read_text(encoding="utf-8") if tpath.exists() else "(no transcript captured)"

    store = _load(project_id)
    qa = "\n".join(f"Q: {e['question']}\nA: {e['answer']}" for e in store["entries"]) or "(no questions asked)"

    prompt = (
        "You are writing a detailed, professional meeting record from the transcript "
        "and copilot Q&A below. The transcript is speaker-labeled: '(Me)' is the consultant "
        "(the user), '(Client)' is the other party. Attribute points to the correct speaker. "
        "Write in Markdown. Be thorough and specific — quote or "
        "paraphrase concrete points from the transcript, don't be vague. Use this structure:\n\n"
        "# Meeting Record\n"
        "## Executive Summary\n(2-4 sentence overview of what the meeting was about and its outcome)\n"
        "## Attendees & Context\n(who/what was discussed, inferred from transcript)\n"
        "## Detailed Discussion\n(the main body — walk through each topic discussed, in order, "
        "with specifics. Use subheadings for each topic.)\n"
        "## Key Points\n(bulleted list of the most important takeaways)\n"
        "## Decisions Made\n(bulleted; write 'None noted.' if none)\n"
        "## Action Items\n(bulleted, format: **Owner** — task — deadline if mentioned; 'None noted.' if none)\n"
        "## Open Questions & Follow-ups\n(bulleted; 'None noted.' if none)\n\n"
        f"=== MEETING TRANSCRIPT ===\n{transcript}\n\n"
        f"=== COPILOT Q&A DURING MEETING ===\n{qa}"
    )

    resp = client.models.generate_content(
        model=MODEL,
        contents=[types.Part.from_text(text=prompt)],
        config=types.GenerateContentConfig(max_output_tokens=4096),
    )
    summary_md = resp.text or "# Meeting Record\n\n(summary generation failed)"

    body_html = _md_to_html(summary_md)
    generated = _now()
    doc = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>Meeting Record — {project_id}</title>
<style>
  @page {{ size: A4; margin: 2cm; }}
  body {{ font-family: Helvetica, Arial, sans-serif; color: #1a1a1a; line-height: 1.5; }}
  h1 {{ font-size: 22px; color: #1a3a8b; border-bottom: 2px solid #2b6df6; padding-bottom: 6px; }}
  h2 {{ font-size: 16px; color: #2b4a8b; margin-top: 18px; border-bottom: 1px solid #cccccc; padding-bottom: 3px; }}
  h3 {{ font-size: 13px; color: #333333; margin-top: 12px; }}
  p {{ font-size: 11px; margin: 6px 0; }}
  .meta {{ color: #888888; font-size: 9px; margin-top: 24px; border-top: 1px solid #dddddd; padding-top: 6px; }}
  ul, ol {{ font-size: 11px; margin: 4px 0 4px 14px; }}
  li {{ margin: 3px 0; }}
  strong {{ color: #1a1a1a; }}
</style></head>
<body>
{body_html}
<div class="meta">Generated by Meeting Copilot · {generated} · Project: {project_id}</div>
</body></html>"""

    spath = DATA_DIR / f"summary_{project_id}.html"
    spath.write_text(doc, encoding="utf-8")

    # also render a real PDF from the same HTML (pure-python, no system deps)
    pdf_ok = False
    ppath = DATA_DIR / f"summary_{project_id}.pdf"
    try:
        from xhtml2pdf import pisa
        with open(ppath, "wb") as pf:
            result = pisa.CreatePDF(doc, dest=pf)
        pdf_ok = not result.err
    except Exception as e:
        print(f"[summary] PDF generation skipped ({e}); HTML still available.")

    return {
        "summary": summary_md,
        "file": str(ppath if pdf_ok else spath),
        "download_url": f"http://localhost:8787/download/{project_id}",
        "is_pdf": pdf_ok,
    }


@app.get("/download/{project_id}")
def download_summary(project_id: str):
    """Serve the PDF if available, else the HTML document."""
    from fastapi.responses import FileResponse
    ppath = DATA_DIR / f"summary_{project_id}.pdf"
    spath = DATA_DIR / f"summary_{project_id}.html"
    if ppath.exists():
        return FileResponse(str(ppath), media_type="application/pdf",
                            filename=f"meeting_record_{project_id}.pdf")
    if spath.exists():
        return FileResponse(str(spath), media_type="text/html",
                            filename=f"meeting_record_{project_id}.html")
    return {"error": "No summary generated yet."}


@app.get("/project/{project_id}")
def get_project(project_id: str):
    return _load(project_id)
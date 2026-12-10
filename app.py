"""BriefReady — run this file to start the whole website.

    python app.py

Then open http://127.0.0.1:8000 in your browser.

This file holds the web server: it serves the website in the frontend/ folder
and the API the website calls (/api/...). The real work happens in:
    brief.py   — the pipeline (mask -> AI proposes -> code checks -> brief)
    checks.py  — the plain-code rules (quote check, vague words, masking...)
    ai.py      — Gemini / Groq / offline analyser and the prompts
"""
from __future__ import annotations

import logging
import threading
import time
from collections import defaultdict, deque
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

import brief
from ai import AllProvidersFailed, build_chain, settings
from brief import AnalysisResult, AnalyzeRequest, AnswerRequest, ReplyRequest
from checks import CATEGORIES

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("briefready")
FRONTEND = Path(__file__).resolve().parent / "frontend"


# ============================================================================
# Demo samples (fictional — no real clients)
# ============================================================================
SAMPLES = [
    {
        "id": "cafe_website",
        "title": "Café website (WhatsApp)",
        "text": "Hi! Need a modern website for my café. Keep it simple, just a few pages. "
                "Can you do it ASAP? Will send photos later.",
        "sample_reply": "Hi! We'd like it live by 15 January. Pages: Home, Menu, About and Contact. "
                        "No online ordering for now, just show the menu. I'll send the menu text and photos by Friday. "
                        "Keep it clean, dark colours like our Instagram.",
    },
    {
        "id": "gym_app",
        "title": "Gym booking app (email)",
        "text": "Hello, we need an app for our gym. Members should be able to book classes and see the timetable. "
                "Launch before New Year and keep it affordable. My partner Rohan will approve the design. "
                "Contact me at 98765 43210.",
        "sample_reply": "Android only for now. Budget is Rs 60,000. We want members to pay inside the app using UPI. "
                        "Launch date is 28 December.",
    },
    {
        "id": "invoice_automation",
        "title": "Invoice automation (chat)",
        "text": "Can you automate our invoices? Every month we copy orders from Google Sheets into invoices by hand. "
                "We need PDF invoices emailed to customers automatically. Budget is Rs 15,000 and we need it within 3 weeks. "
                "Our accountant will check the first 10 invoices before we go live.",
        "sample_reply": "We use Gmail. The invoice should have our logo and GST number, I will share the logo tomorrow.",
    },
]


# ============================================================================
# Rate limit (per IP, one-minute window) — protects the free AI quota
# ============================================================================
class RateLimiter:
    def __init__(self, per_minute: int):
        self.per_minute = per_minute
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        if self.per_minute <= 0:
            return True
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] > 60:
                q.popleft()
            if len(q) >= self.per_minute:
                return False
            q.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = RateLimiter(settings.rate_limit_per_minute)


# ============================================================================
# The app
# ============================================================================
app = FastAPI(
    title="BriefReady",
    version="1.0.0",
    description="Turns one informal project request into a verified review, brief, checklist and client questions.",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.allowed_origins),
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


def _guard(request: Request) -> None:
    fwd = request.headers.get("x-forwarded-for")
    ip = fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "unknown")
    if not limiter.allow(ip):
        raise HTTPException(status_code=429, detail="Too many requests. Please wait a minute and try again.")


def _run(fn, *args):
    try:
        return fn(*args)
    except brief.InputError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except AllProvidersFailed as exc:
        log.error("all providers failed: %s", exc)
        raise HTTPException(status_code=503, detail="The analysis service is unavailable right now. Try again, or load a sample.") from exc


# ---------------- API ----------------
@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "providers": [{"name": p.name, "configured": p.available()} for p in build_chain()],
        "max_input_chars": settings.max_input_chars,
    }


@app.get("/api/taxonomy")
def taxonomy():
    return [{"key": c.key, "label": c.label, "description": c.description, "priority": c.priority, "weight": c.weight}
            for c in CATEGORIES]


@app.get("/api/samples")
def samples():
    return SAMPLES


@app.post("/api/analyze", response_model=AnalysisResult)
def analyze(body: AnalyzeRequest, request: Request):
    """Step 1–2: analyse one pasted request."""
    _guard(request)
    log.info("analyze chars=%d", len(body.text or ""))  # length only — never the client's text
    return _run(brief.analyze, body.text)


@app.post("/api/answer", response_model=AnalysisResult)
def answer(body: AnswerRequest, request: Request):
    """Improvement 2: apply one typed answer to one decision (no AI call)."""
    _guard(request)
    return _run(brief.apply_answer, body.request_text, body.findings, body.category, body.answer, body.source)


@app.post("/api/reply", response_model=AnalysisResult)
def reply(body: ReplyRequest, request: Request):
    """Improvement 2: paste the client's whole reply; answers are matched and checked."""
    _guard(request)
    return _run(brief.apply_reply, body.request_text, body.findings, body.reply)


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):  # never leak stack traces or client text
    log.exception("unhandled error on %s", request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Something went wrong. Please try again."})


# ---------------- Website (the frontend/ folder) ----------------
if FRONTEND.exists():
    app.mount("/static", StaticFiles(directory=FRONTEND), name="static")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(FRONTEND / "index.html")

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon():
        return FileResponse(FRONTEND / "favicon.svg", media_type="image/svg+xml")


if __name__ == "__main__":
    import os

    port = int(os.getenv("PORT", "8000"))
    print(f"\n  BriefReady is running →  http://127.0.0.1:{port}\n  (press Ctrl+C to stop)\n")
    uvicorn.run("app:app", host="0.0.0.0" if os.getenv("PORT") else "127.0.0.1", port=port, reload=False)

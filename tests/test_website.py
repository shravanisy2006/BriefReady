"""End-to-end test of the basic page in a real browser (Playwright).

Skipped unless RUN_E2E=1. Setup once:  pip install pytest-playwright  &&  playwright install chromium
Run (PowerShell):  $env:RUN_E2E="1"; pytest tests/test_website.py
"""
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

if os.getenv("RUN_E2E") != "1":
    pytest.skip("set RUN_E2E=1 to run browser tests", allow_module_level=True)

playwright = pytest.importorskip("playwright.sync_api")
ROOT = Path(__file__).resolve().parents[1]


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture(scope="module")
def server():
    port = _free_port()
    env = dict(os.environ, PROVIDER_ORDER="rules", RATE_LIMIT_PER_MINUTE="1000")
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app:app", "--port", str(port)],
                            cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}"
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            break
        except OSError:
            time.sleep(0.2)
    yield url
    proc.terminate()


def test_paste_review_highlight_answer_copy(server):
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        sent = []
        page.on("request", lambda r: sent.append(r.post_data or "") if r.method == "POST" else None)
        page.goto(server)
        page.fill("#request", "Need a modern website for my café. Just a few pages. ASAP. Mail me at a.b@example.com")
        page.click("#analyze")
        page.wait_for_selector(".finding")
        # privacy masking: the email never leaves the browser...
        assert all("a.b@example.com" not in body for body in sent)
        # ...but the user still sees it
        assert "a.b@example.com" in page.inner_text("#source")
        # click-to-highlight
        page.locator(".finding", has_text="Deadline").first.click()
        assert page.inner_text("#source mark") == "ASAP"
        # answer and update: answer the deadline question
        q = page.locator("#questions li").first  # highest priority: the deadline
        q.locator(".link-btn").click()
        q.locator("input[type=text]").fill("15 January 2027")
        q.locator("button[type=submit]").click()
        page.wait_for_function("document.querySelector('#brief-timeline').value === '15 January 2027'")
        # brief still marks the rest as open
        assert page.locator("input.open").count() > 0
        browser.close()

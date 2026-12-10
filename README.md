# BriefReady

**Understand the request. Clarify the scope. Build with confidence.**

Paste one client request, such as a WhatsApp or email message. BriefReady then:

- marks 10 key project decisions as **Confirmed**, **Unclear** or **Missing**, and shows the client's exact words as proof
- flags vague words like "modern", "ASAP" and "a few pages", and explains why each is risky
- builds an editable brief and checklist **only** from confirmed details; everything else says *To be confirmed*
- writes 5–7 polite questions to send back, most important first

It also has the three named improvements:

1. **Click-to-highlight evidence:** click any item and its quote lights up in the client's message.
2. **Answer and update:** type an answer, or paste the client's whole reply, and the brief updates. Contradictions are flagged instead of overwritten.
3. **Privacy masking:** emails and phone numbers are hidden in the browser before anything is sent.

Team Pixels · CodeElite

---

## Files

```
BriefReady/
├── app.py            ← run this. Web server + API, and it serves the website
├── brief.py          the pipeline: mask → AI proposes → code checks → brief, checklist, questions
├── checks.py         plain-code rules: the 10 decisions, vague words, masking, quote check, injection check
├── ai.py             Gemini → Groq → offline fallback, prompts, settings from .env
├── frontend/         the website — edit these freely
│   ├── index.html    page layout and text
│   ├── style.css     colours, fonts and spacing (change the colours at the top)
│   └── script.js     what the buttons do; talks to app.py
├── evaluation/
│   ├── evaluate.py   accuracy report on 30 labelled requests + attack/privacy tests
│   ├── dataset/      the test requests and how they were labelled
│   └── results/      reports
├── tests/            automatic tests (pytest)
├── requirements.txt
├── .env.example      copy to .env and add your API keys
└── render.yaml       free deployment on Render
```

---

## Run it (Windows, step by step)

You need **Python 3.10 or newer**. Check with `python --version`.

1. Open `C:\Projects\BriefReady` in VS Code, then open a terminal (Terminal → New Terminal).

2. Create a virtual environment and turn it on:

   ```powershell
   python -m venv .venv
   .venv\Scripts\Activate.ps1
   ```

   You should see `(.venv)` at the start of the line. If PowerShell says scripts are disabled, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, then run the second line again.

3. Install the packages:

   ```powershell
   pip install -r requirements.txt
   ```

4. Add your API keys:

   ```powershell
   copy .env.example .env
   notepad .env
   ```

   Paste your Gemini key after `GEMINI_API_KEY=` (free at https://aistudio.google.com/apikey) and your Groq key after `GROQ_API_KEY=` (free at https://console.groq.com/keys). Then save.

   > Without keys, the site still works using the offline keyword check. It's less accurate, and the page will say so.

5. Start it:

   ```powershell
   python app.py
   ```

6. Open **http://127.0.0.1:8000**. Pick a sample, click **Analyse request**, click any item to see its evidence, add an answer or use the sample client reply, then copy or download the brief.

Stop with `Ctrl + C`. Next time, run only `.venv\Scripts\Activate.ps1` and then `python app.py`.

---

## Editing the website (for Yash)

The website is plain HTML, CSS and JavaScript in `frontend/`. There is no build step: save a file and refresh the browser.

- **Text and layout:** `frontend/index.html`, which is split into sections (HEADER, HERO, HOW IT WORKS, THE TOOL).
- **Look:** `frontend/style.css`. The colours are variables at the top (`--brand`, `--ok`, `--warn`, …).
- **Behaviour:** `frontend/script.js`, split into sections (masking, talking to the server, rendering, actions).

Please keep these rules when redesigning:

- Mask text with `maskText()` before sending it, and use `unmask()` only for display.
- Show status as an icon plus a word, never by colour alone.
- Only show a field as agreed when the server says `confirmed: true`. User edits are labelled "Edited by you".
- Always show `notice` and `warnings`.

### The API in app.py

| Call | Send | Get back |
|---|---|---|
| `GET /api/samples` | — | demo requests `[{id, title, text, sample_reply}]` |
| `POST /api/analyze` | `{ "text": "<masked request>" }` | a **result** (below) |
| `POST /api/answer` | `{ request_text: result.text, findings: result.findings, category, answer, source: "client_answer" or "user" }` | a new result |
| `POST /api/reply` | `{ request_text: result.text, findings: result.findings, reply }` | a new result |
| `GET /api/health` | — | which AI providers are configured |

A **result** contains:

- `text`: the masked request.
- `findings`: always 10 items, each with `category`, `label`, `status`, `quote`, `start`, `end`, `source`, `note`, `conflict` and `answer_text`.
- `vague_terms`, `questions`, `brief` (`summary`, `fields`, `checklist`), `readiness` (`confirmed`, `total`, `score`), `provider`, `warnings` and `notice`.

To highlight an item, wrap `text[start:end]`. For answers, use `answer_text[start:end]` instead. Errors come back as `{ "detail": "message" }`.

You can try every call yourself at http://127.0.0.1:8000/docs.

---

## Tests

```powershell
pytest
```

You should see 50 tests pass. They never call a real AI, so they are free and work offline.

The optional browser test needs a one-time setup:

```powershell
pip install pytest-playwright
playwright install chromium
$env:RUN_E2E="1"; pytest tests/test_website.py
```

## Evaluation

```powershell
python evaluation\evaluate.py --provider rules    # offline baseline, instant
python evaluation\evaluate.py --provider gemini   # needs GEMINI_API_KEY (about 33 calls)
```

The report is saved to `evaluation\results\eval_<provider>.md`. It covers:

- quote validity: target 100%
- missing decisions wrongly confirmed: target 0
- precision per class: target ≥ 85%
- vague-word recall
- accuracy by category and by domain
- prompt-injection and privacy tests

**Offline baseline:** 83.7% accuracy over 300 labels, 100% of quotes real, 6/6 attack and privacy tests passed. It still confirmed 5 decisions that the labels mark as missing. Run the Gemini evaluation for the numbers you submit.

The 30 labels were written by hand. Two team members should check them (see `evaluation/dataset/LABELLING.md`).

## Deploy (free)

1. Push to GitHub.
2. In Render, choose New + → Blueprint and select the repo.
3. Add `GEMINI_API_KEY` and `GROQ_API_KEY`.

The website and API run together on one URL. The free server sleeps after 15 idle minutes, so open the site a minute before a demo.

## Privacy and safety

- Nothing is stored on the server: there is no database, and only the length of each request is logged.
- Emails and phone numbers are masked before any AI call. Names and addresses are not masked yet.
- The Gemini free tier may use inputs to improve Google's products. Use only synthetic or anonymised text.
- Results are an AI draft for a person to review, not a contract. Never commit `.env`.

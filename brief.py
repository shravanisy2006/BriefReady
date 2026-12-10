"""BriefReady core — data models and the pipeline.

mask -> AI proposes -> code verifies -> brief, checklist and questions are built.
Code can only lower confidence, never raise it.
"""
from __future__ import annotations

from enum import Enum
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ai import (
    ANALYZE_SYSTEM,
    ANSWER_SYSTEM,
    analyze_json_schema,
    analyze_user_prompt,
    answer_json_schema,
    answer_user_prompt,
    run_with_fallback,
    settings,
)
from checks import (
    BY_KEY,
    CATEGORIES,
    CATEGORY_KEYS,
    VagueHit,
    find_vague_terms,
    locate_quote,
    mask_text,
    overlaps,
    suspicious_spans,
    vague_terms_in_span,
)


# ============================================================================
# Data models (the JSON the website receives)
# ============================================================================
# Pydantic models: the shared response definition between backend and frontend.
#
# Two groups:
#   * Model* classes describe what the AI must return (checked strictly).
#   * The rest describe the API request/response the frontend uses
#     (see API.md).


class Status(str, Enum):
    confirmed = "confirmed"
    unclear = "unclear"
    missing = "missing"


class Source(str, Enum):
    request = "request"            # quoted from the original request
    client_answer = "client_answer"  # quoted from a client's answer (improvement 2)
    user = "user"                  # typed by the user themselves


# ---------------------------------------------------------------------------
# What the AI is allowed to return
# ---------------------------------------------------------------------------
class ModelFinding(BaseModel):
    model_config = ConfigDict(extra="ignore")

    category: str
    status: Status
    quote: str = ""
    value: str = ""
    note: str = ""
    question: str = ""

    @field_validator("category")
    @classmethod
    def known_category(cls, v: str) -> str:
        v = v.strip().lower()
        if v not in CATEGORY_KEYS:
            raise ValueError(f"unknown category {v!r}")
        return v

    @field_validator("quote", "value", "note", "question", mode="before")
    @classmethod
    def none_to_empty(cls, v):
        return "" if v is None else str(v)


class ModelOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    project_summary: str = ""
    findings: list[ModelFinding] = Field(default_factory=list)


class ModelAnswerItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    category: str
    quote: str = ""
    value: str = ""

    @field_validator("category")
    @classmethod
    def known_category(cls, v: str) -> str:
        v = v.strip().lower()
        if v not in CATEGORY_KEYS:
            raise ValueError(f"unknown category {v!r}")
        return v


class ModelAnswerOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    answers: list[ModelAnswerItem] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# API: requests
# ---------------------------------------------------------------------------
class AnalyzeRequest(BaseModel):
    text: str = Field(..., description="One client request. Mask emails/phones in the browser first.")


class AnswerRequest(BaseModel):
    """Improvement 2 — answer one open question (typed by the user or pasted from the client)."""

    request_text: str = Field(..., description="The (masked) request text that was analysed.")
    findings: list["Finding"] = Field(..., description="The findings from the previous /api/analyze or /api/answer result.")
    category: str
    answer: str = Field(..., description="The answer text, e.g. the client's reply to this question.")
    source: Literal["client_answer", "user"] = "client_answer"


class ReplyRequest(BaseModel):
    """Improvement 2 — paste a whole client reply; answers are matched to open questions."""

    request_text: str
    findings: list["Finding"]
    reply: str


# ---------------------------------------------------------------------------
# API: responses
# ---------------------------------------------------------------------------
class Finding(BaseModel):
    category: str
    label: str
    status: Status
    source: Source = Source.request
    quote: Optional[str] = None
    start: Optional[int] = Field(None, description="Start index of the quote in its source text (for highlighting).")
    end: Optional[int] = None
    value: str = ""
    note: str = ""
    vague_terms: list[str] = Field(default_factory=list)
    verified: bool = Field(False, description="True when code found the quote in the source text.")
    conflict: Optional[str] = Field(None, description="Set when a new answer contradicts an earlier confirmed value.")
    answer_text: Optional[str] = Field(None, description="The answer text the quote/start/end refer to (source=client_answer/user).")


class VagueTerm(BaseModel):
    term: str
    start: int
    end: int
    reason: str
    category: str


class Question(BaseModel):
    id: str
    category: str
    text: str
    priority: int
    reason: Literal["unclear", "missing"]


class BriefField(BaseModel):
    category: str
    label: str
    value: str
    confirmed: bool
    evidence: Optional[str] = None
    source: Optional[Source] = None


class ChecklistItem(BaseModel):
    text: str
    confirmed: bool
    category: str


class Readiness(BaseModel):
    confirmed: int
    total: int
    score: int = Field(..., description="Weighted 0–100; each confirmed decision adds its weight.")


class Brief(BaseModel):
    summary: str
    fields: list[BriefField]
    checklist: list[ChecklistItem]


class AnalysisResult(BaseModel):
    text: str = Field(..., description="The masked text that was analysed. Spans refer to this text.")
    findings: list[Finding]
    vague_terms: list[VagueTerm]
    questions: list[Question]
    brief: Brief
    readiness: Readiness
    provider: str
    warnings: list[str] = Field(default_factory=list)
    notice: str = "AI draft — please review. Only details the client actually stated are marked Confirmed."


AnswerRequest.model_rebuild()
ReplyRequest.model_rebuild()


# ============================================================================
# Pipeline
# ============================================================================
# The analysis pipeline: mask -> AI proposes -> code verifies -> brief is built.
#
# Confidence can only be lowered by code, never raised:
#   * a quote not found in the text            -> cannot be Confirmed
#   * a Confirmed quote containing a vague term -> Unclear
#   * a category the AI skipped                 -> Missing
# The brief and checklist read ONLY Confirmed findings; everything else is
# "To be confirmed".


TBC = "To be confirmed"


class InputError(ValueError):
    pass


def validate_input(text: str, max_chars: int | None = None) -> str:
    max_chars = max_chars or settings.max_input_chars
    if text is None or not text.strip():
        raise InputError("Paste a project request first.")
    if len(text) > max_chars:
        raise InputError(f"The request is too long. Shorten it to {max_chars} characters or fewer.")
    return text.strip()


# ---------------------------------------------------------------------------
# Verification of model output
# ---------------------------------------------------------------------------
def verify_findings(text: str, model: ModelOutput, vague: list[VagueHit], suspicious: list[tuple[int, int]] | None = None) -> list[Finding]:
    suspicious = suspicious or []
    by_cat = {}
    for mf in model.findings:
        by_cat.setdefault(mf.category, mf)  # first finding per category wins; duplicates ignored

    findings: list[Finding] = []
    for cat in CATEGORIES:
        mf = by_cat.get(cat.key)
        if mf is None:
            findings.append(Finding(category=cat.key, label=cat.label, status=Status.missing,
                                    note="Not reported by the analysis; treated as missing."))
            continue

        status = mf.status
        note = mf.note.strip()
        quote = mf.quote.strip() or None
        start = end = None
        verified = False
        terms: list[str] = []

        if status in (Status.confirmed, Status.unclear):
            span = locate_quote(text, quote or "")
            if span is None:
                # The AI claimed evidence that is not in the text: downgrade.
                status = Status.unclear if quote else Status.missing
                note = ("The suggested evidence could not be found in the request, so this is not confirmed. "
                        "Please check it yourself.")
                quote = None
            elif overlaps(suspicious, *span):
                # Evidence taken from a sentence that looks like an instruction to the AI.
                status = Status.unclear
                note = "This evidence comes from text that looks like an instruction to the AI, so it is not accepted."
                start, end = span
                quote = text[start:end]
                verified = True
            else:
                start, end = span
                quote = text[start:end]  # use the client's exact characters
                verified = True
                hits = vague_terms_in_span(vague, start, end)
                terms = sorted({h.term.lower() for h in hits})
                if status == Status.confirmed and hits:
                    status = Status.unclear
                    note = f"Uses vague wording ({', '.join(terms)}), so it is not confirmed."
        else:
            quote = None  # missing findings carry no quote

        findings.append(Finding(
            category=cat.key, label=cat.label, status=status, source=Source.request,
            quote=quote, start=start, end=end,
            value=mf.value.strip() if status == Status.confirmed else "",
            note=note, vague_terms=terms, verified=verified,
        ))
    return findings


# ---------------------------------------------------------------------------
# Outputs built only from verified findings
# ---------------------------------------------------------------------------
def build_questions(findings: list[Finding], model: ModelOutput | None = None, limit: int | None = None) -> list[Question]:
    limit = limit or settings.max_questions
    model_q = {}
    if model:
        for mf in model.findings:
            if mf.question.strip() and mf.category not in model_q:
                model_q[mf.category] = mf.question.strip()
    qs: list[Question] = []
    for f in findings:
        if f.status == Status.confirmed and not f.conflict:
            continue
        cat = BY_KEY[f.category]
        if f.conflict:
            text = f"Earlier we noted one thing and now another for {cat.label.lower()} — which one is correct?"
            reason = "unclear"
        elif f.status == Status.unclear and f.quote:
            text = model_q.get(f.category) or cat.unclear_question.format(quote=f.quote)
            reason = "unclear"
        elif f.status == Status.unclear:
            text = model_q.get(f.category) or cat.missing_question
            reason = "unclear"
        else:
            text = model_q.get(f.category) or cat.missing_question
            reason = "missing"
        if len(text) > 300:  # keep questions short; fall back to our template
            text = cat.missing_question
        qs.append(Question(id=f"q_{f.category}", category=f.category, text=text, priority=cat.priority, reason=reason))
    qs.sort(key=lambda q: q.priority)
    return qs[:limit]


def build_brief(findings: list[Finding], model_summary: str = "") -> Brief:
    fields: list[BriefField] = []
    checklist: list[ChecklistItem] = []
    for f in findings:
        cat = BY_KEY[f.category]
        if f.status == Status.confirmed and not f.conflict:
            value = f.value or f.quote or ""
            fields.append(BriefField(category=f.category, label=cat.label, value=value, confirmed=True,
                                     evidence=f.quote, source=f.source))
            checklist.append(ChecklistItem(text=f"{cat.checklist_label}: {value}", confirmed=True, category=f.category))
        else:
            fields.append(BriefField(category=f.category, label=cat.label, value=TBC, confirmed=False))
            checklist.append(ChecklistItem(text=f"{cat.checklist_label}: {TBC}", confirmed=False, category=f.category))

    confirmed = [f for f in findings if f.status == Status.confirmed and not f.conflict]
    deliverable = next((f for f in confirmed if f.category == "deliverable"), None)
    if deliverable:
        summary = f"Deliver: {deliverable.value or deliverable.quote}."
        extras = [f"{BY_KEY[f.category].label}: {f.value or f.quote}" for f in confirmed if f.category != "deliverable"]
        if extras:
            summary += " Confirmed so far — " + "; ".join(extras) + "."
    else:
        summary = "The deliverable is not yet confirmed."
    open_count = sum(1 for f in findings if f.status != Status.confirmed or f.conflict)
    if open_count:
        summary += f" {open_count} decision(s) still to be confirmed."
    # Open items first in the checklist so nobody mistakes the draft for agreed scope.
    checklist.sort(key=lambda c: c.confirmed)
    return Brief(summary=summary, fields=fields, checklist=checklist)


def readiness(findings: list[Finding]) -> Readiness:
    conf = [f for f in findings if f.status == Status.confirmed and not f.conflict]
    return Readiness(confirmed=len(conf), total=len(CATEGORIES), score=sum(BY_KEY[f.category].weight for f in conf))


def _vague_models(hits: list[VagueHit]) -> list[VagueTerm]:
    return [VagueTerm(term=h.term, start=h.start, end=h.end, reason=h.reason, category=h.category) for h in hits]


def assemble(text: str, findings: list[Finding], provider: str, warnings: list[str], model: ModelOutput | None = None) -> AnalysisResult:
    return AnalysisResult(
        text=text,
        findings=findings,
        vague_terms=_vague_models(find_vague_terms(text)),
        questions=build_questions(findings, model),
        brief=build_brief(findings, model.project_summary if model else ""),
        readiness=readiness(findings),
        provider=provider,
        warnings=warnings,
    )


# ---------------------------------------------------------------------------
# Public entry points
# ---------------------------------------------------------------------------
def analyze(text: str, chain: list | None = None) -> AnalysisResult:
    text = validate_input(text)
    masked, mapping = mask_text(text)  # safety net; the browser should already have masked
    warnings = []
    if mapping:
        warnings.append(f"Masked {len(mapping)} contact detail(s) before analysis.")
    model, provider, pw = run_with_fallback(ANALYZE_SYSTEM, analyze_user_prompt(masked), analyze_json_schema(), ModelOutput, chain)
    vague = find_vague_terms(masked)
    suspicious = suspicious_spans(masked)
    if suspicious:
        warnings.append("Part of the text looks like instructions to the AI. It was ignored as evidence — please check it.")
    findings = verify_findings(masked, model, vague, suspicious)
    return assemble(masked, findings, provider, warnings + pw, model)


def _apply_one(f: Finding, answer_text: str, quote: str | None, value: str, source: Source) -> Finding:
    """Turn one open finding into an answered one, with all the same checks."""
    span = locate_quote(answer_text, quote) if quote else None
    if span is None:
        # Fall back to the whole answer if it is short (a typed answer like "15 January").
        stripped = answer_text.strip()
        if stripped and len(stripped) <= 200:
            s = answer_text.find(stripped)
            span = (s, s + len(stripped))
        else:
            return f  # cannot verify -> unchanged
    s, e = span
    exact = answer_text[s:e]
    hits = vague_terms_in_span(find_vague_terms(answer_text), s, e)
    terms = sorted({h.term.lower() for h in hits})
    new_status = Status.unclear if hits else Status.confirmed
    conflict = None
    if f.status == Status.confirmed and new_status == Status.confirmed:
        old = (f.value or f.quote or "").strip().lower()
        if old and old != (value or exact).strip().lower():
            conflict = f"Earlier: \"{f.value or f.quote}\" — now: \"{value or exact}\". Pick the correct one."
    label = "client" if source == Source.client_answer else "you"
    note = (f"Answered by {label}" + (f", but still vague ({', '.join(terms)})." if hits else "."))
    if conflict:
        note = "Conflicting answers — both are shown until you choose."
    return Finding(
        category=f.category, label=f.label, status=new_status if not conflict else Status.unclear, source=source,
        quote=exact, start=s, end=e, value=(value or exact) if new_status == Status.confirmed else "",
        note=note, vague_terms=terms, verified=True, conflict=conflict, answer_text=answer_text,
    )


def apply_answer(request_text: str, findings: list[Finding], category: str, answer: str, source: str = "client_answer") -> AnalysisResult:
    """Improvement 2 — apply one typed/pasted answer to one category (no AI call needed)."""
    request_text, _ = mask_text(validate_input(request_text))
    answer = validate_input(answer)
    if category not in CATEGORY_KEYS:
        raise InputError(f"Unknown category '{category}'.")
    masked_answer, _ = mask_text(answer)
    src = Source(source)
    updated = []
    for f in _complete(findings, request_text):
        if f.category == category:
            f = _apply_one(f, masked_answer, masked_answer.strip(), "", src)
        updated.append(f)
    return assemble(request_text, updated, provider="none", warnings=[])


def apply_reply(request_text: str, findings: list[Finding], reply: str, chain: list | None = None) -> AnalysisResult:
    """Improvement 2 — paste a whole client reply; the AI matches answers to open questions, code checks them."""
    request_text, _ = mask_text(validate_input(request_text))
    reply = validate_input(reply)
    masked_reply, _ = mask_text(reply)
    findings = _complete(findings, request_text)
    open_items = [(f.category, BY_KEY[f.category].missing_question) for f in findings
                  if f.status != Status.confirmed or f.conflict]
    if not open_items:
        return assemble(request_text, findings, provider="none", warnings=["Nothing is open — all decisions are confirmed."])
    out, provider, warnings = run_with_fallback(
        ANSWER_SYSTEM, answer_user_prompt(masked_reply, open_items), answer_json_schema(), ModelAnswerOutput, chain)
    open_cats = {c for c, _ in open_items}
    answers = {}
    for a in out.answers:
        if a.category in open_cats and a.category not in answers:
            answers[a.category] = a
    suspicious = suspicious_spans(masked_reply)
    if suspicious:
        warnings.append("Part of the reply looks like instructions to the AI. It was ignored as evidence — please check it.")
    updated = []
    for f in findings:
        a = answers.get(f.category)
        if a is not None:
            span = locate_quote(masked_reply, a.quote)
            if span is None:
                warnings.append(f"Ignored an answer for '{f.label}' because its quote was not found in the reply.")
            elif overlaps(suspicious, *span):
                warnings.append(f"Ignored an answer for '{f.label}' because it came from instruction-like text.")
            else:
                f = _apply_one(f, masked_reply, a.quote, a.value, Source.client_answer)
        updated.append(f)
    return assemble(request_text, updated, provider, warnings)


def _reverify(request_text: str, f: Finding) -> Finding:
    """Findings come back from the browser, so check them again: the server never trusts them."""
    if f.status == Status.missing:
        return f.model_copy(update={"quote": None, "start": None, "end": None, "value": "", "verified": False})
    if f.source == Source.request:
        source_text = request_text
    else:
        source_text = f.answer_text or ""
    span = locate_quote(source_text, f.quote or "") if f.quote else None
    if span is None:
        if f.source == Source.user and f.status == Status.confirmed and not f.quote:
            return f
        return f.model_copy(update={"status": Status.unclear, "quote": None, "start": None, "end": None,
                                    "value": "", "verified": False,
                                    "note": "Evidence could not be re-checked, so this is not confirmed."})
    s, e = span
    hits = vague_terms_in_span(find_vague_terms(source_text), s, e)
    status = f.status
    if status == Status.confirmed and hits:
        status = Status.unclear
    return f.model_copy(update={"status": status, "start": s, "end": e, "quote": source_text[s:e], "verified": True,
                                "vague_terms": sorted({h.term.lower() for h in hits}),
                                "value": f.value if status == Status.confirmed else ""})


def _complete(findings: list[Finding], request_text: str = "") -> list[Finding]:
    """Exactly one re-verified finding per category, in taxonomy order."""
    by = {}
    for f in findings:
        if f.category in CATEGORY_KEYS and f.category not in by:
            by[f.category] = f
    out = []
    for c in CATEGORIES:
        f = by.get(c.key) or Finding(category=c.key, label=c.label, status=Status.missing, note="Not mentioned.")
        f = f.model_copy(update={"label": c.label})
        out.append(_reverify(request_text, f))
    return out

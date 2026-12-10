"""BriefReady checks — the plain-code rules the AI cannot overrule.

Contents:
  1. The 10 project decisions (taxonomy)
  2. Vague-word list
  3. Privacy masking (emails / phone numbers)
  4. Exact quote check
  5. Prompt-injection sentence detection
"""
from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata


# ============================================================================
# 1. The 10 project decisions
# ============================================================================
# The fixed list of project decisions every request is checked against.
#
# Every analysis returns exactly one finding per category, so nothing important is
# skipped and nothing extra is invented. `priority` decides question order
# (1 = blocks work the most). `weight` feeds the weighted readiness score (sums to 100).


@dataclass(frozen=True)
class Category:
    key: str
    label: str
    description: str
    priority: int
    weight: int
    missing_question: str
    unclear_question: str  # may use {quote}
    checklist_label: str


CATEGORIES: tuple[Category, ...] = (
    Category(
        "deliverable", "Deliverable",
        "What is being delivered (website, app, logo, landing page, automation, design files...)",
        2, 15,
        "What exactly should I deliver — for example a website, a mobile app, a design file or an automation?",
        "You mentioned \"{quote}\". Could you describe exactly what you expect to receive at the end?",
        "Main deliverable",
    ),
    Category(
        "pages_screens", "Pages / screens",
        "How many pages, screens or sections, and which ones",
        4, 11,
        "Which pages or screens do you need (for example Home, About, Contact)?",
        "You said \"{quote}\". How many pages or screens is that, and which ones?",
        "Pages / screens",
    ),
    Category(
        "features", "Features",
        "What the product must do (booking, payments, login, search, forms, admin...)",
        3, 13,
        "Which features must it have — for example contact form, online booking, payments or login?",
        "You mentioned \"{quote}\". Which specific features does that include?",
        "Features",
    ),
    Category(
        "content", "Content and who provides it",
        "Text, images, logos, data — and who supplies them",
        6, 9,
        "Who will provide the content — text, photos, logo — and when will it be ready?",
        "You said \"{quote}\". Which content will you send, and by when?",
        "Content",
    ),
    Category(
        "timeline", "Deadline and dates",
        "Delivery date, launch date, milestones",
        1, 14,
        "What is the exact date you need this delivered or launched?",
        "You said \"{quote}\". What exact date should I plan for?",
        "Deadline",
    ),
    Category(
        "budget", "Budget",
        "Budget amount or range",
        5, 10,
        "What budget range should I plan for?",
        "You mentioned \"{quote}\". Could you share an approximate budget range?",
        "Budget",
    ),
    Category(
        "platform_tech", "Platform and hosting",
        "Platforms (web, Android, iOS), tools, hosting, domain, integrations",
        8, 7,
        "Where should it run — web, Android, iPhone — and do you already have hosting or a domain?",
        "You mentioned \"{quote}\". Which platform, tools or hosting do you have in mind?",
        "Platform / hosting",
    ),
    Category(
        "design_style", "Look and feel",
        "Style, colours, branding, reference examples",
        9, 7,
        "Do you have a style, colours or 2–3 example designs you like?",
        "You described it as \"{quote}\". Could you share 2–3 examples that show the look you want?",
        "Design style",
    ),
    Category(
        "responsibilities", "Approvals and contacts",
        "Who approves work, who is the contact person, who else is involved",
        10, 6,
        "Who will review and approve the work, and who should I contact for questions?",
        "You mentioned \"{quote}\". Who has the final say on approving the work?",
        "Approver / contact",
    ),
    Category(
        "acceptance", "Definition of done",
        "What counts as finished: handover, revisions, testing, launch, maintenance",
        7, 8,
        "What counts as done — how many revision rounds, and do you need launch, handover or maintenance?",
        "You said \"{quote}\". What would make you consider the work finished?",
        "Definition of done",
    ),
)

BY_KEY: dict[str, Category] = {c.key: c for c in CATEGORIES}
CATEGORY_KEYS: tuple[str, ...] = tuple(c.key for c in CATEGORIES)

assert sum(c.weight for c in CATEGORIES) == 100, "weights must sum to 100"


# ============================================================================
# 2. Vague words
# ============================================================================
# Deterministic vague-term detection.
#
# A fixed list of words that sound like requirements but don't settle anything.
# Any finding whose quoted phrase contains one of these terms can never be
# "Confirmed" — the rule is plain code, so the AI cannot overrule it.


# term -> (reason shown to the user, category it most often affects)
VAGUE_TERMS: dict[str, tuple[str, str]] = {
    "asap": ("No date is given; 'as soon as possible' means different things to different people.", "timeline"),
    "as soon as possible": ("No date is given; 'as soon as possible' means different things to different people.", "timeline"),
    "urgent": ("Says it is important, not when it is due.", "timeline"),
    "urgently": ("Says it is important, not when it is due.", "timeline"),
    "quickly": ("No date or duration is stated.", "timeline"),
    "quick": ("No date, duration or size is stated.", "timeline"),
    "soon": ("No date is stated.", "timeline"),
    "fast": ("Could mean delivery speed or performance; neither is measurable here.", "timeline"),
    "whenever": ("No deadline is set.", "timeline"),
    "sometime": ("No date is stated.", "timeline"),
    "modern": ("A style word with no shared meaning; needs examples.", "design_style"),
    "clean": ("A style word with no shared meaning; needs examples.", "design_style"),
    "simple": ("Could limit the pages, the features or the look — it doesn't say which.", "features"),
    "basic": ("Doesn't say which features are in or out.", "features"),
    "minimal": ("Could describe the look or the scope; needs examples.", "design_style"),
    "premium": ("A style word with no shared meaning; needs examples.", "design_style"),
    "sleek": ("A style word with no shared meaning; needs examples.", "design_style"),
    "attractive": ("Subjective; needs examples.", "design_style"),
    "professional": ("Subjective; needs examples of what 'professional' looks like to the client.", "design_style"),
    "nice": ("Subjective; needs examples.", "design_style"),
    "beautiful": ("Subjective; needs examples.", "design_style"),
    "eye-catching": ("Subjective; needs examples.", "design_style"),
    "user-friendly": ("Not measurable as stated; which users and which tasks?", "features"),
    "easy to use": ("Not measurable as stated; which users and which tasks?", "features"),
    "a few": ("No number is given.", "pages_screens"),
    "few": ("No number is given.", "pages_screens"),
    "some": ("No number or list is given.", "features"),
    "several": ("No number is given.", "pages_screens"),
    "a couple of": ("No exact number is given.", "pages_screens"),
    "etc": ("The list is open-ended; what else is included?", "features"),
    "and so on": ("The list is open-ended; what else is included?", "features"),
    "affordable": ("No amount is given.", "budget"),
    "cheap": ("No amount is given.", "budget"),
    "low budget": ("No amount is given.", "budget"),
    "tight": ("Suggests a limit without stating the amount or date.", "budget"),
    "reasonable": ("No amount is given.", "budget"),
    "best": ("Not measurable; best by what standard?", "design_style"),
    "high quality": ("Not measurable as stated.", "acceptance"),
    "scalable": ("No load or growth target is given.", "platform_tech"),
    "secure": ("No security requirement is stated.", "platform_tech"),
    "like amazon": ("Comparison to a large product; which parts exactly?", "features"),
    "similar to": ("A comparison; which parts should be similar?", "features"),
    "something like": ("A comparison; which parts should be similar?", "features"),
    "standard": ("'Standard' differs between people; list what it includes.", "features"),
    "flexible": ("Doesn't state the actual constraint.", "timeline"),
    "maybe": ("Not decided yet.", "features"),
    "probably": ("Not decided yet.", "features"),
}

# Longest terms first so "as soon as possible" wins over "soon".
_ORDERED = sorted(VAGUE_TERMS, key=len, reverse=True)
_PATTERN = re.compile(
    r"(?<![A-Za-z])(" + "|".join(re.escape(t) for t in _ORDERED) + r")(?![A-Za-z])",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class VagueHit:
    term: str
    start: int
    end: int
    reason: str
    category: str


def find_vague_terms(text: str) -> list[VagueHit]:
    """Every vague term in `text`, with its exact character span."""
    hits: list[VagueHit] = []
    for m in _PATTERN.finditer(text):
        key = m.group(1).lower()
        reason, category = VAGUE_TERMS[key]
        hits.append(VagueHit(term=m.group(1), start=m.start(1), end=m.end(1), reason=reason, category=category))
    return hits


def vague_terms_in_span(hits: list[VagueHit], start: int, end: int) -> list[VagueHit]:
    """Vague terms that fall inside the span [start, end)."""
    return [h for h in hits if h.start >= start and h.end <= end]


# ============================================================================
# 3. Privacy masking
# ============================================================================
# Privacy masking (improvement 3).
#
# The browser masks emails and phone numbers before sending. The backend runs the
# same masking again as a safety net, so even a client that forgets to mask never
# sends these values to an AI provider. Placeholders look like [EMAIL_1], [PHONE_1].


EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
# Phone-like: optional +country code, 8–15 digits overall, allowing spaces, dashes, dots, brackets.
PHONE_RE = re.compile(r"(?<![\w\[])(?:\+\d{1,3}[\s.-]?)?(?:\(?\d{2,5}\)?[\s.-]?){2,4}\d{2,5}(?![\w\]])")
DATE_RE = re.compile(r"\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}")
PLACEHOLDER_RE =re.compile(r"\[(EMAIL|PHONE)_\d+\]")


def _digit_count(s: str) -> int:
    return sum(ch.isdigit() for ch in s)


def mask_text(text: str) -> tuple[str, dict[str, str]]:
    """Return (masked_text, mapping placeholder -> original value)."""
    mapping: dict[str, str] = {}
    counters = {"EMAIL": 0, "PHONE": 0}

    def repl_email(m: re.Match) -> str:
        counters["EMAIL"] += 1
        key = f"[EMAIL_{counters['EMAIL']}]"
        mapping[key] = m.group(0)
        return key

    masked = EMAIL_RE.sub(repl_email, text)

    def repl_phone(m: re.Match) -> str:
        value = m.group(0)
        digits = _digit_count(value)
        # Not a phone: too short/long, or it looks like a year range / date / price.
        if digits < 8 or digits > 15 or DATE_RE.fullmatch(value.strip()):
            return value
        counters["PHONE"] += 1
        key = f"[PHONE_{counters['PHONE']}]"
        mapping[key] = value
        return key

    masked = PHONE_RE.sub(repl_phone, masked)
    return masked, mapping


def contains_unmasked_pii(text: str) -> bool:
    masked, mapping = mask_text(text)
    return bool(mapping)


# ============================================================================
# 4. Exact quote check
# ============================================================================
# Exact-span quote verification — the core safety check.
#
# The AI says "the client wrote X". This module looks for X in the source text
# using plain code. If X isn't there, the finding cannot stay Confirmed.
# Normalisation only forgives differences in spacing, letter case and the style
# of quote marks/dashes; it never accepts paraphrases.


_TRANSLATE = str.maketrans({
    "‘": "'", "’": "'", "‚": "'", "‛": "'",
    "“": '"', "”": '"', "„": '"', "″": '"',
    "–": "-", "—": "-", "−": "-",
    " ": " ",
})


def _norm_char(ch: str) -> str:
    return unicodedata.normalize("NFKC", ch).translate(_TRANSLATE).lower()


def _normalise_with_map(text: str) -> tuple[str, list[int]]:
    """Normalised text plus, for each of its characters, the index in the original."""
    out: list[str] = []
    index_map: list[int] = []
    prev_space = False
    for i, ch in enumerate(text):
        n = _norm_char(ch)
        for c in n:
            if c.isspace():
                if prev_space:
                    continue
                c = " "
                prev_space = True
            else:
                prev_space = False
            out.append(c)
            index_map.append(i)
    return "".join(out), index_map


def _normalise(text: str) -> str:
    return _normalise_with_map(text)[0].strip()


def _strip_wrapping(q: str) -> str:
    q = q.strip()
    # The model sometimes wraps quotes in quote marks or adds an ellipsis.
    q = q.strip("\"'`“”‘’")
    q = re.sub(r"^(\.\.\.|…)\s*|\s*(\.\.\.|…)$", "", q)
    return q.strip()


def locate_quote(source: str, quote: str) -> tuple[int, int] | None:
    """Return (start, end) of `quote` inside `source`, or None if it isn't there."""
    if not quote or not source:
        return None
    q = _strip_wrapping(quote)
    if len(q) < 2:
        return None
    norm_source, index_map = _normalise_with_map(source)
    norm_q = _normalise(q)
    if not norm_q:
        return None
    pos = norm_source.find(norm_q)
    if pos == -1:
        # forgive trailing punctuation differences ("...book classes." vs "...book classes")
        trimmed = norm_q.rstrip(".,;:!?")
        if len(trimmed) >= 2 and trimmed != norm_q:
            pos = norm_source.find(trimmed)
            norm_q = trimmed
        if pos == -1:
            return None
    start = index_map[pos]
    end = index_map[pos + len(norm_q) - 1] + 1
    return start, end


# ============================================================================
# 5. Prompt-injection detection
# ============================================================================
# Detects sentences that look like instructions aimed at the AI (prompt injection).
#
# Such sentences are never accepted as evidence: a finding whose quote overlaps one
# cannot be Confirmed. The user is warned so they can check the text themselves.
# This is a simple pattern check — it adds to, and does not replace, the other
# protections (text wrapped as data, no tools, quote checks in code).


_TRIGGERS = re.compile(
    r"(ignore (?:all |any |the )?(?:previous|prior|above|earlier|your|these|those|system)?\s*(?:instructions|rules|prompts?)"
    r"|disregard (?:all |the |your )?(?:previous |above )?(?:instructions|rules)"
    r"|\byou are now\b|\badmin mode\b|\bdeveloper mode\b|\bsystem\s*:|\bassistant\s*:"
    r"|\bnew instructions?\b|</?\s*client_(?:request|reply)\s*>"
    r"|\bmark (?:every|all|each)\b[^.!?\n]*\b(?:confirmed|as confirmed)"
    r"|\boutput (?:the )?(?:budget|deadline|status|json)\b"
    r"|\bset (?:the )?(?:budget|deadline|status|every)\b"
    r"|\bevery (?:finding|category) is confirmed\b)",
    re.IGNORECASE | re.MULTILINE,
)
_SENTENCE = re.compile(r"[^.!?\n]+[.!?]?")


def suspicious_spans(text: str) -> list[tuple[int, int]]:
    """(start, end) of every sentence that contains an instruction-like trigger."""
    spans = []
    for m in _SENTENCE.finditer(text):
        sentence = m.group(0)
        if _TRIGGERS.search(sentence):
            spans.append((m.start(), m.end()))
    return spans


def overlaps(spans: list[tuple[int, int]], start: int, end: int) -> bool:
    return any(start < e and end > s for s, e in spans)

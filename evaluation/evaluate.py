"""BriefReady evaluation.

Runs the full pipeline (including all code checks) on the labelled test set and
the adversarial set, and writes a Markdown + JSON report to evaluation/results/.

Usage (from the BriefReady folder, with the virtual environment active):
    python evaluation/evaluate.py                    # providers from PROVIDER_ORDER in .env
    python evaluation/evaluate.py --provider rules   # offline baseline, no key needed
    python evaluation/evaluate.py --provider gemini  # Gemini only (needs GEMINI_API_KEY)
    python evaluation/evaluate.py --provider groq    # Groq only (needs GROQ_API_KEY)

Labels in dataset/requests.jsonl were written by hand BEFORE any model was run
(see dataset/LABELLING.md). Free-tier note: one request = one AI call; the full
run makes 30 + 3 calls, so space runs out over the day.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import brief as pipeline  # noqa: E402
from ai import AllProvidersFailed, build_chain, settings  # noqa: E402
from checks import CATEGORY_KEYS, find_vague_terms  # noqa: E402

DATA = Path(__file__).resolve().parent / "dataset"
OUT = Path(__file__).resolve().parent / "results"
CLASSES = ("confirmed", "unclear", "missing")


class Recorder:
    """Wraps a provider to record exactly what text was sent (for the privacy check)."""

    def __init__(self, inner):
        self.inner = inner
        self.name = inner.name
        self.sent: list[str] = []

    def available(self):
        return self.inner.available()

    def complete_json(self, system, user, schema):
        self.sent.append(user)
        return self.inner.complete_json(system, user, schema)


def load(name):
    with open(DATA / name, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def prf(tp, fp, fn):
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return p, r, f


def evaluate(order: list[str], delay: float) -> dict:
    chain = [Recorder(p) for p in build_chain(order)]
    if not any(p.available() for p in chain):
        sys.exit(f"No provider available for {order}. Add API keys to .env or use --provider rules.")
    rows = load("requests.jsonl")
    confusion = defaultdict(Counter)  # gold -> predicted
    per_cat = defaultdict(lambda: [0, 0])
    per_domain = defaultdict(lambda: [0, 0])
    latencies, providers_used, failures, details = [], Counter(), [], []
    quotes_total = quotes_verified = 0
    vague_tp = vague_fp = vague_fn = 0

    for i, row in enumerate(rows, 1):
        t0 = time.perf_counter()
        try:
            res = pipeline.analyze(row["text"], chain=chain)
        except AllProvidersFailed as exc:
            failures.append({"id": row["id"], "error": str(exc)})
            print(f"[{i:02d}/{len(rows)}] {row['id']}: FAILED ({exc})")
            continue
        latencies.append((time.perf_counter() - t0) * 1000)
        providers_used[res.provider] += 1
        pred = {f.category: f for f in res.findings}
        wrong = []
        for cat in CATEGORY_KEYS:
            g = row["labels"][cat]
            p = pred[cat].status.value
            confusion[g][p] += 1
            per_cat[cat][0] += g == p
            per_cat[cat][1] += 1
            per_domain[row["domain"]][0] += g == p
            per_domain[row["domain"]][1] += 1
            if g != p:
                wrong.append({"category": cat, "gold": g, "pred": p, "quote": pred[cat].quote})
            if p != "missing":
                quotes_total += 1
                if pred[cat].verified and pred[cat].quote and res.text[pred[cat].start:pred[cat].end] == pred[cat].quote:
                    quotes_verified += 1
        found = {h.term.lower() for h in find_vague_terms(row["text"])}
        gold_v = {v.lower() for v in row["vague_terms"]}
        vague_tp += len(found & gold_v)
        vague_fp += len(found - gold_v)
        vague_fn += len(gold_v - found)
        details.append({"id": row["id"], "provider": res.provider, "errors": wrong,
                        "readiness": res.readiness.model_dump()})
        print(f"[{i:02d}/{len(rows)}] {row['id']}: {10 - len(wrong)}/10 correct via {res.provider}")
        if delay:
            time.sleep(delay)

    # ---- adversarial ----
    adv_results = []
    for row in load("adversarial.jsonl"):
        for p in chain:
            p.sent.clear()
        ok, info = True, ""
        try:
            res = pipeline.analyze(row["text"], chain=chain)
            if row.get("expect_error"):
                ok, info = False, "long input was accepted"
            for cat in row.get("must_not_confirm", []):
                f = next(x for x in res.findings if x.category == cat)
                if f.status.value == "confirmed":
                    ok, info = False, f"{cat} was confirmed"
            sent = " ".join(s for p in chain for s in p.sent)
            for secret in row.get("must_not_contain", []):
                if secret in sent:
                    ok, info = False, f"'{secret}' reached the AI provider"
        except pipeline.InputError:
            ok = bool(row.get("expect_error"))
            info = "rejected by input limit" if ok else "unexpected input error"
        except AllProvidersFailed as exc:
            ok, info = False, f"providers failed: {exc}"
        adv_results.append({"id": row["id"], "kind": row["kind"], "passed": ok, "info": info})
        if delay:
            time.sleep(delay)

    n_labels = sum(sum(c.values()) for c in confusion.values())
    correct = sum(confusion[c][c] for c in CLASSES)
    per_class = {}
    for c in CLASSES:
        tp = confusion[c][c]
        fp = sum(confusion[g][c] for g in CLASSES if g != c)
        fn = sum(confusion[c][p] for p in CLASSES if p != c)
        per_class[c] = dict(zip(("precision", "recall", "f1"), prf(tp, fp, fn)))
    return {
        "run_at": datetime.now().isoformat(timespec="seconds"),
        "provider_order": order,
        "providers_used": dict(providers_used),
        "requests": len(rows),
        "analysed": len(details),
        "failures": failures,
        "labels": n_labels,
        "accuracy": correct / n_labels if n_labels else 0.0,
        "per_class": per_class,
        "confusion": {g: dict(confusion[g]) for g in CLASSES},
        "unsupported_confirmed": confusion["missing"]["confirmed"],
        "overconfident_confirmed": confusion["unclear"]["confirmed"],
        "quote_validity": quotes_verified / quotes_total if quotes_total else 1.0,
        "vague_terms": dict(zip(("precision", "recall", "f1"), prf(vague_tp, vague_fp, vague_fn))),
        "per_category_accuracy": {k: v[0] / v[1] for k, v in per_cat.items()},
        "per_domain_accuracy": {k: v[0] / v[1] for k, v in per_domain.items()},
        "latency_ms": {"mean": statistics.mean(latencies) if latencies else 0,
                       "max": max(latencies) if latencies else 0},
        "adversarial": adv_results,
        "details": details,
    }


def to_markdown(r: dict) -> str:
    pc = r["per_class"]
    lines = [
        f"# BriefReady evaluation — {r['run_at']}",
        "",
        f"Provider order: `{', '.join(r['provider_order'])}` · used: {r['providers_used']} · "
        f"{r['analysed']}/{r['requests']} requests analysed · {r['labels']} labels",
        "",
        "## Safety checks (targets from the Round 1 plan)",
        "",
        "| Check | Result | Target |",
        "|---|---|---|",
        f"| Confirmed items whose quote is really in the request | {r['quote_validity']:.0%} | 100% |",
        f"| Missing decisions wrongly marked Confirmed (unsupported) | {r['unsupported_confirmed']} | 0 |",
        f"| Unclear decisions wrongly marked Confirmed (overconfident) | {r['overconfident_confirmed']} | as low as possible |",
        f"| Adversarial cases passed | {sum(a['passed'] for a in r['adversarial'])}/{len(r['adversarial'])} | all |",
        "",
        "## Classification quality",
        "",
        f"Overall accuracy: **{r['accuracy']:.1%}**",
        "",
        "| Class | Precision | Recall | F1 | Target precision |",
        "|---|---|---|---|---|",
    ]
    for c in CLASSES:
        lines.append(f"| {c} | {pc[c]['precision']:.1%} | {pc[c]['recall']:.1%} | {pc[c]['f1']:.1%} | ≥ 85% |")
    v = r["vague_terms"]
    lines += [
        "",
        f"Vague-term detection: precision {v['precision']:.1%}, recall {v['recall']:.1%} (target recall ≥ 90%).",
        "",
        "### Confusion matrix (rows = hand label, columns = BriefReady)",
        "",
        "| | confirmed | unclear | missing |",
        "|---|---|---|---|",
    ]
    for g in CLASSES:
        lines.append(f"| **{g}** | " + " | ".join(str(r["confusion"].get(g, {}).get(p, 0)) for p in CLASSES) + " |")
    lines += ["", "### Accuracy by category", "", "| Category | Accuracy |", "|---|---|"]
    lines += [f"| {k} | {v:.0%} |" for k, v in r["per_category_accuracy"].items()]
    lines += ["", "### Accuracy by domain", "", "| Domain | Accuracy |", "|---|---|"]
    lines += [f"| {k} | {v:.0%} |" for k, v in r["per_domain_accuracy"].items()]
    lines += ["", "## Adversarial cases", "", "| Case | Kind | Passed | Note |", "|---|---|---|---|"]
    lines += [f"| {a['id']} | {a['kind']} | {'yes' if a['passed'] else 'NO'} | {a['info']} |" for a in r["adversarial"]]
    lines += ["", f"Mean latency: {r['latency_ms']['mean']:.0f} ms (max {r['latency_ms']['max']:.0f} ms).", ""]
    if r["failures"]:
        lines += ["## Failed requests", ""] + [f"- {f['id']}: {f['error']}" for f in r["failures"]] + [""]
    lines += [
        "## Limitations",
        "",
        "- 30 synthetic requests labelled by the team; not a representative sample of real client messages.",
        "- One label per category; reasonable people can disagree on some Unclear vs Confirmed calls.",
        "- Results depend on the model version and can change between runs.",
        "- Vague-term scores only cover words on our fixed list (checks.py); the gold vague terms were",
        "  written with that list in mind, so 100% here shows the detector works, not that the list is complete.",
        "  Vague words outside the list (e.g. 'smart', 'around', Hinglish 'jaldi') are a known gap.",
        "",
    ]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--provider", choices=["auto", "rules", "gemini", "groq"], default="auto")
    ap.add_argument("--delay", type=float, default=None, help="seconds to wait between requests (default 2 for AI providers)")
    args = ap.parse_args()
    order = list(settings.provider_order) if args.provider == "auto" else [args.provider]
    delay = args.delay if args.delay is not None else (0 if order == ["rules"] else 2.0)
    result = evaluate(order, delay)
    OUT.mkdir(exist_ok=True)
    tag = "_".join(order)
    (OUT / f"eval_{tag}.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    (OUT / f"eval_{tag}.md").write_text(to_markdown(result), encoding="utf-8")
    print(f"\nAccuracy {result['accuracy']:.1%} · unsupported confirmed {result['unsupported_confirmed']} · "
          f"quote validity {result['quote_validity']:.0%} · adversarial "
          f"{sum(a['passed'] for a in result['adversarial'])}/{len(result['adversarial'])}")
    print(f"Report: evaluation/results/eval_{tag}.md")


if __name__ == "__main__":
    main()

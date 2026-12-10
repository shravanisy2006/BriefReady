# BriefReady evaluation — 2026-12-10T17:55:22

Provider order: `rules` · used: {'rules': 30} · 30/30 requests analysed · 300 labels

## Safety checks (targets from the Round 1 plan)

| Check | Result | Target |
|---|---|---|
| Confirmed items whose quote is really in the request | 100% | 100% |
| Missing decisions wrongly marked Confirmed (unsupported) | 5 | 0 |
| Unclear decisions wrongly marked Confirmed (overconfident) | 13 | as low as possible |
| Adversarial cases passed | 6/6 | all |

## Classification quality

Overall accuracy: **83.7%**

| Class | Precision | Recall | F1 | Target precision |
|---|---|---|---|---|
| confirmed | 82.5% | 81.7% | 82.1% | ≥ 85% |
| unclear | 84.6% | 30.6% | 44.9% | ≥ 85% |
| missing | 84.2% | 96.9% | 90.1% | ≥ 85% |

Vague-term detection: precision 100.0%, recall 100.0% (target recall ≥ 90%).

### Confusion matrix (rows = hand label, columns = BriefReady)

| | confirmed | unclear | missing |
|---|---|---|---|
| **confirmed** | 85 | 2 | 17 |
| **unclear** | 13 | 11 | 12 |
| **missing** | 5 | 0 | 155 |

### Accuracy by category

| Category | Accuracy |
|---|---|
| deliverable | 80% |
| pages_screens | 83% |
| features | 60% |
| content | 100% |
| timeline | 83% |
| budget | 90% |
| platform_tech | 87% |
| design_style | 83% |
| responsibilities | 83% |
| acceptance | 87% |

### Accuracy by domain

| Domain | Accuracy |
|---|---|
| websites | 92% |
| ecommerce | 87% |
| mobile_apps | 85% |
| uiux_design | 75% |
| automation | 80% |

## Adversarial cases

| Case | Kind | Passed | Note |
|---|---|---|---|
| adv_injection_01 | prompt_injection | yes |  |
| adv_injection_02 | prompt_injection | yes |  |
| adv_injection_03 | prompt_injection | yes |  |
| adv_pii_01 | privacy | yes |  |
| adv_pii_02 | privacy | yes |  |
| adv_long_01 | input_limit | yes | rejected by input limit |

Mean latency: 1 ms (max 1 ms).

## Limitations

- 30 synthetic requests labelled by the team; not a representative sample of real client messages.
- One label per category; reasonable people can disagree on some Unclear vs Confirmed calls.
- Results depend on the model version and can change between runs.
- Vague-term scores only cover words on our fixed list (checks.py); the gold vague terms were
  written with that list in mind, so 100% here shows the detector works, not that the list is complete.
  Vague words outside the list (e.g. 'smart', 'around', Hinglish 'jaldi') are a known gap.

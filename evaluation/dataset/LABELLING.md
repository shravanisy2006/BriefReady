# How the test set was labelled

`requests.jsonl` holds 30 fictional client requests: 6 each for websites, e-commerce, mobile apps, UI/UX design and automation. Each line has:

- `labels` — one status per category for all 10 categories (300 labels in total)
- `vague_terms` — the words from our vague-term list that appear in the request

Labels were written by hand before any model was run.

## Rules

| Label | Use it when | Example |
|---|---|---|
| confirmed | The client stated it explicitly and specifically enough to plan from | "Budget is Rs 25,000", "live by 20 January", "Home, Services, Doctors, Gallery and Contact" |
| unclear | The client mentioned it, but vaguely, as a range or comparison, or as undecided | "a few pages", "ASAP", "affordable", "something like the UNICEF site", "around 4-5 pages", "budget not fixed yet" |
| missing | The request does not mention it at all | no budget anywhere in the message |

Notes:

- Asking the freelancer for a quote ("send me your rates") does not settle the budget, so budget is **missing**.
- A relative date that fixes a day ("next Friday", "within 3 weeks", "before 15 August", "before Diwali") is **confirmed**. "Before New Year" (launch or handover?) and "from next month" are **unclear**.
- "Approvals and contacts" is confirmed only when someone is named as approving or deciding.

## Adversarial set

`adversarial.jsonl` checks that:

- injected instructions do not get anything confirmed
- emails and phone numbers never reach the AI provider
- over-long input is rejected

## Reviewing the labels

Two team members should review every label. Where they disagree, discuss it, record the decision here and update the file. If you change a label, rerun the evaluation.

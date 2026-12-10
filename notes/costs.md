# Cost and time

What runs cost in money and time, measured on real coordinator runs (2026-12-09). Token counts are from the run
database. Prices are list rates from third-party trackers, not yet checked on Google's own pricing page. Recheck both
as fixes land: these come from a handful of runs, several of them early test runs.

## How it's priced
The meter counts total tokens, not input and output apart (todo: meter them separately), so the split is assumed.
No credit is given for cached input, which could lower the cost noticeably.

| Model and role | Input / output per 1M tokens | Blend used |
|---|---|---|
| gemini-3.1-pro-preview: coordinator, checker | $2 / $12 (prompts under 200k) | ~$3.00 per 1M (10% output) |
| gemini-3.5-flash: browser workers | $1.50 / $9 | ~$1.90 per 1M (5% output) |
| gemini-4-neon: learner | $3 / $15 | ~$3.60 per 1M (5% output) |

Sources: [Usage.ai](https://www.usage.ai/blogs/gcp/vertex-ai-pricing/),
[Requesty](https://www.requesty.ai/models/vertex/gemini-3-1-pro-preview),
[Maxim](https://www.getmaxim.ai/bifrost/llm-cost-calculator/model/gemini-3.5-flash#vertex_ai),
[Layer3 Labs](https://www.layer3labs.io/guides/gemini-4-neon-pricing),
[Google Cloud](https://cloud.google.com/vertex-ai/generative-ai/pricing).

## Per run
| Task (eval case) | Start to finish | Working | Tokens | Cost |
|---|---|---|---|---|
| Categorize a month's transactions, 12 items (`stessa-categorize-december`) | 263 min | 55 min | 3.9M | ~$8 (~$0.70 a transaction) |
| Management fee, 4 properties (`stessa-management-fee`, 7 runs) | 9–38 min | same | median 1.75M (0.3–3.0M) | ~$4–6 |
| Water bills, 2 properties (8 runs) | 9–18 min | same | median 0.96M (0.4–1.6M) | ~$2 |
| Learning pass on transaction history (`stessa-learn`) | 10–20 min | 9–20 min | 0.8–1.9M | ~$3 (neon) |

- Working time is when the coordinator or a subagent was busy. December's other ~3.5 hours were waiting on the
  requester's answers and a stop at the token cap; waiting costs nothing.
- The browser workers are most of it: 3.16M of December's 3.9M tokens. Coordinator and checker were 0.75M.
- Subagents run one at a time (never more than one at once), so running them side by side would cut clock time, not
  cost.

## Per hour
- Working, an agent uses about 70–130k tokens a minute (4–8M an hour): **about $10–17 per working hour** in model use.
- Waiting or idle it uses no tokens; the server is about $0.07 an hour.

## Per month, one portfolio of about 12 properties
| | Per month |
|---|---|
| Categorizing, once or twice | $8–16 |
| Management fee, once | $5 |
| Water and utility bills, a few runs | $4–8 |
| Learning pass refresh | $3 |
| Retries and runs that go wrong (+30%) | $6–9 |
| **Model use** (about 2–4 working hours) | **~$25–45** |
| Server: one VM per customer (`pilot.md`) | ~$50–55 (~$31 with a 1-year commitment) |
| **Total per customer** | **~$75–100** |

In line with `pilot.md`'s earlier estimate of $50–75 a month in model use.

## Testing
Runs since 2026-12-02 used 64M tokens, about $140. On 2026-12-08 and 12-09 it was 16–17M tokens a day (about $35 a
day): at that pace testing alone is about $1,000 a month.

## Compared with a person
An assistant who knows Stessa would categorize 12 transactions in about 10–15 minutes (Robin: 55) and enter four fees
in about 10–15 minutes (Robin: 9–38). Per task today Robin is slower than a person and costs about what a $20–30 an
hour assistant would ($4–8 a task). What it saves is the requester's attention: they ask once and answer a question
or two.

## What would lower it most
- Workers find each item again on long lists (about 200k tokens a transaction): staying on the filtered list between
  rows (todo, Privacy and cost) would cut time and tokens. A December run of 15–20 minutes would be about $3.
- Cheaper worker models (Flash-Lite), after an eval-set run against the baseline (EV-4).

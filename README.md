<p align="center"><img src="coinvoyage/web/static/logo.svg" width="72" alt="Coinvoyage logo"></p>

<h1 align="center">Coinvoyage</h1>

<p align="center"><b>An AI money agent for people who live between two countries.</b><br>
Drop in a receipt, a bank statement or a tenancy agreement. Coinvoyage reads it, files it, converts it,<br>and tells you what's coming up, who owes whom, and whether your money will last.</p>

<p align="center"><img src="docs/screens/overview.png" width="820" alt="Coinvoyage overview page"></p>

## Why this exists

I moved from Bengaluru to the UK for my MSc in 2026 and tracked every cost in a spreadsheet: the visa, the health surcharge, flights, rent instalments, money sent from home, and every Aldi receipt. By September the "actual spent" column was empty. Typing in receipts, converting rupees to pounds and working out who owed whom for shared shopping took too long to keep up.

Budgeting apps sort card spending well, but none of the ones I tried deals with life across two countries:

- money moving between two currencies, and what each transfer really cost
- big one-off costs that wreck your monthly averages
- rent and tuition paid in instalments with due dates
- bills split with flatmates
- whether your savings will last until a fixed date, such as the end of a course

Coinvoyage does those jobs for you. It is built for international students, people moving abroad for work, and anyone whose money lives in two places.

## What it does

| | |
|---|---|
| **Reads anything you give it** | Receipt photos and PDF bills are read by Gemini. Bank statement CSVs from most banks are read with no AI at all. Old spreadsheets can be imported table by table. |
| **Understands plain messages** | "Paid £30 at Aldi for me and Sam, split it" becomes an expense and a debt. "How much did I spend on eating out in November?" gets a number. |
| **Sorts and learns** | Shop names are matched to categories. When it isn't sure, the item goes to a review list, and your answer is remembered for next time. |
| **Two currencies, done properly** | Every expense is converted at the exchange rate on the day you paid. |
| **Real cost of transfers** | Each transfer is compared with the market rate on that day, so you see what the bank's rate and fees really cost you. |
| **One-off costs kept apart** | Visa, tuition, flights and deposits don't distort your everyday monthly spending. |
| **Payments due** | Upload a tenancy agreement or fee letter and the instalments and due dates fill in by themselves. |
| **Friends and flatmates** | Running balances per person, with one-click settle up. |
| **Budgets and runway** | Monthly budgets per category, plus a forecast of the date your money runs out. |
| **Duplicate check** | The same amount at the same shop on the same or next day is flagged. |
| **Company mode** | Checks a batch of employee expense claims against a written policy: approve, reject with a reason, or send to a manager. |
| **Runs on its own** | n8n workflows pick up receipts from a Google Drive folder and email you a weekly summary. |
| **Private** | Everything is stored in one SQLite file on your own computer. Export to Excel at any time. |

## Try it in two minutes

```bash
git clone https://github.com/navyata-nagaraju/coinvoyage.git
cd coinvoyage
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m coinvoyage demo                             # optional: made-up example data
python -m coinvoyage serve --db demo.db               # or just: python -m coinvoyage serve
```

Open http://localhost:5000. To turn on the AI features, copy `.env.example` to `.env` and paste in a free [Gemini API key](https://aistudio.google.com/apikey). Everything except reading photos and chat works without a key.

With Docker: `docker compose up`

## How the agent works

```mermaid
flowchart LR
    A[File or message] --> B{What is it?}
    B -- bank CSV --> C[Statement reader]
    B -- photo or PDF --> D[Gemini reads it<br>prompt v2]
    B -- chat message --> E[Gemini plans<br>tool calls]
    D --> F{Document type}
    F -- receipt --> G[add_expense]
    F -- payment schedule --> H[add_instalment]
    F -- transfer --> I[add_transfer]
    C --> G
    E --> G & H & I & J[record_debt, query_spending,<br>budget_status, ...]
    G --> K[Check: category confidence,<br>exchange rate, duplicates, budget]
    K -- unsure --> L[Review list]
    K -- fine --> M[Ledger]
    L -- your answer --> N[Learned rule]
```

The model never writes to the database directly. It can only call eleven tools, and every tool runs plain Python against the ledger, so the numbers always come from code, not from the model. Clear rules, such as shop names, exchange rates, duplicates and policy limits, are handled by code first. The AI is used only where reading or judgement is needed. Every step is written to a trace that you can open under each answer, so you can see what the agent did and why.

## Measured results

Every run of `eval/run_eval.py` adds a line to [`eval/results/REPORT.md`](eval/results/REPORT.md).

| Test | Set | Result |
|---|---|---|
| Category from shop name, rules only, no AI | 100 hand-labelled bank-statement descriptions | **94%** first version, **97%** after allowing word prefixes ("NANDOS", "SAINSBURYS") |
| Reading receipts: shop, date, currency, total | 40 generated receipts, 2 payment schedules and 2 transfer advices, some faded, tilted, discounted or with Indian date formats | run `python eval/run_eval.py extract --prompt v1` and `--prompt v2` |
| Choosing the right tools from a chat message | 20 messages with expected tool calls | run `python eval/run_eval.py chat` |

The rules were improved while looking at this same set, so the 97% will be lower on new shop names. Unknown shops fall back to the AI or to the review list rather than a wrong guess.

## Screens

| Add | Review | Transfers |
|---|---|---|
| <img src="docs/screens/add.png" width="280"> | <img src="docs/screens/review.png" width="280"> | <img src="docs/screens/transfers.png" width="280"> |
| **Payments due** | **Import a spreadsheet** | **Company mode** |
| <img src="docs/screens/payments.png" width="280"> | <img src="docs/screens/import.png" width="280"> | <img src="docs/screens/company.png" width="280"> |

## Project layout

```
coinvoyage/
  agent.py          the agent: document pipeline and tool-calling chat
  ledger.py         adds, converts, checks and summarises everything
  categorise.py     learned rules, then shop keywords, then AI
  fx.py             exchange rates (Frankfurter, ECB data) and transfer cost
  policy.py         company expense policy checks
  llm.py            Gemini over plain REST, plus a FakeLLM for tests
  importers/        bank CSV reader and spreadsheet importer
  prompts/          versioned prompts (extract_v1, extract_v2, ...)
  templates/        starting setups and shop-name lists, in YAML
  policies/         example company policy
  server.py         Flask API
  web/              the web page (plain HTML, CSS and JavaScript)
automation/         n8n workflows
eval/               test sets, receipt generator and evaluation script
tests/              pytest suite, no internet or API key needed
```

## Contributing

Coinvoyage is meant to work for anyone in any two countries, and that needs local knowledge. Some easy places to start:

- **Add your bank:** Teach the statement reader your bank's CSV columns.
- **Add your shops:** Add local shop names to a `templates/merchants_<country>.yaml` file.
- **Add a template:** Write a starting setup for your situation, such as "Working holiday in Australia".

See [CONTRIBUTING.md](CONTRIBUTING.md) and the [roadmap](ROADMAP.md). Issues labelled `good first issue` are a good start.

## Licence

MIT. Built by [Navyata Nagaraju](https://www.linkedin.com/in/navyata-nagaraju).

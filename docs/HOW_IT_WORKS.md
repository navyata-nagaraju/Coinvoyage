# How Coinvoyage works

A walk through the code in the order data flows through it. Read this before changing anything big.

## 1. Everything goes through the Ledger

`coinvoyage/ledger.py` is the centre. Whatever way an expense arrives, it ends up in `Ledger.add_expense()`, which does four things in order:

1. **Category:** Asks the `Categoriser` for a category and a confidence score.
2. **Currency:** Converts the amount to the user's local currency at the rate on the day of payment (`fx.py`).
3. **Duplicates:** Looks for the same amount at a shop with a similar name within one day.
4. **Review:** If the category confidence is low, there is no exchange rate, or it looks like a duplicate, it saves the expense with status `review` and a plain reason.

Nothing is thrown away. Unsure items are saved and shown in the Review list, so the user decides.

## 2. Categories: cheapest method first

`categorise.py` tries three things and stops at the first that works:

1. **Learned rules:** If the user corrected this shop before, use their answer. This is free and always right for them.
2. **Keywords:** Shop names listed in `templates/merchants_*.yaml`. This is free and instant.
3. **AI:** Gemini picks from the user's categories and gives a confidence score. Only used when 1 and 2 fail.

This order keeps the app fast, cheap and private: most expenses never reach the AI.

## 3. The agent

`agent.py` has two entry points.

**Documents** follow a fixed pipeline: received, read, decide, act, check. A CSV goes straight to the bank reader with no AI. A photo or PDF is sent to Gemini with the extraction prompt, which returns JSON with a `doc_type`. The code then routes on that type: receipts become expenses, payment schedules become instalments, and transfer advices become transfers. Each step is added to a `trace` list that the web page shows under "What the agent did".

**Chat** is a tool-calling loop. The model gets the user's message, a system prompt and the list of eleven tools. It answers with one or more `functionCall`s. The code runs each one against the Ledger and sends the results back. The loop repeats until the model replies with text, with a limit of six rounds. The model can only act through the tools, so every number it reports comes from the database.

## 4. Prompts are versioned

Prompts live in `coinvoyage/prompts/` as `name_vN.txt`. To improve one, copy it to a new version and compare the two with `eval/run_eval.py`. This is how you show a change helped, with a number, instead of guessing.

## 5. Evaluation

- `eval/data/categories.csv`: 100 bank-style shop descriptions with the right category.
- `eval/make_receipts.py`: draws 40 receipt images, some deliberately hard (faded, tilted, blurred, discounts, subtotals, Indian date format), plus payment schedules and transfer advices, each with a JSON answer file.
- `eval/data/chat.jsonl`: 20 messages with the tools the agent should call.
- `eval/run_eval.py`: scores each set and appends to `eval/results/REPORT.md`.

## 6. Company mode

`policy.py` checks claims against a YAML policy: banned words, per-category limits, receipt needed over an amount, submission deadline, manager approval over an amount, and weekend claims with no reason. Hard rules reject; judgement calls escalate to a person.

## 7. Web app and automation

`server.py` is a Flask API. `web/` is one HTML page with plain JavaScript and no build step. `automation/` holds two n8n workflows that call the same API, one for a Google Drive receipts folder and one for a weekly email.

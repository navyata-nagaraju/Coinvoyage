# Automations with n8n

[n8n](https://n8n.io) is a free, open-source tool for joining apps together with drag-and-drop workflows.
These two workflows make Coinvoyage run on its own.

| Workflow | What it does |
|---|---|
| `n8n_receipts_folder.json` | Watches a Google Drive folder called **Receipts**. When you drop a photo or PDF in, it sends it to the Coinvoyage agent, and emails you if the agent wants you to check something. |
| `n8n_weekly_summary.json` | Every Monday at 8am, asks Coinvoyage for last week's summary and emails it to you: total spent, budgets close to the limit, payments due, and who owes whom. |

## Set up

1. Start Coinvoyage: `python -m coinvoyage serve --host 0.0.0.0`
2. Start n8n, for example with Docker:
   `docker run -it --rm -p 5678:5678 -e COINVOYAGE_EMAIL=you@example.com -e COINVOYAGE_URL=http://host.docker.internal:5000 n8nio/n8n`
3. Open http://localhost:5678, choose **Import from file** and pick each JSON file.
4. Click the Gmail and Google Drive nodes and connect your Google account.
5. In the receipts workflow, pick your **Receipts** folder in the first node.
6. Switch both workflows to **Active**.

If n8n runs outside Docker, set `COINVOYAGE_URL=http://localhost:5000`.

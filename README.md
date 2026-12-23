# Shop-Assist-kipps

A small Python demo of a customer-support ticket workflow for ShopAssist. It classifies a sample order request, updates a customer contact in Kipps, and records follow-up messages and ticket status.

## What it does

The workflow in [`workflow.py`](workflow.py):

1. Identifies the customer's language as English, Hindi, or Hinglish.
2. Normalizes and validates order IDs in the `SA` plus five digits format.
3. Assigns a priority and next step based on the issue, order ID, and in-memory demo order data.
4. Creates or updates a contact through the Kipps Contacts API when live mode is enabled.
5. Queues follow-up message text and updates contact tags and metadata.

This is a demo, not a production support service. Order data is hard-coded, and follow-up messages are printed rather than sent through WhatsApp.

## Requirements

- Python 3.9 or newer
- `requests`

## Set up

From the project directory, create and activate a virtual environment, then install the dependency:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install requests
```

On Windows PowerShell, activate the environment with:

```powershell
.\.venv\Scripts\Activate.ps1
```

The script optionally reads configuration from a `.env` file in the project directory. For the default dry-run, no API key or `.env` file is needed.

| Variable | Default | Description |
| --- | --- | --- |
| `KIPPS_BASE_URL` | `https://backend.kipps.ai` | Base URL for the Kipps API. |
| `KIPPS_API_KEY` | Empty | API key required for live contact API requests. |
| `KIPPS_AUTH_PREFIX` | Empty | Optional prefix added before the API key in the `Authorization` header (for example, `Bearer`). |
| `DEMO_MODE` | `true` | When `true`, contact create/update operations are dry-run and print their payloads. Set to `false` to enable API writes. |
| `SEND_CUSTOM_FIELDS` | `false` | When `true`, includes serialized ticket metadata in the contact's `custom_fields`. |
| `FOLLOWUP_1_DELAY_SEC` | `5` | Seconds to wait before preparing the first follow-up. |
| `FOLLOWUP_2_DELAY_SEC` | `8` | Seconds to wait before preparing the second follow-up. |

Example `.env` for live API use:

```dotenv
KIPPS_API_KEY=your_api_key
# Set this only if your API expects a prefixed authorization value:
# KIPPS_AUTH_PREFIX=Bearer
DEMO_MODE=false
```

Keep real credentials in `.env`, not in source control. The repository's [`.gitignore`](.gitignore) excludes that file.

## Run

```bash
python workflow.py
```

The script runs a hard-coded sample ticket (`SA10002`). In the default demo mode, it prints the contact payloads and simulated follow-ups without creating or updating a live contact. To try a different sample, edit the arguments in the `run_ticket_pipeline(...)` call at the bottom of `workflow.py`.

To enable contact creation and updates, add a valid `KIPPS_API_KEY` to `.env` and set `DEMO_MODE=false`. The workflow uses the Kipps Contacts endpoint at `/api/v1/contacts/contacts/`; it can search for, create, and patch contacts. Live mode may modify real contact data, so verify your API credentials and target environment before running it.

## Project layout

```text
workflow.py              Workflow implementation and sample entry point
kb/shopassist_kb.txt     Knowledge-base content file
prompts/system_prompt.md Prompt content file
```

The current Python workflow does not load the KB or prompt files; they are included as project resources for future integration.

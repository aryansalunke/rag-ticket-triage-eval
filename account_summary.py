"""
Task 2 — TAM Account Health Summariser

Callable entry point: summarize_account(account_id: str) -> dict

Given an account ID, pulls the account record and its linked tickets from
the mock dataset, and produces a 3-section brief: executive summary,
open risks & flagged issues (with direct ticket quotes for any churn/
escalation flag), and recommended TAM talking points.

Determinism: temperature=0 + fixed seed, same approach as Task 1 —
required so the eval harness (Task 3) gets reproducible results.

Date anchoring: the dataset is frozen in early-to-mid 2026 (tickets span
2026-02-20 to 2026-05-22), well before real "today". Anchoring "last 90
days" to wall-clock time would return zero tickets for every account, so
we anchor it to the dataset's own latest ticket timestamp instead. See
DESIGN_NOTE.md for the full justification.
"""

import os
import json
import re
from datetime import datetime, timedelta
from dotenv import load_dotenv
from google import genai
from google.genai import types


load_dotenv()

_client = None
_ACCOUNTS = None
_TICKETS = None


def get_client() -> genai.Client:
    global _client
    if _client is None:
        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError(
                "GEMINI_API_KEY not set. Copy .env.example to .env and add your key."
            )
        _client = genai.Client(api_key=api_key)
    return _client


def _load_data():
    global _ACCOUNTS, _TICKETS
    if _ACCOUNTS is None:
        with open("data/accounts.json") as f:
            _ACCOUNTS = {a["account_id"]: a for a in json.load(f)}
    if _TICKETS is None:
        with open("data/tickets.json") as f:
            _TICKETS = json.load(f)
    return _ACCOUNTS, _TICKETS


def _dataset_latest_date(tickets: list[dict]) -> datetime:
    return max(datetime.fromisoformat(t["created_at"].replace("Z", "+00:00")) for t in tickets)


MODEL_NAME = "gemini-3.1-flash-lite"
PROMPT_VERSION = "account-summary-v1"

SUMMARY_SYSTEM_PROMPT = """You are an assistant that prepares TAM (Technical Account Manager) briefs \
ahead of Quarterly Business Reviews (QBRs), for an enterprise SaaS company with five products: \
DataBridge Pro, CloudSync, AnalyticsHub, SecureVault, and WorkflowEngine.

Given structured account data and that account's ticket history (last 90 days), produce a concise, \
actionable brief.

Rules:
- Executive summary: 3-5 sentences, factual, no fluff.
- Open risks & flagged issues: list concrete risks. For ANY risk you attribute to a specific ticket \
(e.g. churn signal, repeated failure, angry customer language), you MUST include a short DIRECT QUOTE \
(under 20 words) copied verbatim from that ticket's body as justification. Do not paraphrase and call \
it a quote. If a risk comes from the account's own escalation_notes field (not a ticket), cite it as \
"per escalation notes" instead of inventing a ticket quote for it.
- If account data and ticket history seem inconsistent with each other (e.g. escalation notes describe \
something the ticket history doesn't support), note that discrepancy honestly rather than papering over it.
- Recommended talking points: concrete, specific to this account, useful for a TAM walking into a QBR.
- If there are zero tickets in the lookback window, say so plainly rather than inventing risk signals.

Respond with ONLY a single valid JSON object, no markdown fences, no commentary, matching exactly \
this schema:

{
  "account_id": string,
  "company": string,
  "executive_summary": string,
  "open_risks": [
    {
      "risk": string,
      "source": "ticket" | "escalation_notes" | "account_metrics",
      "ticket_id": string | null,
      "quote": string | null
    }
  ],
  "talking_points": [string]
}
"""


def _build_user_prompt(account: dict, account_tickets: list[dict], window_start: datetime, window_end: datetime) -> str:
    tickets_block = "\n\n".join(
        f"[{t['ticket_id']}] ({t['urgency']}, {t['category']}, {t['status']}, created {t['created_at']})\n"
        f"Subject: {t['subject']}\nBody: {t['body']}"
        for t in account_tickets
    ) or "(no tickets in the last 90 days)"

    return f"""Account data:
{json.dumps(account, indent=2)}

Ticket history window: {window_start.date()} to {window_end.date()} ({len(account_tickets)} tickets)

Tickets:
{tickets_block}
"""


def summarize_account(account_id: str) -> dict:
    """
    Generate a TAM account health brief for the given account_id.

    Returns a dict matching SUMMARY_SYSTEM_PROMPT's schema. If the
    account_id doesn't exist in the mock dataset, returns an explicit
    error dict rather than raising, so callers (e.g. a REST endpoint)
    can handle it as a normal 404-shaped response.
    """
    accounts, tickets = _load_data()

    account = accounts.get(account_id)
    if account is None:
        return {
            "error": f"No account found with id '{account_id}'.",
            "account_id": account_id,
        }

    account_tickets = [t for t in tickets if t["account_id"] == account_id]

    window_end = _dataset_latest_date(tickets)
    window_start = window_end - timedelta(days=90)
    account_tickets = [
        t for t in account_tickets
        if datetime.fromisoformat(t["created_at"].replace("Z", "+00:00")) >= window_start
    ]
    # Deterministic ordering into the prompt so output doesn't vary run-to-run.
    account_tickets.sort(key=lambda t: t["created_at"])

    # ... [Keep your preceding setup code, data parsing, and window filtering exactly as they are] ...

    client = get_client()
    
    # 1. Create a chat session with the configuration properties
    chat = client.chats.create(
        model=MODEL_NAME,
        config=types.GenerateContentConfig(
            system_instruction=SUMMARY_SYSTEM_PROMPT,
            temperature=0,
            seed=42,
            response_mime_type="application/json",
        ),
    )

    # 2. Send the user prompt through the chat session to bypass the AFC/generation warnings
    response = chat.send_message(
        message=_build_user_prompt(account, account_tickets, window_start, window_end)
    )

    raw_text = response.text.strip()
    raw_text = re.sub(r"^```json\s*|\s*```$", "", raw_text.strip())

    # ... [Keep your JSON decoding and trailing script code exactly as it is] ...


    raw_text = response.text.strip()
    raw_text = re.sub(r"^```json\s*|\s*```$", "", raw_text.strip())

    try:
        result = json.loads(raw_text)
    except json.JSONDecodeError as e:
        raise ValueError(f"Model did not return valid JSON: {e}\nRaw output: {raw_text}")

    result["_prompt_version"] = PROMPT_VERSION
    result["_tickets_in_window"] = len(account_tickets)
    return result


if __name__ == "__main__":
    import sys

    account_id = sys.argv[1] if len(sys.argv) > 1 else "ACC-3336"
    print(f"Summarizing: {account_id}\n")
    result = summarize_account(account_id)
    print(json.dumps(result, indent=2))

import json
import sys
from datetime import timedelta
from account_summary import (
    get_client, MODEL_NAME, SUMMARY_SYSTEM_PROMPT, _build_user_prompt,
    _load_data, _dataset_latest_date,
)
from google.genai import types

def stream_summarize(account_id: str):
    accounts, tickets = _load_data()
    account = accounts.get(account_id)
    if account is None:
        print(f"No account found with id '{account_id}'.")
        return

    account_tickets = [t for t in tickets if t["account_id"] == account_id]
    window_end = _dataset_latest_date(tickets)
    window_start = window_end - timedelta(days=90)
    account_tickets = [
        t for t in account_tickets
        if t["created_at"].replace("Z", "+00:00") >= window_start.isoformat()
    ]
    account_tickets.sort(key=lambda t: t["created_at"])

    client = get_client()
    chat = client.chats.create(
        model=MODEL_NAME,
        config=types.GenerateContentConfig(
            system_instruction=SUMMARY_SYSTEM_PROMPT,
            temperature=0,
            seed=42,
            response_mime_type="application/json",
        ),
    )

    print(f"Streaming brief for {account_id}:\n")
    full_text = ""
    for chunk in chat.send_message_stream(
        message=_build_user_prompt(account, account_tickets, window_start, window_end)
    ):
        if chunk.text:
            print(chunk.text, end="", flush=True)
            full_text += chunk.text

    print("\n\n--- Parsed final JSON ---")
    print(json.dumps(json.loads(full_text), indent=2))


if __name__ == "__main__":
    account_id = sys.argv[1] if len(sys.argv) > 1 else "ACC-3336"
    stream_summarize(account_id)
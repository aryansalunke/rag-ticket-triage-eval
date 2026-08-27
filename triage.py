"""
Task 1 — Intelligent Ticket Triage Agent

Callable entry point: triage_ticket(ticket: dict) -> dict

Given a raw ticket (subject + body, optionally more fields), this:
  1. Retrieves the most relevant knowledge-base chunk(s) via kb_retrieval.
  2. Calls Gemini with a structured-output prompt to classify + draft a
     first response, grounded in the retrieved KB context.
  3. Returns a structured dict matching the task's requirements.

Determinism: temperature=0 and a fixed seed are set so repeated runs on
the same ticket produce stable output (relevant for Task 3's eval harness,
which needs reproducible pass/fail results).
"""

import os
import json
import re
from dotenv import load_dotenv
from google import genai
from google.genai import types

from kb_retrieval import retrieve

load_dotenv()

_client = None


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


MODEL_NAME = "gemini-3.1-flash-lite"
PROMPT_VERSION = "triage-v1"  # bump on any prompt wording change (Task 4 bonus: prompt versioning)

TRIAGE_SYSTEM_PROMPT = """You are a support-ticket triage assistant for an enterprise SaaS company \
with five products: DataBridge Pro, CloudSync, AnalyticsHub, SecureVault, and WorkflowEngine.

Given a raw support ticket and (optionally) relevant knowledge-base excerpts, produce a structured \
triage assessment. You must:

1. Classify the product area and issue category. The issue_category MUST be exactly one of these values: \
"Bug", "Feature Request", "How-To", "Performance", "Billing", "Integration", "Onboarding", "Data Loss". \
The product_area MUST be one of: "DataBridge Pro", \
"CloudSync", "AnalyticsHub", "SecureVault", "WorkflowEngine", or "Unclear / Not Specified" if the ticket \
text and product hint do not clearly indicate one of the five products. Do NOT guess a specific product \
when the ticket is genuinely ambiguous — "Unclear / Not Specified" is a valid, honest answer.
2. Assign an urgency tier P1 (critical, e.g. outage/data loss/security) to P4 (low, e.g. minor \
how-to question), with a short reasoning sentence.
3. State whether a knowledge-base match was found and, if so, which doc/section it corresponds to. \
If none of the provided KB excerpts genuinely address the ticket's issue, say so honestly rather \
than forcing a weak match.
4. Recommend a responder team (e.g. "Tier 1 Support", "Tier 2 Support - <Product>", "Security Team", \
"Billing Team", "TAM / Account Management" for churn-risk-flavoured tickets).
5. Draft a short, professional first-response message an agent could send with light editing, \
acknowledging the issue and referencing the KB fix if one was found.

Respond with ONLY a single valid JSON object, no markdown fences, no commentary, matching exactly \
this schema:

{
  "product_area": string,
  "issue_category": string,
  "urgency": "P1" | "P2" | "P3" | "P4",
  "urgency_reasoning": string,
  "kb_match_found": boolean,
  "kb_match_doc": string | null,
  "kb_match_reasoning": string,
  "recommended_team": string,
  "draft_response": string
}
"""


def _build_user_prompt(ticket: dict, kb_context: str) -> str:
    subject = ticket.get("subject", "")
    body = ticket.get("body", "")
    product_hint = ticket.get("product", "")
    plan_tier = ticket.get("plan_tier", "")

    return f"""Ticket subject: {subject}
Ticket body: {body}
Product (if stated by customer): {product_hint or "not specified"}
Customer plan tier: {plan_tier or "unknown"}

Relevant knowledge-base excerpts (may or may not be genuinely relevant — judge for yourself):
{kb_context if kb_context else "(no closely matching KB excerpts found)"}
"""


def triage_ticket(ticket: dict) -> dict:
    """
    Classify and triage a single support ticket.

    Args:
        ticket: dict with at least 'subject' and 'body'. Optionally
            'product' and 'plan_tier' for better retrieval/context.

    Returns:
        dict matching the structured triage schema (see TRIAGE_SYSTEM_PROMPT).
    """
    query_text = f"{ticket.get('subject', '')} {ticket.get('body', '')}"
    product_hint = ticket.get("product")

    retrieved = retrieve(query_text, product_hint=product_hint, top_k=3)
    kb_context = "\n\n".join(
        f"[{chunk.breadcrumb}]\n{chunk.text}" for chunk, score in retrieved
    )

    client = get_client()
    chat = client.chats.create(
        model=MODEL_NAME,
        config=types.GenerateContentConfig(
            system_instruction=TRIAGE_SYSTEM_PROMPT,
            temperature=0,          # determinism for eval reproducibility
            seed=42,
            response_mime_type="application/json",
        ),
    )

    # 2. Transmit the payload using send_message to completely bypass the SDK warning loop
    response = chat.send_message(
        message=_build_user_prompt(ticket, kb_context)
    )

    raw_text = response.text.strip()
    # Defensive parse: strip markdown fences if the model adds them anyway.
    raw_text = re.sub(r"^```json\s*|\s*```$", "", raw_text.strip())

    # ... [Keep your JSON validation checks and metadata packing exactly the same] ...

    try:
        result = json.loads(raw_text)
    except json.JSONDecodeError as e:
        raise ValueError(f"Model did not return valid JSON: {e}\nRaw output: {raw_text}")

    result["_ticket_id"] = ticket.get("ticket_id")
    result["_prompt_version"] = PROMPT_VERSION
    result["_retrieved_kb_candidates"] = [c.breadcrumb for c, s in retrieved]
    return result


if __name__ == "__main__":
    import sys

    with open("data/tickets.json") as f:
        tickets = json.load(f)

    if len(sys.argv) > 1:
        ticket_id = sys.argv[1]
        sample = next((t for t in tickets if t["ticket_id"] == ticket_id), None)
        if sample is None:
            print(f"No ticket found with id {ticket_id}")
            sys.exit(1)
    else:
        sample = tickets[2]  # default: the CloudSync/Snowflake webhook one

    print(f"Triaging: {sample['ticket_id']} — {sample['subject']}\n")
    result = triage_ticket(sample)
    print(json.dumps(result, indent=2))

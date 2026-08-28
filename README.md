# AI Support & TAM Tooling

Production-style AI tooling for Technical Support and Technical Account Management teams, built exclusively against the provided synthetic dataset.

The project implements:

- Intelligent support-ticket triage with knowledge-base retrieval
- TAM account health summarisation
- Automated evaluation and regression testing
- A Streamlit interface for non-technical users
- Streaming LLM output
- GitHub Actions CI evaluation
- Prompt versioning and change tracking

No external customer data or external knowledge sources are used.

---
## Loom Walkthrough

[Watch the walkthrough](https://www.loom.com/share/0bda0bef2b8940dba5846a40a376ff5f) — code overview, live demo of Tasks 1 & 2, and eval results (17:18).

---

## Architecture

```text
                         ┌─────────────────────┐
                         │   Support Ticket    │
                         └──────────┬──────────┘
                                    │
                                    ▼
                         ┌─────────────────────┐
                         │   KB Retrieval      │
                         │ IDF-weighted keyword│
                         │       scoring       │
                         └──────────┬──────────┘
                                    │
                                    ▼
                         ┌─────────────────────┐
                         │       Gemini        │
                         │ Structured JSON     │
                         │ output + seed       │
                         └──────────┬──────────┘
                                    │
                                    ▼
                         ┌─────────────────────┐
                         │   Triage Result     │
                         └──────────┬──────────┘


                         ┌─────────────────────┐
                         │     Account ID      │
                         └──────────┬──────────┘
                                    │
                     ┌──────────────┴──────────────┐
                     ▼                             ▼
              Account record                Ticket history
                     │                             │
                     └──────────────┬──────────────┘
                                    ▼
                         ┌─────────────────────┐
                         │       Gemini        │
                         │ Deterministic JSON  │
                         └──────────┬──────────┘
                                    │
                                    ▼
                         ┌─────────────────────┐
                         │    TAM Brief        │
                         │ Summary / Risks /   │
                         │ Talking Points      │
                         └──────────┬──────────┘
```

## Setup

### Requirements

Python 3.10+ is recommended.

### Installation

```bash
git clone https://github.com/aryansalunke/rag-ticket-triage-eval.git
cd rag-ticket-triage-eval
```

```bash
python -m venv venv
```

Activate the environment:

**Windows**

```powershell
.\venv\Scripts\Activate.ps1
```

**macOS/Linux**

```bash
source venv/bin/activate
```

Install dependencies:

```bash
pip install -r requirements.txt
```

Create the environment file:

```bash
cp .env.example .env
```

On Windows PowerShell, alternatively:

```powershell
Copy-Item .env.example .env
```

Add the Gemini API key to `.env`:

```env
GEMINI_API_KEY=YOUR_GEMINI_API_KEY
```

The real API key is intentionally excluded from version control.

---

## Task 1 — Intelligent Ticket Triage Agent

### What it does

The triage pipeline accepts a raw support ticket containing a subject and body, with optional product and plan information.

It produces structured output containing:

- Product area
- Issue category
- Urgency tier (P1–P4)
- Urgency reasoning
- Knowledge-base match status
- Relevant knowledge-base document/section
- KB-match reasoning
- Recommended responder team
- Draft first-response message

The callable entry point is:

```python
triage_ticket(ticket: dict) -> dict
```

implemented in `triage.py`.

### Processing flow

1. The ticket subject and body are used as the retrieval query.
2. The supplied Markdown knowledge base is split into section-level chunks.
3. Each chunk is scored using IDF-weighted keyword overlap.
4. The highest-ranking relevant sections are supplied to Gemini as context.
5. Gemini classifies and prioritises the ticket and generates the response.
6. The result is parsed as JSON and returned as a Python dictionary.

The model is explicitly instructed not to force a knowledge-base match when the retrieved material is not genuinely relevant.

### Knowledge-base retrieval

The knowledge base is intentionally implemented without a vector database.
The supplied KB is small (approximately nine documents and fewer than 100 sections), so embedding infrastructure would add dependency, latency and API cost without providing meaningful benefit at this scale.

Retrieval uses:

- Tokenisation and stop-word filtering
- Inverse document frequency (IDF)
- Weighted token overlap
- A small product-document boost
- A heading-overlap boost

Rare and distinctive terms such as error codes therefore contribute more than common words.

### Task 1 sample run

```bash
python triage.py TKT-10002
```

The command loads the ticket from `data/tickets.json`, retrieves relevant KB sections, calls the model and prints the structured triage result.

Result:

```bash
Triaging: TKT-10002 — Webhook from CloudSync not reaching Snowflake

{
  "product_area": "CloudSync",
  "issue_category": "Integration",
  "urgency": "P2",
  "urgency_reasoning": "High volume of failed deliveries (9175) indicates a significant service disruption for a business-critical integration.",
  "kb_match_found": false,
  "kb_match_doc": null,
  "kb_match_reasoning": "The provided KB excerpts cover billing, workflow deduplication and general integration errors, but none address the specific failure of CloudSync webhooks to Snowflake.",
  "recommended_team": "Tier 2 Support - CloudSync",
  "draft_response": "Hello, thank you for reaching out. I am sorry to hear that your CloudSync webhooks are failing to reach Snowflake. Given the high volume of failed deliveries, I have escalated this to our Tier 2 CloudSync team for an immediate investigation. Please keep the attached logs available, as our engineers may need to review specific error codes from those failed attempts. We will update you as soon as we have more information.",
  "_ticket_id": "TKT-10002",
  "_prompt_version": "triage-v1",
  "_retrieved_kb_candidates": [
    "billing\\billing-and-plans.md > How Seat Billing Works",
    "products\\workflowengine.md > Duplicate workflow executions",
    "troubleshooting\\performance-and-integrations.md > Common Integration Errors"
  ]
}
```

---

## Task 2 — TAM Account Health Summariser

### What it does

The account summariser accepts an account ID and combines:

- The account record from `data/accounts.json`
- Tickets belonging to that account
- Tickets falling within the required 90-day lookback window

It produces three sections:

1. Executive Summary
2. Open Risks & Flagged Issues
3. Recommended Talking Points

The callable entry point is:

```python
summarize_account(account_id: str) -> dict
```

implemented in `account_summary.py`.

### Risk detection and evidence

Risks attributed to a ticket must contain a direct quote from the original ticket body.

The output distinguishes between:

- `ticket`
- `escalation_notes`
- `account_metrics`

This prevents account-level escalation information from being incorrectly presented as if it came from a ticket.

The prompt also instructs the model to surface inconsistencies between account-level information and the actual ticket history rather than silently accepting conflicting claims.

### Dataset-aware 90-day window

The supplied dataset is frozen in early-to-mid 2026, with ticket timestamps ending in May 2026.
Using the real current date for the 90-day calculation would therefore exclude the supplied historical tickets.

The implementation anchors the window to the latest ticket timestamp in the supplied dataset and looks back 90 days from there.
This keeps the implementation faithful to the intent of the task while remaining reproducible against the frozen dataset.

### Determinism

Task 2 uses:

- `temperature = 0`
- `seed = 42`

The ticket history is also sorted deterministically before being supplied to the model.
The evaluation harness runs repeated calls to verify that the resulting outputs are identical.

### Task 2 sample run

```bash
python account_summary.py ACC-3336
```
Result:
```bash
Summarizing: ACC-3336

{
  "account_id": "ACC-3336",
  "company": "Omni Consumer Products",
  "executive_summary": "Omni Consumer Products is currently flagged as 'At Risk' with declining usage trends and a significant discrepancy between internal escalation notes and actual ticket history. While escalation notes report three P1 tickets in the last 30 days, the system shows only one P2 ticket regarding DataBridge Pro performance. The account is currently under-utilizing licensed seats, with 152 seats inactive.",
  "open_risks": [
    {
      "risk": "Discrepancy between reported P1 escalation volume and actual ticket history.",
      "source": "escalation_notes",
      "ticket_id": null,
      "quote": null
    },
    {
      "risk": "Customer is actively considering a competing vendor evaluation.",
      "source": "escalation_notes",
      "ticket_id": null,
      "quote": null
    },
    {
      "risk": "Performance degradation in DataBridge Pro impacting 198 users.",
      "source": "ticket",
      "ticket_id": "TKT-10293",
      "quote": "Page loads are taking 119+ seconds and API operations are timing out."
    }
  ],
  "talking_points": [
    "Address the discrepancy regarding P1 ticket volume to ensure alignment on support experience.",
    "Discuss the specific performance bottlenecks in DataBridge Pro and provide a technical roadmap for stability.",
    "Review the current seat utilization gap and identify barriers to adoption for the 152 inactive users.",
    "Directly address the threat of a competing vendor evaluation and identify the specific pain points driving this consideration."
  ],
  "_prompt_version": "account-summary-v1",
  "_tickets_in_window": 1
}
```

---

## Task 3 — Evaluation Harness

The project includes an automated evaluation harness:

```bash
python eval_harness.py
```

The harness contains six test cases for each task, for twelve task cases in total.

It combines:

### Rule-based evaluation

Structural and deterministic checks verify things such as:

- Required output fields
- Valid urgency values
- KB match consistency
- Valid risk sources
- Ticket IDs belonging to the correct account/window
- Ticket quotes being genuine substrings of the source ticket
- Executive-summary structure
- Non-empty talking points

### LLM-as-judge evaluation

A separate Gemini evaluation prompt scores qualitative aspects that are difficult to verify using simple rules, including:

- Quality and relevance of draft responses
- Whether KB-match claims are honest
- Whether summaries remain grounded in the supplied data
- Whether talking points are account-specific
- Whether known data inconsistencies are surfaced

### Scoring

Each case receives:

- Pass/fail
- Quality score from 0 to 1
- Rule score
- LLM-judge score
- Hard-failure status
- Evaluation notes

The final quality score is:

60% rule-based score + 40% LLM-judge score

with a passing threshold of:

0.70

### Adversarial coverage

The test suite includes adversarial scenarios such as:

- Ambiguous tickets matching multiple possible KB patterns
- Accounts with conflicting escalation information
- Accounts with severe account-level risk information but no linked tickets
- Non-existent account IDs

These cases are designed to test whether the system invents evidence or handles uncertainty explicitly.

### Current evaluation result

The latest clean-environment evaluation produced:

- Total cases: 12
- Passed: 12
- Failed: 0
- Pass rate: 100%

- Task 1: 6/6 passed (Average quality score: 0.96)
- Task 2: 6/6 passed (Average quality score: 0.993)

The detailed results are included in:

- `eval_report.json`
- `eval_report.md`

---

## Bonus Features

### Streamlit UI

Run:

```bash
streamlit run app.py
```

The UI provides two workflows:

#### Ticket Triage

Users can either:

- Select a ticket from the provided dataset, or
- Paste a custom ticket

The interface displays urgency, product area, issue category, reasoning, KB status, retrieved KB candidates, recommended team and draft response.

#### Account Brief

A TAM can select an account and generate the QBR-ready account brief with:

- Executive summary
- Open risks and flagged issues
- Source ticket quotes
- Recommended talking points

### Streaming

Streaming output is implemented using Gemini's streaming API.

Run:

```bash
python streaming_demo.py ACC-3336
```

The model response is displayed incrementally before the final JSON is parsed.

### Automated CI

GitHub Actions runs the evaluation harness on pushes and pull requests to the main branches.

The workflow:

1. Checks out the repository
2. Creates a Python environment
3. Installs `requirements.txt`
4. Inject `GEMINI_API_KEY` through GitHub Secrets
5. Runs `eval_harness.py`
6. Outputs the generated evaluation report

The API key is never stored in the repository.

### Prompt Versioning

Prompt versions are tracked in:

`PROMPTS_CHANGELOG.md`

The application also includes the active prompt version in generated outputs.
This makes prompt changes easier to correlate with evaluation results and regression behaviour.

---

## Project Structure

```text
.
├── data/
│   ├── accounts.json
│   └── tickets.json
├── knowledge-base/
├── triage.py
├── kb_retrieval.py
├── account_summary.py
├── eval_harness.py
├── app.py
├── streaming_demo.py
├── eval_report.json
├── eval_report.md
├── PROMPTS_CHANGELOG.md
├── requirements.txt
├── .env.example
├── .gitignore
└── DESIGN_NOTE.md
```

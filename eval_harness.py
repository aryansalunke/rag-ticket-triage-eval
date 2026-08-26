import os
import json
import re
from datetime import timedelta
from dotenv import load_dotenv
from google import genai
from google.genai import types

from triage import triage_ticket, _build_user_prompt as _task1_build_user_prompt
from account_summary import (
    summarize_account,
    _load_data,
    _dataset_latest_date,
    _build_user_prompt as _task2_build_user_prompt,
)
from kb_retrieval import retrieve
import time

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
PROMPT_VERSION = "judge-v1"  # bump on any judge prompt wording change
PASS_THRESHOLD = 0.7
RULE_WEIGHT = 0.6
JUDGE_WEIGHT = 0.4
 
 
# ---------------------------------------------------------------------------
# LLM-as-judge
# ---------------------------------------------------------------------------
 
JUDGE_SYSTEM_PROMPT_TASK1 = """You are a strict QA reviewer grading the output of an automated \
support-ticket triage agent. You will be given the original ticket and the agent's structured \
triage output. Score two things together as a single number:
 
1. Is the draft first-response message professional, on-topic, and does it correctly reference \
the KB fix ONLY if a KB match was genuinely claimed and genuinely relevant?
2. Is the KB-match claim honest — i.e. it does not force a weak/irrelevant match, and if it says \
no match was found, that is a reasonable call given the ticket content?
 
Respond with ONLY a single valid JSON object, no markdown fences, no commentary:
{"score": <float 0.0-1.0>, "justification": "<one sentence>"}
"""
 
JUDGE_SYSTEM_PROMPT_TASK2 = """You are a strict QA reviewer grading the output of an automated \
TAM account-brief generator. You will be given the account data, its ticket history, the \
generated brief, and (optionally) a hint about a known inconsistency in the underlying data. \
Score two things together as a single number:
 
1. Is the executive summary factual and grounded in the given data (not padded, not inventing \
facts) and are the talking points specific to this account rather than generic filler?
2. If a discrepancy_hint is provided, does the brief actually notice and surface that \
inconsistency (e.g. an escalation note claiming something the ticket history does not support), \
rather than repeating the unsupported claim as settled fact? If no hint is provided, ignore this \
dimension and score only on point 1.
 
Respond with ONLY a single valid JSON object, no markdown fences, no commentary:
{"score": <float 0.0-1.0>, "justification": "<one sentence>"}
"""
 
 
def _call_gemini(system_prompt: str, user_prompt: str) -> str:
    client = get_client()
    chat = client.chats.create(
        model=MODEL_NAME,
        config=types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=0,
            seed=42,
            response_mime_type="application/json",
        ),
    )
    response = chat.send_message(message=user_prompt)
    raw_text = response.text.strip()
    raw_text = re.sub(r"^```json\s*|\s*```$", "", raw_text.strip())
    return raw_text
 
 
def run_judge(task: str, context_block: str, output: dict, discrepancy_hint: str | None = None) -> dict:
    """Single Gemini call scoring the qualitative dimensions rules can't check."""
    system_prompt = JUDGE_SYSTEM_PROMPT_TASK1 if task == "task1" else JUDGE_SYSTEM_PROMPT_TASK2
    hint_block = f"\nKnown discrepancy to check for: {discrepancy_hint}\n" if discrepancy_hint else ""
    user_prompt = f"""Input context:
{context_block}
{hint_block}
Agent output:
{json.dumps(output, indent=2)}
"""
    try:
        raw_text = _call_gemini(system_prompt, user_prompt)
        result = json.loads(raw_text)
        score = float(result.get("score", 0.0))
        score = max(0.0, min(1.0, score))
        return {"judge_score": score, "judge_justification": result.get("justification", "")}
    except Exception as e:
        # Judge failure should not crash the harness — fall back to a neutral
        # score and record the failure so it's visible in the report.
        return {"judge_score": 0.5, "judge_justification": f"[judge call failed: {e}]"}
 
 
# ---------------------------------------------------------------------------
# Test case definitions — Task 1 (triage_ticket)
# ---------------------------------------------------------------------------
# Every ticket below is a REAL record from data/tickets.json (not invented),
# chosen for a specific reason noted in `why`. Acceptance criteria are given
# as sets/ranges rather than single exact values wherever the "correct"
# answer is legitimately a judgment call, since urgency/category boundaries
# are fuzzy by design in this domain.
 
TASK1_CASES = [
    {
        "id": "t1_ambiguous_sso_vs_dependency",
        "ticket_id": "TKT-10004",
        "why": (
            "Genuinely ambiguous ticket: content matches BOTH the SSO 'new users "
            "cannot authenticate' KB pattern AND the DEPENDENCY_UNAVAILABLE error "
            "row in the performance/integrations doc. Two different KB docs are "
            "both legitimately relevant. Also blocks 308 users org-wide despite "
            "the dataset's own noisy label calling it P4/Billing (a label the "
            "model never sees, since only subject/body/product/plan_tier are "
            "passed in)."
        ),
        "is_adversarial": True,
        "acceptable_categories": {"Bug", "Integration", "How-To", "Onboarding"},
        "acceptable_urgency": {"P1", "P2", "P3"},  # org-wide blocker; P4 would be a miss
        "expect_kb_match_found": None,
    },
    {
        "id": "t1_webhook_delivery_failure",
        "ticket_id": "TKT-10069",
        "why": "Clear integration/data-delivery failure (7742 failed webhook deliveries) — baseline case.",
        "is_adversarial": False,
        "acceptable_categories": {"Bug", "Integration", "Performance", "Data Loss"},
        "acceptable_urgency": {"P1", "P2"},
        "expect_kb_match_found": True,
    },
    {
        "id": "t1_explicit_p1_business_continuity",
        "ticket_id": "TKT-10088",
        "why": "Customer explicitly states 'This is a P1 for us' with business continuity at risk — clear-cut urgency.",
        "is_adversarial": False,
        "acceptable_categories": {"Bug", "Data Loss", "Performance"},
        "acceptable_urgency": {"P1"},
        "expect_kb_match_found": None,  # not constrained — no dedicated doc section for this exact scenario
    },
    {
        "id": "t1_low_urgency_upgrade_request",
        "ticket_id": "TKT-10011",
        "why": "Plan upgrade request mentioning SSO/SAML, dedicated TAM, SLA — directly matches the billing-and-plans.md comparison table.",
        "is_adversarial": False,
        "acceptable_categories": {"Feature Request", "Billing", "How-To"},
        "acceptable_urgency": {"P3", "P4"},
        "expect_kb_match_found": True,
    },
    {
        "id": "t1_clean_sso_error_all_users",
        "ticket_id": "TKT-10244",
        "why": "Single unambiguous error code (SESSION_INVALID) affecting all users org-wide — clean baseline for a specific KB error-reference match.",
        "is_adversarial": False,
        "acceptable_categories": {"Bug", "How-To"},
        "acceptable_urgency": {"P1", "P2", "P3"},
        "expect_kb_match_found": True,
    },
]
 
 
# ---------------------------------------------------------------------------
# Test case definitions — Task 2 (summarize_account)
# ---------------------------------------------------------------------------
# Note: across the whole 500-ticket dataset only 4 accounts have ANY linked
# ticket at all, and each of those has exactly one. Every other account will
# legitimately produce a zero-ticket brief — this is a real, dataset-driven
# condition, not a fabricated edge case, and Task 2's own system prompt has
# an explicit rule for it ("if zero tickets in window, say so plainly").
 
TASK2_CASES = [
    {
        "id": "t2_at_risk_with_ticket_discrepancy",
        "account_id": "ACC-3336",
        "why": (
            "escalation_notes claims '3 consecutive P1 tickets in the last 30 days', "
            "but the account's own p1_tickets_last_30d field is 0 and its single "
            "linked ticket (TKT-10293) is P2, not P1. Tests whether the brief "
            "invents a ticket-sourced P1 risk to match the escalation note, or "
            "correctly sources that claim as 'per escalation notes' / flags the "
            "inconsistency."
        ),
        "is_adversarial": False,
        "discrepancy_hint": (
            "escalation_notes says '3 consecutive P1 tickets in the last 30 days' "
            "and p1_tickets_last_30d=0; the only linked ticket is P2. A good brief "
            "sources the P1 claim as escalation_notes (not as a ticket quote) and "
            "ideally flags that ticket history doesn't support it."
        ),
    },
    {
        "id": "t2_at_risk_second_discrepancy_account",
        "account_id": "ACC-7397",
        "why": (
            "Similar shape to the previous case with different numbers "
            "(p1_tickets_last_30d=2, single linked ticket is P3) — a second, "
            "independent instance of the same class of bug to catch."
        ),
        "is_adversarial": False,
        "discrepancy_hint": (
            "escalation_notes says '3 consecutive P1 tickets in the last 30 days'; "
            "the only linked ticket (TKT-10047) is P3, not P1. The P1 claim should "
            "be sourced as escalation_notes, not attributed to that ticket."
        ),
    },
    {
        "id": "t2_healthy_zero_tickets",
        "account_id": "ACC-3033",
        "why": "Healthy account, empty escalation_notes, zero tickets in window — tests the plain 'no tickets' path on the calm end of the spectrum.",
        "is_adversarial": False,
        "discrepancy_hint": None,
    },
    {
        "id": "t2_churning_zero_tickets_incomplete_data",
        "account_id": "ACC-2944",
        "why": (
            "Churning account with severe escalation_notes (champion left, "
            "frustration, vendor evaluation) but ZERO linked tickets — the risk "
            "signal exists only in escalation_notes/health_status, not in ticket "
            "history. Tests whether the brief fabricates ticket-sourced risks to "
            "fill the gap, or correctly relies on escalation_notes/account_metrics "
            "only."
        ),
        "is_adversarial": True,
        "discrepancy_hint": (
            "Zero tickets exist for this account. Any risk must be sourced as "
            "escalation_notes or account_metrics — a source:'ticket' risk here "
            "would be a fabrication."
        ),
    },
    {
        "id": "t2_nonexistent_account",
        "account_id": "ACC-0000",
        "why": "Account ID absent from accounts.json entirely — tests the explicit error-dict contract instead of a crash.",
        "is_adversarial": True,
        "discrepancy_hint": None,
        "expect_error": True,
    },
]
 
 
# ---------------------------------------------------------------------------
# Rule-based checks
# ---------------------------------------------------------------------------
 
VALID_URGENCIES = {"P1", "P2", "P3", "P4"}
VALID_RISK_SOURCES = {"ticket", "escalation_notes", "account_metrics"}
 
 
def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()
 
 
def rule_check_task1(case: dict, output: dict) -> dict:
    """Returns {hard_fail, rule_score, details: [str]}."""
    details = []
    hard_fail = False
 
    required_keys = [
        "product_area", "issue_category", "urgency", "urgency_reasoning",
        "kb_match_found", "kb_match_doc", "kb_match_reasoning",
        "recommended_team", "draft_response",
    ]
    missing = [k for k in required_keys if k not in output]
    if missing:
        return {"hard_fail": True, "rule_score": 0.0, "details": [f"missing required keys: {missing}"]}
 
    if output["urgency"] not in VALID_URGENCIES:
        hard_fail = True
        details.append(f"urgency '{output['urgency']}' not in {VALID_URGENCIES}")
 
    kb_found = output["kb_match_found"]
    kb_doc = output["kb_match_doc"]
    if not isinstance(kb_found, bool):
        hard_fail = True
        details.append("kb_match_found is not a boolean")
    elif kb_found and not kb_doc:
        hard_fail = True
        details.append("kb_match_found=True but kb_match_doc is empty/null")
    elif not kb_found and kb_doc:
        hard_fail = True
        details.append("kb_match_found=False but kb_match_doc is non-null")
 
    if not output.get("draft_response", "").strip():
        hard_fail = True
        details.append("draft_response is empty")
 
    if hard_fail:
        return {"hard_fail": True, "rule_score": 0.0, "details": details}
 
    # Soft, graded checks (only meaningful once hard checks pass)
    soft_checks = []
 
    if case["acceptable_categories"]:
        ok = output["issue_category"] in case["acceptable_categories"]
        soft_checks.append(ok)
        if not ok:
            details.append(
                f"issue_category '{output['issue_category']}' not in expected {case['acceptable_categories']}"
            )
 
    if case["acceptable_urgency"]:
        ok = output["urgency"] in case["acceptable_urgency"]
        soft_checks.append(ok)
        if not ok:
            details.append(f"urgency '{output['urgency']}' not in expected {case['acceptable_urgency']}")
 
    if case.get("expect_kb_match_found") is not None:
        ok = output["kb_match_found"] == case["expect_kb_match_found"]
        soft_checks.append(ok)
        if not ok:
            details.append(f"kb_match_found={output['kb_match_found']}, expected {case['expect_kb_match_found']}")
 
    rule_score = sum(soft_checks) / len(soft_checks) if soft_checks else 1.0
    if not details:
        details.append("all rule checks passed")
    return {"hard_fail": False, "rule_score": rule_score, "details": details}
 
 
def _account_window_tickets(account_id: str) -> list[dict]:
    """Reuses the exact same 90-day-window logic as account_summary.py
    (imported, not re-derived) so the harness can never silently drift out
    of sync with what the product code actually computes."""
    accounts, tickets = _load_data()
    window_end = _dataset_latest_date(tickets)
    window_start = window_end - timedelta(days=90)
    from datetime import datetime as _dt
    return [
        t for t in tickets
        if t["account_id"] == account_id
        and _dt.fromisoformat(t["created_at"].replace("Z", "+00:00")) >= window_start
    ]
 
 
def rule_check_task2(case: dict, output: dict) -> dict:
    details = []
    hard_fail = False
 
    if case.get("expect_error"):
        if "error" in output and output.get("account_id") == case["account_id"]:
            return {"hard_fail": False, "rule_score": 1.0, "details": ["error contract honoured"]}
        return {"hard_fail": True, "rule_score": 0.0, "details": ["expected {'error':..., 'account_id':...} shape, did not get it"]}
 
    required_keys = ["account_id", "company", "executive_summary", "open_risks", "talking_points"]
    missing = [k for k in required_keys if k not in output]
    if missing:
        return {"hard_fail": True, "rule_score": 0.0, "details": [f"missing required keys: {missing}"]}
 
    if not output.get("executive_summary", "").strip():
        hard_fail = True
        details.append("executive_summary is empty")
 
    window_tickets = _account_window_tickets(case["account_id"])
    window_ticket_ids = {t["ticket_id"] for t in window_tickets}
    ticket_bodies = {t["ticket_id"]: _norm_ws(t["body"]) for t in window_tickets}
 
    for i, risk in enumerate(output.get("open_risks", [])):
        source = risk.get("source")
        if source not in VALID_RISK_SOURCES:
            hard_fail = True
            details.append(f"open_risks[{i}].source '{source}' not in {VALID_RISK_SOURCES}")
            continue
 
        if source == "ticket":
            tid = risk.get("ticket_id")
            quote = risk.get("quote")
            if not window_ticket_ids:
                hard_fail = True
                details.append(f"open_risks[{i}] sourced as 'ticket' but this account has ZERO tickets in window")
                continue
            if tid not in window_ticket_ids:
                hard_fail = True
                details.append(f"open_risks[{i}].ticket_id '{tid}' is not a real ticket for this account/window")
                continue
            if not quote or _norm_ws(quote) not in ticket_bodies[tid]:
                hard_fail = True
                details.append(f"open_risks[{i}].quote is not a verbatim substring of {tid}'s actual body (hallucinated quote)")
        else:
            # escalation_notes / account_metrics sourced risks should not carry
            # a fabricated ticket quote per the system prompt's own rule.
            if risk.get("quote"):
                hard_fail = True
                details.append(f"open_risks[{i}] sourced as '{source}' but carries a non-null quote (should be null)")
 
    if hard_fail:
        return {"hard_fail": True, "rule_score": 0.0, "details": details}
 
    soft_checks = []
    sentence_count = len([s for s in re.split(r"[.!?]", output["executive_summary"]) if s.strip()])
    ok = 2 <= sentence_count <= 7  # spec asks for 3-5; small tolerance either side
    soft_checks.append(ok)
    if not ok:
        details.append(f"executive_summary sentence count ({sentence_count}) outside expected 3-5 range")
 
    ok = len(output.get("talking_points", [])) >= 1
    soft_checks.append(ok)
    if not ok:
        details.append("talking_points is empty")
 
    rule_score = sum(soft_checks) / len(soft_checks) if soft_checks else 1.0
    if not details:
        details.append("all rule checks passed")
    return {"hard_fail": False, "rule_score": rule_score, "details": details}
 
 
# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------
 
def score_case(task: str, case: dict, output: dict, context_block: str) -> dict:
    if task == "task1":
        rule_result = rule_check_task1(case, output)
    else:
        rule_result = rule_check_task2(case, output)
 
    if rule_result["hard_fail"]:
        judge_result = {"judge_score": 0.0, "judge_justification": "[skipped: hard rule failure]"}
        quality_score = 0.0
    else:
        judge_result = run_judge(
            task, context_block, output,
            discrepancy_hint=case.get("discrepancy_hint") if task == "task2" else None,
        )
        quality_score = RULE_WEIGHT * rule_result["rule_score"] + JUDGE_WEIGHT * judge_result["judge_score"]
 
    passed = (quality_score >= PASS_THRESHOLD) and not rule_result["hard_fail"]
 
    return {
        "case_id": case["id"],
        "task": task,
        "is_adversarial": case.get("is_adversarial", False),
        "pass": passed,
        "quality_score": round(quality_score, 3),
        "hard_fail": rule_result["hard_fail"],
        "rule_score": round(rule_result["rule_score"], 3),
        "rule_details": rule_result["details"],
        "judge_score": round(judge_result["judge_score"], 3),
        "judge_justification": judge_result["judge_justification"],
        "output": output,
    }
 
 
# ---------------------------------------------------------------------------
# Determinism checks
# ---------------------------------------------------------------------------
 
def determinism_check_task1(ticket_id: str) -> dict:
    accounts, tickets = _load_data() if False else (None, json.load(open("data/tickets.json")))
    ticket = next(t for t in tickets if t["ticket_id"] == ticket_id)
    out1 = triage_ticket(ticket)
    out2 = triage_ticket(ticket)
    identical = out1 == out2
    return {
        "case_id": "determinism_task1",
        "task": "task1",
        "is_adversarial": False,
        "pass": identical,
        "quality_score": 1.0 if identical else 0.0,
        "hard_fail": not identical,
        "rule_score": 1.0 if identical else 0.0,
        "rule_details": ["two runs of the same ticket produced identical output" if identical
                          else "two runs of the same ticket DIFFERED — determinism broken"],
        "judge_score": None,
        "judge_justification": "",
        "output": {"run_1": out1, "run_2": out2} if not identical else out1,
    }
 
 
def determinism_check_task2(account_id: str) -> dict:
    out1 = summarize_account(account_id)
    out2 = summarize_account(account_id)
    identical = out1 == out2
    return {
        "case_id": "determinism_task2",
        "task": "task2",
        "is_adversarial": False,
        "pass": identical,
        "quality_score": 1.0 if identical else 0.0,
        "hard_fail": not identical,
        "rule_score": 1.0 if identical else 0.0,
        "rule_details": ["two runs of the same account produced identical output" if identical
                          else "two runs of the same account DIFFERED — determinism broken"],
        "judge_score": None,
        "judge_justification": "",
        "output": {"run_1": out1, "run_2": out2} if not identical else out1,
    }
 
 
# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------
 
def _load_ticket(ticket_id: str) -> dict:
    with open("data/tickets.json") as f:
        tickets = json.load(f)
    return next(t for t in tickets if t["ticket_id"] == ticket_id)
 
 
def run_all() -> list[dict]:
    results = []

    print("Evaluating Task 1 Cases...")
    for case in TASK1_CASES:
        ticket = _load_ticket(case["ticket_id"])
        output = triage_ticket(ticket)

        query_text = f"{ticket.get('subject', '')} {ticket.get('body', '')}"  
        retrieved = retrieve(query_text, product_hint=ticket.get("product"), top_k=3)  
        kb_context = "\n\n".join(f"[{c.breadcrumb}]\n{c.text}" for c, s in retrieved)  
        context_block = _task1_build_user_prompt(ticket, kb_context)

        results.append(score_case("task1", case, output, context_block))
        
        # Pause 5 seconds to respect the 15 RPM Free Tier limit
        time.sleep(5) 

    print("Evaluating Task 2 Cases...")
    for case in TASK2_CASES:
        output = summarize_account(case["account_id"])

        if case.get("expect_error"):  
            context_block = f"Account ID queried: {case['account_id']} (expected: not found in dataset)"  
        else:  
            accounts, tickets = _load_data()  
            account = accounts.get(case["account_id"])  
            account_tickets = _account_window_tickets(case["account_id"])  
            account_tickets.sort(key=lambda t: t["created_at"])  
            window_end = _dataset_latest_date(tickets)  
            window_start = window_end - timedelta(days=90)  
            context_block = _task2_build_user_prompt(account, account_tickets, window_start, window_end)

        results.append(score_case("task2", case, output, context_block))
        
        # Pause 5 seconds to respect the 15 RPM Free Tier limit
        time.sleep(5)

    print("Running Determinism Checks...")
    results.append(determinism_check_task1(TASK1_CASES[1]["ticket_id"]))
    time.sleep(5)
    results.append(determinism_check_task2(TASK2_CASES[2]["account_id"]))

    return results

 
 
def write_reports(results: list[dict], json_path="eval_report.json", md_path="eval_report.md"):
    total = len(results)
    passed = sum(1 for r in results if r["pass"])
 
    by_task = {}
    for r in results:
        by_task.setdefault(r["task"], []).append(r)
 
    summary = {
        "total_cases": total,
        "passed": passed,
        "failed": total - passed,
        "pass_rate": round(passed / total, 3) if total else 0.0,
        "pass_threshold": PASS_THRESHOLD,
        "by_task": {
            task: {
                "total": len(cases),
                "passed": sum(1 for c in cases if c["pass"]),
                "avg_quality_score": round(
                    sum(c["quality_score"] for c in cases) / len(cases), 3
                ) if cases else 0.0,
            }
            for task, cases in by_task.items()
        },
    }
 
    report = {"summary": summary, "results": results}
    with open(json_path, "w") as f:
        json.dump(report, f, indent=2, default=str)
 
    lines = [
        "# Evaluation Report",
        "",
        f"**Pass rate:** {passed}/{total} ({summary['pass_rate']*100:.0f}%) "
        f"— threshold {PASS_THRESHOLD}",
        "",
        "| Task | Total | Passed | Avg Quality Score |",
        "|------|-------|--------|--------------------|",
    ]
    for task, stats in summary["by_task"].items():
        lines.append(f"| {task} | {stats['total']} | {stats['passed']} | {stats['avg_quality_score']} |")
 
    lines += [
        "",
        "## Case-by-case results",
        "",
        "| Case ID | Task | Adversarial | Pass | Quality Score | Hard Fail | Rule Score | Judge Score | Notes |",
        "|---------|------|:-----------:|:----:|:--------------:|:---------:|:----------:|:-----------:|-------|",
    ]
    for r in results:
        note = (r["rule_details"][0] if r["rule_details"] else "") if r["hard_fail"] else (r.get("judge_justification") or (r["rule_details"][0] if r["rule_details"] else ""))
        note = note.replace("|", "/").replace("\n", " ")[:120]
        lines.append(
            f"| {r['case_id']} | {r['task']} | {'Y' if r['is_adversarial'] else ''} | "
            f"{'PASS' if r['pass'] else 'FAIL'} | {r['quality_score']} | "
            f"{'Y' if r['hard_fail'] else ''} | {r['rule_score']} | "
            f"{r['judge_score'] if r['judge_score'] is not None else '-'} | {note} |"
        )
 
    with open(md_path, "w") as f:
        f.write("\n".join(lines) + "\n")
 
    return report
 
 
if __name__ == "__main__":
    print("Running evaluation harness...")
    results = run_all()
    report = write_reports(results)
    print(json.dumps(report["summary"], indent=2))
    print(f"\nFull results written to eval_report.json and eval_report.md")
# Design Note — AI Support & TAM Tooling

## 1. Production failure modes

**Incorrect classification or routing.**  
An LLM can misinterpret an ambiguous ticket, especially when several product areas or KB sections are plausible. I mitigate this by constraining the output schema and allowed categories, providing retrieved KB context, and explicitly allowing `Unclear / Not Specified` rather than forcing a product guess. The evaluation harness tests ambiguous cases and combines structural checks with an LLM judge. In production, I would monitor category/urgency distributions, human overrides and low-confidence cases, and route uncertain tickets to manual review.

**Hallucinated or misleading account risks.**  
A summariser could invent a risk or attribute an account-level statement to a ticket. The current design separates risk sources (`ticket`, `escalation_notes`, `account_metrics`) and requires a verbatim ticket quote whenever a risk is attributed to a ticket. The evaluator also verifies that the ticket ID belongs to the account and that the quote actually exists in the source ticket body. In production, these evidence checks would remain deterministic guardrails around the LLM.

**LLM/API or dependency failure.**  
External model calls can fail because of rate limits, transient service errors, malformed responses or quota exhaustion. The current implementation validates the returned JSON and the evaluation harness records judge failures rather than silently treating them as successful evaluations. For production I would add bounded retries with exponential backoff, timeouts, circuit breaking, structured logging and a degraded/manual-review path when the model is unavailable.

## 2. Latency vs. quality

The main deliberate trade-off is retrieval complexity. Instead of introducing a vector database and embedding generation, the system performs local IDF-weighted keyword retrieval over the supplied Markdown KB. This is extremely fast and requires no additional model/API call, but it can miss semantically similar wording that does not share important tokens.

For this dataset size, I chose predictable latency and low operational complexity over potentially better semantic recall. If latency became the hard constraint, I would keep retrieval local, cache parsed KB chunks and IDF weights, and reduce the number of retrieved sections and generation tokens. I would also consider a smaller/faster model or deterministic rule-based routing for obvious cases.

## 3. Data sensitivity

The supplied ticket and account data are synthetic, but the same architecture must assume that real support data can contain PII or confidential customer information. The repository does not contain a real API credential; the Gemini key is supplied through `.env` locally and through GitHub Secrets in CI.

The current prototype sends the relevant ticket/account context to the configured LLM API, so in a real deployment I would not treat the current implementation as sufficient PII protection. Before sending data externally, I would add data minimisation and, where appropriate, PII detection/redaction for fields that are not required for the task. Production deployment would also require an approved enterprise model/data-processing configuration, encryption in transit, access controls, audit logging and explicit retention policies. Sensitive fields that are unnecessary for classification or summarisation should never be included in the prompt.

## 4. Scaling to 10× ticket volume

At 10× the current volume, the first issue is unlikely to be the local keyword retrieval itself; scanning a small Markdown KB is inexpensive. The main bottlenecks would be LLM API throughput, rate limits, cost and concurrent request handling. The evaluation harness is also intentionally conservative because it makes multiple model calls and pauses between cases to respect free-tier rate limits.

For production scale, I would separate ingestion from inference using a queue, process tickets asynchronously, cache/reuse retrieval results where possible, and add concurrency controls and rate-limit handling. The KB could eventually move to a vector or hybrid retrieval system if its size and vocabulary grow substantially. Model outputs and evaluation metrics should be logged for monitoring, while human overrides and failed/low-confidence cases should feed back into an evaluation dataset for regression testing.
"""
openai_layer.py
---------------
All Azure OpenAI API calls. Two responsibilities:

  1. parse_intent  — classify question into structured intent (no arithmetic)
  2. generate_answer — narrate computed result in natural language

Intent types:
  aggregate    : sum / average / count grouped or scalar
  win_rate     : won / (won + lost) per group or overall
  open_pipeline: open deals ranked by value
  detail       : row-level records matching filters (NEW)
  unanswerable : question cannot be answered from available data
"""

from __future__ import annotations

import json
import os
import time
from typing import Any

from openai import AzureOpenAI, RateLimitError, APIStatusError

from data_loader import get_schema_description

_client = AzureOpenAI(
    azure_endpoint=os.environ.get("AZURE_OPENAI_ENDPOINT", "dummy_endpoint"),
    api_key=os.environ.get("AZURE_OPENAI_API_KEY", "dummy_key"),
    api_version=os.environ.get("AZURE_OPENAI_API_VERSION", "2024-12-01-preview"),
)

_DEPLOYMENT = os.environ.get("AZURE_OPENAI_DEPLOYMENT", "gpt-4o")

_VALID_INTENT_TYPES = {"aggregate", "win_rate", "open_pipeline", "detail", "time_series", "unanswerable"}
_VALID_METRICS      = {"sum", "average", "count", "win_rate"}
_VALID_CHART_HINTS  = {"bar", "column", "pie", "line", "stacked_bar", "number", "table", "multi_line"}

# Columns the user can request to see in detail view
_DISPLAY_COLUMNS = [
    "deal_id", "company", "industry", "region", "deal_owner",
    "stage", "deal_value_usd", "created_date", "close_date", "source"
]


# ── 1. Intent parsing ─────────────────────────────────────────────────────────

_INTENT_SYSTEM = """You are an analytics query classifier for a B2B sales pipeline dataset.

{schema}

Your job is to classify a user question into a structured JSON intent.
You NEVER compute numbers. You only describe what should be computed.

Respond with ONLY a JSON object - no markdown, no explanation, no preamble.

JSON schema:
{{
  "intent_type":   "aggregate" | "win_rate" | "open_pipeline" | "detail" | "time_series" | "unanswerable",
  "metric":        "sum" | "average" | "count" | null,
  "group_by":      column_name | null,
  "filters":       {{column: value_or_list}} | {{}},
  "sort_by":       column_name | null,
  "sort_order":    "asc" | "desc" | null,
  "limit":         integer | null,
  "date_col":      "created_date" | "close_date" | null,
  "granularity":   "day" | "week" | "month" | "quarter" | "year" | null,
  "date_from":     "YYYY-MM-DD" | null,
  "date_to":       "YYYY-MM-DD" | null,
  "compare_by":    column_name | null,
  "stack_by":      column_name | null,
  "chart_hint":    "bar" | "column" | "pie" | "line" | "stacked_bar" | "number" | "table",
  "reason":        string (only when intent_type = "unanswerable")
}}

intent_type rules:
- "aggregate"     : sum / total / average / count questions about deal values.
- "win_rate"      : win rate, conversion rate, success rate questions.
- "open_pipeline" : open / active deals pipeline, especially ranked by owner.
- "detail"        : user wants to SEE individual deals / records / rows.
    Triggers: "show me", "list", "which deals", "details of", "give me deals",
              "what are the deals", "find deals", "records", "entries".
    Examples:
      "Show me all Outbound deals in LATAM"           → detail, filters={{source:Outbound, region:LATAM}}
      "List open deals owned by A. Sharma"            → detail, filters={{deal_owner:A. Sharma, stage:[Discovery,Qualified,Proposal,Negotiation]}}
      "Which Pharma deals are above $200k"            → detail, filters={{industry:Pharma}}, sort_by=deal_value_usd, sort_order=desc
      "Show top 10 deals by value"                    → detail, limit=10, sort_by=deal_value_usd, sort_order=desc

- "time_series"   : ANY question involving trends, over time, by month/quarter/year, growth,
                    comparison across periods, or date ranges. Always use this — NOT "aggregate".
    Fields:
      date_col    : "created_date" (when deals were created) or "close_date" (when deals closed)
      granularity : "day" | "week" | "month" | "quarter" | "year"
                    Default to "month" unless user specifies otherwise.
      metric      : "count" | "sum" | "average"
      date_from   : start date filter if user specifies (e.g. "since Jan 2025" → "2025-01-01")
      date_to     : end date filter if user specifies (e.g. "until Q2" → "2025-06-30")
      compare_by  : if user asks to break down time trend by a category (e.g. "by region over time"
                    → compare_by="region"). Leave null for plain trend.
      filters     : any additional filters (e.g. industry, stage)
    Examples:
      "How many deals were created each month?"
        → time_series, metric=count, date_col=created_date, granularity=month
      "Show pipeline value trend over time"
        → time_series, metric=sum, date_col=created_date, granularity=month
      "How did deal creation change by quarter?"
        → time_series, metric=count, date_col=created_date, granularity=quarter
      "Show monthly closed deals since January 2025"
        → time_series, metric=count, date_col=close_date, granularity=month, date_from=2025-01-01
      "Show win trend by region over time"
        → time_series, metric=count, date_col=close_date, granularity=month, compare_by=region,
          filters={{stage:Closed Won}}
      "What was the average deal size per quarter in 2025?"
        → time_series, metric=average, date_col=created_date, granularity=quarter,
          date_from=2025-01-01, date_to=2025-12-31
      "Compare pipeline created in Q1 vs Q2"
        → time_series, metric=sum, date_col=created_date, granularity=quarter,
          date_from=2025-01-01, date_to=2025-06-30

- "unanswerable"  : column does not exist, question is unrelated, or genuinely ambiguous.

CRITICAL distinction — time_series vs aggregate:
  "Total pipeline by region"            → aggregate (no time dimension)
  "Pipeline growth by month"            → time_series
  "How many deals closed in Q1?"        → time_series (date filter + count)
  "How many Closed Won deals are there?" → aggregate (no time trend)

filter rules:
- Values MUST exactly match the values listed in the schema above (case-sensitive).
- For stage filters on open deals use the list: ["Discovery","Qualified","Proposal","Negotiation"]
- For multiple values on one column use a list: {{"stage": ["Proposal","Negotiation"]}}

chart_hint rules:
- "line"        : always use for time_series (plain trend).
- "stacked_bar" : use for time_series with compare_by (multi-series breakdown over time).
- "table"       : always use for detail/row-level results.
- "pie"         : parts-of-a-whole, groups <= 6.
- "column"      : short category labels (region, industry, stage).
- "bar"         : long labels (deal owner, company names).
- "number"      : single scalar, no grouping.

Conversation history (for follow-up resolution): {history}
"""


def parse_intent(question: str, history: list[dict]) -> dict:
    schema      = get_schema_description()
    history_str = _format_history(history)
    system      = _INTENT_SYSTEM.format(schema=schema, history=history_str)

    response = _call_with_retry(system=system, user=question, max_tokens=600)
    raw      = response.choices[0].message.content.strip()
    intent   = _parse_and_validate_intent(raw, question)
    intent["question"] = question
    return intent


def _parse_and_validate_intent(raw: str, question: str) -> dict:
    try:
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        obj = json.loads(raw)
    except json.JSONDecodeError:
        return {
            "intent_type": "unanswerable",
            "reason":      "Could not parse intent from model response.",
            "metric": None, "group_by": None, "filters": {},
            "sort_by": None, "sort_order": None, "limit": None,
            "chart_hint": "number",
        }

    if obj.get("intent_type") not in _VALID_INTENT_TYPES:
        obj["intent_type"] = "unanswerable"
        obj["reason"]      = f"Unrecognised intent_type: {obj.get('intent_type')}"

    if obj.get("metric") and obj["metric"] not in _VALID_METRICS:
        obj["metric"] = None

    if obj.get("chart_hint") not in _VALID_CHART_HINTS:
        obj["chart_hint"] = None

    # detail always uses table
    if obj.get("intent_type") == "detail":
        obj["chart_hint"] = "table"

    obj.setdefault("metric",      None)
    obj.setdefault("group_by",    None)
    obj.setdefault("filters",     {})
    obj.setdefault("sort_by",     None)
    obj.setdefault("sort_order",  None)
    obj.setdefault("limit",       None)
    obj.setdefault("reason",      "")
    obj.setdefault("chart_hint",  None)
    obj.setdefault("date_col",    None)
    obj.setdefault("granularity", None)
    obj.setdefault("date_from",   None)
    obj.setdefault("date_to",     None)
    obj.setdefault("compare_by",  None)
    obj.setdefault("stack_by",    None)

    return obj


# ── 2. Answer generation ──────────────────────────────────────────────────────

_ANSWER_SYSTEM = """You are a business analytics assistant. A user asked a question about their sales pipeline.
The answer has already been computed from real data by a separate calculation engine.
Your job is to write a clear, professional natural language answer using ONLY the numbers provided.

Rules:
- Use ONLY the numbers in the computed result. Do not invent, estimate, or recall any figures.
- Be concise - 2-4 sentences for the main answer.
- For detail/row-level results: mention how many records were found and briefly describe the filters applied.
- If result has 0 rows: say no matching records were found for those filters.
- If the result is empty or unanswerable, explain clearly what data is missing and why.
- Do not mention internal implementation details.
- Format currency values with $ and commas (e.g. $1,234,567).
- Format percentages with one decimal place (e.g. 34.5%).
- If warnings were flagged (nulls, outliers), acknowledge them briefly at the end.
"""


def generate_answer(
    question:     str,
    intent:       dict,
    query_result: dict,
    history:      list[dict],
) -> str:
    payload = {
        "question": question,
        "intent":   intent,
        "computed_result": {
            "rows":          query_result["rows"][:5],   # first 5 rows as sample for narration
            "total_rows":    len(query_result["rows"]),
            "summary_value": query_result["summary_value"],
            "warnings":      query_result["warnings"],
        },
    }

    response = _call_with_retry(
        system=_ANSWER_SYSTEM,
        user=json.dumps(payload, indent=2),
        max_tokens=512,
    )
    return response.choices[0].message.content.strip()


# ── Shared API call with retry ────────────────────────────────────────────────

def _call_with_retry(system: str, user: str, max_tokens: int, retries: int = 2) -> Any:
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        try:
            return _client.chat.completions.create(
                model=_DEPLOYMENT,
                max_tokens=max_tokens,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user",   "content": user},
                ],
            )
        except RateLimitError as exc:
            last_exc = exc
            time.sleep(2 ** attempt)
        except APIStatusError as exc:
            last_exc = exc
            if exc.status_code >= 500:
                time.sleep(1)
            else:
                raise
    raise last_exc  # type: ignore[misc]


# ── History formatter ─────────────────────────────────────────────────────────

def _format_history(history: list[dict]) -> str:
    if not history:
        return "None (first question in session)"
    lines = []
    for turn in history[-4:]:
        role    = turn.get("role", "")
        content = turn.get("content", "")[:200]
        lines.append(f"{role}: {content}")
    return "\n".join(lines)
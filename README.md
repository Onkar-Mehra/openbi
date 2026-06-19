# OpenBI — Conversational Pipeline Analytics

A small web application where you can ask plain-English questions about a B2B sales pipeline and get back **grounded answers** (real numbers computed from actual data), an **appropriate chart**, and a **transparent reasoning trace** — all in a chat interface.

> Tech Stack: React + TypeScript (frontend), Python Flask (backend), Azure OpenAI GPT-4o (AI layer), Pandas (computation).

---

## Quick Start

```bash
# 1. Clone the repo
git clone https://github.com/Onkar-Mehra/openbi
cd openbi

# 2. Add your Azure OpenAI credentials
cp backend/.env.example backend/.env
# Open backend/.env and fill in your real values
```

**Terminal 1 — Backend**
```bash
cd backend
python -m venv env
env\Scripts\activate        # Windows
# source env/bin/activate   # Mac / Linux
pip install -r requirements.txt
python app.py
# → Running on http://localhost:5001
```

**Terminal 2 — Frontend**
```bash
cd frontend
npm install
npm run dev
# → Running on http://localhost:3000
```

Open **http://localhost:3000** in your browser.

> **Requires:** Python 3.10+, Node 18+

### Environment variables (`backend/.env`)

```env
AZURE_OPENAI_ENDPOINT=https://your-resource.cognitiveservices.azure.com/
AZURE_OPENAI_API_KEY=your_key_here
AZURE_OPENAI_API_VERSION=2024-12-01-preview
AZURE_OPENAI_DEPLOYMENT=gpt-4o
PORT=5001
FLASK_DEBUG=false
```

---

## What it can answer

### Aggregate queries
- *"What's the total pipeline value by region?"*
- *"What's the average deal size for closed-won deals?"*
- *"How many deals are in each stage?"*
- *"What's the total pipeline value for the Pharma industry?"*

### Win rate
- *"What's the win rate by industry?"*
- *"What's our overall conversion rate?"*
- *"Which region has the highest win rate?"*

### Open pipeline
- *"Which deal owner has the largest open pipeline?"*
- *"Show me open pipeline by region"*
- *"Who has the most deals in negotiation?"*

### Time series & trends
- *"How many deals were created each month?"*
- *"Compare pipeline by region over time"*
- *"Show Closed Won trend by industry monthly"*
- *"How did deal creation change week by week?"*

### Multi-dimension breakdowns (stacked charts)
- *"Pipeline by region broken down by industry"*
- *"Deal count by owner broken down by stage"*
- *"Pipeline by industry broken down by source"*
- *"Deals by region broken down by deal owner"*

### Row-level / granular
- *"Show me all Outbound deals in LATAM"*
- *"List open deals owned by A. Sharma"*
- *"Which Pharma deals are above $200k?"*
- *"Show top 10 deals by value"*
- *"Give me details of all deals in Negotiation stage"*

### Graceful refusals (honest, no hallucination)
- *"Which deals are most likely to close next quarter?"* → no probability column, clearly explained
- *"What's the average customer satisfaction score?"* → no such column, clearly explained

---

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                   React + TypeScript                         │
│   chat UI · bar · column · pie · line · multi-line ·        │
│   stacked bar · number · table · trace panel                 │
└──────────────────────────┬──────────────────────────────────┘
                           │  POST /api/query
┌──────────────────────────▼──────────────────────────────────┐
│                     Flask  (app.py)                          │
│              request validation + orchestration              │
└────────┬─────────────────┬──────────────────────────────────┘
         │                 │                    │
         ▼                 ▼                    ▼
  data_loader.py    openai_layer.py      query_engine.py
  Load + normalise  LLM calls only       Pandas only
  CSV once at       No arithmetic        No LLM calls
  startup           No Pandas            No Flask
```

### The grounding guarantee

This is the most important design decision. **The model never produces numbers.**

Every query follows this three-step flow:

```
Step 1 — openai_layer.py  →  Call 1: classify intent
                              Returns JSON only, zero arithmetic
                              e.g. { "intent_type": "time_series",
                                     "metric": "count",
                                     "granularity": "month",
                                     "date_col": "created_date" }

Step 2 — query_engine.py  →  Pandas computes real answer from actual rows
                              No LLM involvement whatsoever

Step 3 — openai_layer.py  →  Call 2: narrate computed result
                              Model writes prose around numbers it received
                              from Pandas — it cannot hallucinate figures
```

The answer is always traceable to real rows. Grounding is structural, not a prompt trick.

---

## Key Architecture Decisions

### 1. Intent classification over code generation

The alternative — asking the model to write Python or SQL and executing it — creates serious problems:

- Requires a sandbox to execute LLM-generated code safely
- Needs injection protection (a crafted question could generate `os.system(...)`)
- Hard to audit: any question could produce any code
- Impossible to trace for the user

Instead, the model classifies questions into a fixed taxonomy:

```
aggregate | win_rate | open_pipeline | detail | time_series | unanswerable
```

Each maps to a pre-written, human-reviewed Pandas function in `query_engine.py`. There is no `eval()`, `exec()`, or dynamic SQL anywhere in the codebase. Every possible output of the system is auditable.

The tradeoff: questions outside the taxonomy return `unanswerable` instead of attempting a best-effort answer. A clear refusal is better than a plausible-sounding wrong answer.

### 2. Domain knowledge injection

Every LLM call receives the full schema including exact valid values for categorical columns with ≤ 15 unique values:

```
stage   [categorical, 6 values]
        Values: 'Closed Lost' (27 rows), 'Closed Won' (40 rows),
                'Discovery' (33 rows), 'Negotiation' (32 rows),
                'Proposal' (38 rows), 'Qualified' (40 rows)

industry [categorical, 5 values]
        Values: 'Engineering' (34 rows), 'Financial Services' (57 rows),
                'Life Sciences' (13 rows), 'Logistics' (33 rows), 'Pharma' (83 rows)
```

This means filter values resolve to exact casing from the data without guessing. It also lets the model correctly answer questions about specific owners, industries, or sources by name.

### 3. Dedicated time_series intent

Time-related questions get their own intent type with five additional fields:

| Field | Purpose | Example |
|---|---|---|
| `date_col` | Which date to use | `created_date` or `close_date` |
| `granularity` | Period size | `day / week / month / quarter / year` |
| `date_from` | Start date filter | `"2025-01-01"` |
| `date_to` | End date filter | `"2025-06-30"` |
| `compare_by` | Break down by category | `"region"` → one line per region |

This enables accurate handling of *"pipeline by quarter"*, *"monthly trend since Jan 2025"*, and *"deals by region over time"* as genuinely different queries rather than awkward aggregates.

### 4. Chart type selection

The model returns a `chart_hint`. The backend respects it but overrides unreadable choices (e.g. pie with 7+ slices → column). Eight chart types supported:

| Chart | When used |
|---|---|
| `column` | Short category labels — region, industry, stage |
| `bar` | Long labels — deal owner names, company names |
| `pie` | Parts of a whole, ≤ 6 groups |
| `line` | Single trend over time |
| `multi_line` | Trend broken down by category (one line per region/industry/etc.) |
| `stacked_bar` | Two categorical dimensions simultaneously |
| `number` | Single scalar — overall win rate, total pipeline |
| `table` | Row-level detail queries with pagination |

---

## Data Quality Handling

| Issue | Raw form | Fix applied |
|---|---|---|
| Industry casing | `'pharma'`, `'Pharma '`, `'Pharma'` | `str.strip().str.title()` at load time — collapses all variants |
| Missing deal value | 3 blank cells: D-1015, D-1088, D-1190 | `pd.to_numeric(..., errors='coerce')` → NaN, excluded from numeric calcs, deal IDs surfaced in trace |
| Outliers | D-1037 ($3M), D-1142 ($2M) | Kept in results, flagged in warnings, both with/without outlier figures shown in trace |
| Region / Stage casing | Already clean | No action needed |

All normalisation runs once in `data_loader.py` at startup. The dataframe is cached via `@lru_cache` — the CSV is never re-parsed per request.

---

## Safety & Robustness

**No executable code is ever generated.** The model returns a JSON intent object. Pre-written Pandas functions execute it.

| Threat vector | Protection |
|---|---|
| Prompt injection via question | 1000 character input cap + intent taxonomy |
| Model generates malicious code | Impossible — model only returns structured JSON |
| Invalid intent type from model | Validated, falls back to `unanswerable` |
| SQL / code injection via filters | Pandas column check + string comparison only, no `eval()` |
| Invalid `stack_by` column | Checked against `df.columns`, falls back to `stage` |
| Unknown column in filters | Skipped silently, logged in trace |
| API timeout / rate limit | Exponential backoff, 3 retries (1s → 2s → 4s) |
| 4xx API error | Not retried (caller bug, no point retrying) |
| Unhandled exception in computation | Caught, returned as `unanswerable` with message |
| Hallucinated numbers | Structurally impossible — model only narrates Pandas output |

---

## Known Limitations

1. **Fixed intent taxonomy** — questions outside the six intent types return `unanswerable`. Complex multi-step questions like *"compare win rate by industry for Q1 vs Q2"* require running two sub-queries and diffing them — not currently supported.

2. **No value-based date filters** — filtering by a specific deal value threshold combined with a date range (e.g. *"deals above $500k created in Q1"*) works in detail intent but not in time-series.

3. **In-memory session only** — conversation history lives in React state. Refreshing the page loses history. There is no database or session store.

4. **Single CSV, no upload** — the dataset is hardcoded to `sample_pipeline.csv`. The system does not support uploading a different file at runtime.

5. **No authentication** — any caller can hit the API. Appropriate for a demo, not for production.

---

## What I'd do with more time

**Higher priority**

- **Eval harness** — a test suite of question → expected answer pairs that runs on every commit. The AI layer currently has no automated tests. Given that prompts can silently degrade with model updates, this is the highest-risk gap.

- **Streaming responses** — surface the answer token-by-token so the UI feels faster. Flask-SSE or a switch to FastAPI with async generators.

- **File upload** — let users drag-and-drop their own CSV. `data_loader.py` already abstracts the file path; this is mostly a frontend + route change. Domain knowledge injection would then work on any dataset automatically.

- **Compare intent** — *"LATAM vs EMEA pipeline"*, *"Q1 vs Q2 win rate"*. Needs a `compare` intent type that runs two sub-queries and returns a side-by-side result.

- **Async backend** — FastAPI + httpx so intent parsing and a speculative pre-fetch can run in parallel, cutting ~500ms per query.

- **Export** — download query results or charts as CSV/PNG directly from the UI.

- **Query caching** — a simple in-memory LRU cache keyed on (question, data hash) to skip redundant LLM calls for repeated questions in the same session.

- **Multi-turn follow-ups on time series** — *"now break that down by industry"* should add `compare_by` to the previous time-series query. Works for simple follow-ups but complex ones may misclassify.

---

## Project Structure

```
openbi/
├── backend/
│   ├── app.py                Flask routes + request validation + orchestration
│   ├── openai_layer.py       Azure OpenAI calls — intent classification + answer narration
│   ├── query_engine.py       All Pandas arithmetic — no LLM, no Flask
│   ├── data_loader.py        CSV load, normalise, cache, schema + domain knowledge
│   ├── requirements.txt
│   ├── .env.example
│   └── sample_pipeline.csv
│
└── frontend/
    ├── index.html
    ├── package.json
    ├── vite.config.ts
    └── src/
        ├── App.tsx                  Chat shell + message state + history management
        ├── styles.css
        ├── types/
        │   └── index.ts             API contract types shared across components
        ├── utils/
        │   └── api.ts               Axios client + currency/value formatters
        └── components/
            ├── ChartPanel.tsx       Routes to correct chart type based on response
            ├── TablePanel.tsx       Paginated table for row-level detail queries
            ├── MessageBubble.tsx    User and assistant message bubbles
            └── TracePanel.tsx       Collapsible step-by-step reasoning trace
```

---

## AI Usage Note

See `AI_USAGE.md` for a full account of which AI tools were used during development,
what was accepted vs overridden, and one specific case where the AI was wrong.

"""
app.py
------
Flask application. Three routes:

  POST /api/query   — main conversational analytics endpoint
  GET  /api/schema  — returns column/value info (used by frontend to show examples)
  GET  /api/health  — liveness check

Contract (POST /api/query):
  Request body:
    {
      "question": string,          // required
      "history":  list[{role, content}]  // optional, for follow-ups
    }

  Response (200):
    {
      "answer":       string,      // natural language answer
      "chart": {
        "type":  "bar"|"number"|"none",
        "rows":  list[{x_key: label, y_key: value}],
        "x_key": string,
        "y_key": string,
        "title": string
      },
      "trace":    string,          // derivation steps
      "warnings": list[string],    // data quality notes
      "intent":   dict             // classified intent (for debugging)
    }

  Response (400): { "error": string }
  Response (500): { "error": string }
"""

import logging
import os

from dotenv import load_dotenv
load_dotenv()  # loads .env before any other import reads os.environ

from flask import Flask, jsonify, request
from flask_cors import CORS

from openai_layer import generate_answer, parse_intent
from data_loader import get_data_quality_summary, get_schema_description
from query_engine import execute_intent

# ── App setup ─────────────────────────────────────────────────────────────────

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
log = logging.getLogger(__name__)

app = Flask(__name__)
CORS(app, resources={r"/api/*": {"origins": "*"}})

# Eagerly load + warm the dataframe on startup so the first request is fast
from data_loader import get_dataframe
get_dataframe()
log.info("Dataframe loaded. %s", get_data_quality_summary())


# ── Routes ────────────────────────────────────────────────────────────────────

@app.route("/api/health", methods=["GET"])
def health():
    return jsonify({"status": "ok", "data": get_data_quality_summary()})


@app.route("/api/schema", methods=["GET"])
def schema():
    return jsonify({"schema": get_schema_description()})


@app.route("/api/query", methods=["POST"])
def query():
    body = request.get_json(silent=True)
    if not body:
        return jsonify({"error": "Request body must be JSON."}), 400

    question = (body.get("question") or "").strip()
    if not question:
        return jsonify({"error": "Field 'question' is required and must be non-empty."}), 400
    if len(question) > 1000:
        return jsonify({"error": "Question is too long (max 1000 characters)."}), 400

    history = body.get("history", [])
    if not isinstance(history, list):
        history = []

    log.info("Query: %r", question[:120])

    try:
        # Step 1 — Claude classifies intent (no arithmetic)
        intent = parse_intent(question, history)
        log.info("Intent: %s", intent)

        # Step 2 — Pandas computes the answer from real data
        query_result = execute_intent(intent)

        # Step 3 — Claude narrates the result (no new numbers)
        answer = generate_answer(question, intent, query_result, history)

        # Step 4 — Build chart payload
        chart = _build_chart_payload(intent, query_result)

        return jsonify({
            "answer":   answer,
            "chart":    chart,
            "trace":    query_result["trace"],
            "warnings": query_result["warnings"],
            "intent":   intent,
        })

    except Exception as exc:
        log.exception("Unhandled error for question %r", question)
        return jsonify({"error": f"Internal error: {str(exc)}"}), 500


# ── Chart payload builder ─────────────────────────────────────────────────────

def _build_chart_payload(intent: dict, result: dict) -> dict:
    chart_type = result.get("chart_type", "none")
    rows       = result.get("rows", [])
    x_key      = result.get("x_key", "")
    y_key      = result.get("y_key", "")

    # Derive a chart title from the intent
    metric   = intent.get("metric", "")
    group_by = intent.get("group_by", "")
    i_type   = intent.get("intent_type", "")

    if i_type == "win_rate":
        title = f"Win Rate{' by ' + group_by.replace('_', ' ').title() if group_by else ''}"
    elif i_type == "open_pipeline":
        title = f"Open Pipeline by {group_by.replace('_', ' ').title() if group_by else 'Owner'}"
    elif metric == "average":
        title = f"Average Deal Value{' by ' + group_by.replace('_', ' ').title() if group_by else ''}"
    elif metric == "sum":
        title = f"Total Pipeline Value{' by ' + group_by.replace('_', ' ').title() if group_by else ''}"
    elif metric == "count":
        title = f"Deal Count{' by ' + group_by.replace('_', ' ').title() if group_by else ''}"
    else:
        title = "Result"

    return {
        "type":       chart_type,
        "rows":       rows,
        "x_key":      x_key,
        "y_key":      y_key,
        "title":      title,
        "stack_keys": result.get("stack_keys", []),
        "columns":    result.get("columns", []),
    }


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5001))
    debug = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    app.run(host="0.0.0.0", port=port, debug=debug)
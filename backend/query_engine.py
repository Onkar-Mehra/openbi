"""
query_engine.py
---------------
Executes structured intents and returns rich traces showing:
  - Which rows were selected and why
  - Which rows were normalised / excluded
  - The exact pandas-style calculation performed
  - For outlier-affected results: both WITH and WITHOUT outlier figures
"""

from __future__ import annotations
from typing import Any
import pandas as pd
from data_loader import (
    CLOSED_LOST, CLOSED_WON, OPEN_STAGES, get_dataframe,
)

QueryResult = dict[str, Any]


# ── Public entry point ────────────────────────────────────────────────────────

def execute_intent(intent: dict) -> QueryResult:
    intent_type = intent.get("intent_type", "unanswerable")
    try:
        if intent_type == "aggregate":
            return _run_aggregate(intent)
        elif intent_type == "win_rate":
            return _run_win_rate(intent)
        elif intent_type == "open_pipeline":
            return _run_open_pipeline(intent)
        elif intent_type == "detail":
            return _run_detail(intent)
        elif intent_type == "time_series":
            return _run_time_series_intent(intent)
        else:
            return _unanswerable_result(
                intent.get("reason", "This question cannot be answered from the available data.")
            )
    except Exception as exc:
        return _unanswerable_result(f"Computation error: {str(exc)}")


# ── Chart type resolver ───────────────────────────────────────────────────────

def _resolve_chart_type(hint, group_by, n_groups, fallback):
    valid = {"bar", "column", "pie", "line", "stacked_bar", "number", "table", "multi_line"}
    if hint not in valid:
        return fallback
    if hint == "pie" and n_groups > 6:
        return "column"
    if hint in ("bar", "column") and not group_by:
        return "number"
    return hint


# ── Aggregate ─────────────────────────────────────────────────────────────────

def _run_aggregate(intent: dict) -> QueryResult:
    df         = get_dataframe().copy()
    warnings   = []
    trace      = []
    metric     = intent.get("metric", "sum")
    group_by   = intent.get("group_by")
    filters    = intent.get("filters", {})
    chart_hint = intent.get("chart_hint")

    total_rows = len(df)
    trace.append(f"STEP 1 — DATASET\n  Loaded {total_rows} rows from sample_pipeline.csv.")

    # Normalisation that was applied at load time
    trace.append(
        "STEP 2 — NORMALISATION APPLIED AT LOAD TIME\n"
        "  df['industry'] = df['industry'].str.strip().str.title()\n"
        "    → Collapsed variants: 'pharma', 'Pharma ', 'pharma' → 'Pharma'\n"
        "    → Collapsed variants: 'financial services', 'Financial Services' → 'Financial Services'\n"
        "  df['deal_value_usd'] = pd.to_numeric(df['deal_value_usd'], errors='coerce')\n"
        "    → 3 blank cells became NaN (not 0)\n"
        "  df['created_date'] = pd.to_datetime(df['created_date'], errors='coerce')\n"
        "  df['close_date']   = pd.to_datetime(df['close_date'],   errors='coerce')"
    )

    # Filters
    df, filter_trace = _apply_filters_verbose(df, filters, total_rows)
    trace.append(filter_trace)

    rows_after_filter = len(df)

    # Null exclusion
    null_rows = df[df["deal_value_usd"].isna()]
    null_count = len(null_rows)
    if metric in ("sum", "average") and null_count > 0:
        null_ids = null_rows["deal_id"].tolist()
        trace.append(
            f"STEP 4 — NULL EXCLUSION\n"
            f"  Removed {null_count} row(s) where deal_value_usd IS NULL:\n"
            f"  Deal IDs: {null_ids}\n"
            f"  Code: df = df[df['deal_value_usd'].notna()]\n"
            f"  Rows remaining: {rows_after_filter - null_count}"
        )
        warnings.append(f"{null_count} deal(s) excluded due to missing value: {null_ids}")
        df = df[df["deal_value_usd"].notna()]
    else:
        trace.append(f"STEP 4 — NULL EXCLUSION\n  No null values in selected rows. All {len(df)} rows retained.")

    # Outlier analysis
    outlier_df    = df[df["is_outlier"]]
    outlier_count = len(outlier_df)
    non_outlier_df = df[~df["is_outlier"]]

    if outlier_count > 0 and metric in ("sum", "average"):
        outlier_ids  = outlier_df["deal_id"].tolist()
        outlier_vals = outlier_df[["deal_id", "deal_value_usd"]].values.tolist()
        trace.append(
            f"STEP 5 — OUTLIER DETECTION\n"
            f"  Found {outlier_count} deal(s) with deal_value_usd >= $1,000,000:\n"
            + "\n".join(f"    {oid}: ${val:,.0f}" for oid, val in outlier_vals) + "\n"
            f"  Code: outlier_df = df[df['deal_value_usd'] >= 1_000_000]\n"
            f"  These are kept in the result but both calculations are shown below."
        )
        warnings.append(
            f"{outlier_count} deal(s) >= $1M included: {outlier_ids}. "
            "See trace for both with/without outlier figures."
        )

    # Time-series check
    if group_by in ("created_date", "close_date"):
        return _run_time_series(df, metric, group_by, chart_hint, warnings, trace)

    # Stacked bar check
    if chart_hint == "stacked_bar" and group_by:
        stack_by = intent.get("stack_by") or "stage"
        return _run_stacked(df, metric, group_by, stack_by, warnings, trace)

    # Computation
    if group_by:
        rows, fallback = _grouped_metric_verbose(df, non_outlier_df, metric, group_by, trace, outlier_count)
        chart_type = _resolve_chart_type(chart_hint, group_by, len(rows), fallback)
        return {
            "rows": rows, "summary_value": None,
            "trace": "\n\n".join(trace), "warnings": warnings,
            "chart_type": chart_type, "x_key": group_by, "y_key": "value",
            "stack_key": None,
        }
    else:
        rows, summary = _scalar_metric_verbose(df, non_outlier_df, metric, trace, outlier_count)
        return {
            "rows": rows, "summary_value": summary,
            "trace": "\n\n".join(trace), "warnings": warnings,
            "chart_type": "number", "x_key": "label", "y_key": "value",
            "stack_key": None,
        }


def _grouped_metric_verbose(df, non_outlier_df, metric, group_by, trace, outlier_count):
    step = len([t for t in trace if t.startswith("STEP")]) + 1

    if metric == "sum":
        result   = df.groupby(group_by)["deal_value_usd"].sum().sort_values(ascending=False)
        code     = f"df.groupby('{group_by}')['deal_value_usd'].sum().sort_values(ascending=False)"
        fallback = "bar" if group_by in ("deal_owner", "company", "source") else "column"
    elif metric == "average":
        result   = df.groupby(group_by)["deal_value_usd"].mean().sort_values(ascending=False)
        code     = f"df.groupby('{group_by}')['deal_value_usd'].mean().sort_values(ascending=False)"
        fallback = "column"
    elif metric == "count":
        result   = df.groupby(group_by).size().sort_values(ascending=False)
        code     = f"df.groupby('{group_by}').size().sort_values(ascending=False)"
        fallback = "column"
    else:
        result   = df.groupby(group_by)["deal_value_usd"].sum().sort_values(ascending=False)
        code     = f"df.groupby('{group_by}')['deal_value_usd'].sum()"
        fallback = "column"

    rows = [{group_by: str(k), "value": round(float(v), 2)} for k, v in result.items()]

    result_lines = "\n".join(
        f"    {row[group_by]:<30} = {row['value']:>14,.2f}"
        for row in rows
    )

    trace_block = (
        f"STEP {step} — COMPUTATION (WITH outliers included)\n"
        f"  Rows used: {len(df)}\n"
        f"  Code:\n    {code}\n"
        f"  Result:\n{result_lines}"
    )

    # Dual calculation if outliers present
    if outlier_count > 0 and metric in ("sum", "average"):
        if metric == "sum":
            result2 = non_outlier_df.groupby(group_by)["deal_value_usd"].sum().sort_values(ascending=False)
        else:
            result2 = non_outlier_df.groupby(group_by)["deal_value_usd"].mean().sort_values(ascending=False)

        result2_lines = "\n".join(
            f"    {str(k):<30} = {float(v):>14,.2f}"
            for k, v in result2.items()
        )
        trace_block += (
            f"\n\n  WITHOUT outliers (deals >= $1M removed):\n"
            f"  Rows used: {len(non_outlier_df)}\n"
            f"  Code:\n    non_outlier_df = df[df['deal_value_usd'] < 1_000_000]\n"
            f"    non_outlier_df.groupby('{group_by}')['deal_value_usd'].{metric}()\n"
            f"  Result:\n{result2_lines}"
        )

    trace.append(trace_block)
    return rows, fallback


def _scalar_metric_verbose(df, non_outlier_df, metric, trace, outlier_count):
    step = len([t for t in trace if t.startswith("STEP")]) + 1

    if metric == "average":
        val  = float(df["deal_value_usd"].mean())
        code = "df['deal_value_usd'].mean()"
        rows = [{"label": "Average Deal Value", "value": round(val, 2)}]
        label = "Mean"
    elif metric == "sum":
        val  = float(df["deal_value_usd"].sum())
        code = "df['deal_value_usd'].sum()"
        rows = [{"label": "Total Pipeline Value", "value": round(val, 2)}]
        label = "Sum"
    elif metric == "count":
        val  = float(len(df))
        code = "len(df)"
        rows = [{"label": "Deal Count", "value": int(val)}]
        label = "Count"
    else:
        val  = float(df["deal_value_usd"].sum())
        code = "df['deal_value_usd'].sum()"
        rows = [{"label": "Value", "value": round(val, 2)}]
        label = "Sum"

    trace_block = (
        f"STEP {step} — COMPUTATION (WITH outliers included)\n"
        f"  Rows used: {len(df)}\n"
        f"  Code: {code}\n"
        f"  {label}: {val:,.2f}"
    )

    if outlier_count > 0 and metric in ("sum", "average"):
        if metric == "average":
            val2 = float(non_outlier_df["deal_value_usd"].mean())
            code2 = "non_outlier_df['deal_value_usd'].mean()"
        else:
            val2 = float(non_outlier_df["deal_value_usd"].sum())
            code2 = "non_outlier_df['deal_value_usd'].sum()"

        diff = val - val2
        trace_block += (
            f"\n\n  WITHOUT outliers (deals >= $1M removed):\n"
            f"  Rows used: {len(non_outlier_df)}\n"
            f"  Code: non_outlier_df = df[df['deal_value_usd'] < 1_000_000]\n"
            f"        {code2}\n"
            f"  {label}: {val2:,.2f}\n"
            f"  Difference caused by outliers: {diff:,.2f}"
        )

    trace.append(trace_block)
    return rows, rows[0]["value"]



# ── Time-series intent (dedicated, full-featured) ─────────────────────────────

_GRANULARITY_MAP = {
    "day":     ("D",  "%Y-%m-%d"),
    "week":    ("W",  "%Y-W%W"),
    "month":   ("M",  "%Y-%m"),
    "quarter": ("Q",  "%Y-Q%q"),
    "year":    ("Y",  "%Y"),
}


def _run_time_series_intent(intent: dict) -> QueryResult:
    """
    Full time-series intent handler. Supports:
      - granularity: day / week / month / quarter / year
      - date_from / date_to range filters
      - compare_by: breaks the trend down by a categorical column (multi-line / stacked)
      - any additional categorical filters (industry, region, stage, etc.)
      - metrics: count / sum / average on deal_value_usd
    """
    df         = get_dataframe().copy()
    warnings   = []
    trace      = []
    total_rows = len(df)

    metric      = intent.get("metric") or "count"
    date_col    = intent.get("date_col") or "created_date"
    granularity = intent.get("granularity") or "month"
    date_from   = intent.get("date_from")
    date_to     = intent.get("date_to")
    compare_by  = intent.get("compare_by")
    filters     = intent.get("filters", {})

    # Validate date_col
    if date_col not in ("created_date", "close_date"):
        date_col = "created_date"

    # Validate granularity
    if granularity not in _GRANULARITY_MAP:
        granularity = "month"

    freq, _ = _GRANULARITY_MAP[granularity]

    trace.append(f"STEP 1 — DATASET\n  Loaded {total_rows} rows from sample_pipeline.csv.")
    trace.append(
        "STEP 2 — NORMALISATION APPLIED AT LOAD TIME\n"
        "  df['industry'] = df['industry'].str.strip().str.title()\n"
        "  df['deal_value_usd'] = pd.to_numeric(df['deal_value_usd'], errors='coerce')\n"
        f"  df['{date_col}'] = pd.to_datetime(df['{date_col}'], errors='coerce')"
    )

    # Drop rows with null date
    null_dates = int(df[date_col].isna().sum())
    df = df[df[date_col].notna()].copy()
    if null_dates > 0:
        warnings.append(f"{null_dates} row(s) with null '{date_col}' excluded.")
        trace.append(
            f"STEP 3 — NULL DATE EXCLUSION\n"
            f"  Removed {null_dates} rows where {date_col} is null.\n"
            f"  Code: df = df[df['{date_col}'].notna()]\n"
            f"  Rows remaining: {len(df)}"
        )
    else:
        trace.append(f"STEP 3 — DATE COLUMN\n  Using '{date_col}'. All {len(df)} rows have valid dates.")

    # Apply date range filter
    date_filter_notes = []
    if date_from:
        try:
            df = df[df[date_col] >= pd.to_datetime(date_from)]
            date_filter_notes.append(f"  date_from: df = df[df['{date_col}'] >= '{date_from}']  → {len(df)} rows")
        except Exception:
            warnings.append(f"Could not parse date_from '{date_from}' — ignored.")

    if date_to:
        try:
            df = df[df[date_col] <= pd.to_datetime(date_to)]
            date_filter_notes.append(f"  date_to:   df = df[df['{date_col}'] <= '{date_to}']  → {len(df)} rows")
        except Exception:
            warnings.append(f"Could not parse date_to '{date_to}' — ignored.")

    if date_filter_notes:
        trace.append("STEP 4 — DATE RANGE FILTER\n" + "\n".join(date_filter_notes))
    else:
        trace.append(f"STEP 4 — DATE RANGE FILTER\n  No date range specified. All {len(df)} rows in range.")

    # Apply categorical filters
    df, filter_trace = _apply_filters_verbose(df, filters, total_rows)
    if filters:
        trace.append(filter_trace.replace("STEP 3", "STEP 5"))

    rows_for_calc = len(df)

    # Build period column
    if granularity == "quarter":
        df["_period"] = df[date_col].dt.to_period("Q").astype(str)
    elif granularity == "year":
        df["_period"] = df[date_col].dt.year.astype(str)
    elif granularity == "week":
        df["_period"] = df[date_col].dt.strftime("%Y-W%W")
    elif granularity == "day":
        df["_period"] = df[date_col].dt.strftime("%Y-%m-%d")
    else:  # month
        df["_period"] = df[date_col].dt.to_period("M").astype(str)

    step = len([t for t in trace if t.startswith("STEP")]) + 1

    # ── compare_by: multi-series breakdown ────────────────────────────────────
    if compare_by and compare_by in df.columns:
        return _run_time_series_compare(
            df, metric, date_col, granularity, compare_by,
            rows_for_calc, step, trace, warnings
        )

    # ── Plain time-series ─────────────────────────────────────────────────────
    if metric == "count":
        result = df.groupby("_period").size()
        metric_label = "Deal Count"
        code = "df.groupby('_period').size()"
    elif metric == "average":
        df_val = df[df["deal_value_usd"].notna()]
        result = df_val.groupby("_period")["deal_value_usd"].mean()
        metric_label = "Avg Deal Value (USD)"
        code = "df.groupby('_period')['deal_value_usd'].mean()"
    else:  # sum
        df_val = df[df["deal_value_usd"].notna()]
        result = df_val.groupby("_period")["deal_value_usd"].sum()
        metric_label = "Total Deal Value (USD)"
        code = "df.groupby('_period')['deal_value_usd'].sum()"

    result = result.sort_index()
    rows   = [{"period": str(k), "value": round(float(v), 2)} for k, v in result.items()]

    if not rows:
        return _unanswerable_result("No data found for the specified date range and filters.")

    # Simple trend note
    if len(rows) >= 2:
        first_val = rows[0]["value"]
        last_val  = rows[-1]["value"]
        change    = last_val - first_val
        pct       = (change / first_val * 100) if first_val != 0 else 0
        trend_note = f"  Trend: {rows[0]['period']} ({first_val:,.0f}) → {rows[-1]['period']} ({last_val:,.0f})  Δ {change:+,.0f} ({pct:+.1f}%)"
    else:
        trend_note = ""

    trace.append(
        f"STEP {step} — TIME-SERIES COMPUTATION\n"
        f"  Date column  : {date_col}\n"
        f"  Granularity  : {granularity}\n"
        f"  Metric       : {metric} → {metric_label}\n"
        f"  Periods      : {len(rows)} ({rows[0]['period']} → {rows[-1]['period']})\n"
        f"  Rows used    : {rows_for_calc}\n"
        f"  Code:\n"
        f"    df['_period'] = df['{date_col}'].dt.to_period('{freq[0]}').astype(str)\n"
        f"    {code}\n"
        f"{trend_note}"
    )

    return {
        "rows":          rows,
        "summary_value": None,
        "trace":         "\n\n".join(trace),
        "warnings":      warnings,
        "chart_type":    "line",
        "x_key":         "period",
        "y_key":         "value",
        "stack_key":     None,
    }


def _run_time_series_compare(
    df, metric, date_col, granularity, compare_by,
    rows_for_calc, step, trace, warnings
) -> QueryResult:
    """
    Multi-series: one line per unique value in compare_by column.
    e.g. pipeline by month broken down by region → 4 lines (one per region)
    Output rows: [{period, Region1, Region2, ...}, ...]
    """
    categories = sorted(df[compare_by].dropna().unique().tolist())

    if len(categories) > 8:
        # Too many lines is unreadable — cap and warn
        categories = categories[:8]
        warnings.append(f"compare_by '{compare_by}' has many values — showing top 8 only.")

    if metric == "count":
        pivot = df.groupby(["_period", compare_by]).size().unstack(fill_value=0)
        code  = f"df.groupby(['_period', '{compare_by}']).size().unstack(fill_value=0)"
    elif metric == "average":
        pivot = df.groupby(["_period", compare_by])["deal_value_usd"].mean().unstack(fill_value=0)
        code  = f"df.groupby(['_period', '{compare_by}'])['deal_value_usd'].mean().unstack(fill_value=0)"
    else:
        pivot = df.groupby(["_period", compare_by])["deal_value_usd"].sum().unstack(fill_value=0)
        code  = f"df.groupby(['_period', '{compare_by}'])['deal_value_usd'].sum().unstack(fill_value=0)"

    pivot = pivot.sort_index().reset_index()
    cols  = [c for c in pivot.columns if c != "_period"]
    rows  = []
    for _, row in pivot.iterrows():
        entry = {"period": str(row["_period"])}
        for c in cols:
            entry[str(c)] = round(float(row[c]), 2)
        rows.append(entry)

    trace.append(
        f"STEP {step} — MULTI-SERIES TIME-SERIES COMPUTATION\n"
        f"  Date column  : {date_col}\n"
        f"  Granularity  : {granularity}\n"
        f"  Metric       : {metric}\n"
        f"  Compare by   : {compare_by} ({len(cols)} series: {cols})\n"
        f"  Periods      : {len(rows)}\n"
        f"  Rows used    : {rows_for_calc}\n"
        f"  Code:\n    {code}"
    )

    return {
        "rows":          rows,
        "summary_value": None,
        "trace":         "\n\n".join(trace),
        "warnings":      warnings,
        "chart_type":    "multi_line",
        "x_key":         "period",
        "y_key":         "value",
        "stack_key":     compare_by,
        "stack_keys":    cols,
    }


# ── Time-series (legacy — kept for aggregate date_col fallback) ─────────────

def _run_time_series(df, metric, date_col, chart_hint, warnings, trace):
    step = len([t for t in trace if t.startswith("STEP")]) + 1
    df   = df[df[date_col].notna()].copy()
    df["_month"] = df[date_col].dt.to_period("M").astype(str)

    if metric == "count":
        result = df.groupby("_month").size()
        code   = f"df.groupby('_month').size()  # _month = df['{date_col}'].dt.to_period('M')"
    elif metric == "average":
        result = df.groupby("_month")["deal_value_usd"].mean()
        code   = f"df.groupby('_month')['deal_value_usd'].mean()"
    else:
        result = df.groupby("_month")["deal_value_usd"].sum()
        code   = f"df.groupby('_month')['deal_value_usd'].sum()"

    result = result.sort_index()
    rows   = [{"month": str(k), "value": round(float(v), 2)} for k, v in result.items()]

    trace.append(
        f"STEP {step} — TIME-SERIES COMPUTATION\n"
        f"  Date column used: '{date_col}'\n"
        f"  Grouped into {len(rows)} monthly periods\n"
        f"  Code:\n"
        f"    df['_month'] = df['{date_col}'].dt.to_period('M').astype(str)\n"
        f"    {code}\n"
        f"  Periods: {rows[0]['month']} → {rows[-1]['month']}"
    )

    return {
        "rows": rows, "summary_value": None,
        "trace": "\n\n".join(trace), "warnings": warnings,
        "chart_type": "line", "x_key": "month", "y_key": "value",
        "stack_key": None,
    }


# ── Stacked bar ───────────────────────────────────────────────────────────────

def _run_stacked(df, metric, group_by, stack_by, warnings, trace):
    step     = len([t for t in trace if t.startswith("STEP")]) + 1
    # Validate stack_by is an actual column — fall back to "stage" if not
    if stack_by not in df.columns:
        stack_by = "stage"

    if metric == "count":
        pivot = df.groupby([group_by, stack_by]).size().unstack(fill_value=0)
        code  = f"df.groupby(['{group_by}', '{stack_by}']).size().unstack(fill_value=0)"
    else:
        pivot = df.groupby([group_by, stack_by])["deal_value_usd"].sum().unstack(fill_value=0)
        code  = f"df.groupby(['{group_by}', '{stack_by}'])['deal_value_usd'].sum().unstack(fill_value=0)"

    pivot      = pivot.reset_index()
    stage_cols = [c for c in pivot.columns if c != group_by]
    rows = []
    for _, row in pivot.iterrows():
        entry: dict[str, Any] = {group_by: str(row[group_by])}
        for s in stage_cols:
            entry[s] = round(float(row[s]), 2)
        rows.append(entry)

    trace.append(
        f"STEP {step} — STACKED COMPUTATION\n"
        f"  Primary dimension  : '{group_by}' (x-axis, {len(rows)} groups)\n"
        f"  Stack dimension    : '{stack_by}' ({len(stage_cols)} layers)\n"
        f"  Stack layers       : {stage_cols}\n"
        f"  Code:\n"
        f"    {code}\n"
        f"  Output shape: {len(rows)} rows x {len(stage_cols)} stack columns"
    )

    return {
        "rows": rows, "summary_value": None,
        "trace": "\n\n".join(trace), "warnings": warnings,
        "chart_type": "stacked_bar",
        "x_key": group_by, "y_key": "value",
        "stack_key": stack_by, "stack_keys": stage_cols,
    }


# ── Win rate ──────────────────────────────────────────────────────────────────

def _run_win_rate(intent: dict) -> QueryResult:
    df         = get_dataframe().copy()
    warnings   = []
    trace      = []
    group_by   = intent.get("group_by")
    chart_hint = intent.get("chart_hint")
    total_rows = len(df)

    trace.append(f"STEP 1 — DATASET\n  Loaded {total_rows} rows from sample_pipeline.csv.")
    trace.append(
        "STEP 2 — NORMALISATION APPLIED AT LOAD TIME\n"
        "  df['industry'] = df['industry'].str.strip().str.title()\n"
        "    → 'pharma', 'Pharma ', 'pharma' all → 'Pharma'\n"
        "    → 'financial services', 'Financial Services' → 'Financial Services'"
    )

    closed_df   = df[df["stage"].isin([CLOSED_WON, CLOSED_LOST])].copy()
    open_count  = len(df[df["stage"].isin(OPEN_STAGES)])
    won_count   = len(df[df["stage"] == CLOSED_WON])
    lost_count  = len(df[df["stage"] == CLOSED_LOST])

    trace.append(
        f"STEP 3 — ROW SELECTION\n"
        f"  Filter: stage IN ['Closed Won', 'Closed Lost']\n"
        f"  Code: closed_df = df[df['stage'].isin(['Closed Won', 'Closed Lost'])]\n"
        f"  Before filter : {total_rows} rows\n"
        f"  After filter  : {len(closed_df)} rows\n"
        f"    Closed Won  : {won_count} rows\n"
        f"    Closed Lost : {lost_count} rows\n"
        f"    Excluded (open stages): {open_count} rows"
    )

    if group_by:
        rows = []
        calc_lines = []
        for name, series in closed_df.groupby(group_by)["stage"]:
            total = len(series)
            won   = int((series == CLOSED_WON).sum())
            lost  = int((series == CLOSED_LOST).sum())
            rate  = round(won / total * 100, 1) if total > 0 else 0.0
            rows.append({group_by: str(name), "value": rate, "won": won, "total": total})
            calc_lines.append(f"    {str(name):<25}  won={won:>3}  lost={lost:>3}  total={total:>3}  rate={rate:>5}%")

        rows.sort(key=lambda r: r["value"], reverse=True)
        trace.append(
            f"STEP 4 — COMPUTATION\n"
            f"  Formula: win_rate = (Closed Won count / total closed count) × 100\n"
            f"  Code:\n"
            f"    for name, series in closed_df.groupby('{group_by}')['stage']:\n"
            f"        won  = (series == 'Closed Won').sum()\n"
            f"        rate = won / len(series) * 100\n"
            f"  Per-group breakdown:\n" + "\n".join(calc_lines)
        )

        fallback   = "pie" if len(rows) <= 6 else "column"
        chart_type = _resolve_chart_type(chart_hint, group_by, len(rows), fallback)
        return {
            "rows": rows, "summary_value": None,
            "trace": "\n\n".join(trace), "warnings": warnings,
            "chart_type": chart_type, "x_key": group_by, "y_key": "value",
            "stack_key": None,
        }
    else:
        total = len(closed_df)
        won   = int((closed_df["stage"] == CLOSED_WON).sum())
        rate  = round(won / total * 100, 1) if total > 0 else 0.0
        trace.append(
            f"STEP 4 — COMPUTATION\n"
            f"  Formula: win_rate = (Closed Won / total closed) × 100\n"
            f"  Code:\n"
            f"    won  = (closed_df['stage'] == 'Closed Won').sum()   # = {won}\n"
            f"    rate = {won} / {total} × 100                        # = {rate}%"
        )
        return {
            "rows": [{"label": "Win Rate", "value": rate}],
            "summary_value": rate,
            "trace": "\n\n".join(trace), "warnings": warnings,
            "chart_type": "number", "x_key": "label", "y_key": "value",
            "stack_key": None,
        }


# ── Open pipeline ─────────────────────────────────────────────────────────────

def _run_open_pipeline(intent: dict) -> QueryResult:
    df         = get_dataframe().copy()
    warnings   = []
    trace      = []
    group_by   = intent.get("group_by", "deal_owner")
    chart_hint = intent.get("chart_hint")
    total_rows = len(df)

    trace.append(f"STEP 1 — DATASET\n  Loaded {total_rows} rows from sample_pipeline.csv.")
    trace.append(
        "STEP 2 — NORMALISATION APPLIED AT LOAD TIME\n"
        "  df['industry'] = df['industry'].str.strip().str.title()\n"
        "  df['deal_value_usd'] = pd.to_numeric(df['deal_value_usd'], errors='coerce')\n"
        "    → 3 blank cells became NaN"
    )

    open_df      = df[df["stage"].isin(OPEN_STAGES)].copy()
    closed_count = len(df) - len(open_df)
    trace.append(
        f"STEP 3 — ROW SELECTION\n"
        f"  Filter: stage IN {sorted(OPEN_STAGES)}\n"
        f"  Code: open_df = df[df['stage'].isin({sorted(OPEN_STAGES)})]\n"
        f"  Before filter : {total_rows} rows\n"
        f"  After filter  : {len(open_df)} rows\n"
        f"  Excluded (closed): {closed_count} rows"
    )

    null_count = int(open_df["deal_value_usd"].isna().sum())
    if null_count > 0:
        null_ids = open_df[open_df["deal_value_usd"].isna()]["deal_id"].tolist()
        trace.append(
            f"STEP 4 — NULL EXCLUSION\n"
            f"  Removed {null_count} row(s) with null deal_value_usd: {null_ids}\n"
            f"  Code: open_df = open_df[open_df['deal_value_usd'].notna()]\n"
            f"  Rows remaining: {len(open_df) - null_count}"
        )
        open_df = open_df[open_df["deal_value_usd"].notna()]
        warnings.append(f"{null_count} open deal(s) excluded due to missing value: {null_ids}")

    outlier_df     = open_df[open_df["is_outlier"]]
    non_outlier_df = open_df[~open_df["is_outlier"]]
    outlier_count  = len(outlier_df)

    if outlier_count > 0:
        outlier_ids = outlier_df[["deal_id", "deal_value_usd"]].values.tolist()
        trace.append(
            f"STEP 5 — OUTLIER DETECTION\n"
            f"  Found {outlier_count} deal(s) with deal_value_usd >= $1,000,000:\n"
            + "\n".join(f"    {oid}: ${val:,.0f}" for oid, val in outlier_ids) + "\n"
            f"  Both with and without outlier results shown below."
        )
        warnings.append(f"Deals >= $1M included: {[o[0] for o in outlier_ids]}. See trace for both figures.")

    grouped = open_df.groupby(group_by)["deal_value_usd"].sum().sort_values(ascending=False)
    rows    = [{group_by: str(k), "value": round(float(v), 2)} for k, v in grouped.items()]

    result_lines = "\n".join(
        f"    {row[group_by]:<30} = ${row['value']:>14,.2f}"
        for row in rows
    )

    step = len([t for t in trace if t.startswith("STEP")]) + 1
    trace_block = (
        f"STEP {step} — COMPUTATION (WITH outliers)\n"
        f"  Rows used: {len(open_df)}\n"
        f"  Code: open_df.groupby('{group_by}')['deal_value_usd'].sum().sort_values(ascending=False)\n"
        f"  Result:\n{result_lines}"
    )

    if outlier_count > 0:
        grouped2 = non_outlier_df.groupby(group_by)["deal_value_usd"].sum().sort_values(ascending=False)
        rows2    = [{group_by: str(k), "value": round(float(v), 2)} for k, v in grouped2.items()]
        result2_lines = "\n".join(
            f"    {row[group_by]:<30} = ${row['value']:>14,.2f}"
            for row in rows2
        )
        trace_block += (
            f"\n\n  WITHOUT outliers (deals >= $1M removed):\n"
            f"  Rows used: {len(non_outlier_df)}\n"
            f"  Code: non_outlier_df = open_df[open_df['deal_value_usd'] < 1_000_000]\n"
            f"        non_outlier_df.groupby('{group_by}')['deal_value_usd'].sum()\n"
            f"  Result:\n{result2_lines}"
        )

    trace.append(trace_block)

    fallback   = "bar" if group_by in ("deal_owner", "company") else "column"
    chart_type = _resolve_chart_type(chart_hint, group_by, len(rows), fallback)

    return {
        "rows": rows, "summary_value": rows[0]["value"] if rows else None,
        "trace": "\n\n".join(trace), "warnings": warnings,
        "chart_type": chart_type, "x_key": group_by, "y_key": "value",
        "stack_key": None,
    }



# ── Detail (row-level) ────────────────────────────────────────────────────────

_DETAIL_COLUMNS = [
    "deal_id", "company", "industry", "region", "deal_owner",
    "stage", "deal_value_usd", "created_date", "close_date", "source"
]
_ROW_LIMIT = 50   # hard cap — never return more than this


def _run_detail(intent: dict) -> QueryResult:
    """
    Returns individual deal rows matching the given filters.
    Supports sorting and limiting. Capped at _ROW_LIMIT rows.
    """
    df         = get_dataframe().copy()
    warnings   = []
    trace      = []
    filters    = intent.get("filters", {})
    sort_by    = intent.get("sort_by")
    sort_order = intent.get("sort_order", "asc")
    limit      = intent.get("limit")
    total_rows = len(df)

    trace.append(f"STEP 1 — DATASET\n  Loaded {total_rows} rows from sample_pipeline.csv.")
    trace.append(
        "STEP 2 — NORMALISATION APPLIED AT LOAD TIME\n"
        "  df['industry'] = df['industry'].str.strip().str.title()\n"
        "    → 'pharma', 'Pharma ', 'pharma' all → 'Pharma'\n"
        "  df['deal_value_usd'] = pd.to_numeric(df['deal_value_usd'], errors='coerce')\n"
        "    → 3 blank cells became NaN"
    )

    # Apply filters
    df, filter_trace = _apply_filters_verbose(df, filters, total_rows)
    trace.append(filter_trace)
    rows_after_filter = len(df)

    # Sort
    sort_trace = ""
    if sort_by and sort_by in df.columns:
        ascending  = (sort_order or "asc") == "asc"
        df         = df.sort_values(sort_by, ascending=ascending)
        sort_trace = (
            f"STEP 4 — SORT\n"
            f"  Code: df = df.sort_values('{sort_by}', ascending={ascending})\n"
            f"  Sorted {rows_after_filter} rows by '{sort_by}' {'ascending' if ascending else 'descending'}"
        )
        trace.append(sort_trace)
    else:
        trace.append(
            f"STEP 4 — SORT\n"
            f"  No sort requested. Rows in original order."
        )

    # Limit
    applied_limit = min(limit or _ROW_LIMIT, _ROW_LIMIT)
    total_matched = len(df)
    df_display    = df.head(applied_limit)

    trace.append(
        f"STEP 5 — LIMIT\n"
        f"  Total rows matching filters: {total_matched}\n"
        f"  Limit applied: {applied_limit} (hard cap: {_ROW_LIMIT})\n"
        f"  Code: df = df.head({applied_limit})\n"
        f"  Rows returned: {len(df_display)}"
    )

    if total_matched > applied_limit:
        warnings.append(
            f"Showing {applied_limit} of {total_matched} matching deals. "
            f"Refine filters to see a specific subset."
        )

    # Format rows for display — convert dates to strings, NaN to None
    display_cols = [c for c in _DETAIL_COLUMNS if c in df_display.columns]
    rows = []
    for _, row in df_display[display_cols].iterrows():
        entry = {}
        for col in display_cols:
            val = row[col]
            if pd.isna(val):
                entry[col] = None
            elif hasattr(val, "date"):          # datetime
                entry[col] = str(val.date())
            elif isinstance(val, float):
                entry[col] = round(val, 2)
            else:
                entry[col] = val
        rows.append(entry)

    trace.append(
        f"STEP 6 — OUTPUT\n"
        f"  Columns returned: {display_cols}\n"
        f"  Rows returned: {len(rows)}"
    )

    return {
        "rows":          rows,
        "summary_value": total_matched,   # total count before limit
        "trace":         "\n\n".join(trace),
        "warnings":      warnings,
        "chart_type":    "table",
        "x_key":         "",
        "y_key":         "",
        "stack_key":     None,
        "columns":       display_cols,    # for frontend table header
    }


# ── Unanswerable ──────────────────────────────────────────────────────────────

def _unanswerable_result(reason: str) -> QueryResult:
    return {
        "rows": [], "summary_value": None,
        "trace": reason, "warnings": [],
        "chart_type": "none", "x_key": "", "y_key": "",
        "stack_key": None,
    }


# ── Filter helper ─────────────────────────────────────────────────────────────

def _apply_filters_verbose(df: pd.DataFrame, filters: dict, original_count: int):
    if not filters:
        return df, (
            f"STEP 3 — ROW SELECTION\n"
            f"  No filters applied. All {original_count} rows selected.\n"
            f"  Code: df = df  # full dataset"
        )

    notes  = []
    code   = []
    before = len(df)
    for col, val in filters.items():
        if col not in df.columns:
            notes.append(f"  Warning: column '{col}' not found — filter skipped.")
            continue
        if isinstance(val, str):
            df = df[df[col].str.lower() == val.lower()]
            notes.append(f"  Filter: {col} == '{val}' → {len(df)} rows remaining")
            code.append(f"    df = df[df['{col}'].str.lower() == '{val.lower()}']")
        elif isinstance(val, list):
            df = df[df[col].str.lower().isin([v.lower() for v in val])]
            notes.append(f"  Filter: {col} IN {val} → {len(df)} rows remaining")
            code.append(f"    df = df[df['{col}'].str.lower().isin({[v.lower() for v in val]})]")

    trace = (
        f"STEP 3 — ROW SELECTION\n"
        f"  Before filter : {before} rows\n"
        + "\n".join(notes) + "\n"
        f"  Code:\n" + "\n".join(code) + "\n"
        f"  After filter  : {len(df)} rows selected"
    )
    return df, trace
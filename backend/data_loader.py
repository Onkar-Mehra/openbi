"""
data_loader.py
--------------
Loads sample_pipeline.csv once at startup, applies all normalisation,
and exposes helpers for querying.

Key addition — get_column_domain_knowledge():
  Scans every column. For columns with <= DOMAIN_MAX_UNIQUE (15) unique
  values, returns the full sorted list of values. This is injected into
  the LLM system prompt so the model knows exact valid filter values,
  not just column names.

  Columns with > 15 unique values (company, deal_id, deal_value_usd, dates)
  get a type/range summary instead — no point listing 200 company names.
"""

import os
from functools import lru_cache

import pandas as pd

_CSV_PATH = os.path.join(os.path.dirname(__file__), "sample_pipeline.csv")

OPEN_STAGES       = {"Discovery", "Qualified", "Proposal", "Negotiation"}
CLOSED_WON        = "Closed Won"
CLOSED_LOST       = "Closed Lost"
CLOSED_STAGES     = {CLOSED_WON, CLOSED_LOST}
OUTLIER_THRESHOLD = 1_000_000
DOMAIN_MAX_UNIQUE = 21   # columns with <= this many unique values get full value lists


# ── Load & normalise ──────────────────────────────────────────────────────────

@lru_cache(maxsize=1)
def get_dataframe() -> pd.DataFrame:
    df = pd.read_csv(_CSV_PATH)

    # 1. Column name hygiene
    df.columns = df.columns.str.strip().str.lower()

    # 2. Strip whitespace from all string columns
    for col in ["industry", "region", "stage", "deal_owner", "company", "source"]:
        df[col] = df[col].str.strip()

    # 3. Industry: normalise casing
    df["industry"] = df["industry"].str.title()

    # 4. Numeric coercion (blanks → NaN, not 0)
    df["deal_value_usd"] = pd.to_numeric(df["deal_value_usd"], errors="coerce")

    # 5. Dates
    df["created_date"] = pd.to_datetime(df["created_date"], errors="coerce")
    df["close_date"]   = pd.to_datetime(df["close_date"],   errors="coerce")

    # 6. Outlier flag
    df["is_outlier"] = df["deal_value_usd"] >= OUTLIER_THRESHOLD

    return df


# ── Column domain knowledge ───────────────────────────────────────────────────

@lru_cache(maxsize=1)
def get_column_domain_knowledge() -> dict:
    """
    For every column in the dataframe:
      - If unique values <= DOMAIN_MAX_UNIQUE  → return sorted list of values
      - If numeric                             → return min, max, mean, null count
      - If date                                → return min, max date
      - Otherwise (high-cardinality string)    → return sample + count

    Returns a dict keyed by column name.
    """
    df      = get_dataframe()
    domains = {}

    # Columns to skip (internal flags, not part of the real data)
    skip = {"is_outlier"}

    for col in df.columns:
        if col in skip:
            continue

        series      = df[col]
        dtype       = series.dtype
        null_count  = int(series.isna().sum())
        non_null    = series.dropna()
        unique_vals = non_null.unique()
        n_unique    = len(unique_vals)

        # ── Date columns ──────────────────────────────────────────────────────
        if pd.api.types.is_datetime64_any_dtype(dtype):
            domains[col] = {
                "type":       "date",
                "min":        str(non_null.min().date()) if len(non_null) else None,
                "max":        str(non_null.max().date()) if len(non_null) else None,
                "null_count": null_count,
                "note":       "Use for time-series queries (group by month/quarter/year)",
            }

        # ── Numeric columns ───────────────────────────────────────────────────
        elif pd.api.types.is_numeric_dtype(dtype):
            domains[col] = {
                "type":        "numeric",
                "min":         round(float(non_null.min()), 2) if len(non_null) else None,
                "max":         round(float(non_null.max()), 2) if len(non_null) else None,
                "mean":        round(float(non_null.mean()), 2) if len(non_null) else None,
                "median":      round(float(non_null.median()), 2) if len(non_null) else None,
                "null_count":  null_count,
                "outlier_count": int(df["is_outlier"].sum()),
                "outlier_threshold": OUTLIER_THRESHOLD,
            }

        # ── Low-cardinality categorical (the key case) ────────────────────────
        elif n_unique <= DOMAIN_MAX_UNIQUE:
            domains[col] = {
                "type":        "categorical",
                "unique_count": n_unique,
                "values":      sorted([str(v) for v in unique_vals]),
                "null_count":  null_count,
                "value_counts": {
                    str(k): int(v)
                    for k, v in non_null.value_counts().items()
                },
            }

        # ── High-cardinality string (company, deal_id, etc.) ─────────────────
        else:
            sample = sorted([str(v) for v in unique_vals])[:5]
            domains[col] = {
                "type":         "high_cardinality_string",
                "unique_count": n_unique,
                "sample_values": sample,
                "null_count":   null_count,
                "note":         f"{n_unique} unique values — too many to list. Use partial match or top-N queries.",
            }

    return domains


# ── Schema description for LLM system prompt ─────────────────────────────────

def get_schema_description() -> str:
    """
    Builds a rich schema string for the LLM.
    Categorical columns with <= 15 unique values include their full value list
    and per-value row counts so the model knows the data distribution.
    """
    df      = get_dataframe()
    domains = get_column_domain_knowledge()

    lines = [
        f"Dataset: B2B sales pipeline — {len(df)} deals total.",
        f"Columns with their data and valid values:",
        "",
    ]

    # Column order for readability
    col_order = ["deal_id", "company", "industry", "region", "deal_owner",
                 "stage", "deal_value_usd", "created_date", "close_date", "source"]

    for col in col_order:
        if col not in domains:
            continue
        info = domains[col]
        t    = info["type"]

        if t == "categorical":
            # Full value list + counts — this is the key grounding info
            val_count_str = ", ".join(
                f"'{v}' ({info['value_counts'].get(v, 0)} rows)"
                for v in info["values"]
            )
            lines.append(
                f"  {col:<18} [categorical, {info['unique_count']} values]\n"
                f"                     Values: {val_count_str}\n"
                f"                     Nulls: {info['null_count']}"
            )

        elif t == "numeric":
            lines.append(
                f"  {col:<18} [numeric]\n"
                f"                     Range: ${info['min']:,.0f} – ${info['max']:,.0f}  "
                f"Mean: ${info['mean']:,.0f}  Median: ${info['median']:,.0f}\n"
                f"                     Nulls: {info['null_count']}  "
                f"Outliers (>= $1M): {info['outlier_count']}"
            )

        elif t == "date":
            lines.append(
                f"  {col:<18} [date]\n"
                f"                     Range: {info['min']} → {info['max']}\n"
                f"                     Nulls: {info['null_count']}  {info['note']}"
            )

        elif t == "high_cardinality_string":
            lines.append(
                f"  {col:<18} [string, {info['unique_count']} unique values]\n"
                f"                     Sample: {info['sample_values']}\n"
                f"                     {info['note']}"
            )

    lines += [
        "",
        "Important constraints:",
        f"  - Open stages  : {sorted(OPEN_STAGES)}",
        f"  - Closed stages: {sorted(CLOSED_STAGES)}",
        "  - There is NO probability, forecast, satisfaction score, or NPS column.",
        "  - Filters must use EXACT values from the 'Values' lists above.",
    ]

    return "\n".join(lines)


# ── Data quality summary ──────────────────────────────────────────────────────

def get_data_quality_summary() -> dict:
    df = get_dataframe()
    return {
        "total_rows":      len(df),
        "null_value_rows": int(df["deal_value_usd"].isna().sum()),
        "outlier_rows":    int(df["is_outlier"].sum()),
        "outlier_threshold": OUTLIER_THRESHOLD,
        "domain_columns":  sum(
            1 for v in get_column_domain_knowledge().values()
            if v["type"] == "categorical"
        ),
    }
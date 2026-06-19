// components/TablePanel.tsx
// Renders row-level deal data for "detail" intent queries

import { useState } from 'react';
import type { Chart, ChartRow } from '../types';
import { formatCurrency } from '../utils/api';

interface Props { chart: Chart }

const CURRENCY_COLS  = new Set(["deal_value_usd"]);
const DATE_COLS      = new Set(["created_date", "close_date"]);
const PAGE_SIZE      = 10;

function formatCell(col: string, val: string | number | null): string {
  if (val === null || val === undefined) return "—";
  if (CURRENCY_COLS.has(col)) return typeof val === "number" ? formatCurrency(val) : String(val);
  if (DATE_COLS.has(col))     return String(val);
  return String(val);
}

function prettifyHeader(col: string): string {
  return col
    .replace(/_/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase())
    .replace("Usd", "USD")
    .replace("Id", "ID");
}

export default function TablePanel({ chart }: Props) {
  const [page, setPage] = useState(0);

  if (!chart.rows.length) return null;

  const columns   = chart.columns?.length ? chart.columns : Object.keys(chart.rows[0]);
  const totalPages = Math.ceil(chart.rows.length / PAGE_SIZE);
  const pageRows   = chart.rows.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);

  return (
    <div className="table-panel">
      <div className="table-meta">
        {chart.rows.length} record{chart.rows.length !== 1 ? "s" : ""} found
        {totalPages > 1 && ` · page ${page + 1} of ${totalPages}`}
      </div>

      <div className="table-scroll">
        <table className="data-table">
          <thead>
            <tr>
              {columns.map((col) => (
                <th key={col}>{prettifyHeader(col)}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {pageRows.map((row: ChartRow, i: number) => (
              <tr key={i} className={i % 2 === 0 ? "row-even" : "row-odd"}>
                {columns.map((col) => (
                  <td
                    key={col}
                    className={CURRENCY_COLS.has(col) ? "cell-number" : ""}
                  >
                    {formatCell(col, row[col] as string | number | null)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {totalPages > 1 && (
        <div className="table-pagination">
          <button
            className="page-btn"
            onClick={() => setPage((p) => Math.max(0, p - 1))}
            disabled={page === 0}
          >
            ← Prev
          </button>
          <span className="page-info">{page + 1} / {totalPages}</span>
          <button
            className="page-btn"
            onClick={() => setPage((p) => Math.min(totalPages - 1, p + 1))}
            disabled={page === totalPages - 1}
          >
            Next →
          </button>
        </div>
      )}
    </div>
  );
}
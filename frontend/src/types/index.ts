// types/index.ts

export interface ChartRow {
  [key: string]: string | number;
}

export interface Chart {
  type: 'bar' | 'column' | 'pie' | 'line' | 'multi_line' | 'stacked_bar' | 'number' | 'table' | 'none';
  rows: ChartRow[];
  x_key: string;
  y_key: string;
  title: string;
  stack_keys?: string[];   // populated for stacked_bar
  columns?: string[];      // populated for table (detail)
}

export interface QueryResponse {
  answer: string;
  chart: Chart;
  trace: string;
  warnings: string[];
  intent: {
    intent_type: string;
    metric: string | null;
    group_by: string | null;
    filters: Record<string, string>;
    chart_hint: string | null;
    sort_by: string | null;
    sort_order: string | null;
    limit: number | null;
    reason?: string;
    question: string;
  };
}

export interface QueryError {
  error: string;
}

export interface HistoryEntry {
  role: 'user' | 'assistant';
  content: string;
}

export interface Message {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  response?: QueryResponse;
  error?: string;
  loading?: boolean;
  timestamp: Date;
}
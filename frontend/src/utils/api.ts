// utils/api.ts
import axios from 'axios';
import type { HistoryEntry, QueryResponse } from '../types';

const client = axios.create({
  baseURL: '/api',
  timeout: 30_000,
  headers: { 'Content-Type': 'application/json' },
});

export async function sendQuery(
  question: string,
  history: HistoryEntry[]
): Promise<QueryResponse> {
  const { data } = await client.post<QueryResponse>('/query', {
    question,
    history,
  });
  return data;
}

export function formatCurrency(value: number): string {
  if (value >= 1_000_000) return `$${(value / 1_000_000).toFixed(1)}M`;
  if (value >= 1_000) return `$${(value / 1_000).toFixed(0)}K`;
  return `$${value.toFixed(0)}`;
}

export function formatValue(value: number, isPercent: boolean): string {
  if (isPercent) return `${value.toFixed(1)}%`;
  return formatCurrency(value);
}
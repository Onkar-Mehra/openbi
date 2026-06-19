// components/ChartPanel.tsx
import {
  BarChart, Bar,
  XAxis, YAxis, CartesianGrid, Tooltip, Legend, ReferenceLine,
  ResponsiveContainer, Cell,
  PieChart, Pie,
  LineChart, Line,
} from 'recharts';
import type { Chart, ChartRow } from '../types';
import TablePanel from './TablePanel';
import { formatCurrency } from '../utils/api';

interface Props { chart: Chart }

// Accessible colour palette — distinct even at small sizes
const COLORS = [
  '#6366f1', '#f59e0b', '#10b981', '#ef4444',
  '#8b5cf6', '#06b6d4', '#f97316', '#84cc16',
  '#ec4899', '#14b8a6',
];

const isPercentChart = (chart: Chart) =>
  chart.title.toLowerCase().includes('win rate') ||
  chart.title.toLowerCase().includes('rate');

function fmtTick(v: number, pct: boolean) {
  if (pct) return `${v}%`;
  if (v >= 1_000_000) return `$${(v / 1_000_000).toFixed(1)}M`;
  if (v >= 1_000)     return `$${(v / 1_000).toFixed(0)}K`;
  return `$${v}`;
}

// ── Shared tooltip ────────────────────────────────────────────────────────────
function ChartTooltip({
  active, payload, label, pct,
}: {
  active?: boolean;
  payload?: Array<{ name: string; value: number; color: string }>;
  label?: string;
  pct: boolean;
}) {
  if (!active || !payload?.length) return null;
  return (
    <div className="chart-tooltip">
      <p className="tooltip-label">{label}</p>
      {payload.map((p, i) => (
        <p key={i} className="tooltip-value" style={{ color: p.color }}>
          {p.name !== 'value' ? `${p.name}: ` : ''}
          {pct ? `${p.value.toFixed(1)}%` : formatCurrency(p.value)}
        </p>
      ))}
    </div>
  );
}

// ── Column chart (vertical bars) ──────────────────────────────────────────────
function ColumnChart({ chart }: Props) {
  const pct  = isPercentChart(chart);
  const rows = chart.rows.slice(0, 12);
  return (
    <ResponsiveContainer width="100%" height={280}>
      <BarChart data={rows} margin={{ top: 4, right: 16, left: 8, bottom: 64 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.06)" />
        <XAxis
          dataKey={chart.x_key}
          tick={{ fill: '#94a3b8', fontSize: 11 }}
          angle={-35} textAnchor="end" interval={0}
        />
        <YAxis
          tickFormatter={(v: number) => fmtTick(v, pct)}
          tick={{ fill: '#94a3b8', fontSize: 11 }} width={60}
        />
        <Tooltip content={<ChartTooltip pct={pct} />} />
        <Bar dataKey={chart.y_key} radius={[4, 4, 0, 0]}>
          {rows.map((_: ChartRow, i: number) => (
            <Cell key={i} fill={COLORS[i % COLORS.length]} />
          ))}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}

// ── Horizontal bar chart ──────────────────────────────────────────────────────
function HorizontalBarChart({ chart }: Props) {
  const pct  = isPercentChart(chart);
  const rows = [...chart.rows].slice(0, 10).reverse(); // reverse so top = top
  return (
    <ResponsiveContainer width="100%" height={Math.max(240, rows.length * 38)}>
      <BarChart data={rows} layout="vertical" margin={{ top: 4, right: 60, left: 8, bottom: 4 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.06)" horizontal={false} />
        <XAxis
          type="number"
          tickFormatter={(v: number) => fmtTick(v, pct)}
          tick={{ fill: '#94a3b8', fontSize: 11 }}
        />
        <YAxis
          type="category" dataKey={chart.x_key}
          tick={{ fill: '#94a3b8', fontSize: 11 }} width={110}
        />
        <Tooltip content={<ChartTooltip pct={pct} />} />
        <Bar dataKey={chart.y_key} radius={[0, 4, 4, 0]}>
          {rows.map((_: ChartRow, i: number) => (
            <Cell key={i} fill={COLORS[i % COLORS.length]} />
          ))}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}

// ── Pie chart ─────────────────────────────────────────────────────────────────
function PieChartPanel({ chart }: Props) {
  const pct = isPercentChart(chart);
  const rows = chart.rows.slice(0, 6);
  const RADIAN = Math.PI / 180;

  const renderLabel = ({
    cx, cy, midAngle, innerRadius, outerRadius, percent, name,
  }: {
    cx: number; cy: number; midAngle: number;
    innerRadius: number; outerRadius: number;
    percent: number; name: string;
  }) => {
    if (percent < 0.05) return null;
    const r  = innerRadius + (outerRadius - innerRadius) * 1.35;
    const x  = cx + r * Math.cos(-midAngle * RADIAN);
    const y  = cy + r * Math.sin(-midAngle * RADIAN);
    return (
      <text x={x} y={y} fill="#94a3b8" textAnchor={x > cx ? 'start' : 'end'}
        dominantBaseline="central" fontSize={11}>
        {name} ({(percent * 100).toFixed(1)}%)
      </text>
    );
  };

  return (
    <ResponsiveContainer width="100%" height={280}>
      <PieChart>
        <Pie
          data={rows} dataKey={chart.y_key} nameKey={chart.x_key}
          cx="50%" cy="50%" outerRadius={90}
          labelLine={false} label={renderLabel}
        >
          {rows.map((_: ChartRow, i: number) => (
            <Cell key={i} fill={COLORS[i % COLORS.length]} />
          ))}
        </Pie>
        <Tooltip
          formatter={(v: number) => pct ? `${v.toFixed(1)}%` : formatCurrency(v)}
          contentStyle={{ background: '#141720', border: '1px solid rgba(255,255,255,0.07)', borderRadius: 6 }}
          labelStyle={{ color: '#94a3b8', fontSize: 12 }}
          itemStyle={{ color: '#e2e8f0', fontSize: 13 }}
        />
        <Legend
          iconType="circle" iconSize={8}
          formatter={(v) => <span style={{ color: '#94a3b8', fontSize: 11 }}>{v}</span>}
        />
      </PieChart>
    </ResponsiveContainer>
  );
}

// ── Line chart ────────────────────────────────────────────────────────────────
function LineChartPanel({ chart }: Props) {
  const pct = isPercentChart(chart);
  return (
    <ResponsiveContainer width="100%" height={260}>
      <LineChart data={chart.rows} margin={{ top: 4, right: 24, left: 8, bottom: 48 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.06)" />
        <XAxis
          dataKey={chart.x_key}
          tick={{ fill: '#94a3b8', fontSize: 11 }}
          angle={-35} textAnchor="end" interval={Math.floor(chart.rows.length / 8)}
        />
        <YAxis
          tickFormatter={(v: number) => fmtTick(v, pct)}
          tick={{ fill: '#94a3b8', fontSize: 11 }} width={60}
        />
        <Tooltip content={<ChartTooltip pct={pct} />} />
        <Line
          type="monotone" dataKey={chart.y_key}
          stroke={COLORS[0]} strokeWidth={2.5}
          dot={{ fill: COLORS[0], r: 3 }} activeDot={{ r: 5 }}
        />
      </LineChart>
    </ResponsiveContainer>
  );
}

// ── Stacked bar chart ─────────────────────────────────────────────────────────
function StackedBarChart({ chart }: Props) {
  const stackKeys = chart.stack_keys ?? [];
  const rows = chart.rows.slice(0, 10);
  return (
    <ResponsiveContainer width="100%" height={300}>
      <BarChart data={rows} margin={{ top: 4, right: 16, left: 8, bottom: 64 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.06)" />
        <XAxis
          dataKey={chart.x_key}
          tick={{ fill: '#94a3b8', fontSize: 11 }}
          angle={-35} textAnchor="end" interval={0}
        />
        <YAxis
          tickFormatter={(v: number) => fmtTick(v, false)}
          tick={{ fill: '#94a3b8', fontSize: 11 }} width={60}
        />
        <Tooltip
          contentStyle={{ background: '#141720', border: '1px solid rgba(255,255,255,0.07)', borderRadius: 6 }}
          labelStyle={{ color: '#94a3b8', fontSize: 12 }}
          itemStyle={{ fontSize: 12 }}
          formatter={(v: number) => formatCurrency(v)}
        />
        <Legend
          iconType="square" iconSize={9}
          formatter={(v) => <span style={{ color: '#94a3b8', fontSize: 11 }}>{v}</span>}
        />
        {stackKeys.map((key, i) => (
          <Bar key={key} dataKey={key} stackId="a"
            fill={COLORS[i % COLORS.length]}
            radius={i === stackKeys.length - 1 ? [4, 4, 0, 0] : [0, 0, 0, 0]}
          />
        ))}
      </BarChart>
    </ResponsiveContainer>
  );
}

// ── Number display ────────────────────────────────────────────────────────────
function NumberPanel({ chart }: Props) {
  const pct   = isPercentChart(chart);
  const value = chart.rows[0]?.[chart.y_key] as number;
  return (
    <div className="number-panel">
      <p className="chart-title">{chart.title}</p>
      <p className="big-number">
        {pct ? `${value.toFixed(1)}%` : formatCurrency(value)}
      </p>
    </div>
  );
}


// ── Multi-line chart (time-series with compare_by) ───────────────────────────
function MultiLineChart({ chart }: Props) {
  const pct      = isPercentChart(chart);
  const seriesKeys = chart.stack_keys ?? [];

  return (
    <ResponsiveContainer width="100%" height={300}>
      <LineChart data={chart.rows} margin={{ top: 4, right: 24, left: 8, bottom: 60 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.06)" />
        <XAxis
          dataKey={chart.x_key}
          tick={{ fill: '#94a3b8', fontSize: 10 }}
          angle={-35} textAnchor="end"
          interval={Math.max(0, Math.floor(chart.rows.length / 8))}
        />
        <YAxis
          tickFormatter={(v: number) => fmtTick(v, pct)}
          tick={{ fill: '#94a3b8', fontSize: 11 }} width={60}
        />
        <Tooltip
          contentStyle={{ background: '#141720', border: '1px solid rgba(255,255,255,0.07)', borderRadius: 6 }}
          labelStyle={{ color: '#94a3b8', fontSize: 12 }}
          itemStyle={{ fontSize: 12 }}
          formatter={(v: number) => pct ? `${v.toFixed(1)}%` : formatCurrency(v)}
        />
        <Legend
          iconType="circle" iconSize={8}
          formatter={(v) => <span style={{ color: '#94a3b8', fontSize: 11 }}>{v}</span>}
        />
        {seriesKeys.map((key, i) => (
          <Line
            key={key}
            type="monotone"
            dataKey={key}
            stroke={COLORS[i % COLORS.length]}
            strokeWidth={2}
            dot={{ r: 2, fill: COLORS[i % COLORS.length] }}
            activeDot={{ r: 4 }}
          />
        ))}
      </LineChart>
    </ResponsiveContainer>
  );
}

// ── Router ────────────────────────────────────────────────────────────────────
export default function ChartPanel({ chart }: Props) {
  if (chart.type === 'none') return null;
  if (chart.type !== 'table' && chart.rows.length === 0) return null;

  return (
    <div className={`chart-panel ${chart.type === 'number' ? '' : 'chart-panel--graph'}`}>
      {chart.type !== 'number' && (
        <p className="chart-title">{chart.title}</p>
      )}
      {chart.type === 'column'      && <ColumnChart       chart={chart} />}
      {chart.type === 'bar'         && <HorizontalBarChart chart={chart} />}
      {chart.type === 'pie'         && <PieChartPanel      chart={chart} />}
      {chart.type === 'line'        && <LineChartPanel     chart={chart} />}
      {chart.type === 'stacked_bar' && <StackedBarChart    chart={chart} />}
      {chart.type === 'number'      && <NumberPanel        chart={chart} />}
      {chart.type === 'table'       && <TablePanel         chart={chart} />}
      {chart.type === 'multi_line'  && <MultiLineChart     chart={chart} />}
    </div>
  );
}
// components/TracePanel.tsx
import { useState } from 'react';

interface Props {
  trace: string;
  warnings: string[];
}

export default function TracePanel({ trace, warnings }: Props) {
  const [open, setOpen] = useState(false);

  if (!trace && warnings.length === 0) return null;

  return (
    <div className="trace-panel">
      {warnings.length > 0 && (
        <div className="warnings">
          {warnings.map((w, i) => (
            <div key={i} className="warning-item">
              <span className="warning-icon">⚠</span>
              <span>{w}</span>
            </div>
          ))}
        </div>
      )}
      <button
        className="trace-toggle"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
      >
        <span className="trace-icon">{open ? '▾' : '▸'}</span>
        <span>How this was calculated</span>
      </button>
      {open && (
        <pre className="trace-body">{trace}</pre>
      )}
    </div>
  );
}
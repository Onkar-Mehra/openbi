// components/MessageBubble.tsx
import type { Message } from '../types';
import ChartPanel from './ChartPanel';
import TracePanel from './TracePanel';

interface Props {
  message: Message;
}

const EXAMPLE_QUESTIONS = [
  'What\'s the total pipeline value by region?',
  'What\'s the win rate by industry?',
  'What\'s the average deal size for closed-won deals?',
  'Which deal owner has the largest open pipeline?',
];

interface ExamplePromptsProps {
  onSelect: (q: string) => void;
}

export function ExamplePrompts({ onSelect }: ExamplePromptsProps) {
  return (
    <div className="example-prompts">
      <p className="example-label">Try asking:</p>
      <div className="example-grid">
        {EXAMPLE_QUESTIONS.map((q) => (
          <button key={q} className="example-chip" onClick={() => onSelect(q)}>
            {q}
          </button>
        ))}
      </div>
    </div>
  );
}

export default function MessageBubble({ message }: Props) {
  if (message.role === 'user') {
    return (
      <div className="message user-message">
        <div className="bubble user-bubble">{message.content}</div>
      </div>
    );
  }

  // Assistant message
  if (message.loading) {
    return (
      <div className="message assistant-message">
        <div className="bubble assistant-bubble loading-bubble">
          <span className="dot" /><span className="dot" /><span className="dot" />
        </div>
      </div>
    );
  }

  if (message.error) {
    return (
      <div className="message assistant-message">
        <div className="bubble assistant-bubble error-bubble">
          <span className="error-icon">✕</span> {message.error}
        </div>
      </div>
    );
  }

  const r = message.response;
  if (!r) return null;

  return (
    <div className="message assistant-message">
      <div className="bubble assistant-bubble">
        <p className="answer-text">{r.answer}</p>
        {r.chart && r.chart.type !== 'none' && (
          <ChartPanel chart={r.chart} />
        )}
        <TracePanel trace={r.trace} warnings={r.warnings} />
      </div>
    </div>
  );
}
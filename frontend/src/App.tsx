// App.tsx
import { useEffect, useRef, useState } from 'react';
import type { HistoryEntry, Message } from './types';
import { sendQuery } from './utils/api';
import MessageBubble, { ExamplePrompts } from './components/MessageBubble';

let msgCounter = 0;
const uid = () => String(++msgCounter);

export default function App() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  const buildHistory = (): HistoryEntry[] =>
    messages
      .filter((m) => !m.loading && !m.error)
      .map((m) => ({
        role: m.role,
        content: m.role === 'assistant' && m.response
          ? m.response.answer
          : m.content,
      }));

  const handleSubmit = async (question: string) => {
    const q = question.trim();
    if (!q || loading) return;

    setInput('');
    setLoading(true);

    const userMsg: Message = {
      id: uid(),
      role: 'user',
      content: q,
      timestamp: new Date(),
    };
    const placeholderId = uid();
    const placeholder: Message = {
      id: placeholderId,
      role: 'assistant',
      content: '',
      loading: true,
      timestamp: new Date(),
    };

    setMessages((prev) => [...prev, userMsg, placeholder]);

    try {
      const history = buildHistory();
      const result = await sendQuery(q, history);

      setMessages((prev) =>
        prev.map((m) =>
          m.id === placeholderId
            ? {
                ...m,
                loading: false,
                content: result.answer,
                response: result,
              }
            : m
        )
      );
    } catch (err: unknown) {
      const errMsg =
        err instanceof Error ? err.message : 'Something went wrong. Please try again.';
      setMessages((prev) =>
        prev.map((m) =>
          m.id === placeholderId
            ? { ...m, loading: false, error: errMsg }
            : m
        )
      );
    } finally {
      setLoading(false);
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSubmit(input);
    }
  };

  const isEmpty = messages.length === 0;

  return (
    <div className="app">
      {/* ── Header ── */}
      <header className="header">
        <div className="header-inner">
          <div className="logo">
            <span className="logo-mark">◈</span>
            <span className="logo-text">OpenBI</span>
          </div>
          <span className="header-sub">Pipeline Analytics</span>
        </div>
      </header>

      {/* ── Messages ── */}
      <main className="messages-area">
        {isEmpty ? (
          <div className="empty-state">
            <div className="empty-icon">◈</div>
            <h1 className="empty-title">Ask your pipeline anything</h1>
            <p className="empty-sub">
              Grounded answers from real data — no guessing, no hallucinating.
            </p>
            <ExamplePrompts onSelect={handleSubmit} />
          </div>
        ) : (
          <div className="messages-list">
            {messages.map((m) => (
              <MessageBubble key={m.id} message={m} />
            ))}
            <div ref={bottomRef} />
          </div>
        )}
      </main>

      {/* ── Input ── */}
      <footer className="input-area">
        <div className="input-inner">
          <textarea
            className="input-box"
            placeholder="Ask a question about your pipeline…"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            rows={1}
            disabled={loading}
          />
          <button
            className={`send-btn ${loading ? 'send-btn--loading' : ''}`}
            onClick={() => handleSubmit(input)}
            disabled={loading || !input.trim()}
            aria-label="Send"
          >
            {loading ? (
              <span className="spinner" />
            ) : (
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2">
                <line x1="22" y1="2" x2="11" y2="13" />
                <polygon points="22 2 15 22 11 13 2 9 22 2" />
              </svg>
            )}
          </button>
        </div>
        <p className="input-hint">Enter to send · Shift+Enter for new line</p>
      </footer>
    </div>
  );
}
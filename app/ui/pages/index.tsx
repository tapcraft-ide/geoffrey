import { FormEvent, useEffect, useRef, useState } from 'react';

interface EventBody {
  text?: string;
  steps?: { id: string; title: string; rationale: string }[];
  cmd?: string;
  intent?: { action: string };
  textContent?: string;
  stderr?: string;
}

interface AGEvent {
  id: string;
  kind: 'text' | 'plan' | 'cmd' | 'diff' | 'log' | 'error' | 'approval';
  sender: 'agent' | 'user';
  body: EventBody & { text?: string };
}

export default function Home() {
  const [runId, setRunId] = useState<string | null>(null);
  const chatRef = useRef<HTMLDivElement>(null);
  const eventsRef = useRef<EventSource | null>(null);
  const [messages, setMessages] = useState<JSX.Element[]>([]);

  useEffect(() => {
    if (!runId) {
      return;
    }
    eventsRef.current?.close();
    const source = new EventSource(`/api/stream?run_id=${runId}`);
    source.onmessage = (event) => {
      try {
        const payload: AGEvent = JSON.parse(event.data);
        renderEvent(payload);
      } catch (err) {
        console.error('event parse', err);
      }
    };
    eventsRef.current = source;
    return () => {
      source.close();
    };
  }, [runId]);

  const appendMessage = (element: JSX.Element) => {
    setMessages((prev) => [...prev, element]);
    requestAnimationFrame(() => {
      const node = chatRef.current;
      if (node) {
        node.scrollTop = node.scrollHeight;
      }
    });
  };

  const renderEvent = (evt: AGEvent) => {
    if (evt.kind === 'text') {
      appendMessage(
        <div key={evt.id} className={`bubble ${evt.sender}`}>
          {evt.body.text}
        </div>
      );
    } else if (evt.kind === 'plan') {
      appendMessage(
        <div key={evt.id} className="bubble agent">
          <h3>Plan</h3>
          <ol>
            {evt.body.steps?.map((step) => (
              <li key={step.id}>
                <strong>{step.title}</strong>
                <p>{step.rationale}</p>
              </li>
            ))}
          </ol>
        </div>
      );
    } else if (evt.kind === 'cmd') {
      appendMessage(
        <div key={evt.id} className="bubble agent cmd">
          $ {evt.body.cmd}
        </div>
      );
    } else if (evt.kind === 'log' || evt.kind === 'diff') {
      appendMessage(
        <div key={evt.id} className="bubble agent">
          <pre>{evt.body.text}</pre>
        </div>
      );
    } else if (evt.kind === 'error') {
      appendMessage(
        <div key={evt.id} className="bubble agent error">
          {evt.body.stderr}
        </div>
      );
    } else if (evt.kind === 'approval') {
      appendMessage(
        <div key={evt.id} className="bubble agent">
          Approval required for action {evt.body.intent?.action}
        </div>
      );
    }
  };

  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const text = form.get('text');
    if (typeof text !== 'string' || !text.trim()) {
      return;
    }
    appendMessage(
      <div key={`user-${Date.now()}`} className="bubble user">
        {text}
      </div>
    );
    const resp = await fetch('/api/chat', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: 'Bearer ' + (localStorage.getItem('api_token') || ''),
      },
      body: JSON.stringify({ text, scope: { namespaces: ['default'] } }),
    });
    if (resp.ok) {
      const data = await resp.json();
      setRunId(data.run_id);
      event.currentTarget.reset();
    }
  };

  return (
    <div className="app">
      <header>
        <h1>Kubernetes Agent</h1>
        <p>Secure chat for Kubernetes operations</p>
      </header>
      <div className="chat" ref={chatRef}>
        {messages}
      </div>
      <form className="composer" onSubmit={onSubmit}>
        <textarea name="text" placeholder="Describe your goal" rows={3} />
        <button type="submit">Send</button>
      </form>
      <style jsx>{`
        .app {
          max-width: 960px;
          margin: 0 auto;
          padding: 2rem;
          display: flex;
          flex-direction: column;
          min-height: 100vh;
        }
        header {
          margin-bottom: 1rem;
        }
        .chat {
          flex: 1;
          overflow-y: auto;
          display: flex;
          flex-direction: column;
          gap: 1rem;
        }
        .bubble {
          border-radius: 1rem;
          padding: 1rem 1.5rem;
          background: #1e293b;
          box-shadow: 0 10px 30px rgba(15, 23, 42, 0.45);
        }
        .bubble.agent {
          background: #172554;
        }
        .bubble.user {
          align-self: flex-end;
          background: #0e7490;
        }
        .bubble.cmd {
          font-family: ui-monospace, SFMono-Regular, SFMono-Regular, Menlo, Monaco, Consolas, 'Liberation Mono', 'Courier New',
            monospace;
        }
        .bubble.error {
          border: 1px solid #ef4444;
          color: #fca5a5;
        }
        .composer {
          display: grid;
          grid-template-columns: 1fr auto;
          gap: 1rem;
          margin-top: 1.5rem;
        }
        textarea {
          background: #0f172a;
          border: 1px solid #1e293b;
          color: inherit;
          border-radius: 0.75rem;
          padding: 0.75rem;
          resize: vertical;
        }
        button {
          background: #38bdf8;
          color: #0f172a;
          border: none;
          padding: 0 2rem;
          border-radius: 0.75rem;
          font-weight: 600;
          display: flex;
          align-items: center;
          justify-content: center;
        }
      `}</style>
    </div>
  );
}

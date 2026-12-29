import { useEffect, useRef, useState } from "react";

export interface Message { from: "you" | "ai"; text: string }

const IDEAS = ["Remove plot 5", "Make plot 3 a park", "Use 30x50 plots", "Make roads 12 m", "Hide houses", "Undo"];

export default function Chat({ messages, waiting, onSend, onClose }: {
  messages: Message[]; waiting: boolean; onSend: (text: string) => void; onClose: () => void;
}) {
  const [text, setText] = useState("");
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { end.current?.scrollIntoView({ block: "nearest" }); }, [messages, waiting]);
  const send = (value: string) => { if (value.trim() && !waiting) { onSend(value.trim()); setText(""); } };

  return (
    <aside className="chat">
      <header><b>Design assistant</b><button onClick={onClose} title="Close">×</button></header>
      <div className="log">
        <p className="ai">Tell me what to change, or click a plot on the land.</p>
        {messages.map((m, i) => <p key={i} className={m.from}>{m.text}</p>)}
        {waiting && <p className="ai wait">Working… free wording can take 15 seconds or more.</p>}
        <div ref={end} />
      </div>
      <div className="ideas">{IDEAS.map((i) => <button key={i} onClick={() => send(i)}>{i}</button>)}</div>
      <form onSubmit={(e) => { e.preventDefault(); send(text); }}>
        <input value={text} onChange={(e) => setText(e.target.value)} placeholder="e.g. make plot 8 a club house" />
        <button className="button primary" disabled={waiting}>Send</button>
      </form>
    </aside>
  );
}

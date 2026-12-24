import { Hourglass, Send, Undo2 } from "lucide-react";
import { useContext, useEffect, useState } from "react";
import { Progress, useRead } from "./progress.jsx";
import { Prose } from "./code.jsx";
import { Atlas } from "./context.js";
import { IconButton } from "./hover.jsx";
import { AgentIcon } from "./icons.jsx";
import { ago, api } from "./util.js";

const STATES = { waiting: "Waiting for the worker", done: "The worker looked again", merged: "" };

/** One note, who wrote it, what became of it, and a way to take it back. */
function Sent({ note, id, onUndo }) {
  const state = STATES[note.state] ?? note.state;
  return (
    <li className={note.undone ? "undone" : ""}>
      <p>{note.body ? <Prose from={id}>{note.body}</Prose> : "Sent back without a note"}</p>
      <footer>
        {note.author ? <AgentIcon name={note.author} size={12} /> : null}
        <span>
          {note.author || "You"}, {ago(note.ts)}
          {note.undone ? ". Taken back" : state && `. ${state}`}
        </span>
        {!note.undone && <IconButton icon={Undo2} label="Take this back" hint="Take this back. The explanation from before returns" className="small" onClick={() => onUndo(note.id)} />}
      </footer>
    </li>
  );
}

/**
 * Sends a node back to the worker that explains things, with a note of what you know about it. Every
 * note stays here with its author, so a wrong one can be found and taken back.
 */
export function SendBack({ id, unknown }) {
  const { project, live, registry, panel, following, refresh } = useContext(Atlas);
  const [iteration, reload] = useState(0);
  const [open, setOpen] = useState(!!panel?.compose);
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const query = "/api/context?" + new URLSearchParams({ project, node: id });
  const state = JSON.stringify(live.context[id]);
  const { value, error:loadError, retry } = useRead(query, [state,live.notes,iteration]);
  const notes = value || [];
  useEffect(() => {
    if (panel?.compose) setOpen(true);
  }, [panel]);
  if (!following) return null;
  const again = async () => {
    reload(n=>n+1);
    refresh();
  };
  const send = async (e) => {
    e.preventDefault();
    const response = await fetch("/api/context", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ project, node: id, note: text }),
    });
    if (!response.ok) return setError((await response.json().catch(() => ({}))).error || "The note could not be sent");
    setError("");
    setText("");
    setOpen(false);
    await again();
  };
  const waiting = notes.some((n) => n.state === "waiting" && !n.undone);
  return (
    <section className="sendback">
      {!value && <Progress error={loadError} retry={retry}>Reading notes…</Progress>}
      {(notes.length > 0 || open) && <h3>Notes for the worker</h3>}
      {notes.length > 0 && (
        <ul>
          {notes.map((n) => (
            <Sent key={n.id} note={n} id={id} onUndo={(row) => api(`/api/context/${row}/undo`, {}).then(again)} />
          ))}
        </ul>
      )}
      {waiting && registry.calls < registry.cap && <Progress since={notes.find(n=>n.state==="waiting").ts*1000}>Waiting for the local model…</Progress>}
      {notes.some(n => !n.undone && !Object.hasOwn(STATES,n.state)) && !waiting &&
        <button className="link" onClick={() => api("/api/context",{project,node:id,note:""}).then(again)}>Retry analysis</button>}
      {waiting && registry.calls >= registry.cap && (
        <small>
          <Hourglass size={12} /> The local model has reached its limit for today, so this waits until it can answer again.
        </small>
      )}
      {open ? (
        <form onSubmit={send}>
          <textarea
            autoFocus
            aria-label="What do you know about this?"
            placeholder="What do you know about this? Such as: this was made by that other tool"
            maxLength={500}
            rows={3}
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && (e.ctrlKey || e.metaKey) && send(e)}
          />
          <div className="choices">
            <button type="submit" className="next">
              <Send size={15} /> {text.trim() ? "Send back with this note" : "Send back without a note"}
            </button>
            <button type="button" className="next" onClick={() => setOpen(false)}>Cancel</button>
          </div>
          {error && <p className="hot" role="alert">{error}.</p>}
        </form>
      ) : (
        <button type="button" className="next" onClick={() => setOpen(true)}>
          <Send size={15} /> {unknown ? "Send back with a note" : "Not right? Send it back with a note"}
        </button>
      )}
    </section>
  );
}

/** Give a service that nobody recognized a name of your own. */
export function Rename({ id, name, given, guess }) {
  const { project, refresh, registry } = useContext(Atlas);
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const custom = registry.settings.names?.[id];
  const save = async (value) => {
    await api("/api/services/rename", { project, node: id, name: value });
    setOpen(false);
    refresh(true);
  };
  if (!open)
    return (
      <div className="choices">
        <button type="button" className="next" onClick={() => { setText(custom || guess || (given ? name : "")); setOpen(true); }}>Rename</button>
        {guess && !custom && <button type="button" className="next" onClick={() => save(guess)}>Call it “{guess}”</button>}
        {custom && <button type="button" className="next" onClick={() => save("")}>Use its own name</button>}
      </div>
    );
  return (
    <form className="inline" onSubmit={(e) => { e.preventDefault(); save(text); }}>
      <input autoFocus aria-label="A name for this service" maxLength={40} value={text} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); setOpen(false); } }} />
      <button type="submit" className="next">Save</button>
    </form>
  );
}

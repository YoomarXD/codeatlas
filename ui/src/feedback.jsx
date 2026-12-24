import { useContext, useState } from "react";
import { Atlas } from "./context.js";
import { hide } from "./hover.jsx";
import { api } from "./util.js";

const scopes = {
  finding: "Only this finding",
  project: "This rule in this project",
  private: "This rule in small or private projects",
};

export function Disagree({ id, kind, node, children = "Disagree" }) {
  const { act, muted, on } = useContext(Atlas);
  const key = id ?? kind + "|" + node;
  if (!on("feedback") || muted.has(key)) return null;
  return (
    <button
      type="button"
      className="link disagree"
      onClick={(e) => {
        e.stopPropagation();
        hide();
        act.disagree({ id: key, kind, node });
      }}
    >
      {children}
    </button>
  );
}

export function Feedback({ finding }) {
  const { act, project, refresh } = useContext(Atlas);
  const [error, fail] = useState("");
  const [saving, save] = useState(false);
  async function submit(e) {
    e.preventDefault();
    const values = Object.fromEntries(new FormData(e.currentTarget));
    save(true);
    try {
      await api("/api/findings?" + new URLSearchParams({ project }), { id: finding.id, ...values });
      await refresh();
      act.disagree(null);
    } catch (e) {
      fail(e.message);
      save(false);
    }
  }
  return (
    <div className="veil" onMouseDown={(e) => e.target === e.currentTarget && act.disagree(null)}>
      <form role="dialog" aria-modal="true" aria-label="Disagree" className="feedback" onSubmit={submit}>
        <h3>{finding.kind}</h3>
        <small>{finding.node || project}</small>
        <label>
          <input type="radio" name="reason" value="wrong" required /> Wrong · learn from similar cases
        </label>
        <label>
          <input type="radio" name="reason" value="irrelevant" required /> Right, but doesn’t matter here
        </label>
        <select name="scope" aria-label="Mute scope">
          {Object.entries(scopes).map(([key, label]) => (
            <option key={key} value={key}>
              {label}
            </option>
          ))}
        </select>
        <small>Small means up to 100 functions. A project without a Git remote is treated as private.</small>
        <textarea name="note" maxLength={500} placeholder="Optional note" aria-label="Optional note" />
        {error && <p role="alert">{error}</p>}
        <div className="choices">
          <button type="submit" disabled={saving} className="next">
            {saving ? "Saving…" : "Mute"}
          </button>
          <button type="button" className="next" onClick={() => act.disagree(null)}>
            Cancel
          </button>
        </div>
      </form>
    </div>
  );
}

export function Muted() {
  const { live, project, refresh } = useContext(Atlas);
  const [error, fail] = useState("");
  async function undo(id) {
    try {
      await api("/api/findings?" + new URLSearchParams({ project }), { undo: id });
      await refresh();
    } catch (e) {
      fail(e.message);
    }
  }
  return (
    <details className="muted">
      <summary>
        {live.muted.length} muted · {live.rules.length} rules
      </summary>
      {error && <p role="alert">{error}</p>}
      {live.rules.map((rule) => (
        <div key={rule.id}>
          <strong>{rule.kind}</strong> · {rule.reason === "wrong" ? "Wrong" : "Doesn’t matter"}
          <small>
            {scopes[rule.scope]} · {rule.node || rule.project}
          </small>
          {rule.note && <p>{rule.note}</p>}
          {live.muted
            .filter((f) => f.feedback === rule.id)
            .map((f) => (
              <small key={f.id}>{f.node || f.message}</small>
            ))}
          <button className="link" onClick={() => undo(rule.id)}>
            Unmute{rule.scope !== "finding" ? " rule" : ""}
          </button>
        </div>
      ))}
    </details>
  );
}

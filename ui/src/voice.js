import { useEffect, useRef } from "react";

const windowId = Math.random().toString(36).slice(2);

/** Wait for spoken commands. The request stays open, so each arrives at once and idling costs nothing. */
export function useVoice(on, project, run) {
  const latest = useRef(run);
  latest.current = run;
  const after = useRef(null);
  useEffect(() => {
    if (!on) return;
    const stop = new AbortController();
    const rest = (ms) => new Promise((done) => setTimeout(done, ms));
    (async () => {
      while (!stop.signal.aborted) {
        try {
          const query = new URLSearchParams({ window: windowId, project });
          if (after.current != null) query.set("after", after.current);
          const response = await fetch("/api/voice/next?" + query, { signal: stop.signal });
          if (!response.ok) throw Error(response.status);
          const answer = await response.json();
          // One for another project switches to it. That view then picks up the same command.
          const other = answer.commands.find((c) => c.project && c.project !== project);
          if (other) {
            pending = other.action === "project" ? null : other;
            return latest.current(other);
          }
          after.current = answer.after;
          for (const command of answer.commands) latest.current(command);
        } catch {
          if (!stop.signal.aborted) await rest(5000);
        }
      }
    })();
    return () => stop.abort();
  }, [on, project]);
  useEffect(() => {
    if (!pending || pending.project !== project) return;
    const command = pending;
    pending = null;
    latest.current(command);
  }, [project]);
}

// Outlives the view of one project.
let pending = null;

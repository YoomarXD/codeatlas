import { api } from "./util.js";
import { useEffect, useState } from "react";

export function Progress({ children, error, retry, since }) {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    setSlow(false);
    const timer = setTimeout(() => setSlow(true), Math.max(0, 8000 - (since ? Date.now() - since : 0)));
    return () => clearTimeout(timer);
  }, [since, error, children]);
  return (
    <span className="progress" role={error ? "alert" : "status"}>
      {!error && <i aria-hidden="true" />}
      {error || children}
      {slow && !error && " · Taking longer than usual"}
      {error && retry && (
        <button
          type="button"
          className="link"
          onClick={(e) => {
            e.stopPropagation();
            retry();
          }}
        >
          Retry
        </button>
      )}
    </span>
  );
}

/** Ignore superseded requests. Keep a retry bound to this particular piece of content. */
export function useRead(path, revision = "") {
  const [attempt, setAttempt] = useState(0);
  const [state, set] = useState({});
  const key = JSON.stringify([path, revision, attempt]);
  useEffect(() => {
    if (!path) return;
    let current = true;
    api(path).then(
      (value) => current && set({ key, value }),
      (error) => current && set({ key, error: error.message }),
    );
    return () => {
      current = false;
    };
  }, [key]);
  const retry = () => setAttempt((n) => n + 1);
  return state.key === key ? { ...state, retry } : { retry };
}

export const ms = (v) =>
  v == null ? "—" : (v < 0.01 && v > 0 ? "<0.01" : Number(v.toFixed(2))) + " ms";
export const stamp = (t) =>
  new Date(t * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
export function ago(t) {
  const s = Date.now() / 1000 - t;
  if (s < 90) return "just now";
  if (s < 5400) return Math.round(s / 60) + " min ago";
  if (s < 129600) return Math.round(s / 3600) + " h ago";
  return Math.round(s / 86400) + " days ago";
}
/** Age in a form short enough for a node. */
export function age(t) {
  const s = Math.max(0, Date.now() / 1000 - t);
  if (s < 60) return "now";
  if (s < 3600) return Math.floor(s / 60) + "m";
  if (s < 86400) return Math.floor(s / 3600) + "h";
  return Math.floor(s / 86400) + "d";
}
export function hourName(key) {
  const start = new Date(key * 1000);
  const clock = (t) => new Date(t * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  const days = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(start).setHours(0, 0, 0, 0)) / 864e5);
  const day = ["Today", "Yesterday"][days] || start.toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" });
  return `${day} ${clock(key)}–${clock(key + 3600)}`;
}
export function until(t) {
  const s = t - Date.now() / 1000;
  return s < 5400
    ? Math.max(1, Math.round(s / 60)) + " min"
    : s < 172800
      ? Math.round(s / 3600) + " h"
      : Math.round(s / 86400) + " days";
}
export const plural = (n, word) =>
  n.toLocaleString() + " " + word + (n === 1 ? "" : word.endsWith("x") ? "es" : "s");

export async function api(path, body) {
  const response = await fetch(
    path,
    body === undefined
      ? undefined
      : {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        },
  );
  if (!response.ok) {
    const detail = await response.json().catch(() => null);
    throw Error(detail?.error || (
      response.status === 404 ? "Waiting for the first scan…" : `Request failed (${response.status})`
    ));
  }
  return response.status === 204 ? null : response.json();
}

export function authorship(by) {
  if (!by) return null;
  const when = ago(by.ts);
  if (!by.agent) return `Changed ${when}, but not by a known agent`;
  if (by.file) return `${by.agent} last edited this file, ${when}`;
  return by.sure ? `${by.agent} changed this, ${when}` : `Probably ${by.agent}, ${when}`;
}

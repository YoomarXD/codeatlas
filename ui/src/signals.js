// What arrows and glows say. Each visual property has exactly one job.
import { ms } from "./util.js";

/** How slow a call is, from calm to warm, as a share of the slow limit. */
export const PACE = [
  [0.1, "fast", "Blue: fast"],
  [0.4, "steady", "Yellow: getting slower"],
  [1, "slow", "Orange: close to the limit"],
  [Infinity, "over", "Red: over the limit"],
];
export const PACES = ["unknown", ...PACE.map((p) => p[1])];
export function pace(p95, limit) {
  if (p95 == null) return ["unknown", "Gray: no timing yet"];
  const [, name, text] = PACE.find(([share]) => p95 <= limit * share);
  return [name, `${text}, p95 ${ms(p95)} against ${ms(limit)}`];
}

/** Thickness means calls and nothing else. */
export const thickness = (calls) => (calls ? Math.min(9, 1.6 + Math.log2(calls + 1) * 0.75) : 1.2);
export const LINES = {
  code: "Solid: committed code",
  seen: "Dotted: only seen running. The parser cannot find this call in the code",
  draft: "Dashed: code that is not committed yet",
};
export const dashes = (line, width) =>
  ({
    seen: { strokeDasharray: `0.1 ${width * 1.6 + 3}`, strokeLinecap: "round" },
    draft: { strokeDasharray: `${width * 1.5 + 6} ${width + 4}` },
  })[line];

/** The functions most likely to hide a mess: often rewritten, or called from many places. */
export function hotSpots(nodes, edges, most = 3) {
  const callers = new Map();
  for (const [a, b] of edges) if (a !== b) callers.set(b, (callers.get(b) || 0) + 1);
  const spots = [];
  for (const n of nodes) {
    const used = callers.get(n.id) || 0;
    const rewritten = n.churn >= 3 ? Math.min(1, n.churn / 10) : 0;
    const central = used >= 5 ? Math.min(1, used / 25) : 0;
    const heat = 1 - (1 - rewritten) * (1 - central);
    if (heat) spots.push({ id: n.id, heat, churn: n.churn, callers: used });
  }
  // Only the hottest few glow. If everything did, nothing would stand out.

  return new Map(spots.sort((a, b) => b.heat - a.heat || b.churn - a.churn || b.callers - a.callers || a.id.localeCompare(b.id)).slice(0, most).map((s) => [s.id, s]));
}

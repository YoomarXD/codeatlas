export { KEYS, MODES, SIGNS } from "./modes.js";
import { HEAT, SIGNS, WORK } from "./modes.js";
import { agentColor } from "./icons.jsx";
import { ms, plural } from "./util.js";

const PLAIN = "#1c222d";

export const KIND_COLORS = { added: "#3ddc97", changed: "#b58cff", removed: "#ff6b66" };
const KIND_FILLS = {
  added: ["#1c4c40", "Green: added in this step"],
  changed: [SIGNS.changes, "Purple: changed in this step"],
  removed: ["#5a3136", "Red: removed in this step"],
};

/** The fill of a node and the sentence that explains it, so no legend is needed. */
export function paint(fns, mode, live, slow, lit, shade = true) {
  const count = (test) => fns.filter(test).length;
  const some = (n) => (fns.length === 1 ? "" : ` (${n} of ${fns.length})`);
  if (mode === "step") {
    const kinds = fns.map((f) => lit.get(f.id)?.kind);
    const kind = ["removed", "added", "changed"].find((k) => kinds.includes(k));
    if (!kind) return [PLAIN, "Gray: not touched in this step"];
    const [fill, why] = KIND_FILLS[kind];
    return [fill, why + some(kinds.filter((k) => k === kind).length)];
  }
  if (mode === "coverage") {
    const known = count((f) => f.covered != null);
    if (!known) return [PLAIN, "Gray: no coverage report for this code"];
    const bare = count((f) => f.covered === false);
    return bare
      ? ["#7f2a78", "Pink: not touched by any test" + some(bare)]
      : [SIGNS.coverage, "Green: tests touch this code"];
  }
  if (mode === "churn") {
    const most = fns.reduce((m, f) => Math.max(m, f.churn), 0);
    const step = most >= 8 ? 4 : most >= 4 ? 3 : most >= 2 ? 2 : most;
    return [
      [PLAIN, ...WORK][step],
      most
        ? `Amber, brighter when reworked more often: ${fns.length > 1 ? "up to " : ""}${plural(most, "change")} in 7 days`
        : "Unshaded: no changes in 7 days",
    ];
  }
  if (mode === "changes") {
    const by = (s) => count((f) => f.status === s);
    if (by("removed")) return ["#5a3136", "Red: removed since the snapshot before" + some(by("removed"))];
    if (by("added")) return ["#1c4c40", "Green: added since the snapshot before" + some(by("added"))];
    if (by("changed")) return [SIGNS.changes, "Purple: changed since the snapshot before" + some(by("changed"))];
    return [PLAIN, "Gray: same as the snapshot before"];
  }
  if (mode === "uncalled") {
    const n = count((f) => f.uncalled && !f.test);
    const share = Math.round(100*n/Math.max(1,fns.length));
    return [n ? `color-mix(in srgb, ${SIGNS.uncalled} ${shade ? share : 100}%, ${PLAIN})` : PLAIN,
      `${n} of ${fns.length} uncalled (${share}%). Callbacks can look unused.`];
  }
  if (mode === "agents") {
    const [top] = share(fns);
    return top
      ? [
          `color-mix(in srgb, ${agentColor(top[0])} 34%, #141820)`,
          `Tinted for ${top[0]}` +
            (fns.length > 1 ? `, who last changed ${top[1]} of ${fns.length}` : ", who changed it last"),
        ]
      : [PLAIN, "Gray: no known agent changed this"];
  }
  const timed = fns.filter(f => !f.quietSlow).map((f) => live.nodes[f.id]).filter(Boolean);
  if (!timed.length) return [PLAIN, "Gray: not seen running in the last 5 minutes"];
  const p95 = Math.max(...timed.map((t) => t.p95));
  const step = p95 > slow ? 3 : p95 > slow * 0.4 ? 2 : p95 > slow * 0.1 ? 1 : 0;
  const how = ["Dark red: running, and fast", "Red: running, getting slower", "Red: running, close to the limit", "Bright red: running, and slow"][step];
  return [HEAT[step], `${how}, p95 ${ms(p95)} against ${slow} ms`];
}

/** Agents by how many of these functions they changed last. */
export function share(fns) {
  const tally = new Map();
  for (const f of fns) if (f.by?.agent) tally.set(f.by.agent, (tally.get(f.by.agent) || 0) + 1);
  return [...tally].sort((a, b) => b[1] - a[1]);
}

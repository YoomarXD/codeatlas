// Turns the list of snapshots into hours, and works out what changed in each.

const hourOf = (ts) => new Date(ts * 1000).setMinutes(0, 0, 0) / 1000;
const pair = (e) => e.join("\n");

/** Add up several steps. A function added and then edited still counts as added. */
export function combine(steps) {
  const nodes = new Map();
  const added = new Set();
  const removed = new Set();
  for (const step of steps) {
    for (const [id, kind, agent, sure] of step.nodes) {
      const before = nodes.get(id)?.kind;
      nodes.set(id, {
        kind:
          kind === "changed" && before === "added"
            ? "added"
            : kind === "added" && before === "removed"
              ? "changed"
              : kind,
        agent,
        sure,
        ts: step.ts,
      });
    }
    for (const key of step.added.map(pair)) if (!removed.delete(key)) added.add(key);
    for (const key of step.removed.map(pair)) if (!added.delete(key)) removed.add(key);
  }
  const agents = new Map();
  for (const { agent } of nodes.values()) agents.set(agent, (agents.get(agent) || 0) + 1);
  return { nodes, added, removed, agents: [...agents].sort((a, b) => b[1] - a[1]) };
}

/** Group steps by clock hour, oldest first. Hours without a snapshot are left out. */
export function byHour(steps) {
  const hours = new Map();
  for (const step of steps) {
    const key = hourOf(step.ts);
    if (!hours.has(key)) hours.set(key, []);
    hours.get(key).push(step);
  }
  return [...hours].map(([key, list]) => ({ key, steps: list, ...combine(list) }));
}

// One word for what an arrow does: what the parser or an add-on knows, or else the small model's note.

const NOT_VERBS = new Set(["this", "its", "is", "has", "was", "does", "always", "as", "us", "plus", "thus", "process", "class", "access"]);

/** The verb a note begins with. "Reads the inventory and..." gives "reads". */
export function verb(note) {
  const word = note?.explanation?.trim().match(/^[A-Za-z]+(?=[\s,])/)?.[0].toLowerCase();
  return word && word.length < 13 && word.endsWith("s") && !NOT_VERBS.has(word) ? word : "";
}

const SHORT = {
  "connects to": "connects", "talks to": "talks", "refers to": "refers", "depends on": "needs", "rebuilt from": "rebuilds",
  "shares the network of": "shares network",
};

export function wordOf(pair, nodes) {
  if (pair.what && pair.what !== "calls") return SHORT[pair.what] || (pair.what.startsWith("shares ") ? "shares" : pair.what);
  const to = nodes.get(pair.b);
  return to?.word || verb(to?.note) || "calls";
}

/** The word for a whole arrow. A bundle that does two things about equally names both. */
export function linkWord(link, nodes) {
  const tally = new Map();
  for (const pair of link.pairs.values()) {
    const word = wordOf(pair, nodes);
    tally.set(word, (tally.get(word) || 0) + (pair.seen?.count || 1));
  }
  const [first, second] = [...tally].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  if (!second || first[1] >= 2 * second[1]) return first[0];
  return first[0].length + second[0].length < 18 ? `${first[0]}, ${second[0]}` : first[0];
}

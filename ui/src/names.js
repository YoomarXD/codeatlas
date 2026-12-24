// Finds names of code inside ordinary text, so every mention can link to its place on the map.

const CODE = /[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*/g;
const TEXT = /(?:\.{0,2}\/)?[\w$@][\w$@-]*(?:(?:::|[./:#])[\w$@][\w$@-]*)*(?:\(\))?/g;

/** Look up functions, classes, files, modules and folders by every way people write them. */
export function nameIndex(tree, edges) {
  const words = new Map();
  const add = (word, id) => {
    if (!word) return;
    if (!words.has(word)) words.set(word, new Set());
    words.get(word).add(id);
  };
  for (const item of tree.values()) {
    const { id, kind } = item;
    // Names inside other codebases stay out, or common words would stop pointing at your code.
    if (item.part && !item.part.parent) add(item.part.name, id);
    if (item.part?.path) add(item.part.path, id);
    if (!id || kind === "split" || item.part || id.startsWith("@")) continue;
    add(id, id);
    if (kind === "folder") {
      add(id.split("/").pop(), id);
      add(id.replaceAll("/", "."), id);
    } else if (kind === "file") {
      const parts = id.split("/");
      parts.forEach((_, i) => {
        const path = parts.slice(i).join("/");
        const stem = path.replace(/\.\w+$/, "");
        for (const word of [path, stem, stem.replaceAll("/", ".")]) add(word, id);
        if (stem.endsWith("/__init__")) add(stem.slice(0, -9).replaceAll("/", "."), id);
      });
    } else {
      const [path, name] = [id.slice(0, id.indexOf(":")), id.slice(id.indexOf(":") + 1)];
      const file = path.split("/").pop();
      const leaf = name.split(".").pop();
      for (const word of [name, leaf, `${file}:${name}`, `${file.replace(/\.\w+$/, "")}.${leaf}`])
        add(word, id);
    }
  }
  const calls = new Map();
  const near = new Map();
  const link = (map, a, b) => map.set(a, (map.get(a) || new Set()).add(b));
  for (const [a, b] of edges) {
    link(calls, a, b);
    link(near, a, b);
    link(near, b, a);
  }
  return { words, calls, near, tree };
}

/** A word that is unlikely to be plain English. */
const distinctive = (word) => /[\d_$./:#]|[a-z][A-Z]|[A-Z].*[A-Z]/.test(word);

/**
 * Which part of the code a word means, or null. A plain word such as "load" only counts when the
 * function it is written about really calls it, or is called by it.
 */
export function findName(index, word, { from, code = false, sure = false, kinds } = {}) {
  const called = word.endsWith("()");
  const name = word.replace(/\(\)$/, "").replace(/^\.{0,2}\//, "").replace(/:\d+$/, "");
  const near = (code ? index.calls : index.near).get(from) || new Set();
  let found = [...(index.words.get(name) || [])];
  if (kinds) found = found.filter((id) => kinds.includes(index.tree.get(id).kind));
  if (code) found = found.filter((id) => id !== from);
  const close = found.filter((id) => near.has(id) && id !== from);
  if (close.length === 1 && name.length > 2) return close[0];
  if (sure || called || distinctive(name)) {
    if (found.length === 1) return found[0];
    const path = from && from.split(":")[0];
    const local = found.filter((id) => id.startsWith(path + ":"));
    if (path && local.length === 1) return local[0];
  }
  if (!found.length && name.includes(".")) {
    // "self.save" or "db.save": trust the last part only when a real call backs it up.
    const leaf = name.split(".").pop();
    const hits = [...(index.words.get(leaf) || [])].filter((id) => near.has(id) && id !== from);
    if (hits.length === 1) return hits[0];
  }
  return null;
}

/** Cut text into plain strings and { text, id } mentions. */
export function mentions(index, text, options = {}) {
  const parts = [];
  let at = 0;
  for (const match of text.matchAll(options.code ? CODE : TEXT)) {
    const word = match[0];
    const end = match.index + word.length;
    const sure = options.sure || (!options.code && text[end] === "(");
    const id = findName(index, word, { ...options, sure });
    if (!id) continue;
    if (match.index > at) parts.push(text.slice(at, match.index));
    parts.push({ text: word, id });
    at = end;
  }
  if (at < text.length) parts.push(text.slice(at));
  return parts;
}

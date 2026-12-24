// Boxes come from the code's own structure, splits the user accepted, and what adapters add.

export const ROOT = "";

const leaf = (fn) => fn.name.split(fn.address ? "::" : ".").pop();

/**
 * Build the box tree: folder, file, class, accepted split, function. Parts come from adapters. One
 * can hold folders of this project, and guests are the functions inside a part.
 */
export function buildTree(functions, splits = {}, { parts = [], guests = [], hidden } = {}) {
  const tree = new Map([
    [ROOT, { id: ROOT, kind: "project", name: "", parent: null, children: [] }],
  ]);
  const names = new Set(functions.map((n) => n.id));
  const splitOf = new Map();
  for (const [box, groups] of Object.entries(splits))
    for (const group of groups || [])
      for (const id of group.nodes) splitOf.set(id, [box, group.name]);

  function box(id, kind, name, parent) {
    if (!tree.has(id)) {
      tree.set(id, { id, kind, name, parent, children: [] });
      tree.get(parent).children.push(id);
    }
    return id;
  }

  // A held folder leaves its place in the project and moves into the part that holds it.
  const held = new Map(parts.flatMap((p) => (p.holds || []).map((folder) => [folder, p.id])));
  const folderBox = (names) => {
    let at = held.get("") ?? ROOT;
    names.forEach((name, i) => {
      const id = names.slice(0, i + 1).join("/");
      at = box(id, "folder", name, held.get(id) ?? at);
    });
    return at;
  };
  const known = new Set(parts.map((p) => p.id));
  const place = (part) => {
    if (tree.has(part.id)) return;
    if (known.has(part.parent)) place(parts.find((p) => p.id === part.parent));
    const parent = tree.has(part.parent) ? part.parent : part.path ? folderBox(part.path.split("/").slice(0, -1)) : ROOT;
    box(part.id, part.kind, part.name, parent);
    tree.get(part.id).part = part;
  };
  // Parts that hold folders come first, so the folders find them.
  for (const part of [...parts].sort((a, b) => !a.holds - !b.holds)) place(part);

  for (const fn of [...functions, ...guests]) {
    if (hidden?.has(fn.id)) continue;
    let at;
    if (fn.guest) {
      const inside = fn.flat || fn.path === fn.guest ? [] : fn.path.slice(fn.guest.length + 1).split("/");
      at = fn.guest;
      inside.forEach((name, i) => {
        const last = i === inside.length - 1;
        at = box(`${at}/${name}`, !last ? (fn.address ? "group" : "folder") : fn.address ? "group" : "file", name, at);
      });
    } else {
      const folders = fn.path.split("/");
      const file = folders.pop();
      at = box(fn.path, "file", file, folderBox(folders));
    }
    // Names from a binary, and parts of a library without its source, have no file to divide.
    const scope = fn.address || fn.flat || fn.icon === "part" ? [] : fn.name.split(".").slice(0, -1);
    scope.forEach((name, i) => {
      const id = fn.path + ":" + scope.slice(0, i + 1).join(".");
      // A function nested in another function sits beside it instead of inside.
      if (!names.has(id)) at = box(id, "class", name, at);
    });
    const [target, name] = splitOf.get(fn.id) || [];
    if (target === at) at = box(at + "::" + name, "split", "around " + name, at);
    tree.set(fn.id, {
      id: fn.id,
      kind: "function",
      name: fn.icon === "part" || fn.flat ? fn.name : leaf(fn),
      parent: at,
      children: [],
      fn,
    });
    tree.get(at).children.push(fn.id);
  }

  // Moving a held folder out can leave the ones around it empty.
  const prune = (id) => {
    const item = tree.get(id);
    if (item.kind !== "folder" || item.children.length || item.part) return;
    tree.delete(id);
    const { children } = tree.get(item.parent);
    children.splice(children.indexOf(id), 1);
    prune(item.parent);
  };
  if (held.size) for (const id of [...tree.keys()]) if (tree.has(id)) prune(id);

  // A folder that only holds another folder adds a click and no information.
  for (const item of [...tree.values()]) {
    if (item.kind !== "folder" || item.part || !tree.has(item.id)) continue;
    let only = item;
    while (only.children.length === 1 && tree.get(only.children[0]).kind === "folder") {
      const child = tree.get(only.children[0]);
      if (child.part) break;
      child.name = only.name + "/" + child.name;
      child.parent = only.parent;
      const siblings = tree.get(only.parent).children;
      siblings[siblings.indexOf(only.id)] = child.id;
      tree.delete(only.id);
      only = child;
    }
  }

  const collect = (item) => {
    item.fns = item.fn ? [item.fn] : item.children.flatMap((c) => collect(tree.get(c)));
    item.by = item.fns.reduce((last, f) => (f.by && f.by.ts > (last?.ts ?? 0) ? f.by : last), null);
    return item.fns;
  };
  collect(tree.get(ROOT));
  return tree;
}

/** Ids from the top level down to this one, without the root. */
export function trail(tree, id) {
  const path = [];
  for (let at = tree.get(id); at && at.id !== ROOT; at = tree.get(at.parent)) path.unshift(at.id);
  return path;
}

/** Match an id from an alert or note, which may name a merged folder. */
export function resolve(tree, id) {
  if (id == null) return null;
  if (tree.has(id)) return id;
  const inner = [...tree.keys()].filter((k) => k.startsWith(id + "/"));
  return inner.sort((a, b) => a.length - b.length)[0] ?? null;
}

/** How many boxes the edge of the diagram shows before the rest go behind "more". */
export const SIDE = 24;

/** For each open box, pick which children fit. The rest go behind one "more" node. */
export function shownChildren(tree, open, rank, limits = {}) {
  const shown = new Map();
  const visit = (id) => {
    const { children } = tree.get(id);
    const limit = limits[id] || 90;
    let list = children;
    if (children.length > limit) {
      const best = [...children].sort((a, b) => rank(b) - rank(a)).slice(0, limit);
      const keep = new Set(best);
      list = children.filter((c) => keep.has(c));
    }
    let aside = false;
    const side = id === ROOT && !limits[ROOT] ? list.filter((c) => tree.get(c).part?.side) : [];
    if (side.length > SIDE) {
      const extra = new Set([...side].sort((a, b) => rank(b) - rank(a)).slice(SIDE));
      list = list.filter((c) => !extra.has(c));
      aside = list.length + extra.size === children.length;
    }
    shown.set(id, { list, hidden: children.length - list.length, set: new Set(list), aside });
    for (const c of list) if (open.has(c)) visit(c);
  };
  visit(ROOT);
  return shown;
}

/** Return what stands for a function on screen: itself, or the folded box around it. */
export function representative(tree, open, shown) {
  const memo = new Map();
  return (id) => {
    if (memo.has(id)) return memo.get(id);
    let result = null;
    let parent = ROOT;
    for (const step of trail(tree, id)) {
      if (!shown.get(parent).set.has(step)) {
        result = parent + "::more";
        break;
      }
      result = step;
      if (!open.has(step)) break;
      parent = step;
    }
    memo.set(id, result);
    return result;
  };
}

/** A call belongs to its caller's code. "seen" means only a trace shows it, not the parser. */
function lineOf(pairs) {
  if (pairs.some((p) => p.inCode && p.draft)) return "draft";
  return pairs.some((p) => p.inCode) ? "code" : "seen";
}

/** Bundle function calls into one arrow per visible pair. */
export function bundle(calls, observed, rep, nodes, within) {
  const links = new Map();
  const add = (a, b, measured, what, seen) => {
    const from = rep(a);
    const to = rep(b);
    if (!from || !to || from === to) return;
    const key = from + "\n" + to;
    let link = links.get(key);
    if (link === null) return;
    if (!link) {
      // An arrow from a box to something inside it says nothing.
      if (within?.(from, to)) return void links.set(key, null);
      link = { id: key, from, to, pairs: new Map(), calls: 0, errors: 0, p95: null };
      links.set(key, link);
    }
    const pair = a + "\n" + b;
    const known = link.pairs.get(pair) || { a, b, inCode: false, seen: null, draft: !!nodes.get(a)?.draft };
    if (what) known.what = what;
    if (measured) {
      known.seen = measured;
      link.calls += measured.count;
      link.errors += measured.errors;
      link.p95 = Math.max(link.p95 ?? 0, measured.p95);
    } else if (!seen) known.inCode = true; // An add-on can also report what it only saw running.
    link.pairs.set(pair, known);
  };
  for (const [a, b, what, seen] of calls) add(a, b, null, what, seen);
  for (const [a, b, m] of observed) add(a, b, m);
  for (const [key, link] of links) if (!link) links.delete(key);
  for (const link of links.values()) link.line = lineOf([...link.pairs.values()]);
  return [...links.values()];
}

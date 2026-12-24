// What adapters add to the map: boxes for assets, services, other projects and codebases, what
// those boxes open to, and where an arrow ends when its exact target is not on screen.

const OFF = new Set(["numbers", "stats", "allwords", "rough", "explainer"]);
/** Whether a layer is on. Everything is, except the ones that add text all over the diagram. */
export const layerOn = (layers, key) => layers[key] ?? !OFF.has(key);

/** The adapter node an id belongs to, such as "@lib/flask" for "@lib/flask/app.py:run". */
export function ownerOf(parts, id) {
  if (!id?.startsWith("@")) return null;
  return parts.find((p) => id === p.id || id.startsWith(p.id + "/") || id.startsWith(p.id + ":")) || null;
}

/** Code files without a single function still load assets and use libraries, so they get a box. */
export function strays(parts, edges, functions) {
  const known = new Set(functions.map((n) => n.path));
  const drawn = new Set(parts.map((p) => p.id));
  const found = new Map();
  for (const [a, b] of edges)
    for (const [path, other] of [[a, b], [b, a]]) {
      if (/^@|:/.test(path) || !/\.\w+$/.test(path) || known.has(path)) continue;
      if (drawn.has(other) || drawn.has(other.slice(0, other.lastIndexOf(":"))))
        found.set(path, { id: path, kind: "file", name: path.split("/").pop(), path, caption: "No functions" });
    }
  return [...found.values()];
}

const PLAIN = {
  status: "", draft: false, churn: 0, depth: 0, dependencies: [], external: [], shape: "box",
  icon: "function", technique: "—", complexity: "—", test: false,
};
/** Functions and folders inside opened boxes. They look like code, but are never counted as yours. */
export function guests(parts, inner) {
  const functions = new Map();
  const boxes = new Map();
  for (const [id, level] of inner) {
    const owner = ownerOf(parts, id);
    if (!owner) continue;
    const gray = (used) => !!owner.partial && level.whole && !used;
    for (const b of level.wrap || []) boxes.set(b.id, { ...b, layer: owner.layer });
    for (const b of level.boxes) boxes.set(b.id, { ...b, layer: owner.layer, gray: gray(b.used) });
    for (const n of level.nodes)
      // A handful of used parts needs no files around them.
      functions.set(n.id, { ...PLAIN, ...n, guest: owner.id, gray: gray(n.used), flat: !level.whole && level.nodes.length <= 120 });
  }
  return { functions: [...functions.values()], boxes: [...boxes.values()] };
}

/**
 * Third-party code that is kept inside this project. A closed look shows only what your code calls,
 * and the full look grays out the rest.
 */
export function vendored(parts, functions, edges, wholes) {
  const hidden = new Set();
  const gray = new Set();
  const counts = new Map();
  for (const part of parts) {
    if (part.kind !== "library" || !part.holds?.length) continue;
    const within = (path) => part.holds.some((f) => path.startsWith(f + "/"));
    const mine = new Set(functions.filter((n) => within(n.path)).map((n) => n.id));
    const used = new Set(edges.filter(([a, b]) => mine.has(b) && !mine.has(a)).map(([, b]) => b));
    counts.set(part.id, { used: used.size, all: mine.size });
    for (const id of mine) if (!used.has(id)) (wholes.has(part.id) ? gray : hidden).add(id);
  }
  return { hidden, gray, counts };
}

/** The closest box on the map around an id that is not on the map itself. */
export function seat(tree, id) {
  for (let at = id; at; ) {
    if (tree.has(at)) return at;
    at = at.slice(0, Math.max(at.lastIndexOf("/"), at.lastIndexOf(":"), 0));
  }
  return null;
}

/** Arrows from adapters, with both ends moved to something that is on the map. */
export function settle(tree, edges, inner) {
  const result = [];
  for (const [a, b, what, rough, seen] of edges) {
    // An arrow between folders gives way to the exact ones once either folder is open.
    if (rough && (inner.has(a) || inner.has(b))) continue;
    const from = seat(tree, a);
    const to = seat(tree, b);
    if (!from || !to || from === to) continue;
    if (to !== b && inner.get(to)?.exact) continue;
    result.push(seen ? [from, to, what, true] : [from, to, what]);
  }
  return result;
}

/** Everything opened boxes add to the arrows. */
export const innerEdges = (inner) =>
  [...inner.values()].flatMap((level) => [...level.edges, ...level.links]);

export const LIBRARIES = "@libraries";

/** Only package boxes move. Services, other projects and external APIs keep their own seats. */
export function foldLibraries(parts, graph, focus, open, reveal, badges, now) {
  const libs = parts.filter(p => p.kind === "library" && !p.parent);
  if (!libs.length) return parts;
  const visible = new Set();
  if (!open.has(LIBRARIES) && reveal && focus && !focus.startsWith("@")) {
    const inside = id => id === focus || id.startsWith(focus+"/") || id.startsWith(focus+":") || id.startsWith(focus+".");
    for (const [a,b] of [...graph.layers.edges, ...graph.edges]) {
      if (!inside(a)) continue;
      if (b.startsWith("@lib/")) visible.add(b.split(":")[0]);
      else for (const lib of libs) if (lib.holds?.some(dir => b.startsWith(dir+"/"))) visible.add(lib.id);
    }
  }
  if (!open.has(LIBRARIES)) for (const lib of libs) if (open.has(lib.id) || focus===lib.id || focus.startsWith(lib.id+"/") || focus.startsWith(lib.id+":")) visible.add(lib.id);
  const folded = libs.filter(lib => !visible.has(lib.id));
  if (!folded.length) return parts;
  const fresh = badges ? libs.filter(p => p.added && now-p.added.ts < 604800)
    .sort((a,b) => b.added.ts-a.added.ts)
    .map(p => p.name+" · "+(p.added.agent ? (p.added.sure ? "" : "probably ")+p.added.agent : "unknown agent")) : [];
  const group = {id:LIBRARIES, kind:"library", name:"Libraries", side:true, layer:"libraries", count:folded.length,
    caption:fresh.length ? "New · "+fresh[0]+(fresh.length>1 ? " +"+(fresh.length-1) : "") : "Third-party packages",
    fresh, facts:fresh.map(name => ["New package",name])};
  const move = new Set(folded.map(p=>p.id));
  return [group, ...parts.map(p => move.has(p.id) ? {...p,parent:LIBRARIES} : p)];
}

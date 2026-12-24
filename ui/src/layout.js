import dagre from "@dagrejs/dagre";
import { ROOT, trail } from "./tree.js";

export const PRESETS = ["TB", "LR", "condensed", "grouped"];
const HEADER = 40;
const PAD = 22;

export function nodeSize(item) {
  const fn = item.kind === "function";
  // The second line names who changed it last. Its age gets fixed room, so passing time moves nothing.
  const caption = item.part?.caption ?? item.fn?.caption;
  // Live status has room for "Up 13 minutes", so a change of state moves nothing either.
  const room = { docker: 18, services: 22 }[item.part?.layer] ?? caption?.length;
  const by = caption != null ? room * 5.9 : item.by ? ((item.by.agent || "Unknown").length + 6) * 6.3 + 17 : 0;
  const width = Math.round(Math.max(item.name.length * 7.6, by) + (fn ? 64 : 92));
  return { w: Math.min(Math.max(width, fn ? 96 : 132), 260), h: fn ? 48 : 58 };
}

/** Fill rows left to right. The target width keeps the block close to screen shape. */
function pack(items, gap, atLeast = 0, aspect = 1.9) {
  const area = items.reduce((sum, i) => sum + (i.w + gap) * (i.h + gap), 0);
  const widest = Math.max(0, ...items.map((i) => i.w));
  const limit = Math.max(widest, atLeast, Math.sqrt(area * aspect));
  const at = new Map();
  let x = 0;
  let y = 0;
  let row = 0;
  let w = 0;
  for (const item of items) {
    if (x && x + item.w > limit) {
      x = 0;
      y += row + gap;
      row = 0;
    }
    at.set(item.id, { x, y });
    x += item.w + gap;
    row = Math.max(row, item.h);
    w = Math.max(w, x - gap);
  }
  return { at, w, h: items.length ? y + row : 0 };
}

function layered(items, links, direction) {
  const graph = new dagre.graphlib.Graph();
  graph.setGraph({ rankdir: direction, nodesep: 26, ranksep: 66, marginx: 0, marginy: 0 });
  graph.setDefaultEdgeLabel(() => ({}));
  for (const i of items) graph.setNode(i.id, { width: i.w, height: i.h });
  for (const [a, b] of links) graph.setEdge(a, b);
  dagre.layout(graph);
  const at = new Map();
  let w = 0;
  let h = 0;
  for (const i of items) {
    const n = graph.node(i.id);
    const x = n.x - i.w / 2;
    const y = n.y - i.h / 2;
    at.set(i.id, { x, y });
    w = Math.max(w, x + i.w);
    h = Math.max(h, y + i.h);
  }
  return { at, w, h };
}

/** Callers first, so even the tight grid reads in call order. */
function callOrder(items, links) {
  const depth = new Map(items.map((i) => [i.id, 0]));
  for (let round = 0; round < Math.min(items.length, 12); round++)
    for (const [a, b] of links)
      if (depth.get(b) <= depth.get(a) && depth.get(a) < 12) depth.set(b, depth.get(a) + 1);
  return [...items].sort((a, b) => depth.get(a.id) - depth.get(b.id));
}

function stack(blocks, gap) {
  const at = new Map();
  let y = 0;
  let w = 0;
  for (const block of blocks) {
    if (!block.at.size) continue;
    for (const [id, p] of block.at) at.set(id, { x: p.x, y: p.y + y });
    y += block.h + gap;
    w = Math.max(w, block.w);
  }
  return { at, w, h: Math.max(0, y - gap) };
}

const family = (item) =>
  item.kind === "folder"
    ? " box"
    : (item.name.replace(/^_+/, "").match(/^[A-Z]?[a-z0-9]+|^[A-Z]+/)?.[0] || item.name).toLowerCase();

export function arrange(items, links, preset) {
  if (preset === "condensed") return pack(callOrder(items, links), 14);
  if (preset === "grouped") {
    const groups = new Map();
    for (const i of items) {
      const key = family(i);
      groups.set(key, [...(groups.get(key) || []), i]);
    }
    const loose = [];
    const blocks = [];
    for (const [key, list] of groups)
      if (list.length > 2 || key === " box") blocks.push([key, list]);
      else loose.push(...list);
    if (loose.length) blocks.push([" loose", loose]);
    // Pack each family, then pack the packed blocks.
    const packed = blocks.map(([id, list]) => ({ id, ...pack(callOrder(list, links), 12) }));
    const outer = pack(packed, 52);
    const at = new Map();
    for (const block of packed) {
      const o = outer.at.get(block.id);
      for (const [id, p] of block.at) at.set(id, { x: p.x + o.x, y: p.y + o.y });
    }
    return { at, w: outer.w, h: outer.h };
  }
  const linked = new Set(links.flat());
  const flow = layered(items.filter((i) => linked.has(i.id)), links, preset);
  return stack([flow, pack(items.filter((i) => !linked.has(i.id)), 18, flow.w)], 54);
}

const APART = 110;
const ROW = 58;
const GAP = 26;

/**
 * Boxes from outside the project stand in a grid to the right, closest to what they link to. The
 * gaps between its rows are lanes, so an arrow to a later column passes between boxes and never
 * under one. Open boxes come after the grid.
 */
function atEdge(main, side, links, preset, open, aspect) {
  const inside = new Set(main.map((i) => i.id));
  const body = balanced(main, links.filter(([a, b]) => inside.has(a) && inside.has(b)), preset, aspect);
  const middle = new Map(main.map((i) => [i.id, body.at.get(i.id).y + i.h / 2]));
  const pull = new Map(side.map((i) => [i.id, []]));
  for (const [a, b] of links) {
    if (pull.has(b) && middle.has(a)) pull.get(b).push(middle.get(a));
    if (pull.has(a) && middle.has(b)) pull.get(a).push(middle.get(b));
  }
  // Best connected first, so the first column holds the arrows that matter most.
  const order = (a, b) => pull.get(b.id).length - pull.get(a.id).length || a.id.localeCompare(b.id);
  // Boxes without an arrow go last.
  const mean = (id) => (pull.get(id).length ? pull.get(id).reduce((sum, y) => sum + y, 0) / pull.get(id).length : 1e9);
  const closed = side.filter((i) => !open.has(i.id)).sort(order);
  // Use the height the project already takes, and at least about one screen.
  const rows = Math.max(1, Math.floor(Math.max(body.h, 700) / (ROW + GAP)));
  const { at } = body;
  const lanes = new Map();
  const start = main.length ? body.w + APART : 0;
  let x = start;
  let h = body.h;
  const count = Math.min(rows, closed.length);
  const top = Math.max(0, (body.h - count * (ROW + GAP) + GAP) / 2);
  for (let i = 0; i < closed.length; i += rows) {
    const column = closed.slice(i, i + rows).sort((a, b) => mean(a.id) - mean(b.id) || a.id.localeCompare(b.id));
    column.forEach((item, row) => {
      const y = top + row * (ROW + GAP);
      at.set(item.id, { x, y: y + (ROW - item.h) / 2 });
      // The first column is reached straight from its side.
      lanes.set(item.id, i ? { x: start - 16, y: y - GAP / 2 } : { direct: true });
      h = Math.max(h, y + ROW);
    });
    x += Math.max(...column.map((i) => i.w)) + 54;
  }
  let y = top;
  let widest = 0;
  for (const item of side.filter((i) => open.has(i.id)).sort(order)) {
    at.set(item.id, { x, y });
    // The lane next to its title. Lanes below the last row are free anyway.
    const row = Math.round((y + 20 - top + GAP / 2) / (ROW + GAP));
    if (closed.length) lanes.set(item.id, { x: start - 16, y: top + row * (ROW + GAP) - GAP / 2 });
    widest = Math.max(widest, item.w);
    y += item.h + 40;
    h = Math.max(h, y - 40);
  }
  return { at, lanes, w: widest ? x + widest : x - 54, h };
}

// If a long rank wastes most of the available height or width, wrap it in call order.
export function balanced(items, links, preset, aspect, gap = 36) {
  const flow = arrange(items, links, preset);
  if (!aspect || items.length < 5 || preset === "grouped") return flow;
  const cost = b => Math.max(b.w/aspect,b.h);
  const wrapped = pack(callOrder(items,links),preset === "condensed" ? 14 : gap,0,aspect);
  return cost(wrapped) < cost(flow)*.84 ? wrapped : flow;
}

/** Lay out open boxes from the inside out. Returns absolute rectangles. */
export function layout(tree, open, shown, links, presetFor, aspect) {
  // Each arrow belongs to the innermost box that contains both ends.
  const local = new Map();
  const paths = new Map();
  const pathOf = (id) => {
    if (!paths.has(id)) {
      const more = id.endsWith("::more");
      const base = more ? id.slice(0, -6) : id;
      paths.set(id, more ? [...trail(tree, base), id] : trail(tree, id));
    }
    return paths.get(id);
  };
  for (const { from, to } of links) {
    const a = pathOf(from);
    const b = pathOf(to);
    let i = 0;
    while (a[i] === b[i] && i < a.length && i < b.length) i++;
    if (i >= a.length || i >= b.length) continue;
    const owner = i ? a[i - 1] : ROOT;
    if (!local.has(owner)) local.set(owner, new Map());
    local.get(owner).set(a[i] + "\n" + b[i], [a[i], b[i]]);
  }

  const measure = (id) => {
    const { list, hidden, aside } = shown.get(id);
    const inner = new Map();
    const items = list.map((c) => {
      const item = tree.get(c);
      if (!open.has(c)) return { ...item, ...nodeSize(item) };
      const box = measure(c);
      inner.set(c, box);
      return { ...item, w: box.w, h: box.h };
    });
    if (hidden) items.push({ id: id + "::more", kind: "more", name: "more", w: 124, h: 48, part: aside && { side: true } });
    const root = id === ROOT;
    const pairs = [...(local.get(id)?.values() || [])];
    const side = root ? items.filter((i) => i.part?.side) : [];
    const { at, lanes, w, h } = side.length
      ? atEdge(items.filter((i) => !i.part?.side), side, pairs, presetFor(id), open, aspect)
      : balanced(items, pairs, presetFor(id), aspect);
    const title = root ? 0 : tree.get(id).name.length * 7.6 + 130;
    const extra = root ? 0 : Math.max(0, (title - w - PAD * 2) / 2);
    return {
      items,
      inner,
      at,
      lanes,
      dx: root ? 0 : PAD + extra,
      dy: root ? 0 : HEADER + PAD / 2,
      w: root ? w : Math.max(w + PAD * 2, title),
      h: root ? h : h + HEADER + PAD * 1.5,
    };
  };

  const rects = new Map();
  const place = (box, x, y, depth) => {
    for (const item of box.items) {
      const p = box.at.get(item.id);
      const rect = { x: x + box.dx + p.x, y: y + box.dy + p.y, w: item.w, h: item.h, depth };
      if (box.lanes?.has(item.id)) rect.lane = box.lanes.get(item.id);
      rects.set(item.id, rect);
      if (box.inner.has(item.id)) place(box.inner.get(item.id), rect.x, rect.y, depth + 1);
    }
  };
  place(measure(ROOT), 0, 0, 1);
  return rects;
}

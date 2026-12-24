import assert from "node:assert/strict";
import { test } from "node:test";
import { CORNER, fit, onScreen, readable, squeeze } from "../src/camera.js";
import { byHour } from "../src/hours.js";
import { layout, PRESETS } from "../src/layout.js";
import { MODES, SIGNS } from "../src/modes.js";
import { mentions, nameIndex } from "../src/names.js";
import { guests, innerEdges, settle, vendored } from "../src/parts.js";
import { gap, placeCard } from "../src/place.js";
import { hotSpots, pace, thickness } from "../src/signals.js";
import { bundle, buildTree, representative, resolve, ROOT, shownChildren, SIDE, trail } from "../src/tree.js";
import { linkWord } from "../src/words.js";

const fn = (path, name) => ({ id: `${path}:${name}`, path, name, draft: false });
const fns = [
  fn("src/pay/billing.py", "charge"),
  fn("src/pay/billing.py", "Card.check"),
  fn("src/pay/billing.py", "charge.retry"),
  fn("src/pay/refund.py", "refund"),
  fn("src/web/app.py", "main"),
  fn("tools/a/b/run.py", "go"),
];
const calls = [
  ["src/web/app.py:main", "src/pay/billing.py:charge"],
  ["src/web/app.py:main", "src/pay/refund.py:refund"],
  ["src/pay/refund.py:refund", "src/pay/billing.py:Card.check"],
];
const nodes = new Map(fns.map((n) => [n.id, n]));

function scene(open, preset = "TB", limits) {
  const tree = buildTree(fns);
  const shown = shownChildren(tree, open, () => 0, limits);
  const rep = representative(tree, open, shown);
  const links = bundle(calls, [], rep, nodes);
  return { tree, rep, links, rects: layout(tree, open, shown, links, () => preset) };
}

test("boxes follow folders, files and classes", () => {
  const tree = buildTree(fns);
  assert.deepEqual(tree.get(ROOT).children, ["src", "tools/a/b"]);
  assert.equal(tree.get("tools/a/b").name, "tools/a/b");
  assert.deepEqual(trail(tree, "src/pay/billing.py:Card.check"), [
    "src",
    "src/pay",
    "src/pay/billing.py",
    "src/pay/billing.py:Card",
    "src/pay/billing.py:Card.check",
  ]);
  assert.equal(tree.get("src/pay/billing.py:charge.retry").parent, "src/pay/billing.py");
  assert.equal(tree.get("src").fns.length, 5);
  assert.equal(resolve(tree, "tools"), "tools/a/b");
});

test("folding bundles arrows into the box", () => {
  assert.equal(scene(new Set()).links.length, 0);
  const { links } = scene(new Set(["src"]));
  assert.equal(links.length, 1);
  assert.equal(links[0].to, "src/pay");
  assert.equal(links[0].pairs.size, 2);
});

test("an accepted split becomes a box", () => {
  const tree = buildTree(fns, {
    "src/pay/billing.py": [{ name: "charge", nodes: ["src/pay/billing.py:charge"] }],
    "tools/a/b/run.py": false,
  });
  assert.equal(tree.get("src/pay/billing.py:charge").parent, "src/pay/billing.py::charge");
});

test("children stay inside their box and never overlap", () => {
  const open = new Set(["src", "src/pay", "src/pay/billing.py", "src/web", "tools/a/b"]);
  for (const preset of PRESETS) {
    const { rects, tree } = scene(open, preset);
    for (const [id, r] of rects) {
      const parent = rects.get(tree.get(id).parent);
      if (parent) {
        assert.ok(r.x >= parent.x && r.y >= parent.y, `${preset} ${id}`);
        assert.ok(r.x + r.w <= parent.x + parent.w + 0.5, `${preset} ${id}`);
        assert.ok(r.y + r.h <= parent.y + parent.h + 0.5, `${preset} ${id}`);
      }
      for (const [other, o] of rects)
        if (other !== id && tree.get(other).parent === tree.get(id).parent)
          assert.ok(
            r.x + r.w <= o.x || o.x + o.w <= r.x || r.y + r.h <= o.y || o.y + o.h <= r.y,
            `${preset} ${id} overlaps ${other}`,
          );
    }
  }
});

test("crowded boxes put the rest behind one node", () => {
  const { rects, rep } = scene(new Set(["src", "src/pay"]), "TB", { "src/pay": 1 });
  assert.ok(rects.has("src/pay::more"));
  assert.equal(rep("src/pay/refund.py:refund"), "src/pay::more");
});

test("the line of an arrow says where the call was found", () => {
  const drafts = new Map([...nodes].map(([id, n]) => [id, { ...n, draft: n.name === "refund" }]));
  const same = (id) => id;
  const seen = ["src/pay/billing.py:charge", "tools/a/b/run.py:go", { count: 3, errors: 0, p95: 2 }];
  const line = Object.fromEntries(
    bundle(calls, [seen, [...calls[0], seen[2]]], same, drafts).map((l) => [
      l.from.split(":")[1] + ">" + l.to.split(":")[1],
      l.line,
    ]),
  );
  assert.deepEqual(line, {
    "main>charge": "code",
    "main>refund": "code", // The callee is a draft, but this call is committed.
    "refund>Card.check": "draft",
    "charge>go": "seen",
  });
});

test("thickness follows calls and color follows slowness, never each other", () => {
  assert.ok(thickness(0) < thickness(1) && thickness(1) < thickness(50) && thickness(50) < thickness(1000));
  assert.deepEqual([null, 5, 30, 90, 101].map((v) => pace(v, 100)[0]), ["unknown", "fast", "steady", "slow", "over"]);
});

test("only rewritten or central code is a hot spot", () => {
  const list = Array.from({ length: 40 }, (_, i) => ({ id: "f" + i, churn: i === 1 ? 9 : 1 }));
  const spots = hotSpots(list, list.slice(2, 30).map((n) => [n.id, "f0"]));
  assert.deepEqual([...spots.keys()].sort(), ["f0", "f1"]);
});

test("names in text link to code, and plain words only when a call backs them up", () => {
  const index = nameIndex(buildTree(fns), calls);
  const ids = (text, options) =>
    mentions(index, text, options).filter((p) => p.id).map((p) => p.id);
  const from = "src/web/app.py:main";
  const charge = "src/pay/billing.py:charge";
  assert.deepEqual(ids("It will charge the card."), []);
  assert.deepEqual(ids("It will charge the card.", { from }), [charge]);
  assert.deepEqual(ids("Uses charge() from billing.py, then Card.check."), [
    charge, "src/pay/billing.py", "src/pay/billing.py:Card.check",
  ]);
  assert.deepEqual(ids("See src/pay/billing.py:charge and pay.refund"), [charge, "src/pay/refund.py"]);
  assert.deepEqual(ids("    billing.charge(card)\n    main()", { from, code: true }), [charge]);
  assert.equal(mentions(index, "a charge() b").map((p) => p.text ?? p).join(""), "a charge() b");
});

test("an hour adds up its steps", () => {
  const at = new Date(2026, 0, 5, 14, 10).getTime() / 1000;
  const step = (ts, list, added = [], removed = []) => ({ ts, nodes: list, added, removed });
  const hours = byHour([
    step(at, [["a", "added", "Codex", true], ["b", "changed", "Codex", true]], [["a", "b"]]),
    step(at + 600, [["a", "changed", "Claude", true]], [], [["a", "b"]]),
    step(at + 7200, [["b", "removed", "", false]]),
  ]);
  assert.equal(hours.length, 2);
  assert.equal(hours[0].nodes.get("a").kind, "added");
  assert.deepEqual(hours[0].agents, [["Claude", 1], ["Codex", 1]]);
  assert.equal(hours[0].added.size + hours[0].removed.size, 0);
  assert.equal(hours[1].nodes.get("b").kind, "removed");
});

const parts = [
  { id: "@docker/web", kind: "service", name: "web", layer: "docker", holds: ["src/web"], caption: "Not running" },
  { id: "@docker/pg", kind: "database", name: "pg", layer: "docker", holds: [], caption: "Not running" },
  { id: "@file/src/pay/card.png", kind: "image", name: "card.png", layer: "resources", path: "src/pay/card.png" },
  { id: "@file/art/hero.glb", kind: "model", name: "hero.glb", layer: "resources", path: "art/hero.glb" },
  { id: "@lib/flask", kind: "library", name: "flask", layer: "libraries", side: true, opens: true, partial: true },
  { id: "@project/Other", kind: "project", name: "Other", layer: "projects", side: true, opens: true },
];

test("a service holds its folder, and assets sit in theirs", () => {
  const tree = buildTree(fns, {}, { parts });
  assert.equal(tree.get("src/web").parent, "@docker/web");
  assert.deepEqual(trail(tree, "src/web/app.py:main")[0], "@docker/web");
  assert.equal(tree.get("@docker/web").fns.length, 1);
  assert.equal(tree.get("@file/src/pay/card.png").parent, "src/pay");
  assert.equal(tree.get("@file/art/hero.glb").parent, "art");
  // The only folder left in src is pay, so the two become one box.
  assert.equal(tree.get("src/pay").name, "src/pay");
});

test("a part that holds the whole project takes everything without a box of its own", () => {
  const all = [{ id: "@docker/app", kind: "service", name: "app", holds: [""] }, parts[4]];
  const tree = buildTree(fns, {}, { parts: all });
  assert.deepEqual(tree.get(ROOT).children, ["@docker/app", "@lib/flask"]);
  assert.equal(tree.get("@docker/app").fns.length, fns.length);
});

test("boxes from outside stand apart on the right and overlap nothing", () => {
  const tree = buildTree(fns, {}, { parts });
  const open = new Set(["src/pay"]);
  const shown = shownChildren(tree, open, () => 0);
  const rects = [...layout(tree, open, shown, [], () => "LR")].filter(([id]) => tree.get(id).parent === ROOT);
  const side = rects.filter(([id]) => tree.get(id).part?.side);
  const rest = rects.filter(([id]) => !tree.get(id).part?.side);
  assert.equal(side.length, 2);
  assert.ok(Math.min(...side.map(([, r]) => r.x)) > Math.max(...rest.map(([, r]) => r.x + r.w)));
  const [a, b] = side.map(([, r]) => r).sort((p, q) => p.y - q.y);
  assert.ok(a.y + a.h <= b.y);
});

test("many outside boxes keep the best connected and put the rest behind one node", () => {
  const many = Array.from({ length: 40 }, (_, i) => ({ id: "@lib/l" + i, kind: "library", name: "l" + i, side: true }));
  const tree = buildTree(fns, {}, { parts: many });
  const rank = (id) => Number(id.slice(6)) || 0;
  const { list, hidden } = shownChildren(tree, new Set(), rank).get(ROOT);
  assert.equal(hidden, 40 - SIDE);
  assert.ok(list.includes("@lib/l39") && !list.includes("@lib/l3") && list.includes("src"));
  assert.equal(shownChildren(tree, new Set(), rank, { [ROOT]: 180 }).get(ROOT).hidden, 0);
});

test("an arrow settles on the closest box, until the box can say more", () => {
  const edges = [
    ["src/web/app.py:main", "@lib/flask:jsonify", "uses"],
    ["src/web/none.py", "@docker/pg", "uses"],
  ];
  const closed = buildTree(fns, {}, { parts });
  assert.deepEqual(settle(closed, edges, new Map()), [
    ["src/web/app.py:main", "@lib/flask", "uses"],
    ["src/web", "@docker/pg", "uses"],
  ]);
  const real = "@lib/flask/json.py:jsonify";
  const level = {
    whole: true, exact: true, boxes: [], edges: [],
    nodes: [
      { id: real, path: "@lib/flask/json.py", name: "jsonify", used: true },
      { id: "@lib/flask/app.py:Flask.run", path: "@lib/flask/app.py", name: "Flask.run" },
    ],
    links: [["src/web/app.py:main", real, "uses", false]],
  };
  const inner = new Map([["@lib/flask", level]]);
  const inside = guests(parts, inner);
  assert.deepEqual(inside.functions.map((f) => f.gray), [false, true]);
  const tree = buildTree(fns, {}, { parts: [...parts, ...inside.boxes], guests: inside.functions });
  assert.deepEqual(trail(tree, real), ["@lib/flask", "@lib/flask/json.py", real]);
  assert.deepEqual(settle(tree, [...edges, ...innerEdges(inner)], inner), [
    ["src/web", "@docker/pg", "uses"],
    ["src/web/app.py:main", real, "uses"],
  ]);
});

test("vendored code shows what is called, and grays out the rest on request", () => {
  const lib = [{ id: "@lib/tools", kind: "library", holds: ["src/pay"] }];
  const closed = vendored(lib, fns, calls, new Set());
  assert.deepEqual([...closed.hidden], ["src/pay/billing.py:Card.check", "src/pay/billing.py:charge.retry"]);
  const whole = vendored(lib, fns, calls, new Set(["@lib/tools"]));
  assert.deepEqual([whole.hidden.size, whole.gray.size], [0, 2]);
});

test("arrows to later columns at the edge pass between boxes, not under them", () => {
  const many = Array.from({ length: 20 }, (_, i) => ({ id: "@lib/l" + i, kind: "library", name: "l" + i, side: true }));
  const tree = buildTree(fns, {}, { parts: many });
  const shown = shownChildren(tree, new Set(), () => 0);
  const links = many.map((p) => ({ from: "src", to: p.id }));
  const rects = layout(tree, new Set(), shown, links, () => "LR");
  const side = many.map((p) => rects.get(p.id));
  assert.ok(new Set(side.map((r) => r.x)).size > 1);
  for (const { lane } of side.filter((r) => !r.lane.direct))
    assert.ok(side.every((r) => lane.y <= r.y || lane.y >= r.y + r.h));
});

const at = (x, y, w = 100, h = 50) => ({ x, y, w, h });
const hits = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

test("a card for an arrow covers neither end, also when both are close to the mouse", () => {
  const view = { w: 1400, h: 875 };
  const from = at(500, 400, 170, 52);
  const to = at(760, 380, 170, 52);
  const others = [at(500, 480, 170, 52), at(760, 470, 170, 52), at(560, 250, 170, 52)];
  const spot = placeCard({ card: { w: 300, h: 180 }, at: { x: 715, y: 410 }, view, never: [from, to], avoid: others });
  const card = { ...spot, w: 300, h: 180 };
  for (const box of [from, to, ...others]) assert(!hits(card, box));
  assert(card.x >= 0 && card.y >= 0 && card.x + card.w <= view.w && card.y + card.h <= view.h);
  assert(gap(card, { x: 715, y: 410 }) < 260);
  // With no free place at all it still shows up, and still not on an end.
  const wall = Array.from({ length: 40 }, (_, i) => at((i % 8) * 175, Math.floor(i / 8) * 175, 175, 175));
  const tight = placeCard({ card: { w: 300, h: 180 }, at: { x: 715, y: 410 }, view, never: [from, to], avoid: wall });
  assert(!hits({ ...tight, w: 300, h: 180 }, from) && !hits({ ...tight, w: 300, h: 180 }, to));
});

test("a side panel moves the diagram over, and shrinks it only when it must", () => {
  const from = { w: 1400, h: 800 };
  const to = { w: 1030, h: 800 };
  const view = { x: 0, y: 0, zoom: 1 };
  const inside = (next, boxes) => boxes.every((b) => onScreen(next, b).x >= 0 && onScreen(next, b).x + onScreen(next, b).w <= to.w);
  const right = [at(700, 100), at(1250, 300)];
  const moved = squeeze(view, right, from, to);
  assert.equal(moved.zoom, 1);
  assert(inside(moved, right));
  const wide = [at(60, 100), at(1250, 300)];
  const shrunk = squeeze(view, wide, from, to);
  assert(shrunk.zoom < 1 && inside(shrunk, wide));
  assert.equal(squeeze(view, [at(100, 100)], from, to), view);
  // For a clicked node the text stays large, and the node itself stays in sight.
  const kept = squeeze(view, wide, from, to, wide[1], 0.9);
  assert.equal(kept.zoom, 0.9);
  assert(inside(kept, [wide[1]]));
});

test("a view of everything keeps the corner of the mini map free", () => {
  const size = { w: 1400, h: 875 };
  const boxes = Array.from({ length: 30 }, (_, i) => at((i % 6) * 220, Math.floor(i / 6) * 160, 170, 58));
  const corner = at(size.w - CORNER.w, size.h - CORNER.h, CORNER.w, CORNER.h);
  assert(boxes.some((b) => hits(onScreen(fit(boxes, size), b), corner)));
  const view = fit(boxes, size, { corner: true });
  for (const b of boxes) {
    assert(!hits(onScreen(view, b), corner));
    assert(onScreen(view, b).x >= 0 && onScreen(view, b).y >= 0);
  }
});

test("comparing looks at the changes that can be read together", () => {
  const size = { w: 1030, h: 875 };
  const near = [[at(0, 0)], [at(300, 200)]];
  assert.equal(readable(near, size).length, 2);
  const far = [[at(0, 0), at(200, 0)], [at(9000, 0)]];
  assert.deepEqual(readable(far, size), far[0]);
  assert.deepEqual(readable([], size), []);
});

test("an arrow gets one word: the add-on's, the parser's, or the verb of the note", () => {
  const known = new Map([
    ["a", { word: "writes" }],
    ["b", { word: "", note: { explanation: "Sorts the rows by date." } }],
    ["c", { word: "", note: { explanation: "This function is long." } }],
  ]);
  const link = (...pairs) => ({ pairs: new Map(pairs.map(([b, what, count], i) => [i, { b, what, seen: count && { count } }])) });
  assert.equal(linkWord(link(["a"]), known), "writes");
  assert.equal(linkWord(link(["b"]), known), "sorts");
  assert.equal(linkWord(link(["c"]), known), "calls");
  assert.equal(linkWord(link(["a", "connects to"]), known), "connects");
  assert.equal(linkWord(link(["a"], ["b"]), known), "sorts, writes");
  assert.equal(linkWord(link(["a", null, 50], ["b"]), known), "writes");
});

test("every coloring mode has a color of its own", () => {
  const linear = (c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
  const lab = (hex) => {
    const [r, g, b] = [1, 3, 5].map((i) => linear(parseInt(hex.slice(i, i + 2), 16) / 255));
    const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
    const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
    const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
    return [0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s, 1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s, 0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s];
  };
  const signs = Object.entries(SIGNS);
  for (const [a, one] of signs)
    for (const [b, two] of signs)
      if (a < b) assert(Math.hypot(...lab(one).map((v, i) => v - lab(two)[i])) > 0.1, `${a} and ${b} look alike`);
  assert.deepEqual(Object.keys(MODES), Object.keys(SIGNS));
});

test("a link that was only seen running is dotted", () => {
  const tree = buildTree(fns, {}, { parts: [{ id: "@service/x", kind: "daemon", name: "x", side: true }] });
  const seen = settle(tree, [["src/web/app.py:main", "@service/x", "connects to", false, true]], new Map());
  assert.deepEqual(seen, [["src/web/app.py:main", "@service/x", "connects to", true]]);
  assert.equal(bundle(seen, [], (id) => id, nodes)[0].line, "seen");
});

import { annotations, edgeZ, nodeZ, obstacles, intersects, Z } from "../src/drawing.js";

test("every focused node in a busy graph clears unrelated arrows and annotations", () => {
  const ids = Array.from({length: 40}, (_,i) => i%4 ? "file"+i : "@lib/"+i);
  const boxes = obstacles(new Map(ids.map((id,i) => [id,{x:i%8*200,y:Math.floor(i/8)*120,w:130,h:50}])), new Map());
  for (const focus of ids) {
    const edges = ids.flatMap((source,i) => [1,5,11,15].map(delta => {
      const target = ids[(i+delta)%ids.length], direct = [source,target].includes(focus);
      const data = { direct, halo: i%2, faint: !direct, word: delta===1 ? "reads" : "calls", spot:.5, label:"4×" };
      const zIndex = edgeZ(data);
      assert.ok(zIndex < nodeZ({focused:true}, 1));
      if (!direct) assert.ok(zIndex < Z.direct);
      return { source, target, id:source+target, data, zIndex, at:t=>[i%8*200+150,Math.floor(i/8)*120+130*t] };
    }));
    const labels = annotations(edges, boxes, 1, null, true, () => 47);
    assert.ok(labels.some(l => l.word === "calls ×3"));
    assert.ok(labels.some(l => l.word === "reads"));
    labels.forEach((label,i) => assert.ok(![...boxes, ...labels.slice(0,i)].some(r => intersects(label,r))));
  }
});

import { foldLibraries, LIBRARIES } from "../src/parts.js";

test("packages fold independently of services, focused users, and new-package attribution", () => {
  const a={id:"@lib/a",name:"a",kind:"library",side:true};
  const b={...a,id:"@lib/b",name:"b",added:{ts:99,agent:"Om",sure:true}};
  const db={id:"@db",kind:"database",side:true};
  const graph={edges:[],layers:{edges:[["app.py:run","@lib/a:call","uses"]]}};
  const folded=foldLibraries([a,b,db],graph,"app.py:run",new Set(),true,true,100);
  assert.equal(folded[0].count,1);
  assert.deepEqual(folded[0].fresh,["b · Om"]);
  assert.equal(folded.find(p=>p.id===b.id).parent,LIBRARIES);
  assert.ok(folded.includes(db) && folded.includes(a));
});

test("glow limits rank hot functions instead of rewarding large folders", () => {
  const list=Array.from({length:50},(_,i)=>({id:String(i),churn:i}));
  assert.deepEqual([...hotSpots(list,[]).keys()],["49","48","47"]);
  assert.equal(hotSpots(list,[],6).size,6);
});

import { placeNote } from "../src/place.js";

test("a question mark on the corner of a node is cut out once, outside the node", () => {
  const rects = new Map([["a", { x: 0, y: 0, w: 100, h: 50 }], ["b", { x: 200, y: 0, w: 100, h: 50 }]]);
  const boxes = obstacles(rects, new Map([["a", { ask: "sure" }], ["b", { ask: "soft" }]]));
  assert.equal(boxes.length, 4);
  boxes.forEach((box, i) => assert(!boxes.slice(0, i).some((r) => intersects(box, r))));
  assert(boxes.some((r) => intersects(r, { x: 101, y: -6, w: 1, h: 1 })));
});

test("a shared label stays on the arrow closest to its node", () => {
  const arrow = (id, far) => ({ id, source: "a", target: id, zIndex: 1, at: (t) => [t * far, 0], data: { word: "calls", spot: 0.5 } });
  const [label] = annotations([arrow("long", 4000), arrow("short", 300), arrow("middle", 900)], [], 1, null, true, () => 40);
  assert.equal(label.word, "calls ×3");
  assert.equal(label.id, "short-word");
});

test("an explanation covers neither what is in focus nor the controls", () => {
  const size = { w: 1400, h: 875 };
  const map = { x: size.w - 236, y: size.h - 196, w: 236, h: 196 };
  for (let x = 0; x < size.w - 180; x += 60)
    for (let y = 60; y < size.h - 60; y += 45) {
      const focus = { x, y, w: 180, h: 60 };
      const spot = placeNote({ note: { w: 300, h: 220 }, size, focus, controls: [map] });
      assert(!spot.over && !intersects(spot, focus) && !intersects(spot, map));
      // Next to the zoom buttons on the left, or at the right edge.
      assert(spot.x === 56 || spot.x + spot.w === size.w - 16);
    }
});

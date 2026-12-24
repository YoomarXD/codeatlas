import { useViewport } from "@xyflow/react";
import { useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { CORNER, fit, onScreen } from "./camera.js";
import { Canvas } from "./canvas.jsx";
import { Prose } from "./code.jsx";
import { Atlas } from "./context.js";
import { Disagree } from "./feedback.jsx";
import { balanced } from "./layout.js";
import { placeNote } from "./place.js";
import { Progress } from "./progress.jsx";
import { bundle } from "./tree.js";
import { ago, api, plural } from "./util.js";

const keyOf = (path) => "block/" + path.join("/");
const url = (what, project, id) => "/api/" + what + "?" + new URLSearchParams({ project, id });

/** Read one level at a time, with one background request in flight. A depth
 * change cancels the pending traversal without throwing away completed levels. */
function useLevels(project, graph, depth, at) {
  const [levels, setLevels] = useState({});
  const pending = useRef(new Set());
  const read = useCallback(
    async (path) => {
      const key = keyOf(path);
      if (pending.current.has(key)) return;
      pending.current.add(key);
      const update = (value) => setLevels((prev) => ({ ...prev, [key]: value }));
      update({ busy: true, since: Date.now() });
      try {
        const blocks = await api(url("sketch", project, graph.id), { path });
        update({ blocks });
      } catch (error) {
        update({ error: error.message, path });
      } finally {
        pending.current.delete(key);
      }
    },
    [project, graph.id],
  );
  const root = levels[keyOf([])];
  const current = levels[keyOf(at)];
  useEffect(() => {
    if (!root) return void read([]);
    if (!root.blocks || depth === "expand" || pending.current.size) return;
    if (Object.values(levels).some((level) => level.error)) return;
    const candidates =
      depth === "next" ? current?.blocks || [] : Object.values(levels).flatMap((level) => level.blocks || []);
    const next = candidates.find((block) => block.ids.length > 1 && !levels[keyOf(block.path)]);
    if (next) read(next.path);
  }, [levels, depth, current, root, read]);
  return { levels, read, current };
}

export function Rough({ size, onReady }) {
  const atlas = useContext(Atlas);
  const { graph, nodes, act, project, registry, on } = atlas;
  const [path, setPath] = useState([]);
  const [wanted, want] = useState(null);
  const [over, hover] = useState(null);
  const { current, read, levels } = useLevels(project, graph, registry.settings.sketchDepth, path);
  const flow = useRef(null);
  const ready = useCallback(
    (instance) => {
      flow.current = instance;
      onReady(instance);
    },
    [onReady],
  );
  const blocks = current?.blocks;
  const wide = size.w / Math.max(1, size.h - 200);
  const { tree, rects, links } = useMemo(() => {
    const tree = new Map(),
      owner = new Map();
    for (const block of blocks || []) {
      const id = keyOf(block.path);
      tree.set(id, { ...block, id, parent: "", children: [], fns: block.ids.map((i) => nodes.get(i)).filter(Boolean) });
      block.ids.forEach((i) => owner.set(i, id));
    }
    const links = bundle(graph.edges, [], (id) => owner.get(id), nodes);
    const items = [...tree.values()].map(({ id }) => ({ id, w: 258, h: 105 }));
    // Room between the blocks, so the arrows that make the shape of the project can be followed.
    const { at } = balanced(
      items,
      links.map((l) => [l.from, l.to]),
      "LR",
      wide,
      72,
    );
    const rects = new Map(items.map((i) => [i.id, { ...at.get(i.id), w: i.w, h: i.h, depth: 1 }]));
    return { tree, rects, links };
  }, [blocks, graph, nodes, wide]);
  useEffect(() => {
    if (wanted && levels[keyOf(wanted)]?.blocks) {
      setPath(wanted);
      want(null);
      hover(null);
    }
  }, [levels, wanted]);
  useEffect(() => {
    if (rects.size && flow.current) {
      const view = fit([...rects.values()], { w: size.w, h: size.h - 100 }, { corner: on("minimap") });
      flow.current.setViewport({ ...view, y: view.y + 85 }, { duration: 0 });
    }
  }, [rects, size, on]);
  if (!blocks)
    return (
      <div className="waiting">
        <Progress error={current?.error} retry={() => read([])} since={current?.since}>
          {`Reading ${plural(graph.nodes.length, "function")} and naming groups…`}
        </Progress>
      </div>
    );
  const faces = new Map();
  for (const [id, block] of tree) {
    const load = levels[id];
    const expand = () => {
      want(block.path);
      if (!load?.blocks) read(block.path);
    };
    faces.set(id, {
      name: block.name,
      icon: "group",
      shape: "box",
      agents: [],
      focused: id === over,
      spot: id === over,
      fill: on("colors") ? "#203c46" : "#1c222d",
      count: block.ids.length,
      sketch: { ...block, expand, load },
      caption: "Generated " + ago(block.ts),
    });
  }
  const drawn = links.map((l) => {
    const direct = [l.from, l.to].includes(over);
    return {
      ...l,
      face: {
        direct,
        faint: !!over && !direct,
        width: 1.5,
        line: "code",
        spot: 0.5,
        pace: "unknown",
        word: on("allwords") || (direct && on("words")) ? "calls" : "",
      },
    };
  });
  const press = (id) => act.go(tree.get(id).ids[0]);
  const back = (to) => {
    setPath(to);
    want(null);
    hover(null);
  };
  const failed = Object.values(levels).find((l) => l.error && !tree.has(keyOf(l.path)));
  const busy = Object.values(levels).find((l) => l.busy);
  return (
    <>
      <Atlas.Provider
        value={{
          ...atlas,
          tree,
          faces,
          links: drawn,
          rough: true,
          picking: false,
          act: { ...act, press, over: hover, fly: ([id]) => press(id) },
        }}
      >
        <Canvas rects={rects} faces={faces} links={on("arrows") ? drawn : []} size={size} onReady={ready} />
      </Atlas.Provider>
      <div className="sketch-heading">
        <strong>Rough sketch</strong> · For eyeballing only. This map is approximate.
        {path.map((index, i) => (
          <button key={i} onClick={() => back(path.slice(0, i))}>
            ‹ {levels[keyOf(path.slice(0, i))].blocks[index].name}
          </button>
        ))}
        <button onClick={() => act.layer("rough", false)}>Exact map</button>
        {!blocks.length && <span>No functions in this snapshot.</span>}
        {busy && <Progress since={busy.since}>Naming groups…</Progress>}
        {failed && <Progress error={failed.error} retry={() => read(failed.path)} />}
      </div>
    </>
  );
}

const NOTE = { w: 300, h: 220 };

export function Explainer({ id, rects, size, playing }) {
  const { graph, project, tree, act, muted, live, open, on, step } = useContext(Atlas);
  const item = tree.get(id);
  const [force, setForce] = useState(false);
  const [attempt, retry] = useState(0);
  const [result, set] = useState(null);
  const [rested, settle] = useState(0);
  const skip = "Skip explanation|" + id;
  const learned = live.muted.some((m) => m.id === skip && m.reason === "wrong");
  const viewport = useViewport();
  useEffect(() => {
    let here = true;
    set(null);
    if (!item) return;
    if (muted.has(skip) && !learned && !force) {
      set({ skipped: true });
      return;
    }
    const timer = setTimeout(() => {
      api(url("explain", project, graph.id), {
        node: id,
        force: force || learned,
        members: item.fns.map((f) => f.id),
      }).then(
        (value) => here && set(value),
        (error) => here && set({ error: error.message }),
      );
    }, 120);
    return () => {
      here = false;
      clearTimeout(timer);
    };
  }, [id, project, graph.id, force, learned, attempt, muted.has(skip)]);
  // The note looks for the best place once the view rests, and before that only if it is in the way.
  useEffect(() => {
    const timer = setTimeout(() => settle((n) => n + 1), 180);
    return () => clearTimeout(timer);
  }, [viewport.x, viewport.y, viewport.zoom, rects, size]);
  const spot = useRef(null);
  const rect = rects.get(id);
  if (!rect || !item || (result?.skipped && muted.has(skip))) return null;
  const seen = (key) => {
    const box = onScreen(viewport, rects.get(key));
    return open.has(key) ? { ...box, h: Math.min(box.h, 42 * viewport.zoom) } : box;
  };
  const focus = seen(id);
  const last = spot.current;
  const place = last?.place;
  const hit =
    place && focus.x < place.x + place.w && place.x < focus.x + focus.w && focus.y < place.y + place.h && place.y < focus.y + focus.h;
  if (!place || hit || last.rested !== rested || last.size !== size) {
    const controls = [];
    if (on("minimap")) controls.push({ x: size.w - CORNER.w, y: size.h - CORNER.h, ...CORNER });
    if (on("stats")) controls.push({ x: size.w - 250, y: 56, w: 250, h: 350 });
    if (playing) controls.push({ x: size.w / 2 - 290, y: size.h - 170, w: 580, h: 170 });
    if (step) controls.push({ x: 60, y: size.h - 100, w: size.w - 296, h: 100 });
    const note = { ...NOTE, w: Math.min(NOTE.w, size.w - 72) };
    spot.current = { rested, size, place: placeNote({ note, size, focus, controls, avoid: [...rects.keys()].map(seen) }) };
  }
  const at = spot.current.place;
  if (at.over) return null;
  // A short note keeps to the edge it is closest to.
  const low = at.y + at.h / 2 > size.h / 2;
  const style = { left: at.x, width: at.w, [low ? "bottom" : "top"]: low ? size.h - at.y - at.h : at.y };
  return (
    <aside className="explainer" aria-label="Explanation" style={style}>
      <strong>{item.name}</strong>
      {!result || result.error ? (
        <Progress error={result?.error} retry={() => retry((n) => n + 1)}>
          Reading code and writing a note…
        </Progress>
      ) : result.skipped ? (
        <div>
          <button className="link" onClick={() => setForce(true)}>
            Explain anyway
          </button>{" "}
          ·{" "}
          <Disagree kind="Skip explanation" node={id}>
            Disagree with skip
          </Disagree>
        </div>
      ) : (
        <>
          <p>
            <Prose from={id}>{result.explanation}</Prose>
          </p>
          <button className="link" onClick={() => act.go(id)}>
            Code and notes
          </button>
        </>
      )}
    </aside>
  );
}

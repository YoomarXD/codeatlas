import { ReactFlowProvider } from "@xyflow/react";
import "@xyflow/react/dist/base.css";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { fit, readable, squeeze } from "./camera.js";
import { Canvas } from "./canvas.jsx";
import { Breadcrumbs, Timeline, Tools } from "./chrome.jsx";
import { Feedback } from "./feedback.jsx";
import { Atlas } from "./context.js";
import { byHour, combine } from "./hours.js";
import { HoverCard, hide, mute, rest, useHover } from "./hover.jsx";
import { boxIcon } from "./icons.jsx";
import { Rough, Explainer } from "./insight.jsx";
import { Progress, useRead } from "./progress.jsx";
import { layout, PRESETS } from "./layout.js";
import { look } from "./look.js";
import { nameIndex } from "./names.js";
import { foldLibraries, LIBRARIES, guests, innerEdges, layerOn, ownerOf, settle, strays, vendored } from "./parts.js";
import { paint, share } from "./paint.js";
import { Panel } from "./panels.jsx";
import { hasPreview, Lightbox } from "./previews.jsx";
import { hotSpots, pace, thickness } from "./signals.js";
import "./style.css";
import { Switches } from "./switches.jsx";
import { Player, Stage } from "./tour.jsx";
import { bundle, buildTree, representative, resolve, ROOT, shownChildren, trail } from "./tree.js";
import { age, api, ms } from "./util.js";
import { useVoice } from "./voice.js";
import { linkWord } from "./words.js";

const start = new URLSearchParams(location.search);
const query = (path, project, id) =>
  `/api/${path}?project=${encodeURIComponent(project)}${id ? "&id=" + id : ""}`;

const NONE = [];
const OUTSIDE = "#1c222d";
// The fill of a box with live status, and what it means.
const TONES = {
  ok: ["#1a4640", "Green: running"],
  warn: ["#5a4025", "Amber: starting"],
  bad: ["#64353a", "Red: needs a look"],
  off: ["#1c222d", "Gray: not running"],
};
const SHAPES = { database: "cylinder", external: "hexagon", service: "box", daemon: "box", files: "box", timer: "pill" };
for (const kind of ["image", "audio", "video", "model", "font", "scene", "material", "page", "data", "config"]) SHAPES[kind] = "sheet";

const calm = matchMedia("(prefers-reduced-motion: reduce)");

/** How wide the column on the right is. The canvas ends where it begins, so it never covers a node. */
const LEGIBLE = 0.5; // Smaller than this, names no longer fit in their boxes.
const NARROW = 900; // Below this there is no room for both, and panels lie over the diagram.
function roomFor(panel, tour, width) {
  if (width <= NARROW) return 0;
  if (tour) return tour.steps.some((s) => s.lines) ? Math.min(520, Math.round(width * 0.38)) : 0;
  if (!panel) return 0;
  return panel.type === "flame" ? Math.min(900, Math.round(width * 0.58)) : 370;
}
function useWindow() {
  const [size, setSize] = useState({ w: innerWidth, h: innerHeight });
  useEffect(() => {
    const look = () => setSize({ w: innerWidth, h: innerHeight });
    addEventListener("resize", look);
    return () => removeEventListener("resize", look);
  }, []);
  return size;
}
/** How far a point is from the middle of the screen, so long flights get more time. */
function away(flow, x, y) {
  const at = flow.flowToScreenPosition({ x, y });
  return Math.hypot(at.x - innerWidth / 2, at.y - innerHeight / 2);
}

/** A suggested reading order: likely entry points first, then what they call. */
function readingOrder(graph, incoming) {
  const next = new Map();
  for (const [a, b] of graph.edges) next.set(a, [...(next.get(a) || []), b]);
  const starts = graph.nodes
    .filter((n) => !n.test && !incoming.has(n.id) && next.has(n.id))
    .sort((a, b) => next.get(b.id).length - next.get(a.id).length);
  const seen = new Set();
  for (const first of starts) {
    const todo = [first.id];
    while (todo.length) {
      const id = todo.pop();
      if (seen.has(id)) continue;
      seen.add(id);
      todo.push(...[...(next.get(id) || [])].reverse());
    }
  }
  return [...seen];
}

/** Where the camera goes for one step of a tour. */
const aimOf = (step) => [step.node, ...step.highlight];

/** The boxes that are already there on the way to something that is not on the map yet. */
function folders(tree, id) {
  const parts = id.split(":")[0].split("/");
  return parts.map((_, i) => parts.slice(0, i + 1).join("/")).filter((path) => tree.has(path));
}

/** Whether nobody has explained a node yet: "sure" for something unrecognized, "soft" for plain code. */
function asks({ fn, part }) {
  if (part) return part.unknown && !part.note ? "sure" : "";
  if (!fn || fn.secret || fn.status === "removed") return "";
  if (fn.guest) return fn.icon === "part" && !fn.note ? "soft" : "";
  return !fn.test && (!fn.note || fn.note.confidence === "low") ? "soft" : "";
}

function ghost(id) {
  const [path, ...name] = id.split(":");
  return {
    id, path, name: name.join(":"), line: 0, status: "removed", draft: false, churn: 0, depth: 0,
    dependencies: [], external: [], shape: "box", icon: "function", technique: "—", complexity: "—",
  };
}

function useData() {
  const [state, setState] = useState({ registry: null, data: null, error: "" });
  const [wanted, setWanted] = useState({ project: start.get("project"), id: null });
  const latest = useRef(state);
  latest.current = state;
  const token = useRef(0);

  const load = useCallback(async (project, id) => {
    const mine = ++token.current;
    setState(s => ({...s, loading:project, error:""}));
    const graph = await api(query("graph", project, id));
    const live = await api(query("live", project, graph.id));
    if (mine === token.current)
      setState((s) => ({ ...s, data: { project, graph, live, following: !id }, error: "", loading:null }));
  }, []);

  const refresh = useCallback(async (again) => {
    const mine = token.current;
    try {
      const registry = await api("/api/projects");
      setState((s) => ({ ...s, registry }));
      const names = registry.projects;
      const project = names.includes(wanted.project)
        ? wanted.project
        : names.includes("CodeAtlas")
          ? "CodeAtlas"
          : names[0];
      const { data } = latest.current;
      if (!project) throw Error("No projects found yet.");
      if (data?.project !== project || (wanted.id ? data.graph.id !== wanted.id : !data.following))
        return await load(project, wanted.id);
      const live = await api(query("live", project, wanted.id));
      if (mine !== token.current) return;
      const moved = live.latest !== data.graph.id || live.notes !== data.graph.noteCount;
      if (!wanted.id && (again === true || moved || live.layers !== data.graph.layers.stamp))
        return await load(project, null);
      setState((s) => {
        // Keep the old object when nothing moved, so an idle dashboard does no layout work.
        const same = JSON.stringify(s.data?.live) === JSON.stringify(live);
        return { ...s, error: "", data: same ? s.data : { ...s.data, live } };
      });
    } catch (error) {
      setState((s) => ({ ...s, error: error.message, loading:null }));
    }
  }, [wanted, load]);

  useEffect(() => {
    refresh();
    const timer = setInterval(refresh, 10000);
    return () => clearInterval(timer);
  }, [refresh]);
  return { ...state, setWanted, refresh, setState };
}

function App() {
  const { registry, data, error, loading, setWanted, refresh, setState } = useData();
  if (!data || !registry)
    return (
      <div className="waiting" role="status">
        <Progress error={error} retry={() => refresh(true)}>Reading the project map…</Progress>
      </div>
    );
  return (
    <ReactFlowProvider key={data.project}>
      <Dashboard {...{ registry, data, error, setWanted, refresh, setState }} />
      {loading && <div className="offline"><Progress>{"Reading "+loading+"…"}</Progress></div>}
    </ReactFlowProvider>
  );
}

function Dashboard({ registry, data, error, setWanted, refresh, setState }) {
  const { project, live, following } = data;
  const [open, setOpen] = useState(() => new Set());
  const [focus, setFocus] = useState(ROOT);
  const [panel, setPanel] = useState(null);
  const [mode, setMode] = useState("hot");
  const [agent, setAgent] = useState(null);
  const [compare, setCompare] = useState(null);
  const [limits, setLimits] = useState({});
  const [spot, setSpot] = useState(null);
  const [disagreement, disagree] = useState(null);
  const mutedKey = JSON.stringify(live.muted.map(f => f.id));
  const muted = useMemo(() => new Set(live.muted.flatMap(f => [f.id, f.kind+"|"+f.node])), [mutedKey]);
  const [finding, setFinding] = useState(false);
  const [tourAt, setTourAt] = useState(-1);
  const [switching, setSwitching] = useState(false);
  const [inner, setInner] = useState(() => new Map()); // What opened boxes from adapters hold
  const [wholes, setWholes] = useState(() => new Set()); // Third-party boxes that show everything
  const [jobs, setJobs] = useState({});
  const [keyboard, setKeyboard] = useState(null);
  const [lights, setLights] = useState(null); // Highlighted by voice
  const [play, setPlay] = useState(null); // A tour an agent sent: { title, steps, at, playing }
  const [picking, setPicking] = useState(false); // The legend picker
  const [large, setLarge] = useState(null); // The picture shown at its full size
  const [over, setOver] = useState(null);
  const timeline = useRead(query("timeline", project), live.latest);
  const steps = timeline.value || NONE;
  const [picked, setPicked] = useState(null); // { hour, id }, where id narrows it to one snapshot
  const [minute, setMinute] = useState(0);
  const scrub = useRef(0);
  const flow = useRef(null);
  const aim = useRef({ ids: null, instant: true });
  const compared = useRef(false); // The next move goes to what changed
  const { settings } = registry;
  const layerKey = JSON.stringify(settings.layers);
  const on = useCallback((key) => layerOn(settings.layers, key), [layerKey]);
  const glow = on("spots");
  const rough = on("rough");
  const explainId = play?.steps[play.at]?.node || lights?.[0] || keyboard || focus;
  const screen = useWindow();
  const room = roomFor(panel, play, screen.w);
  const size = useMemo(() => ({ w: screen.w - room, h: screen.h }), [screen, room]);
  /** What a tour step lights up. Every place of the tour is open from the start, so nothing jumps. */
  const stop = play?.steps[play.at];
  const lit = useMemo(() => (stop ? [stop.node, ...stop.highlight] : lights), [stop, lights]);
  const staged = useMemo(() => (play ? [...new Set(play.steps.flatMap((s) => [s.node, ...s.highlight]))] : lights), [play?.steps, lights]);

  useEffect(() => {
    // Ages on the nodes keep counting while nothing else changes.
    const timer = setInterval(() => setMinute((m) => m + 1), 60000);
    return () => clearInterval(timer);
  }, []);
  useEffect(() => () => clearTimeout(scrub.current), []);

  const hours = useMemo(() => byHour(steps), [steps]);
  /** What changed in the picked hour or snapshot. Comparing two versions takes over from it. */
  const step = useMemo(() => {
    const hour = picked && !compare && hours.find((h) => h.key === picked.hour);
    if (!hour) return null;
    return picked.id ? { ...hour, ...combine(hour.steps.filter((s) => s.id === picked.id)) } : hour;
  }, [picked, hours, compare]);

  const difference = useMemo(() => {
    const before = new Set(data.graph.priorEdges.map((e) => e.join("\n")));
    const now = new Set(data.graph.edges.map((e) => e.join("\n")));
    const minus = (a, b) => [...a].filter((e) => !b.has(e)).map((e) => e.split("\n"));
    return data.graph.priorEdges.length
      ? { added: minus(now, before), removed: minus(before, now) }
      : { added: [], removed: [] };
  }, [data.graph]);

  const { graph, incoming } = useMemo(() => {
    const incoming = new Set(data.graph.edges.map(([, b]) => b));
    let functions = data.graph.nodes.map((n) => ({
      ...n, uncalled: !incoming.has(n.id) && !muted.has("Uncalled|"+n.id),
      by: muted.has("Attribution|"+n.id) ? null : n.by,
      quietSlow: muted.has("Slow function|"+n.id),
      icon: muted.has("Possible secret|"+n.id) ? "function" : n.icon,
    }));
    let { edges } = data.graph;
    if (compare === "both" || compare === "before") {
      functions = [...functions, ...data.graph.removed.map(ghost)];
      edges = [...edges, ...difference.removed];
    }
    if (compare === "before") {
      functions = functions.filter((n) => n.status !== "added");
      edges = data.graph.priorEdges;
    }
    if (step) {
      const here = new Set(functions.map((n) => n.id));
      const lost = [...step.nodes].filter(([id, c]) => c.kind === "removed" && !here.has(id));
      functions = [...functions, ...lost.map(([id]) => ghost(id))];
      const known = new Set(edges.map((e) => e.join("\n")));
      edges = [...edges, ...[...step.removed].filter((k) => !known.has(k)).map((k) => k.split("\n"))];
    }
    const suggestions = Object.fromEntries(Object.entries(data.graph.suggestions).filter(([id]) => !muted.has("Suggested split|"+id)));
    return { graph: { ...data.graph, suggestions, nodes: functions, edges }, incoming };
  }, [data.graph, compare, difference, step, muted]);

  const splits = settings.splits[project];
  const splitKey = JSON.stringify(splits);
  // Adapters draw the project as it is now, also next to an older snapshot.
  const parts = useMemo(() => {
    let shown = graph.layers.nodes.filter((n) => on(n.layer));
    if (on("foldlibs")) shown = foldLibraries(shown, graph, focus, open, on("focuslibs"), on("newlibs"), Date.now()/1000);
    return [...shown, ...strays(shown, graph.layers.edges, graph.nodes)];
  }, [graph, on, focus, open]);
  const own = useMemo(() => vendored(parts, graph.nodes, graph.edges, wholes), [parts, graph, wholes]);
  const inside = useMemo(() => guests(parts, inner), [parts, inner]);
  const nodes = useMemo(() => new Map([...graph.nodes, ...inside.functions].map((n) => [n.id, n])), [graph, inside]);
  const tree = useMemo(
    () => buildTree(graph.nodes, splits, { parts: [...parts, ...inside.boxes], guests: inside.functions, hidden: own.hidden }),
    [graph, splitKey, parts, inside, own],
  );
  const arrows = useMemo(
    () => [...graph.edges, ...settle(tree, [...graph.layers.edges, ...innerEdges(inner)], inner)],
    [graph, tree, inner],
  );
  const names = useMemo(() => nameIndex(tree, graph.edges), [tree, graph]);
  const spots = useMemo(() => hotSpots(data.graph.nodes.filter(n => !muted.has("Hot spot|"+n.id)), data.graph.edges, settings.spotCount), [data.graph, settings.spotCount, muted]);
  const locate = useCallback((id) => resolve(tree, id), [tree]);
  const under = useCallback((id, box) => box === ROOT || trail(tree, id).includes(box), [tree]);
  const title = useCallback(
    (id) => (id.endsWith("::more") ? "more" : tree.get(id)?.name || id || project),
    [tree, project],
  );

  // Everything an alert touches, from the node up to the outermost box.
  const alerted = useMemo(() => {
    const ids = new Set();
    if (!on("alerts")) return ids;
    for (const a of live.alerts) {
      const at = a.node && locate(a.node);
      if (at) for (const id of trail(tree, at)) ids.add(id);
    }
    return ids;
  }, [live.alerts, tree, locate, on]);
  const noted = useMemo(() => {
    const ids = new Set();
    if (!on("notes")) return ids;
    const sent = Object.keys(live.context).filter((id) => live.context[id][0]);
    for (const node of [...live.remarks.map((r) => r.node), ...sent]) {
      const at = locate(node);
      if (at) for (const id of trail(tree, at)) ids.add(id);
    }
    return ids;
  }, [live.remarks, live.context, tree, locate, on]);

  const degree = useMemo(() => {
    const count = new Map();
    for (const [a, b] of arrows)
      for (const id of [a, b])
        for (const step of trail(tree, id)) count.set(step, (count.get(step) || 0) + 1);
    return count;
  }, [arrows, tree]);

  const presetFor = useCallback(
    (id) => {
      const chosen = settings.layout || settings.layouts[project]?.[id];
      if (chosen) return chosen;
      // Someone else's codebase is a list to look things up in. With all its arrows it is a hairball.
      const outside = id.startsWith("@") && !tree.get(id)?.part?.holds;
      return outside && (id.startsWith("@bin/") || tree.get(id)?.children.length > 24) ? "condensed" : "LR";
    },
    [settings, project, tree],
  );
  const layoutKey = settings.layout + JSON.stringify(settings.layouts[project]);
  const pinned = useMemo(() => new Set([...open, ...trail(tree, focus)]), [open, focus, tree]);

  // Only the running calls that exist change the arrows, not every new timing.
  const observed = compare === "before" ? [] : live.edges;
  const observedKey = observed.map(([a, b]) => a + b).join();
  const { shown, rep } = useMemo(() => {
    const rank = (id) =>
      (pinned.has(id) ? 1e9 : 0) + (alerted.has(id) ? 1e8 : 0) +
      // A service the project needs has few arrows, and still matters more than one more package.
      (tree.get(id)?.part?.service || id === "@run" ? 1e4 : 0) + (degree.get(id) || 0);
    // While something is highlighted, the boxes around it show little else.
    const near = new Map();
    for (const id of (staged || []).map(locate))
      for (const step of id ? trail(tree, id) : []) {
        const { parent } = tree.get(step);
        if (parent !== ROOT) near.set(parent, (near.get(parent) || new Set()).add(step));
      }
    const first = new Set([...near.values()].flatMap((s) => [...s]));
    const few = Object.fromEntries([...near].map(([id, s]) => [id, s.size]));
    const shown = shownChildren(tree, open, (id) => rank(id) + (first.has(id) ? 1e10 : 0), { ...limits, ...few });
    return { shown, rep: representative(tree, open, shown) };
  }, [tree, open, limits, pinned, alerted, degree, staged, locate]);
  const within = useCallback((a, b) => under(a, b) || under(b, a), [under]);
  const shape = useMemo(() => bundle(arrows, observed, rep, nodes, within), [arrows, rep, nodes, observedKey]);
  const rects = useMemo(
    () => layout(tree, open, shown, shape, presetFor, screen.w/Math.max(1,screen.h-105)),
    [tree, open, shown, shape, layoutKey, screen],
  );

  const hovered = useHover()?.key;
  const spotted = useMemo(() => {
    if (!spot) return null;
    const at = locate(spot);
    return at && rep(at);
  }, [spot, rep, locate]);

  /** The node that was clicked. Its arrows stay lit, each with a word for what it does. */
  const chosen = useMemo(() => {
    if (!panel || !["function", "box"].includes(panel.type)) return null;
    const at = locate(panel.id);
    return at && !open.has(at) ? rep(at) : null;
  }, [panel, locate, rep, open]);

  const active = useMemo(() => new Set([chosen, keyboard, over, hovered, spotted,
    ...(lit || []).map(id => locate(id)).filter(Boolean).map(rep)].filter(Boolean)),
    [chosen, keyboard, over, hovered, spotted, lit, locate, rep]);

  // Tightly packed boxes leave no room for arrows, so theirs wait until a box is pointed at.
  const quiet = useMemo(() => {
    const packed = (link) => {
      const [a, b] = [link.from, link.to].map((id) =>
        id.endsWith("::more") ? [...trail(tree, id.slice(0, -6)), id] : trail(tree, id),
      );
      let i = 0;
      while (i < a.length && a[i] === b[i]) i++;
      // Boxes at the edge stand close together too, and so does what is in them.
      const far = (path) => !i && tree.get(path[0])?.part?.side;
      if ((far(a) && (far(b) || a.length > 1)) || (far(b) && b.length > 1)) return true;
      // Every box the arrow would cross on its way, from the one around both ends to each end.
      const crossed = [i ? a[i - 1] : ROOT, ...a.slice(i, -1), ...b.slice(i, -1)];
      return crossed.some((id) => ["condensed", "grouped"].includes(presetFor(id)));
    };
    return new Set(shape.filter(packed).map((link) => link.id));
  }, [shape, tree, layoutKey]);
  const bundled = useMemo(() => bundle(arrows, observed, rep, nodes, within), [arrows, live.edges, rep, nodes, compare]);

  const links = useMemo(() => {
    const plus = step ? step.added : new Set(difference.added.map((e) => e.join("\n")));
    const minus = step ? step.removed : new Set(difference.removed.map((e) => e.join("\n")));
    const lights = lit && new Set(lit.map((id) => locate(id)).map((id) => id && rep(id)));
    return bundled.map((link) => {
      const keys = [...link.pairs.keys()];
      const halo =
        (compare || step) &&
        (keys.some((k) => minus.has(k)) ? "removed" : keys.some((k) => plus.has(k)) ? "added" : "");
      const touches = (id) => link.from === id || link.to === id;
      const direct = active.has(link.from) || active.has(link.to);
      const selected = panel?.type === "edge" && panel.id === link.id;
      const between = lights && lights.has(link.from) && lights.has(link.to);
      const picked = (chosen && touches(chosen)) || (keyboard && touches(keyboard));
      const says = on("allwords") || (on("words") && (picked || between));
      const packed = quiet.has(link.id);
      return {
        ...link,
        face: {
          pace: on("colors") && ![...link.pairs.values()].some(p => nodes.get(p.b)?.quietSlow) ? pace(link.p95, graph.slow)[0] : "unknown",
          width: thickness(link.calls),
          line: link.line,
          halo,
          faint: active.size ? !direct && !selected : !!step && !halo,
          selected,
          hidden: packed && !direct && !selected && !halo,
          direct,
          far: !direct && !selected && [link.from, link.to].some((id) => tree.get(id)?.part?.side || id === "::more"),
          word: says ? linkWord(link, nodes) : "",
          // Labels sit toward the far end, where the arrows of one node have spread out.
          spot: picked ? (link.from === chosen ? 0.58 : 0.42) : 0.5,
          label: on("numbers") && link.calls ? `${link.calls.toLocaleString()}×  ${ms(link.p95)}` : "",
        },
      };
    });
  }, [active, bundled, quiet, graph.slow, rep, hovered, over, panel, compare, difference, step, lit, chosen, nodes, locate, on]);

  const faces = useMemo(() => {
    const result = new Map();
    const view = compare ? "changes" : step ? "step" : mode;
    const lights = lit && new Set(lit.map((id) => locate(id)).map((id) => id && rep(id)));
    const near = hovered && new Set([hovered]);
    if (near)
      for (const l of links) {
        if (l.from === hovered) near.add(l.to);
        if (l.to === hovered) near.add(l.from);
      }
    for (const [id, rect] of rects) {
      const item = tree.get(id);
      if (!item) {
        const { hidden } = shown.get(id.slice(0, -6));
        result.set(id, { focused: active.has(id), name: "more", icon: "more", shape: "box", fill: "#161b24", why: "", agents: [], count: hidden });
        continue;
      }
      const isOpen = open.has(id);
      const { part } = item;
      const status = live.parts[id];
      const sent = live.context[id];
      const mine = item.fns.filter((f) => !f.guest);
      let [fill, why] = paint(mine, view, live, graph.slow, step?.nodes, on("uncalledshade"));
      if (status?.tone in TONES) [fill, why] = TONES[status.tone];
      else if (id.startsWith("@") || !item.fns.length) [fill, why] = [OUTSIDE, ""];
      if (!on("colors")) [fill, why] = [OUTSIDE, "Colors are switched off"];
      const changed = step && item.fns.map((f) => step.nodes.get(f.id)?.kind).filter(Boolean);
      const hottest = item.fns.reduce((top, f) => {
        const s = spots.get(f.id);
        return s && s.heat > (top?.heat || 0) ? s : top;
      }, null);
      const { by } = item;
      result.set(id, {
        name: item.name,
        icon: boxIcon(item),
        shape: item.fn?.shape || part?.shape || SHAPES[part?.kind] || "box",
        fill,
        why,
        open: isOpen,
        agents: on("colors") ? share(item.fns) : [],
        side: !!part?.side && !isOpen,
        gray: !active.has(id) && (!!part?.gray || (item.fns.length > 0 && item.fns.every((f) => f.gray || own.gray.has(f.id)))),
        fresh: !!item.fn?.fresh,
        tone: status?.tone,
        busy: !!jobs[id]?.since,
        newPackages: part?.fresh,
        caption: status?.text || part?.caption || item.fn?.caption,
        // An open box offers its own diagram, or the rest of a third-party codebase.
        project: part?.project,
        whole: part?.partial && (part.holds?.length || part.source || part.kind === "binary") ? (wholes.has(id) ? "all" : "used") : null,
        who: by && {
          name: by.agent,
          label: `${by.agent || "Unknown"}${by.agent && (by.file || !by.sure) ? "?" : ""} ${age(by.ts)}`,
        },
        lit: changed?.length ? ["removed", "added", "changed"].find((k) => changed.includes(k)) : "",
        unlit: !active.has(id) && !!step && !changed.length && !isOpen,
        hottest,
        heat: glow && !step && !compare && hottest ? hottest.heat : 0,
        count: id === LIBRARIES ? part.count : item.fn ? 0 : (part?.opens && part.count) || item.fns.length || item.children.length,
        draft: item.fns.some((f) => f.draft),
        alert: alerted.has(id),
        note: noted.has(id),
        waiting: on("notes") && !!sent?.[1],
        ask: !on("notes") || isOpen ? "" : asks(item),
        depth: rect.depth,
        crowded: !!graph.suggestions[id] && splits?.[id] === undefined,
        focused: active.has(id),
        selected: panel?.id === id,
        spot: spotted === id || !!lights?.has(id),
        faint: !active.has(id) && (
          (agent && !item.fns.some((f) => f.by?.agent === agent)) ||
          (near && !near.has(id) && !isOpen) ||
          (lights && !near && !lights.has(id) && !isOpen) ||
          (spotted && spotted !== id && !isOpen)),
      });
    }
    return result;
  }, [active, rects, tree, shown, open, mode, compare, live, graph, alerted, noted, panel, agent, hovered, links, spotted, splitKey, step, spots, glow, minute, on, own, wholes, jobs, lit]);

  const flight = useRef(null); // Where the camera is going, until it is there
  const fly = useCallback(
    (ids, instant) => {
      const list = (ids || [...rects.keys()]).filter((id) => rects.has(id));
      if (!list.length || !flow.current) return;
      rest();
      const boxes = list.map((id) => rects.get(id));
      // Only what is asked for has to stay clear of the mini map: these nodes, or what an open box holds.
      const inner = list.flatMap((id) => (open.has(id) ? [...rects].filter(([k]) => !open.has(k) && k !== id && under(k, id)).map(([, r]) => r) : [rects.get(id)]));
      const stage = play ? { w: size.w, h: size.h - 150 } : size; // The player sits at the bottom.
      const next = fit(boxes, stage, { corner: on("minimap") && !play, inner });
      const middle = [(stage.w / 2 - next.x) / next.zoom, (stage.h / 2 - next.y) / next.zoom];
      pushed.current = null;
      const duration = instant || calm.matches ? 0 : Math.min(900, 380 + away(flow.current, ...middle) / 6);
      // A busy page starts the move late, so its end counts and not the clock. The limit is for a
      // move that something else cut short.
      const mine = { view: next, until: performance.now() + duration + 1000 };
      flight.current = mine;
      const done = flow.current.setViewport(next, { duration });
      done.then(() => {
        if (flight.current === mine) flight.current = null;
      });
      return done;
    },
    [rects, size, open, under, on, !play],
  );
  /** A panel opens or closes. What was on screen stays there: it moves over, or shrinks a little. */
  const pushed = useRef(null);
  const before = useRef(size);
  useLayoutEffect(() => {
    const from = before.current;
    before.current = size;
    if (rough || !flow.current || from.w === size.w || from.h !== size.h || aim.current) return;
    // A panel can open while the camera is still on its way. Then the destination counts.
    const now = flow.current.getViewport();
    const view = performance.now() < flight.current?.until ? flight.current.view : now;
    flight.current = null;
    const back = pushed.current;
    pushed.current = null;
    let next = view;
    if (size.w < from.w) {
      const leaves = [...rects].filter(([id]) => !open.has(id));
      const keep = panel?.id && rects.get(chosen);
      // Around a clicked node, its neighbors matter and the rest can go, so the text stays large.
      const near = keep && new Set([chosen, ...links.flatMap((l) => (l.from === chosen ? [l.to] : l.to === chosen ? [l.from] : []))]);
      const boxes = leaves.filter(([id]) => !near || near.has(id)).map(([, r]) => r);
      next = keep ? squeeze(view, boxes, from, size, keep, 0.8)
        : fit([...rects.values()], size, { corner:on("minimap"), inner:boxes });
      // Too much is open to read all of it at once. The box that was opened then matters most.
      if (!keep && next.zoom < LEGIBLE && focusBox && rects.has(focusBox))
        next = fit([rects.get(focusBox)], size, { corner:on("minimap"), inner:leaves.filter(([id]) => under(id,focusBox)).map(([, r]) => r) });
      if (next !== view) pushed.current = { view: back?.view || view, w: back?.w || from.w };
    } else if (back && size.w >= back.w) next = back.view;
    else pushed.current = back;
    if (next !== now) flow.current.setViewport(next, { duration: calm.matches ? 0 : 260 });
  }, [size]);
  // Move the camera only after an action asked for it, never on a background refresh.
  useEffect(() => {
    if (!aim.current || rough) return;
    const { ids, instant } = aim.current;
    aim.current = null;
    const found = ids && ids.map((id) => rep(id) && (rects.has(id) ? id : rep(id))).filter(Boolean);
    if (!aim.current && found && compared.current) {
      // The changes can be far apart. Show as many of them as stay readable, by the file they are in.
      compared.current = false;
      const files = new Map();
      for (const id of new Set(found)) files.set(tree.get(id)?.parent, [...(files.get(tree.get(id)?.parent) || []), id]);
      const groups = [...files.values()].map((list) => list.map((id) => ({ ...rects.get(id), id })));
      const best = readable(groups, size).map((r) => r.id);
      return fly(best.length ? best : null, instant);
    }
    fly(found, instant);
  });

  // A removed list item never reports that the mouse left it.
  useEffect(() => setSpot(null), [panel, live.alerts]);

  /** Fetch what a box from an adapter opens to. */
  const token = useRef(new Map());
  const enter = useCallback(
    async (id, whole) => {
      const mine = Symbol();
      token.current.set(id,mine);
      const update = job => setJobs(old => {
        const next={...old};
        if (job) next[id]=job;
        else delete next[id];
        return next;
      });
      update({since:Date.now(),whole});
      try {
        const level = await api(`/api/box?${new URLSearchParams({ project, id, ...(whole ? { whole: 1 } : {}) })}`);
        if (mine !== token.current.get(id)) return null;
        update(null);
        setInner((old) => {
          const next = new Map(old).set(id, level);
          // A single folder on the way was skipped, so it counts as open too.
          for (const b of level.wrap || []) next.set(b.id, { ...level, nodes: [], boxes: [], edges: [], links: [], wrap: [] });
          return next;
        });
        return level;
      } catch (error) {
        if (mine === token.current.get(id)) update({error:error.message,whole});
        return null;
      }
    },
    [project],
  );
  // Names in a binary change while agents work, and another project moves on. Follow what is open.
  const versions = JSON.stringify(Object.values(live.parts).map((p) => p.stamp));
  const seen = useRef("");
  useEffect(() => {
    const now = graph.layers.stamp + versions;
    const before = seen.current;
    seen.current = now;
    if (!before || before === now || !inner.size) return;
    for (const [id, level] of inner) {
      const owner = ownerOf(graph.layers.nodes, id);
      if (!owner) setInner((old) => new Map([...old].filter(([key]) => key !== id)));
      else if (!level.wrap || level.nodes.length || level.boxes.length) enter(id, wholes.has(owner.id));
    }
  }, [versions, graph.layers.stamp]);

  const onReady = useCallback((instance) => {
    flow.current = instance;
  }, []);

  const focusBox = useMemo(() => {
    const path = trail(tree, focus).filter((id) => open.has(id));
    return path.at(-1) ?? ROOT;
  }, [tree, focus, open]);

  const act = {
    disagree,
    keyboard(id) {
      if (!id?.endsWith("::more")) setKeyboard(id);
    },
    panel(value) {
      setPanel(value);
      setLarge(null);
      if (!value) setTourAt(-1);
    },
    /** The details of a node, with the note box open. */
    compose(id) {
      setFocus(id);
      setPanel({ type: tree.get(id)?.fn ? "function" : "box", id, compose: true });
    },
    legend: () => {
      act.pick(false);
      setPanel({ type: "legend" });
    },
    enlarge: setLarge,
    /** Somebody moved the view by hand, so closing a panel leaves it where it is. */
    moved() {
      flight.current = null;
      pushed.current = null;
    },
    /** The legend picker: a click only says what a look means, until Esc or another click on its button. */
    pick(value = !picking) {
      setPicking(value);
      mute(value);
      if (value) setPanel(null);
    },
    /** Move within a tour, pause it, or end it with null. */
    play(change) {
      if (!change) {
        setPlay(null);
        return;
      }
      const next = { ...play, ...change };
      setPlay(next);
      if (next.at !== play.at) aim.current = { ids: aimOf(next.steps[next.at]) };
    },
    /** Open every place of a tour first, so between steps only the camera moves. */
    begin(title, steps) {
      setKeyboard(null);
      if (rough) act.layer("rough",false);
      hide();
      act.pick(false);
      setPanel(null);
      setLights(null);
      setTourAt(-1);
      const places = steps.flatMap((s) => [s.node, ...s.highlight]).map(locate).filter(Boolean);
      setOpen((s) => new Set([...s, ...places.flatMap((id) => trail(tree, id).slice(0, -1))]));
      setPlay({ title, steps, at: 0, playing: true });
      aim.current = { ids: aimOf(steps[0]) };
    },
    spot: setSpot,
    fly,
    over: setOver,
    /** Switch a layer at once, then remember it. */
    layer(key, value = !on(key)) {
      if (key === "rough") {
        setSwitching(false);
        setOver(null);
        setKeyboard(null);
        if (value) { setPanel(null); setLights(null); setPlay(null); setCompare(null); }
        else aim.current = {ids:focus ? [focus] : null,instant:true};
      }
      if (key==="foldlibs" || key==="focuslibs") aim.current={ids:focus ? [focus] : null};
      const layers = { ...settings.layers, [key]: value };
      setState((s) => ({ ...s, registry: { ...s.registry, settings: { ...s.registry.settings, layers } } }));
      act.settings({ layer: key, on: value });
    },
    switches: () => setSwitching((s) => !s),
    mode: (m) => {
      setMode(m);
      setAgent(null);
    },
    filter: (name) => {
      setAgent(name);
      setMode(name ? "agents" : "hot");
    },
    zoom(by) {
      flight.current = null;
      flow.current.zoomTo(flow.current.getZoom() * by, { duration: 180 });
    },
    press(id) {
      setKeyboard(null);
      if (id.endsWith("::more")) {
        const box = id.slice(0, -6);
        setLights(null);
        setLimits((l) => ({ ...l, [box]: (l[box] || 90) + 90 }));
        aim.current = { ids: box ? [box] : null };
        return;
      }
      const { fn, part, children } = tree.get(id);
      if (on("focuslibs") && on("foldlibs") && !id.startsWith("@") && open.has(LIBRARIES))
        setOpen(s => new Set([...s].filter(o => !trail(tree,o).includes(LIBRARIES))));
      if (fn || (part && !part.opens && !children.length)) {
        setFocus(id);
        setPanel({ type: fn ? "function" : "box", id });
        setLarge(part?.kind === "image" && on("previews") && hasPreview(part) ? id : null);
      } else act.open(id);
    },
    async open(id) {
      const { part } = tree.get(id);
      if (part?.opens && !inner.has(id)) {
        hide();
        const level = await enter(id, wholes.has(ownerOf(graph.layers.nodes, id)?.id));
        if (!level) return setPanel({ type: "box", id });
        for (const b of level.wrap || []) setOpen((s) => new Set(s).add(b.id));
      }
      // A service with one folder in it opens in one click.
      const [only, more] = tree.get(id).children;
      if (part?.holds && only && !more && tree.get(only).kind === "folder") setOpen((s) => new Set(s).add(only));
      setOpen((s) => new Set(s).add(id));
      setFocus(id);
      aim.current = { ids: [id] };
    },
    fold(id) {
      hide();
      setOpen((s) => new Set([...s].filter((o) => !trail(tree, o).includes(id))));
      const { parent } = tree.get(id);
      setFocus(parent);
      aim.current = { ids: parent ? [parent] : null };
    },
    /** Show all of a third-party codebase with the unused parts grayed out, or only the used parts. */
    async whole(id) {
      const show = !wholes.has(id);
      if (tree.get(id).part.opens) {
        const level = await enter(id, show);
        if (!level) return;
        setInner((old) => new Map([...old].filter(([key]) => key === id || !key.startsWith(id + "/") || level.wrap?.some((b) => b.id === key))));
        for (const b of level.wrap || []) setOpen((s) => new Set(s).add(b.id));
      }
      setWholes((s) => {
        const next = new Set(s);
        if (show) next.add(id);
        else next.delete(id);
        return next;
      });
      setOpen((s) => new Set(s).add(id));
      setFocus(id);
      aim.current = { ids: [id] };
    },
    unlight() {
      aim.current = { ids: lights };
      setLights(null);
    },
    /** Light up several parts, open the way to them and bring them all on screen. */
    light(ids) {
      setKeyboard(null);
      if (rough) act.layer("rough",false);
      const found = ids.map(locate).filter(Boolean);
      hide();
      setLights(found.length ? found : null);
      if (!found.length) return;
      setPanel(null);
      setOpen((s) => new Set([...s, ...found.flatMap((id) => trail(tree, id).slice(0, -1))]));
      aim.current = { ids: found };
    },
    /** Close everything below a box on the current path, and look at that box. */
    up(id) {
      hide();
      setOpen((s) => new Set([...s].filter((o) => o === id || !trail(tree, o).includes(id))));
      setFocus(id);
      aim.current = { ids: id ? [id] : null };
    },
    async home() {
      hide();
      // Keep the old diagram mounted for the entire zoom-out. Only then fold it.
      if (!rough && open.size && !calm.matches) {
        const arrived = await fly(null);
        if (arrived === false) return;
      }
      setKeyboard(null);
      setOver(null);
      if (rough) act.layer("rough",false);
      setOpen(new Set());
      setFocus(ROOT);
      setPanel(null);
      setTourAt(-1);
      setLights(null);
      setPlay(null);
      setLarge(null);
      aim.current = { ids: null };
    },
    /** Open every box on the way to a part of the code, fly to it, and show its details. */
    go(target) {
      setKeyboard(null);
      if (rough) act.layer("rough",false);
      const id = locate(target);
      if (!id) return;
      hide();
      setSpot(null);
      setLights(null);
      setPlay(null);
      setLarge(null);
      const item = tree.get(id);
      const path = trail(tree, id);
      // Something with nothing in it is shown, not opened.
      setOpen((s) => new Set([...s, ...(item.children.length ? path : path.slice(0, -1))]));
      setFocus(id);
      setPanel({ type: item.fn ? "function" : "box", id });
      aim.current = { ids: [id] };
    },
    async tour() {
      const list = readingOrder(graph, incoming);
      if (!list.length) return;
      const at = (tourAt + 1) % list.length;
      setTourAt(at);
      act.go(list[at]);
    },
    compare(value) {
      setKeyboard(null);
      if (rough) act.layer("rough",false);
      setPicked(null);
      setCompare(value);
      setPanel(value ? { type: "compare" } : null);
      if (!value) return;
      // Open the way to a few changed files, and zoom to what changed in them.
      const touched = [...data.graph.nodes.filter((n) => n.status).map((n) => n.id), ...data.graph.removed];
      const files = [...new Set(touched.map((id) => id.split(":")[0]))].slice(0, 6);
      const near = touched.filter((id) => files.includes(id.split(":")[0]));
      if (!compare) {
        setOpen(new Set(files.flatMap((f) => (tree.has(f) ? trail(tree, f) : near.filter((id) => id.startsWith(f + ":")).flatMap((id) => folders(tree, id))))));
        setFocus(ROOT);
      }
      compared.current = near.length > 0;
      aim.current = { ids: near.length ? near : null };
    },
    project: (name) => setWanted({ project: name, id: null }),
    /** Light up what changed in an hour, or in one snapshot of it, and show the code as of then. */
    step(hour, id) {
      clearTimeout(scrub.current);
      if (!hour) return act.latest();
      if (compare) setPanel(null);
      setCompare(null);
      setPicked({ hour: hour.key, id });
      const target = id ?? hour.steps.at(-1).id;
      // The lights follow the mouse at once. The older code loads when it rests.
      scrub.current = setTimeout(() => setWanted({ project, id: target === live.latest ? null : target }), 160);
    },
    latest() {
      clearTimeout(scrub.current);
      setPicked(null);
      setPanel((p) => (p?.type === "step" ? null : p));
      setWanted({ project, id: null });
    },
    async adapter(name, value) {
      await act.settings({ adapter: name, on: value });
      refresh();
    },
    async settings(change) {
      const saved = await api("/api/settings", change);
      setState((s) => ({ ...s, registry: { ...s.registry, settings: saved } }));
    },
    layout(preset) {
      aim.current = null;
      act
        .settings(settings.layout ? { layout: preset } : { project, box: focusBox, layout: preset })
        .then(() => {
          aim.current = { ids: focusBox ? [focusBox] : null };
        });
    },
    nextLayout(id) {
      hide();
      const next = PRESETS[(PRESETS.indexOf(presetFor(id)) + 1) % PRESETS.length];
      setFocus(id);
      act
        .settings(settings.layout ? { layout: next } : { project, box: id, layout: next })
        .then(() => {
          aim.current = { ids: [id] };
        });
    },
    async split(id, groups) {
      await act.settings({ project, box: id, split: groups });
      setPanel(null);
      if (groups) act.open(id);
    },
    async dismiss(id) {
      hide();
      await api(`/api/alerts/${id}/dismiss`, {});
      refresh();
    },
    async unremark(id) {
      await api(`/api/remarks/${id}/delete`, {});
      refresh();
    },
  };

  // Read when the view stands still, so it tells where an earlier command really led.
  const screenNow = useRef(null);
  screenNow.current = () => ({
    project, snapshot: following ? "latest" : data.graph.id, coloring: mode, rough, focus: focus || "everything", panel,
    lit: lit || [],
    tour: play && { title: play.title, stop: play.at + 1, of: play.steps.length, playing: play.playing, ...stop },
  });
  useVoice(registry.adapters.some((a) => a.name === "voice" && a.on && !a.problem), project, (command) => {
    if (command.action === "layer") {
      if (command.layer === "rough" && !command.on) aim.current={ids:null,instant:true};
      const layers = { ...settings.layers, [command.layer]: command.on };
      return setState((s) => ({ ...s, registry: { ...s.registry, settings: { ...s.registry.settings, layers } } }));
    }
    if (command.action === "look") return on("pictures") && look(command, () => screenNow.current());
    if (command.project !== project) act.project(command.project);
    else if (command.action === "tour") act.begin(command.title, command.steps);
    else if (command.action === "highlight") act.light(command.ids);
    else if (command.action === "focus") act.go(command.ids[0]);
  });

  // A link from Grafana or a notification names the node to show.
  const linked = useRef(start.get("node"));
  useEffect(() => {
    if (!linked.current || start.get("project") !== project) return;
    act.go(linked.current);
    linked.current = null;
  });

  const keys = useRef(null);
  keys.current = (e) => {
    if (e.key === "Escape") {
      hide();
      if (disagreement) disagree(null);
      else if (picking) act.pick(false);
      else if (large) setLarge(null);
      else if (play) act.play(play.asking && !play.playing ? { asking: null } : null);
      else if (switching) setSwitching(false);
      else if (panel) setPanel(null);
      else if (lights) act.unlight();
      else if (picked) act.latest();
      return;
    }
    if (e.target.closest("input,textarea,select") || e.ctrlKey || e.metaKey || e.altKey) return;
    if (play && !e.target.closest(".track")) {
      if (e.key.toLowerCase() === "q") {
        e.preventDefault();
        return act.play({ playing: false, asking: performance.now() });
      }
      const to = { ArrowLeft: play.at - 1, ArrowRight: play.at + 1 }[e.key];
      if (to != null || (e.key === " " && !e.target.closest("button"))) {
        e.preventDefault();
        if (to == null) act.play({ playing: !play.playing });
        else if (play.steps[to]) act.play({ at: to, playing: false });
        return;
      }
    }
    if (disagreement) return;
    const run = {
      "+": () => act.zoom(1.35),
      "=": () => act.zoom(1.35),
      "-": () => act.zoom(1 / 1.35),
      f: () => fly(null),
      h: act.home,
      home: act.home,
      u: () => {
        const parent = trail(tree, focus).at(-2);
        if (parent) act.up(parent);
        else act.home();
      },
      l: act.switches,
      d: () => act.pick(),
      "/": () => setFinding(true),
      "?": () => setPanel({ type: "keys" }),
    }[e.key.toLowerCase()];
    if (run) {
      e.preventDefault();
      run();
    }
  };
  useEffect(() => {
    const listen = (e) => keys.current(e);
    addEventListener("keydown", listen);
    return () => removeEventListener("keydown", listen);
  }, []);

  const diagram = () => {
    const ids = [...rects.keys()].filter((id) => !open.has(id));
    const text = (id) => title(id).replace(/["\n[\]]/g, "_");
    return [
      "flowchart LR",
      ...ids.map((id, i) => `  N${i}["${text(id)}"]`),
      ...links.map((l) => `  N${ids.indexOf(l.from)} ${{ draft: "-. draft .->", seen: "-.->", code: "-->" }[l.line]} N${ids.indexOf(l.to)}`),
    ].join("\n");
  };

  const tour = { on: tourAt >= 0, at: tourAt, list: tourAt >= 0 ? readingOrder(graph, incoming) : [] };
  const value = {
    registry, project, graph, live, following, muted, nodes, tree, faces, links, open, focus, focusBox, panel, mode,
    agent, compare, difference, tour, act, locate, under, title, presetFor, diagram,
    names, spots, hours, step, picked, on, arrows, inner, own, lights, picking, refresh,
  };
  return (
    <Atlas.Provider value={value}>
      <main style={{ "--room": room + "px" }} className={[(mode !== "hot" || step || compare) && on("quietmodes") && "quiet-mode", panel && "paneled", play && "touring", picking && "picking", ...["icons", "labels", "authors"].map((k) => !on(k) && "no-" + k)].filter(Boolean).join(" ")}>
        <div className="canvas">
          {rough ? <Rough key={graph.id} size={size} onReady={onReady} /> :
            <Canvas rects={rects} faces={faces} links={on("arrows") ? links : NONE} size={size} onReady={onReady} />}
          {!rough && following && on("explainer") && explainId && tree.has(explainId) && explainId !== LIBRARIES &&
            <Explainer key={explainId+":"+graph.id} id={explainId} rects={rects} size={size} playing={!!play} />}
          {Object.keys(jobs).length > 0 && <div className="job-list">{Object.entries(jobs).map(([id,job]) =>
            <Progress key={id} since={job.since} error={job.error && title(id)+" · "+job.error}
              retry={() => inner.has(id) ? (job.whole !== wholes.has(id) ? act.whole(id) : enter(id,job.whole)) : act.open(id)}>
              {"Reading "+title(id)+"…"}
            </Progress>)}</div>}
        </div>
        {!rough && <Breadcrumbs />}
        <Tools finding={finding} setFinding={setFinding} switching={switching} />
        {switching && <Switches />}
        {on("hours") && !play && (timeline.value ? <Timeline /> :
          <div className="offline"><Progress error={timeline.error} retry={timeline.retry}>Reading history…</Progress></div>)}
        {play && room > 0 && <Stage step={stop} />}
        {play && <Player tour={play} />}
        {picking && (
          <button type="button" className="lights" onClick={() => act.pick(false)}>
            Click anything to see what its look means <kbd>Esc</kbd>
          </button>
        )}
        {large && <Lightbox id={large} />}
        {lights && (
          <button type="button" className="lights" onClick={() => act.unlight()}>
            {lights.length} highlighted <kbd>Esc</kbd>
          </button>
        )}
        <Panel value={panel} />
        <HoverCard />
        {disagreement && <Feedback finding={disagreement} />}
        {!graph.nodes.length && !parts.length && <div className="waiting">No functions found in this project.</div>}
        {error && (
          <div className="offline" role="status">
            <Progress error={error} retry={() => refresh(true)} />
          </div>
        )}
      </main>
    </Atlas.Provider>
  );
}

createRoot(document.getElementById("root")).render(<App />);

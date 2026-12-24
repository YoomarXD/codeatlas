import {
  Background, BaseEdge, EdgeLabelRenderer, Handle, MiniMap, Position, ReactFlow, useReactFlow, useViewport,
} from "@xyflow/react";
import { ChevronDown, Eye, EyeOff, Hourglass, Info, LayoutGrid, Lightbulb, SquareArrowOutUpRight } from "lucide-react";
import { memo, useContext, useEffect, useMemo, useRef, useState } from "react";
import { CORNER, onScreen } from "./camera.js";
import { BoxCard, EdgeCard } from "./cards.jsx";
import { Progress } from "./progress.jsx";
import { plural, stamp } from "./util.js";
import { Atlas } from "./context.js";
import { annotations, cutouts, edgeZ, nodeZ, obstacles, Z } from "./drawing.js";
import { Dictionary } from "./dictionary.jsx";
import { hide, follow, leave, pin, showSoon, tip } from "./hover.jsx";
import { AgentIcon, agentColor, KindIcon } from "./icons.jsx";
import { KIND_COLORS } from "./paint.js";
import { dashes, PACES } from "./signals.js";
import { trail } from "./tree.js";


const REDUCED = matchMedia("(prefers-reduced-motion: reduce)");
const TWEEN = 340;

function Stripe({ agents }) {
  if (!agents.length) return null;
  const total = agents.reduce((n, [, c]) => n + c, 0);
  let at = 0;
  const stops = agents.map(([name, c]) => {
    const from = at;
    at += (100 * c) / total;
    return `${agentColor(name)} ${from}% ${at}%`;
  });
  return <i className="stripe" style={{ background: `linear-gradient(${stops.join(",")})` }} />;
}

const Hidden = () => (
  <>
    <Handle type="target" position={Position.Left} isConnectable={false} />
    <Handle type="source" position={Position.Right} isConnectable={false} />
  </>
);

/** On anything nobody has explained: a way to say what you know about it. */
function AskMark({ id, how, name }) {
  const { act } = useContext(Atlas);
  return (
    <button
      type="button"
      className={"ask nodrag " + how}
      aria-label={"Send back with a note: " + name}
      {...tip("Nobody has explained this yet. Click to send it back with a note")}
      onClick={(e) => {
        e.stopPropagation();
        hide();
        act.compose(id);
      }}
    >
      ?
    </button>
  );
}

const Leaf = memo(function Leaf({ id, data }) {
  return (
    <div
      className={`node ${data.shape} ${data.draft ? "draft" : ""} ${data.alert ? "pulse" : ""} ${data.selected ? "selected" : ""} ${data.faint ? "faint" : ""} ${data.spot ? "spot" : ""} ${data.lit ? "lit" : ""} ${data.unlit ? "unlit" : ""} ${data.side ? "outside" : ""} ${data.gray ? "gray" : ""} ${data.fresh ? "fresh" : ""} ${data.busy ? "busy" : ""}`}
      style={{ "--fill": data.fill, "--lit": KIND_COLORS[data.lit], "--heat": data.heat }}
    >
      <Hidden />
      {data.heat > 0 && <i className="ember" />}
      <span className="body" />
      <Stripe agents={data.agents} />
      <KindIcon kind={data.icon} />
      <span className="text">
        <span className="name">{data.name}</span>
        {data.caption != null ? (
          <span className="caption">
            {data.tone && <i className={"tone " + data.tone} />}
            {data.caption}
          </span>
        ) : data.who && (
          <span className="byline">
            <AgentIcon name={data.who.name} size={11} /> {data.who.label}
          </span>
        )}
        {data.sketch && <BlockActions block={data.sketch} />}
      </span>
      {data.newPackages?.length > 0 && <span className="new-package" title={data.newPackages.join("\n")}>+{data.newPackages.length}</span>}
      {data.count > 0 && <span className="count">{data.count}</span>}
      {data.note && <i className="dot" />}
      {data.waiting ? (
        <span className="ask queued"><Hourglass size={11} strokeWidth={2} /></span>
      ) : data.ask && <AskMark id={id} how={data.ask} name={data.name} />}
      {data.crowded && (
        <span className="bulb">
          <Lightbulb size={13} strokeWidth={1.6} />
        </span>
      )}
    </div>
  );
});

const Open = memo(function Open({ id, data }) {
  const { act, picking } = useContext(Atlas);
  return (
    <div
      className={`open ${id.startsWith("@") ? "part" : ""} ${data.gray ? "gray" : ""} ${data.alert ? "alerting" : ""} ${data.faint ? "faint" : ""} ${data.spot ? "spot" : ""}`}
      style={{ "--depth": data.depth }}
    >
      <Hidden />
      <header>
        <button type="button" className="fold nodrag" onClick={(e) => (picking ? pin(() => <Dictionary id={id} />, e, [id]) : act.fold(id))} aria-label={"Fold " + data.name}>
          <ChevronDown size={14} strokeWidth={1.8} />
          <KindIcon kind={data.icon} size={14} />
          <span>{data.name}</span>
          {data.note && <i className="dot" />}
          {data.caption && (
            <small>
              {data.tone && <i className={"tone " + data.tone} />}
              {data.caption}
            </small>
          )}
        </button>
        <span className="tools nodrag">
          {data.whole && (
            <button
              type="button"
              className="icon small hint"
              aria-label={data.whole === "all" ? "Show only the used parts" : "Show the whole codebase"}
              aria-pressed={data.whole === "all"}
              {...tip(data.whole === "all" ? "Show only the parts your code uses" : "Show the whole codebase, with unused parts grayed out")}
              onClick={() => act.whole(id)}
            >
              {data.whole === "all" ? <EyeOff size={14} strokeWidth={1.6} /> : <Eye size={14} strokeWidth={1.6} />}
            </button>
          )}
          {data.project && (
            <button type="button" className="icon small hint" aria-label={"Open the diagram of " + data.project} {...tip("Open its own diagram")} onClick={() => act.project(data.project)}>
              <SquareArrowOutUpRight size={14} strokeWidth={1.6} />
            </button>
          )}
          {data.crowded && (
            <button type="button" className="icon small hint" aria-label="Suggested split" {...tip("Crowded. See a suggested split")} onClick={() => act.panel({ type: "split", id })}>
              <Lightbulb size={14} strokeWidth={1.6} />
            </button>
          )}
          <button type="button" className="icon small" aria-label={"Layout of " + data.name} {...tip("Next layout for this box")} onClick={() => act.nextLayout(id)}>
            <LayoutGrid size={14} strokeWidth={1.6} />
          </button>
          <button type="button" className="icon small" aria-label={"Details of " + data.name} {...tip("Details")} onClick={() => act.panel({ type: "box", id })}>
            <Info size={14} strokeWidth={1.6} />
          </button>
        </span>
      </header>
    </div>
  );
});

const bend = (x1, y1, a, b, c, d, x2, y2) => ({
  path: `M${x1},${y1} C${a},${b} ${c},${d} ${x2},${y2}`,
  at(t) {
    const s = 1 - t;
    const mix = (p, q, r, z) => s * s * s * p + 3 * s * s * t * q + 3 * s * t * t * r + t * t * t * z;
    return [mix(x1, a, c, x2), mix(y1, b, d, y2)];
  },
});

/** The line stops at the base of its arrowhead, so a thick line never covers the point. */
function anchors(a, b, head, lane) {
  const ax = a.x + a.w / 2;
  const ay = a.y + a.h / 2;
  const bx = b.x + b.w / 2;
  const by = b.y + b.h / 2;
  if (ax < lane?.x) {
    // Through the lane between two rows of boxes, then into the side of the target.
    const x1 = a.x + a.w;
    const end = b.x - 34;
    const x2 = b.x - head;
    const y2 = Math.min(by, b.y + 29);
    const c = Math.max(30, (lane.x - x1) / 2);
    return {
      path: `M${x1},${ay} C${x1 + c},${ay} ${lane.x - c},${lane.y} ${lane.x},${lane.y} L${end},${lane.y} C${end + 16},${lane.y} ${x2 - 16},${y2} ${x2},${y2}`,
      at: () => [(x1 + lane.x) / 2, (ay + lane.y) / 2],
    };
  }
  // Leave from the sides that face each other, so arrows suit any layout.
  const gapX = Math.abs(bx - ax) - (a.w + b.w) / 2;
  const gapY = Math.abs(by - ay) - (a.h + b.h) / 2;
  if (gapX > gapY || (lane?.direct && gapX > 0)) {
    const s = bx > ax ? 1 : -1;
    const x1 = ax + (s * a.w) / 2;
    const x2 = bx - s * (b.w / 2 + head);
    const c = Math.max(24, Math.abs(x2 - x1) / 2) * s;
    return bend(x1, ay, x1 + c, ay, x2 - c, by, x2, by);
  }
  const s = by > ay ? 1 : -1;
  const y1 = ay + (s * a.h) / 2;
  const y2 = by - s * (b.h / 2 + head);
  const c = Math.max(24, Math.abs(y2 - y1) / 2) * s;
  return bend(ax, y1, ax, y1 + c, bx, y2 - c, bx, y2);
}
const HEADS = [[2.5, 11], [5, 16], [Infinity, 23]];

const Arrow = memo(function Arrow({ id, data }) {
  const { path, size } = data;
  // Selection and changes show as a halo, which leaves the line's own three signals alone.
  return (
    <g clipPath="url(#clear-boxes)" className={`${data.faint ? "faint" : ""} ${data.direct ? "direct" : ""} ${data.far ? "far" : ""}`}>
      <path className={`halo ${data.halo || ""} ${data.selected ? "selected" : ""}`} d={path} strokeWidth={data.width + 8} />
      <BaseEdge
        id={id}
        path={path}
        interactionWidth={18}
        markerEnd={`url(#tip-${data.pace}-${size})`}
        className={`arrow ${data.pace} ${data.line}`}
        style={{ strokeWidth: data.width, ...dashes(data.line, data.width) }}
      />
    </g>
  );
});

const nodeTypes = { leaf: Leaf, open: Open };
const edgeTypes = { arrow: Arrow };

const ruler = document.createElement("canvas").getContext("2d");
function Labels({ edges, boxes, hovered, merge }) {
  const { zoom } = useViewport();
  const scale = Math.max(1, 1 / zoom);
  const labels = useMemo(() => annotations(edges, boxes, scale, hovered, merge, (word, label) => {
    ruler.font = (word ? "bold " : "") + "11px system-ui";
    return Math.ceil(ruler.measureText(word || label).width);
  }), [edges, boxes, scale, hovered, merge]);
  return <EdgeLabelRenderer>{labels.map(({ id, x, y, w, h, word, label, pace }) => (
    <span key={id} className={"onarrow " + pace}
      style={{ zIndex: Z.label, transform: `translate(-50%, -50%) translate(${x+w/2}px, ${y+h/2}px) scale(${scale})` }}>
      {word ? <b>{word}</b> : label}
    </span>
  ))}</EdgeLabelRenderer>;
}

const within = (r, from, to) => ({
  x: to.x + (r.x - from.x) * (to.w / from.w),
  y: to.y + (r.y - from.y) * (to.h / from.h),
  w: r.w * (to.w / from.w),
  h: r.h * (to.h / from.h),
  depth: r.depth,
});

/** Move from one arrangement to the next. Opening grows out of the box, folding shrinks into it. */
function useTween(target, tree) {
  const [frame, setFrame] = useState({ rects: target, gone: new Map(), t: 1 });
  const current = useRef({ rects: target, tree });
  useEffect(() => {
    const before = current.current;
    if (before.rects === target) return;
    const settle = () => {
      current.current = { rects: target, tree };
      setFrame({ rects: target, gone: new Map(), t: 1 });
    };
    if (REDUCED.matches || !before.rects.size || target.size === 0 || target.size > 700)
      return settle();
    const ancestor = (id, rects) => {
      const base = id.endsWith("::more") ? id.slice(0, -6) : id;
      const path = trail(tree.has(base) ? tree : before.tree, base);
      if (base === id) path.pop();
      return path.reverse().find((p) => rects.has(p));
    };
    const moves = [];
    for (const [id, to] of target) {
      let from = before.rects.get(id);
      if (!from) {
        const box = ancestor(id, before.rects);
        from = box && target.has(box) ? within(to, target.get(box), before.rects.get(box)) : to;
      }
      moves.push([id, from, to, false]);
    }
    for (const [id, from] of before.rects) {
      if (target.has(id)) continue;
      const box = ancestor(id, target);
      if (box && before.rects.has(box))
        moves.push([id, from, within(from, before.rects.get(box), target.get(box)), true]);
    }
    const start = performance.now();
    let handle = 0;
    const step = (now) => {
      const raw = Math.min(1, Math.max(0, now - start) / TWEEN);
      if (raw === 1) return settle();
      const t = 1 - (1 - raw) ** 3;
      const rects = new Map();
      const gone = new Map();
      for (const [id, a, b, leaving] of moves) {
        const mix = (k) => a[k] + (b[k] - a[k]) * t;
        const rect = { x: mix("x"), y: mix("y"), w: mix("w"), h: mix("h"), depth: b.depth };
        (leaving ? gone : rects).set(id, rect);
      }
      current.current = { rects, tree };
      setFrame({ rects, gone, t });
      handle = requestAnimationFrame(step);
    };
    handle = requestAnimationFrame(step);
    // Timers stop in hidden tabs. Settling then keeps the diagram correct.
    return () => cancelAnimationFrame(handle);
  }, [target, tree]);
  return frame;
}

function MapNode({ id, x, y, width, height, color, strokeColor, className }) {
  const { tree, act, rough } = useContext(Atlas);
  const item = tree.get(id);
  return (
    <rect
      className={className}
      x={x}
      y={y}
      width={width}
      height={height}
      rx={6}
      fill={color}
      stroke={strokeColor}
      strokeWidth={5}
      onMouseEnter={(e) => item && !rough && showSoon(() => <BoxCard id={id} />, e, undefined, [])}
      onMouseMove={follow}
      onMouseLeave={leave}
      onClick={() => act.fly([id])}
    />
  );
}

/** Whether a node lies under the mini map, which then steps back and lets the mouse through. */
function useCovered(rects, faces, size, on) {
  const flow = useReactFlow();
  const [covered, setCovered] = useState(false);
  const check = useRef(null);
  check.current = () => {
    if (!on) return;
    const view = flow.getViewport();
    let hit = false;
    for (const [id, r] of rects) {
      if (faces.get(id)?.open) continue;
      const at = onScreen(view, r);
      if (at.x + at.w > size.w - CORNER.w + 22 && at.x < size.w - 14 && at.y + at.h > size.h - CORNER.h + 16 && at.y < size.h - 30) {
        hit = true;
        break;
      }
    }
    setCovered(hit);
  };
  useEffect(() => check.current(), [rects, size.w, size.h, on]);
  return [covered, check];
}

export function Canvas({ rects, faces, links, size, onReady }) {
  const { act, tree, on, picking, rough } = useContext(Atlas);
  const [covered, look] = useCovered(rects, faces, size, on("minimap"));
  const [hoveredEdge, hoverEdge] = useState(null);
  const [moving, setMoving] = useState(false);
  const frame = useRef(null);
  const flow = useReactFlow();
  const { rects: now, gone, t } = useTween(rects, tree);
  function zoomText(zoom) {
    const root = frame.current;
    if (!root) return;
    root.style.setProperty("--name-size", Math.max(14,12/zoom)+"px");
    root.classList.toggle("distant", zoom < .82);
  }
  useEffect(() => { onReady(flow); zoomText(flow.getZoom()); }, [flow, onReady, on]);

  const nodes = useMemo(() => {
    const list = [];
    const push = (id, r, leaving) => {
      const data = faces.get(id) || (leaving && { ...leavingFace(tree, id) });
      if (!data) return;
      list.push({
        id,
        type: data.open ? "open" : "leaf",
        data,
        position: { x: r.x, y: r.y },
        width: r.w,
        height: r.h,
        // Without these, React Flow drops every arrow until it has measured the nodes again, so
        // each hover and click made all of them blink.
        measured: { width: r.w, height: r.h },
        handles: [
          { type: "target", position: Position.Left, x: 0, y: r.h / 2, width: 1, height: 1 },
          { type: "source", position: Position.Right, x: r.w, y: r.h / 2, width: 1, height: 1 },
        ],
        zIndex: nodeZ(data, r.depth),
        style: leaving ? { opacity: 1 - t, pointerEvents: "none" } : undefined,
      });
    };
    for (const [id, r] of now) push(id, r, false);
    for (const [id, r] of gone) push(id, r, true);
    return list;
  }, [now, gone, t, faces, tree]);

  const boxes = useMemo(() => obstacles(now, faces), [now, faces]);
  const clip = useMemo(() => cutouts(boxes), [boxes]);
  const edges = useMemo(() => links
    .filter(l => !l.face.hidden && now.has(l.from) && now.has(l.to))
    .map(l => {
      const size = HEADS.findIndex(([most]) => l.face.width <= most);
      const { path, at } = anchors(now.get(l.from), now.get(l.to), HEADS[size][1] - 1, rects.get(l.to)?.lane);
      return { id: l.id, source: l.from, target: l.to, type: "arrow", at,
        zIndex: t < 1 ? Z.background : edgeZ(l.face), data: { ...l.face, size, path } };
    }), [links, now, rects, t]);

  return (
    <ReactFlow
      ref={frame}
      nodes={nodes}
      edges={edges}
      nodeTypes={nodeTypes}
      edgeTypes={edgeTypes}
      zIndexMode="manual"
      nodesDraggable={false}
      nodesConnectable={false}
      elementsSelectable={false}
      nodesFocusable
      edgesFocusable={false}
      zoomOnDoubleClick={false}
      onlyRenderVisibleElements={nodes.length > 250}
      minZoom={0.3}
      maxZoom={2.5}
      colorMode="dark"
      proOptions={{ hideAttribution: true }}
      onBlurCapture={e => {
        if (!e.currentTarget.contains(e.relatedTarget)) {
          if (rough) act.over(null);
          else act.keyboard(null);
        }
      }}
      onFocusCapture={e => {
        const n = e.target.closest(".react-flow__node");
        if (n && e.target.matches(":focus-visible") && !picking) {
          if (rough) act.over(n.dataset.id);
          else act.keyboard(n.dataset.id);
        }
      }}
      onNodeClick={(e, n) => {
        hide();
        if (picking) {
          if (n.type === "leaf") pin(() => <Dictionary id={n.id} />, e, [n.id]);
          return;
        }
        if (n.type === "leaf") act.press(n.id);
      }}
      onPaneClick={() => (picking ? hide() : act.panel(null))}
      onNodeMouseEnter={(e, n) => {
        if (!rough && n.type === "leaf") showSoon(() => <BoxCard id={n.id} />, e, n.id, [n.id]);
        else if (e.target.closest?.(".fold")) showSoon(() => <BoxCard id={n.id} />, e, undefined, [n.id]);
        act.over(n.id);
      }}
      onNodeMouseMove={(_, n) => n.type === "leaf" && follow(_)}
      onNodeMouseLeave={() => {
        leave();
        act.over(null);
      }}
      onEdgeMouseEnter={(e, edge) => { hoverEdge(edge.id); if (!rough) showSoon(() => <EdgeCard id={edge.id} />, e, undefined, [edge.source, edge.target]); }}
      onEdgeMouseMove={follow}
      onEdgeMouseLeave={() => { hoverEdge(null); leave(); }}
      onEdgeClick={(e, edge) => {
        hide();
        if (rough) return act.press(edge.source);
        if (picking) return pin(() => <Dictionary id={edge.id} edge />, e, [edge.source, edge.target]);
        act.panel({ type: "edge", id: edge.id });
      }}
      onMoveStart={(e) => {
        hide();
        setMoving(true);
        if (e) act.moved();
      }}
      onMove={(_, {zoom}) => zoomText(zoom)}
      className={on("zoomdetail") ? "detail" : ""}
      onMoveEnd={() => {
        setMoving(false);
        look.current();
      }}
    >
      <svg className="markers" aria-hidden>
        <defs>
          <clipPath id="clear-boxes" clipPathUnits="userSpaceOnUse"><path clipRule="evenodd" d={clip} /></clipPath>
          {PACES.flatMap((pace) =>
            HEADS.map(([, size], i) => (
              <marker key={pace + i} id={`tip-${pace}-${i}`} viewBox="0 0 10 10" refX="1" refY="5" markerWidth={size} markerHeight={size} markerUnits="userSpaceOnUse" orient="auto">
                <path className={"tip " + pace} d="M0,1 L10,5 L0,9z" />
              </marker>
            )),
          )}
        </defs>
      </svg>
      {t === 1 && <Labels edges={edges} boxes={boxes} hovered={hoveredEdge} merge={on("mergewords")} />}
      <Background gap={34} size={1} color="#1e242e" />
      {on("minimap") && <MiniMap
        className={covered && !moving ? "covered" : ""}
        pannable
        zoomable
        nodeComponent={MapNode}
        nodeColor={(n) => (n.data.open ? "#ffffff0a" : n.data.alert ? "#ff6b66" : n.data.fill)}
        nodeStrokeColor={(n) => (n.data.alert ? "#ff6b66" : n.data.open ? "#39414f" : "#566176")}
        nodeClassName={(n) => (n.data.alert && !n.data.open ? "pulse" : "")}
        maskColor="#0b0e1299"
        maskStrokeColor="#b9abff"
        maskStrokeWidth={2}
        bgColor="transparent"
        ariaLabel="Overview of the whole diagram"
      />}
    </ReactFlow>
  );
}

function leavingFace(tree, id) {
  const item = tree.get(id);
  return {
    name: item?.name || "more",
    icon: item?.kind || "more",
    shape: "box",
    fill: "#1c222d",
    agents: [],
    open: false,
  };
}



function BlockActions({ block }) {
  const {load, ids, expand, ts} = block;
  if (load?.busy || load?.error) return <Progress error={load.error} since={load.since} retry={expand}>
    {`Reading ${plural(ids.length,"function")}…`}
  </Progress>;
  return <span className="block-actions" title={stamp(ts)}>
    {ids.length>1 && <button type="button" className="link nodrag" onClick={e => {e.stopPropagation(); expand();}}>Expand</button>}
    <span>Code and notes ↗</span>
  </span>;
}

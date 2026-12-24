import { useContext, useMemo } from "react";
import { Disagree } from "./feedback.jsx";
import { Prose, Ref } from "./code.jsx";
import { Atlas } from "./context.js";
import { AgentIcon, AlertIcon, boxIcon, KindIcon, kindName } from "./icons.jsx";
import { layout } from "./layout.js";
import { Asset } from "./previews.jsx";
import { share } from "./paint.js";
import { dashes, LINES, pace } from "./signals.js";
import { bundle, shownChildren } from "./tree.js";
import { ago, authorship, ms, plural } from "./util.js";

export function Row({ name, children, ...props }) {
  return (
    <div className="row" {...props}>
      <span>{name}</span>
      <b>{children}</b>
    </div>
  );
}
/** What a box holds, in the units that fit it. */
export const size = (item) =>
  item.fns.length || !item.children.length ? plural(item.fns.length, "function") : plural(item.children.length, "item");
export const Lines = ({ children }) => <div className="lines">{children}</div>;

export function useBox(id) {
  const atlas = useContext(Atlas);
  return useMemo(() => {
    const item = atlas.tree.get(id);
    if (!item) return null;
    const inside = new Set(item.fns.map((f) => f.id));
    const timed = item.fns
      .filter((f) => atlas.live.nodes[f.id])
      .map((f) => ({ fn: f, ...atlas.live.nodes[f.id] }));
    return {
      item,
      timed,
      busiest: [...timed].sort((a, b) => b.count - a.count)[0],
      slowest: [...timed].sort((a, b) => b.p95 - a.p95)[0],
      alerts: atlas.live.alerts.filter((a) => {
        const at = a.node && atlas.locate(a.node);
        return at === id || inside.has(at) || (at && atlas.under(at, id));
      }),
      remarks: atlas.live.remarks.filter((r) => atlas.locate(r.node) === id),
      agents: share(item.fns),
    };
  }, [atlas.tree, atlas.live, id]);
}

export function AlertLine({ alert, box }) {
  const { locate } = useContext(Atlas);
  const at = alert.node && locate(alert.node);
  return (
    <p className="alertline">
      <AlertIcon kind={alert.kind} size={14} />
      <span>
        {box != null && at && at !== box && <><Ref id={at} />: </>}
        {alert.kind}. <Prose from={at}>{alert.message}</Prose>
        {alert.agent ? ` after a change by ${alert.agent}` : ""} <Disagree {...alert} />
      </span>
    </p>
  );
}
export function Remark({ remark, onDelete }) {
  return (
    <blockquote>
      <Prose from={remark.node}>{remark.body}</Prose>
      <footer>
        <AgentIcon name={remark.agent} size={12} /> {remark.agent}, {ago(remark.ts)}
        {onDelete && (
          <button type="button" className="link" onClick={onDelete}>
            Remove
          </button>
        )}
      </footer>
    </blockquote>
  );
}

/** A small drawing of what is inside a box, shown before you open it. */
export function Preview({ id }) {
  const { tree, graph, nodes, faces, presetFor } = useContext(Atlas);
  const drawing = useMemo(() => {
    const item = tree.get(id);
    if (!item?.children.length || item.children.length > 60) return null;
    // Lay the box out alone, as if it were the only thing in the project.
    const small = new Map([
      ["", { ...tree.get(""), children: ["frame"] }],
      ["frame", { ...item, id: "frame", parent: "" }],
      ...item.children.map((c) => [c, { ...tree.get(c), parent: "frame" }]),
    ]);
    const inside = new Set(item.fns.map((f) => f.id));
    const top = new Map(item.children.flatMap((c) => tree.get(c).fns.map((f) => [f.id, c])));
    const links = bundle(
      graph.edges.filter(([a, b]) => inside.has(a) && inside.has(b)),
      [],
      (f) => top.get(f),
      nodes,
    );
    const open = new Set(["frame"]);
    const shown = shownChildren(small, open, () => 0);
    const rects = layout(small, open, shown, links, () => presetFor(id));
    return { rects, links, frame: rects.get("frame"), list: item.children };
  }, [id, tree, graph]);
  if (!drawing) return null;
  const { rects, links, frame, list } = drawing;
  return (
    <svg className="preview" viewBox={`0 0 ${frame.w} ${frame.h}`} preserveAspectRatio="xMidYMid meet" aria-hidden>
      {links.map((l) => {
        const a = rects.get(l.from);
        const b = rects.get(l.to);
        return a && b ? (
          <line key={l.id} x1={a.x + a.w / 2} y1={a.y + a.h / 2} x2={b.x + b.w / 2} y2={b.y + b.h / 2} />
        ) : null;
      })}
      {list.map((c) => {
        const r = rects.get(c);
        return <rect key={c} x={r.x} y={r.y} width={r.w} height={r.h} rx="8" fill={faces.get(c)?.fill || "#2a3341"} />;
      })}
    </svg>
  );
}

/** Who changed a function last, and in which chat. */
export function Who({ fn }) {
  if (!fn.by) return <p className="who">No agent is known to have changed this</p>;
  return (
    <p className="who">
      <AgentIcon name={fn.by.agent} size={14} />
      <span>
        {authorship(fn.by)}
        {fn.by.thread && (
          <em>
            {" "}
            “<Prose from={fn.id}>{fn.by.thread}</Prose>”
          </em>
        )}
      </span>
    </p>
  );
}

/** What an adapter knows about a node. */
export const Facts = ({ part }) =>
  part.facts?.length > 0 && (
    <Lines>
      {part.facts.map(([name, value]) => (
        <Row key={name} name={name}>{value}</Row>
      ))}
    </Lines>
  );

function PartCard({ item }) {
  const { live, arrows, under } = useContext(Atlas);
  const { part, id } = item;
  const status = live.parts[id];
  const inside = (end) => end === id || under(end, id);
  const users = [...new Set(arrows.filter(([a, b]) => inside(b) && !inside(a)).map(([a]) => a))];
  return (
    <>
      <h4>
        <KindIcon kind={item.kind} /> {item.name}
      </h4>
      <small>{kindName(item.kind)}</small>
      <Asset item={item} small />
      {status?.text && <p><i className={"tone " + status.tone} /> {status.text}</p>}
      {part.note && <div className="note">{part.note.explanation}</div>}
      <Facts part={part} />
      {users.length > 0 && <p>Used by <Names ids={users} most={4} /></p>}
      {item.children.length > 0 && <small>{plural(item.children.length, "item")} inside. Click to open it</small>}
      {part.opens && !item.children.length && <small>Click to open it here</small>}
      {part.unknown && !part.note && <small>Nobody has explained this yet. The question mark on it sends a note</small>}
    </>
  );
}

function GuestCard({ fn }) {
  const { arrows } = useContext(Atlas);
  const yours = [...new Set(arrows.filter(([a, b]) => b === fn.id && !a.startsWith("@")).map(([a]) => a))];
  return (
    <>
      <h4>
        <KindIcon kind={fn.icon} /> {fn.name}
      </h4>
      {fn.note && <div className="note">{fn.note.explanation}</div>}
      <small>{fn.address || (fn.line ? `${fn.path.slice(fn.guest.length + 1)}:${fn.line}` : "Source not on this computer")}</small>
      {yours.length > 0 ? <p>Used by <Names ids={yours} most={4} /></p> : fn.gray && <p>Your code does not use this part</p>}
    </>
  );
}

function FunctionCard({ id }) {
  const { live, faces, compare, graph } = useContext(Atlas);
  const { item, alerts, remarks } = useBox(id);
  const { fn } = item;
  const timing = live.nodes[id];
  const face = faces.get(id);
  return (
    <>
      <h4>
        <KindIcon kind={fn.icon} /> {fn.name}
      </h4>
      <small>
        <Ref id={fn.path}>
          {fn.path}:{fn.line}
        </Ref>
      </small>
      {alerts.map((a) => (
        <AlertLine key={a.id} alert={a} />
      ))}
      {fn.note && <div className="note"><Prose from={id}>{fn.note.explanation}</Prose></div>}
      <Lines>
        <Row name="Technique"><Prose from={id}>{fn.note?.technique || fn.technique}</Prose></Row>
        <Row name="Estimated cost">{fn.note?.complexity || fn.complexity}</Row>
        <Row name="Last 5 min">
          {timing ? `${plural(timing.count, "call")}, p95 ${ms(timing.p95)}` : "Not seen running"}
        </Row>
      </Lines>
      {timing?.p95 > graph.slow && <Disagree kind="Slow function" node={id}>Disagree with slow rating</Disagree>}
      <Who fn={fn} />
      {fn.by?.agent && <Disagree kind="Attribution" node={id}>Disagree with attribution</Disagree>}
      {remarks.map((r) => (
        <Remark key={r.id} remark={r} />
      ))}
      <Meaning face={face} fn={fn} compare={compare} />
    </>
  );
}

/** Say what the colors and marks on this node mean, in place of a legend. */
function Meaning({ face, fn }) {
  if (!face) return null;
  return (
    <div className="meaning">
      {face.why && (
        <p>
          <i className="swatch" style={{ background: face.fill }} />
          {face.why}
        </p>
      )}
      {fn && face.shape !== "box" && (
        <p>
          <i className={"swatch shape " + face.shape} />
          {{ pill: "Pill: a flow starts here", cylinder: "Cylinder: stores data", hexagon: "Hexagon: talks to something outside" }[face.shape]}
        </p>
      )}
      {face.hottest && (
        <p>
          <i className="swatch ember" style={{ "--heat": face.hottest.heat }} />
          <span>
            Hot spot: {!fn && <><Ref id={face.hottest.id} />, </>}
            {[
              face.hottest.churn > 0 && `rewritten ${plural(face.hottest.churn, "time")} in 7 days`,
              face.hottest.callers > 0 && `called by ${plural(face.hottest.callers, "function")}`,
            ].filter(Boolean).join(", ")} <Disagree kind="Hot spot" node={face.hottest.id} />
          </span>
        </p>
      )}
      {face.draft && (
        <p>
          <i className="swatch dashed" />
          Dashed: not committed yet
        </p>
      )}
    </div>
  );
}

export function BoxCard({ id }) {
  const { tree, live } = useContext(Atlas);
  const item = tree.get(id);
  if (!item)
    return id.endsWith("::more") ? <b>Less connected items. Click to show more</b> : null;
  if (item.part) return <PartCard item={item} />;
  if (item.fn?.guest) return <GuestCard fn={item.fn} />;
  return item.fn ? <FunctionCard id={id} /> : <GroupCard id={id} live={live} />;
}

function GroupCard({ id }) {
  const { faces, graph, step } = useContext(Atlas);
  const { item, busiest, slowest, alerts, remarks, agents } = useBox(id);
  const suggestion = graph.suggestions[id];
  const touched = step ? item.fns.filter((f) => step.nodes.has(f.id)) : [];
  return (
    <>
      <h4>
        <KindIcon kind={boxIcon(item)} /> {item.name || "Project"}
      </h4>
      <small>
        {item.id !== item.name && item.id ? <><Ref id={item.id.split("::")[0]}>{item.id.split("::")[0]}</Ref> · </> : ""}
        {size(item)}
      </small>
      {alerts.slice(0, 3).map((a) => (
        <AlertLine key={a.id} alert={a} box={id} />
      ))}
      {alerts.length > 3 && <p>and {plural(alerts.length - 3, "more alert")}</p>}
      {item.part?.fresh?.map(name => <p key={name}>New · {name}</p>)}
      <Preview id={id} />
      {touched.length > 0 && (
        <p>
          Changed in this step: <Names ids={touched.map((f) => f.id)} />
        </p>
      )}
      <Lines>
        {busiest && (
          <Row name="Busiest">
            <Ref id={busiest.fn.id}>{busiest.fn.name}</Ref>, {plural(busiest.count, "call")}
          </Row>
        )}
        {slowest && (
          <Row name="Slowest">
            <Ref id={slowest.fn.id}>{slowest.fn.name}</Ref>, {ms(slowest.p95)}
          </Row>
        )}
        <Row name="Open alerts">{alerts.length || "None"}</Row>
        {item.by && <Row name="Last change">{item.by.agent || "Unknown"}, {ago(item.by.ts)}</Row>}
      </Lines>
      {agents.length > 0 && (
        <p className="who wrap">
          {agents.map(([name, n]) => (
            <span key={name}>
              <AgentIcon name={name} size={14} /> {name} {n}
            </span>
          ))}
        </p>
      )}
      {remarks.map((r) => (
        <Remark key={r.id} remark={r} />
      ))}
      {suggestion && <p>Crowded. Open it to see a suggested split</p>}
      <Meaning face={faces.get(id)} />
    </>
  );
}

/** A short list of links. */
export function Names({ ids, most = 6 }) {
  return (
    <>
      {ids.slice(0, most).map((id, i) => (
        <span key={id}>
          {i > 0 && ", "}
          <Ref id={id}>{id.includes(":") && !id.startsWith("@") ? id.slice(id.indexOf(":") + 1) : undefined}</Ref>
        </span>
      ))}
      {ids.length > most && ` and ${ids.length - most} more`}
    </>
  );
}

/** What this arrow's thickness, line and color each say. */
export function Reading({ link }) {
  const { graph } = useContext(Atlas);
  const { width, line, halo } = link.face;
  const [tone, text] = pace(link.p95, graph.slow);
  const pairs = [...link.pairs.values()];
  const count = (test) => pairs.filter(test).length;
  const hidden = count((p) => !p.inCode);
  const drafts = count((p) => p.inCode && p.draft);
  const kinds = [...new Set(pairs.map((p) => p.what).filter((what) => what && what !== "calls"))];
  const sample = (w, style, name = "unknown") => (
    <svg className="sample" viewBox="0 0 34 12" aria-hidden>
      <line className={"arrow " + name} x1="5" x2="29" y1="6" y2="6" style={{ strokeWidth: w, ...style }} />
    </svg>
  );
  return (
    <div className="meaning">
      <p>
        {sample(width)}
        {link.calls ? `Thickness: ${plural(link.calls, "call")} in 5 minutes` : "Thin: no calls seen in 5 minutes"}
      </p>
      <p>
        {sample(2, dashes(line, 2))}
        <span>
          {kinds.length && line === "code" ? `Solid: found in the code or its config (${kinds.slice(0, 3).join(", ")})` : LINES[line]}
          {line === "draft" && drafts < pairs.length && `, for ${drafts} of ${pairs.length}`}
          {line !== "seen" && hidden > 0 && `. ${plural(hidden, "connection")} only seen running`}
        </span>
      </p>
      <p>
        {sample(3, null, tone)}
        {text}
      </p>
      {halo && (
        <p>
          <i className={"swatch " + halo} />
          {halo === "added" ? "Green halo: new connection" : "Red halo: removed connection"}
        </p>
      )}
    </div>
  );
}

export function EdgeCard({ id }) {
  const { links } = useContext(Atlas);
  const link = links.find((l) => l.id === id);
  if (!link) return null;
  return (
    <>
      <h4>
        <Ref id={link.from} /> → <Ref id={link.to} />
      </h4>
      <small>{plural(link.pairs.size, "connection")} in this arrow {link.face.word} {link.face.label}</small>
      {link.errors > 0 && (
        <Lines>
          <Row name="Failures">{link.errors}</Row>
        </Lines>
      )}
      <Reading link={link} />
    </>
  );
}

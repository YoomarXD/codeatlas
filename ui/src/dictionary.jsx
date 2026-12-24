import { useContext } from "react";
import { Atlas } from "./context.js";
import { AGENT_NAMES, agentColor, AgentIcon, KIND_LIST, KindIcon, kindName } from "./icons.jsx";
import { KEYS, KIND_COLORS, MODES, SIGNS } from "./paint.js";
import { dashes, LINES, PACE } from "./signals.js";
import { linkWord } from "./words.js";
import { ms, plural } from "./util.js";

const Swatch = ({ color, className = "" }) => <i className={"swatch " + className} style={color && { background: color }} />;
const Line = ({ width = 2, line = "code", pace = "unknown" }) => (
  <svg className="sample" viewBox="0 0 34 12" aria-hidden>
    <line className={"arrow " + pace} x1="5" x2="29" y1="6" y2="6" style={{ strokeWidth: width, ...dashes(line, width) }} />
  </svg>
);

export const SHAPES = {
  box: "Plain box: ordinary code, or a folder",
  pill: "Pill: a flow starts here",
  cylinder: "Cylinder: stores data",
  hexagon: "Hexagon: talks to something outside",
  sheet: "One round corner: a file that is not code",
};
const STATUS = { ok: "Green dot: running", warn: "Yellow dot: starting", bad: "Red dot: down or failing", off: "Gray dot: not running" };

/** The styles on one node, each with its meaning and what it is right now. Only what applies is listed. */
function nodeStyles(atlas, id) {
  const { faces, tree, mode, compare, step, live, on, graph } = atlas;
  const face = faces.get(id);
  const item = tree.get(id);
  if (!face) return [];
  if (!item) return [["Shape", <Swatch />, "More items: the least connected ones, folded into one node", plural(face.count, "item")]];
  const { fn, part } = item;
  const alerts = live.alerts.filter((a) => {
    const at = a.node && atlas.locate(a.node);
    return at && (at === id || atlas.under(at, id));
  }).length;
  const view = compare ? "Compare" : step ? "Changes in this hour" : MODES[mode];
  const rows = [];
  const add = (kind, sample, text, value) => rows.push([kind, sample, text, value]);
  if (face.open) {
    add("Color", <Swatch color={`color-mix(in srgb, #fff ${2.4 * face.depth}%, #101318)`} />, "Lighter with every level it lies inside others", `Level ${face.depth}`);
    add("Size", <Swatch className="hollow" />, "As large as what is in it", plural(item.children.length, "item"));
  } else {
    add("Color", <Swatch color={face.fill} />, face.why || "Dark: not your code, so it has no color of its own", face.tone ? "Live status" : `Colored by: ${view}`);
    add("Shape", <Swatch className={"shape " + face.shape} />, SHAPES[face.shape]);
    add("Size", <Swatch className="hollow" />, "Only fits its name. It says nothing about the code");
  }
  if (on("icons")) add("Icon", <KindIcon kind={face.icon} size={15} />, kindName(face.icon));
  if (fn && !fn.guest && !face.open) add("Border", <Swatch className={face.draft ? "dashed" : "hollow"} />, face.draft ? "Dashed: not committed yet" : "Solid: committed");
  else if (face.draft && !face.open) add("Border", <Swatch className="dashed" />, "Dashed: some of its code is not committed yet");
  if (face.side) add("Border", <Swatch className="double" />, "Second edge behind it: a whole codebase or service from outside this project");
  if (face.fresh) add("Border", <Swatch className="fresh" />, "Purple edge: named within the last hour");
  if (face.selected) add("Border", <Swatch className="picked" />, "Thick purple edge: selected");
  if (face.heat > 0) {
    const { churn, callers } = face.hottest;
    const why = [churn > 0 && `rewritten ${plural(churn, "time")} in 7 days`, callers > 0 && `called by ${plural(callers, "function")}`];
    add("Glow", <Swatch className="ember" />, "Warm glow: a hot spot, and wider means hotter", why.filter(Boolean).join(", "));
  }
  if (face.alert) add("Glow", <Swatch className="alarm" />, "Red pulse: an open alert here or inside", plural(alerts, "alert"));
  if (face.lit) add("Glow", <Swatch color={KIND_COLORS[face.lit]} />, "Colored glow: changed in the hour you picked", face.lit);
  if (face.agents.length) add("Tint", <Swatch color={agentColor(face.agents[0][0])} className="bar" />, "Stripe on the left: which agents changed it last", face.agents.map(([name, n]) => (fn ? name : `${name} ${n}`)).join(", "));
  if (face.gray) add("Tint", <Swatch className="pale" />, "Faded: your code does not use it");
  if (face.tone) add("Badges", <i className={"tone " + face.tone} />, STATUS[face.tone], face.caption);
  if (face.who && on("authors")) add("Badges", <AgentIcon name={face.who.name} size={14} />, "Small line: who changed it last. A question mark means this was worked out, not recorded", face.who.label);
  if (face.count > 0) add("Badges", <b className="chip">{face.count}</b>, "Number: what is inside, or the parts your code uses", face.count.toLocaleString());
  if (face.note) add("Badges", <i className="dot still" />, "Yellow dot: it has notes", plural((live.context[id]?.[0] || 0) + live.remarks.filter((r) => atlas.locate(r.node) === id).length, "note"));
  if (face.waiting) add("Badges", <b className="chip">⧗</b>, "Hourglass: sent back, and waiting for the worker");
  if (face.ask) add("Badges", <b className="chip ask-chip">?</b>, "Question mark: nobody has explained this yet. Click it to send a note", face.ask === "soft" ? "No sure explanation" : "Not recognized");
  if (face.crowded) add("Badges", <b className="chip">✦</b>, "Light bulb: crowded, with a suggested split", plural(graph.suggestions[id]?.length || 0, "group"));
  return rows;
}

function arrowStyles(atlas, link) {
  const { graph, nodes, on, step } = atlas;
  const { width, line, halo, pace, far } = link.face;
  const perMinute = link.calls / 5;
  const rows = [
    [
      "Thickness", <Line width={width} />, "Thicker means called more often",
      link.calls ? `${perMinute >= 10 ? Math.round(perMinute).toLocaleString() : Number(perMinute.toFixed(1))} calls a minute` : "Not seen running in the last 5 minutes",
    ],
    ["Line", <Line line={line} />, LINES[line]],
    [
      "Color", <Line width={3} pace={pace} />,
      on("colors") ? (PACE.find((p) => p[1] === pace)?.[2] || "Gray: no timing yet") : "Colors are switched off",
      link.p95 == null ? null : `p95 ${ms(link.p95)}, and the limit is ${graph.slow} ms`,
    ],
    ["Head", <Line />, "Points at what is called or used", `${plural(link.pairs.size, "connection")} in this arrow`],
  ];
  if (halo) rows.push(["Glow", <Swatch className={halo} />, halo === "added" ? "Green halo: a new connection" : "Red halo: a removed connection", step ? "In the hour you picked" : "Since the snapshot before"]);
  if (far) rows.push(["Tint", <Swatch className="pale" />, "Fainter: it leaves the project, or leads to folded items"]);
  if (link.face.word) rows.push(["Badges", <b className="chip">{linkWord(link, nodes)}</b>, "Word: what the call or link does"]);
  return rows;
}

const Rows = ({ rows }) => (
  <dl className="styles">
    {rows.map(([kind, sample, text, value], i) => (
      <div key={i}>
        <dt>{rows[i - 1]?.[0] === kind ? "" : kind}</dt>
        <dd>
          <span className="look">{sample}</span>
          <span>
            {text}
            {value && <b>{value}</b>}
          </span>
        </dd>
      </div>
    ))}
  </dl>
);

/** What every style on one node or arrow means, with a way to the whole legend. */
export function Dictionary({ id, edge }) {
  const atlas = useContext(Atlas);
  const link = edge && atlas.links.find((l) => l.id === id);
  if (edge && !link) return null;
  const rows = link ? arrowStyles(atlas, link) : nodeStyles(atlas, id);
  const name = link ? `${atlas.title(link.from)} → ${atlas.title(link.to)}` : atlas.title(id);
  return (
    <section className="dictionary" aria-label={"What the look of " + name + " means"}>
      <h4>How {name} looks</h4>
      <Rows rows={rows} />
      <button type="button" className="next" onClick={() => atlas.act.legend()}>Every style</button>
    </section>
  );
}

/** Every style the dashboard uses, grouped by kind. */
export function Legend() {
  const { mode } = useContext(Atlas);
  const group = (title, rows, note) => (
    <section key={title}>
      <h3>{title}</h3>
      {note && <p>{note}</p>}
      <Rows rows={rows.map(([sample, text]) => ["", sample, text])} />
    </section>
  );
  return (
    <div className="legend">
      <h2>What every style means</h2>
      {Object.entries(MODES).map(([key, name]) =>
        group(
          `Colored by: ${name}${key === mode ? " (now)" : ""}`,
          key === "agents"
            ? AGENT_NAMES.map((a) => [<Swatch color={agentColor(a)} />, `Changed last by ${a}`])
            : [...KEYS[key].map(([color, text]) => [<Swatch color={color} />, text]), [<Swatch color="#1c222d" />, "Dark: nothing to report"]],
        ),
      )}
      {group("Fill of services", [
        [<Swatch color="#1a4640" />, "Green: running"], [<Swatch color="#5a4025" />, "Brown: starting"],
        [<Swatch color="#64353a" />, "Red: down or failing"], [<Swatch color="#1c222d" />, "Dark: not running"],
      ])}
      {group("Shapes", Object.entries(SHAPES).map(([shape, text]) => [<Swatch className={"shape " + shape} />, text]), "Guessed from names and imports.")}
      {group("Borders", [
        [<Swatch className="hollow" />, "Solid: committed"], [<Swatch className="dashed" />, "Dashed: not committed yet"],
        [<Swatch className="double" />, "Second edge behind it: from outside this project"], [<Swatch className="fresh" />, "Purple edge: named in the last hour"],
        [<Swatch className="picked" />, "Thick purple edge: selected, or highlighted"],
      ])}
      {group("Glows", [
        [<Swatch className="ember" />, "Warm and steady: a hot spot, rewritten often or called from many places"],
        [<Swatch className="alarm" />, "Red and pulsing: an open alert"],
        ...Object.entries(KIND_COLORS).map(([kind, color]) => [<Swatch color={color} />, `${kind[0].toUpperCase() + kind.slice(1)} in the hour you picked`]),
      ])}
      {group("Arrow thickness", [
        [<Line width={1.2} />, "Thin: not seen running in 5 minutes"], [<Line width={4} />, "Medium: about 2 calls a minute"], [<Line width={9} />, "Thick: about 180 calls a minute or more"],
      ])}
      {group("Arrow lines", Object.entries(LINES).map(([line, text]) => [<Line line={line} />, text]))}
      {group("Arrow colors", [[<Line width={3} />, "Gray: no timing yet"], ...PACE.map(([, pace, text]) => [<Line width={3} pace={pace} />, text])])}
      {group("Arrow halos", [[<Swatch className="added" />, "Green: new connection"], [<Swatch className="removed" />, "Red: removed connection"], [<Swatch className="picked" />, "Purple: selected"]])}
      {group("Badges", [
        [<b className="chip">12</b>, "What is inside, or the parts your code uses"], [<Swatch color={agentColor("Claude")} className="bar" />, "Stripe: which agents changed it last"],
        [<i className="dot still" />, "Yellow dot: it has notes"], [<b className="chip ask-chip">?</b>, "Nobody has explained this yet"],
        [<b className="chip">⧗</b>, "Sent back, and waiting for the worker"], [<b className="chip">✦</b>, "Light bulb: crowded, with a suggested split"],
        ...Object.entries(STATUS).map(([tone, text]) => [<i className={"tone " + tone} />, text]),
      ])}
      {group("Icons", KIND_LIST.map(([kind, text]) => [<KindIcon kind={kind} size={15} />, text]))}
    </div>
  );
}

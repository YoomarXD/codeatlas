import { ChevronRight, MapPin } from "lucide-react";
import { useContext, useState } from "react";
import { Row } from "./cards.jsx";
import { Ref } from "./code.jsx";
import { Atlas } from "./context.js";
import { hide, tip } from "./hover.jsx";
import { ms } from "./util.js";

function grow(stacks) {
  const root = { id: "", total: 0, kids: new Map(), path: [] };
  for (const [stack, time] of stacks) {
    let at = root;
    at.total += time;
    for (const id of stack) {
      if (!at.kids.has(id)) at.kids.set(id, { id, total: 0, kids: new Map(), path: [...at.path, id] });
      at = at.kids.get(id);
      at.total += time;
    }
  }
  return root;
}
const levels = (node) => 1 + Math.max(0, ...[...node.kids.values()].map(levels));

/** Wider means more time. The levels share the whole height, and a click makes one box the full width. */
export function Flames() {
  const { live, nodes, act } = useContext(Atlas);
  const [zoom, setZoom] = useState([]);
  const root = grow(live.stacks);
  const name = (id) => nodes.get(id)?.name || id;
  // The numbers move on. Stay as deep as the zoomed path still exists.
  const above = [];
  let at = root;
  for (const id of zoom) {
    if (!at.kids.has(id)) break;
    above.push(at);
    at = at.kids.get(id);
  }
  const boxes = [];
  const place = (node, left, width, level) => {
    let x = left;
    for (const kid of [...node.kids.values()].sort((a, b) => b.total - a.total)) {
      const w = (width * kid.total) / node.total;
      boxes.push({ kid, x, w, level });
      place(kid, x, w, level + 1);
      x += w;
    }
  };
  if (at !== root) boxes.push({ kid: at, x: 0, w: 100, level: 0 });
  place(at, 0, 100, at === root ? 0 : 1);
  const rows = levels(at) - (at === root ? 1 : 0);
  if (!root.total)
    return (
      <>
        <h2>Where time goes</h2>
        <p>Nothing ran in the last 5 minutes.</p>
      </>
    );
  return (
    <div className="flamegraph">
      <h2>Where time goes</h2>
      <nav aria-label="Zoomed in on">
        <button type="button" disabled={at === root} onClick={() => setZoom([])}>All, {ms(root.total)}</button>
        {[...above.slice(1), ...(at === root ? [] : [at])].map((n) => (
          <span key={n.path.join("\n")}>
            <ChevronRight size={13} strokeWidth={1.6} aria-hidden />
            <button type="button" disabled={n === at} onClick={() => setZoom(n.path)}>{name(n.id)}</button>
          </span>
        ))}
        {at !== root && (
          <button type="button" className="next" onClick={() => act.go(at.id)}>
            <MapPin size={15} strokeWidth={1.6} /> Show on the map
          </button>
        )}
      </nav>
      <div className="flames">
        {boxes.map(({ kid, x, w, level }) => (
          <button
            type="button"
            key={kid.path.join("\n")}
            className={`${kid === at ? "zoomed" : ""} ${w < 14 ? "thin" : ""}`}
            style={{ left: x + "%", width: w + "%", top: (100 * level) / rows + "%", height: 100 / rows + "%", "--share": kid.total / root.total }}
            aria-label={`${name(kid.id)}, ${ms(kid.total)}`}
            onClick={() => {
              hide();
              setZoom(kid === at ? kid.path.slice(0, -1) : kid.path);
            }}
            {...tip(() => (
              <>
                <h4><Ref id={kid.id}>{name(kid.id)}</Ref></h4>
                <Row name="Time">{ms(kid.total)}</Row>
                <Row name="Share of all">{Math.round((100 * kid.total) / root.total)}%</Row>
                <small>{kid === at ? "Click to zoom out" : "Click to zoom in"}</small>
              </>
            ))}
          >
            {w > 1.6 && (
              <span>
                {name(kid.id)}
                <small>{ms(kid.total)}</small>
              </span>
            )}
          </button>
        ))}
      </div>
    </div>
  );
}

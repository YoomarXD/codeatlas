import {
  Activity, ArrowDown, ArrowRight, Bell, BookOpen, Bot, ChartNoAxesCombined, ChevronDown, ChevronLeft, ChevronRight, Download, Flame, GitCompare, Globe,
  Grid3x3, Group, History, House, Keyboard, Layers, LayoutGrid, Maximize, Minus, Plus, Puzzle, Recycle, Route, Search,
  Settings, SlidersHorizontal, TestTube, Unplug, X, Zap,
} from "lucide-react";
import { useContext, useEffect, useMemo, useRef, useState } from "react";
import { BoxCard, Names } from "./cards.jsx";
import { Atlas } from "./context.js";
import { hide, IconButton, leave, showSoon, tip } from "./hover.jsx";
import { AgentIcon, agentColor, boxIcon, KindIcon, kindName } from "./icons.jsx";
import { PRESETS } from "./layout.js";
import { MODES, SIGNS } from "./paint.js";
import { Authors } from "./panels.jsx";
import { trail } from "./tree.js";
import { hourName, ms, plural, stamp } from "./util.js";

const MODE_ICONS = {
  hot: [Zap, "Red runs, and brighter red is slower. Dark is quiet"],
  changes: [GitCompare, "What changed since the snapshot before"],
  churn: [Recycle, "Code that keeps being reworked is brighter amber"],
  coverage: [TestTube, "Green code is touched by tests, and pink code is not"],
  uncalled: [Unplug, "Blue code has no known caller"],
  agents: [Bot, "Tinted by the agent that changed it last"],
};
const LAYOUTS = {
  TB: [ArrowDown, "Top to bottom"],
  LR: [ArrowRight, "Left to right"],
  condensed: [Grid3x3, "Condensed"],
  grouped: [Group, "Grouped by module"],
};

function Menu({ icon, label, children, active }) {
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  useEffect(() => {
    if (!open) return;
    const close = (e) => {
      if (e.type === "keydown" ? e.key === "Escape" : !ref.current?.contains(e.target)) setOpen(false);
    };
    addEventListener("pointerdown", close, true);
    addEventListener("keydown", close);
    return () => {
      removeEventListener("pointerdown", close, true);
      removeEventListener("keydown", close);
    };
  }, [open]);
  return (
    <span className="menu" ref={ref}>
      <IconButton icon={icon} label={label} active={open || active} aria-expanded={open} onClick={() => setOpen(!open)} />
      {open && <span className="pop">{children}</span>}
    </span>
  );
}

export function Breadcrumbs() {
  const { tree, focus, project, registry, act } = useContext(Atlas);
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  useEffect(() => {
    if (!open) return;
    const close = (e) => !ref.current?.contains(e.target) && setOpen(false);
    addEventListener("pointerdown", close, true);
    return () => removeEventListener("pointerdown", close, true);
  }, [open]);
  const elsewhere = Object.keys(registry.attention).some((p) => p !== project && p !== "*");
  return (
    <nav className="crumbs" aria-label="Where you are" ref={ref}>
      <button type="button" onClick={() => act.home()} {...tip(() => <BoxCard id="" />)}>
        {project}
      </button>
      <button
        type="button"
        className={"icon small " + (elsewhere ? "attention" : "")}
        aria-label="Switch project"
        aria-expanded={open}
        onClick={() => {
          hide();
          setOpen(!open);
        }}
        {...tip("Switch project" + (elsewhere ? ". Others have open alerts" : ""))}
      >
        <ChevronDown size={14} strokeWidth={1.8} />
      </button>
      {open && (
        <div className="projects">
          {registry.projects.map((name) => (
            <button
              type="button"
              key={name}
              className={name === project ? "active" : ""}
              onClick={() => {
                setOpen(false);
                act.project(name);
              }}
              {...tip(
                registry.health[name]?.[1]
                  ? "The last scan failed: " + registry.health[name][1]
                  : plural(registry.attention[name] || 0, "open alert"),
              )}
            >
              {name}
              {registry.attention[name] > 0 && <i className="dot red" />}
            </button>
          ))}
        </div>
      )}
      {trail(tree, focus).map((id) => (
        <span key={id}>
          <ChevronRight size={13} strokeWidth={1.6} aria-hidden />
          <button type="button" onClick={() => act.up(id)} {...tip(() => <BoxCard id={id} />)}>
            {tree.get(id).name}
          </button>
        </span>
      ))}
    </nav>
  );
}

function Finder({ onClose }) {
  const { tree, act } = useContext(Atlas);
  const [query, setQuery] = useState("");
  const [at, setAt] = useState(0);
  const found = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return [];
    const score = (i) => {
      const name = i.name.toLowerCase();
      return name === q ? 0 : name.startsWith(q) ? 1 : name.includes(q) ? 2 : 3;
    };
    return [...tree.values()]
      .filter((i) => i.id && i.id.toLowerCase().includes(q))
      .map((i) => [score(i), i.id.length, i])
      .sort((a, b) => a[0] - b[0] || a[1] - b[1])
      .slice(0, 12)
      .map((r) => r[2]);
  }, [query, tree]);
  const pick = (item) => {
    onClose();
    act.go(item.id);
  };
  return (
    <div className="finder" onBlur={(e) => !e.currentTarget.contains(e.relatedTarget) && onClose()}>
      <input
        autoFocus
        aria-label="Find a function or file"
        placeholder="Function, file or service"
        value={query}
        onChange={(e) => {
          setQuery(e.target.value);
          setAt(0);
        }}
        onKeyDown={(e) => {
          if (e.key === "Escape") onClose();
          if (e.key === "ArrowDown" || e.key === "ArrowUp") {
            e.preventDefault();
            setAt((at + (e.key === "ArrowDown" ? 1 : -1) + found.length) % (found.length || 1));
          }
          if (e.key === "Enter" && found[at]) pick(found[at]);
        }}
      />
      {found.map((item, i) => (
        <button type="button" key={item.id} className={i === at ? "active" : ""} onClick={() => pick(item)}>
          <KindIcon kind={boxIcon(item)} size={14} />
          <span>
            {item.name}
            <small>{item.fn ? item.fn.path : item.part ? kindName(item.kind) : item.id}</small>
          </span>
        </button>
      ))}
      {query && !found.length && <p>No match</p>}
    </div>
  );
}

function Spark({ field, name, format }) {
  const { live, graph, following } = useContext(Atlas);
  const values = live.series.map((d) => d[field] || 0);
  const max = Math.max(...values);
  if (!max) return <svg viewBox="0 0 120 30" aria-hidden />;
  const show = (e) => {
    const box = e.currentTarget.getBoundingClientRect();
    const i = Math.min(29, Math.max(0, Math.floor((30 * (e.clientX - box.left)) / box.width)));
    showSoon(
      <>
        <b>{format(values[i])}</b>
        <small>
          {name}, {following ? `${(30 - i) * 10} s ago` : `${(30 - i) * 10} s before the end`}
          {graph.rev && ` · commit ${graph.rev.slice(0, 8)}`}
        </small>
      </>,
      e,
    );
  };
  return (
    <svg viewBox="0 0 120 30" preserveAspectRatio="none" onMouseEnter={show} onMouseMove={show} onMouseLeave={hide} role="img" aria-label={name + " over 5 minutes"}>
      <rect width="120" height="30" fill="transparent" />
      <polyline points={values.map((v, i) => `${(i * 120) / 29},${27 - (24 * v) / max}`).join(" ")} />
    </svg>
  );
}

export function Stats() {
  const { live, graph } = useContext(Atlas);
  const s = live.summary;
  const rows = [
    ["Calls per second", s.count ? (s.count / 300).toFixed(3) : "—", "count", (v) => plural(v, "call") + " in 10 s"],
    ["Latency p95", ms(s.p95), "p95", ms],
    ["Mean dwell", ms(s.dwell), "dwell", ms],
    ["Errors", s.count ? s.errors : "—", "errors", (v) => plural(v, "error") + " in 10 s"],
  ];
  return (
    <div className="stats">
      {rows.map(([name, value, field, format]) => (
        <div key={name}>
          <small>{name}</small>
          <b>{value}</b>
          <Spark field={field} name={name} format={format} />
        </div>
      ))}
      <small>
        {plural(graph.nodes.length, "function")}, {plural(graph.edges.length, "connection")}
      </small>
    </div>
  );
}

export function Tools({ finding, setFinding, switching }) {
  const { act, live, graph, registry, project, mode, agent, panel, compare, tour, on, presetFor, focusBox, following, title, step, picking } =
    useContext(Atlas);
  const forced = registry.settings.layout;
  const current = presetFor(focusBox);
  const health = registry.health[project];
  const stale = !health || Date.now() / 1000 - health[0] > 180;
  const agents = [...new Set(graph.nodes.map((n) => n.by?.agent).filter(Boolean))].sort();
  const toggle = (type) => act.panel(panel?.type === type ? null : { type });
  const urgent = live.alerts.length;
  const view = !on("colors") ? ["Colors off", null] : compare ? ["Compare", SIGNS.changes] : step ? ["This hour", SIGNS.changes] : [agent ? `Only ${agent}` : MODES[mode], SIGNS[mode]];
  return (
    <>
      <div className="corner top">
        {(stale || health?.[1]) && (
          <IconButton icon={Unplug} label="Watcher" alert hint={health?.[1] ? "The last scan failed: " + health[1] : "The watcher has stopped reporting"} />
        )}
        {!following && (
          <IconButton icon={History} label="Back to now" active hint={() => <>Showing {stamp(graph.ts)}. Click to return to now</>} onClick={() => act.latest()} />
        )}
        {finding ? <Finder onClose={() => setFinding(false)} /> : <IconButton icon={Search} label="Search" onClick={() => setFinding(true)} />}
        <span className="coloring" aria-live="polite" {...tip(<>Colored by: <b>{view[0]}</b></>)}>
          <i style={{ background: view[1] || "none" }} /> {view[0]}
        </span>
        <Menu icon={Layers} label={"Color by: " + MODES[mode]} active={mode !== "hot" || agent}>
          {Object.entries(MODE_ICONS).map(([key, [icon, hint]]) => (
            <span key={key} className="sign" style={{ "--sign": SIGNS[key] }}>
              <IconButton icon={icon} label={MODES[key]} active={mode === key} hint={() => <><b>{MODES[key]}</b><p>{hint}</p></>} onClick={() => act.mode(key)} />
            </span>
          ))}
          {agents.length > 0 && <hr />}
          {agents.map((name) => (
            <IconButton key={name} icon={() => <AgentIcon name={name} size={18} />} label={"Only " + name} active={agent === name} hint={`Show only what ${name} changed last`} onClick={() => act.filter(agent === name ? null : name)} />
          ))}
        </Menu>
        <Menu icon={LayoutGrid} label="Layout" active={!!forced}>
          {PRESETS.map((key) => (
            <IconButton key={key} icon={LAYOUTS[key][0]} label={LAYOUTS[key][1]} active={current === key} hint={`${LAYOUTS[key][1]}, for ${forced ? "every box" : focusBox ? title(focusBox) : "the top level"}${["condensed", "grouped"].includes(key) ? ". Point at a box to see its arrows" : ""}`} onClick={() => act.layout(key)} />
          ))}
          <hr />
          <IconButton icon={Globe} label="Use one layout everywhere" active={!!forced} hint={forced ? "One layout everywhere. Click to go back to each box's own" : "Use this layout everywhere"} onClick={() => act.settings({ layout: forced ? "" : current })} />
        </Menu>
        <IconButton icon={SlidersHorizontal} label="What to show" active={switching} aria-expanded={switching} hint="Switch arrows, colors, labels and other layers on or off" onClick={act.switches} />
        <IconButton icon={Activity} label="Live numbers" active={on("stats")} hint={() => <Stats />} onClick={() => act.layer("stats")} />
        <IconButton icon={Bell} label="Alerts" alert={urgent > 0} active={panel?.type === "alerts"} hint={urgent ? plural(urgent, "open alert") : "No open alerts"} onClick={() => toggle("alerts")} />
        <IconButton icon={Bot} label="Agents and limits" active={panel?.type === "agents"} onClick={() => toggle("agents")} />
        <IconButton icon={GitCompare} label="Compare with the snapshot before" active={!!compare} onClick={() => act.compare(compare ? null : "both")} />
        <IconButton icon={Route} label={tour.on ? "Next stop on the tour" : "Guided tour"} active={tour.on} onClick={act.tour} />
        <IconButton icon={Flame} label="Where time goes" active={panel?.type === "flame"} onClick={() => toggle("flame")} />
        <Menu icon={Settings} label="More">
          <IconButton icon={ChartNoAxesCombined} label="All charts" hint="All charts, in Grafana" onClick={() => open("http://localhost:3000/d/codeatlas-numbers/numbers?kiosk", "_top")} />
          <IconButton icon={Puzzle} label="Add-ons" onClick={() => toggle("addons")} />
          <IconButton icon={Bell} label="Desktop notifications" onClick={() => toggle("settings")} />
          <IconButton icon={Download} label="Export" onClick={() => toggle("export")} />
          <IconButton icon={Keyboard} label="Keyboard shortcuts" onClick={() => toggle("keys")} />
        </Menu>
      </div>
      <div className="corner bottom">
        <IconButton icon={Plus} label="Zoom in" onClick={() => act.zoom(1.35)} />
        <IconButton icon={Minus} label="Zoom out" onClick={() => act.zoom(1 / 1.35)} />
        <IconButton icon={Maximize} label="Fit everything" onClick={() => act.fly(null)} />
        <IconButton icon={House} label="Back to the top level" onClick={act.home} />
        <IconButton icon={BookOpen} label="What does it look like?" active={picking} hint={picking ? "Click anything to see what its look means. Click here or press Esc to stop" : "Legend picker: click anything to see only what its look means"} onClick={() => act.pick()} />
      </div>
      {on("stats") && (
        <div className="floating">
          <Stats />
        </div>
      )}
    </>
  );
}

const SLOT = 12;
const PAD = 28; // Room for the date over the last bar. Matches .track.

/**
 * One bar per hour in which something was saved, colored by agent. Scrubbing lights up what changed
 * in that hour. The last slot is now.
 */
export function Timeline() {
  const { hours, step, picked, act, compare } = useContext(Atlas);
  const track = useRef(null);
  if (!hours.length) return null;
  const most = Math.max(1, ...hours.map((h) => h.nodes.size));
  const now = hours.length;
  const at = picked && !compare ? hours.findIndex((h) => h.key === picked.hour) : now;
  const pick = (i) => {
    const to = Math.min(now, Math.max(0, i));
    if (to !== at || picked?.id) act.step(hours[to]);
  };
  const under = (e) => {
    const { right } = track.current.getBoundingClientRect();
    return Math.min(now, Math.max(0, now - Math.floor((right - PAD - e.clientX) / SLOT)));
  };
  const summary = (h) => (h.nodes.size ? plural(h.nodes.size, "function") + " changed" : "Nothing changed");
  const card = (i) => () => {
    const h = hours[i];
    if (!h) return <b>Now</b>;
    return (
      <>
        <b>{hourName(h.key)}</b>
        <small>{summary(h)}</small>
        <Authors agents={h.agents} />
        {h.nodes.size > 0 && <p><Names ids={[...h.nodes.keys()]} /></p>}
      </>
    );
  };
  let day = null;
  let labeled = -9;
  return (
    <div className={"time " + (step ? "active" : "")}>
      {step && (
        <div className="moment">
          <IconButton icon={ChevronLeft} label="Hour before" className="small" disabled={at === 0} onClick={() => pick(at - 1)} />
          <button type="button" onClick={() => act.panel({ type: "step" })} {...tip("List what changed")}>
            <b>{hourName(step.key)}</b> {summary(step)}
          </button>
          <IconButton icon={ChevronRight} label="Hour after" className="small" onClick={() => pick(at + 1)} />
          <IconButton icon={X} label="Back to now" className="small" onClick={() => act.latest()} />
        </div>
      )}
      <div
        ref={track}
        className="track"
        role="slider"
        tabIndex={0}
        aria-label="Changes by hour"
        aria-valuemin={0}
        aria-valuemax={now}
        aria-valuenow={at}
        aria-valuetext={hours[at] ? `${hourName(hours[at].key)}, ${summary(hours[at])}` : "Now"}
        onPointerDown={(e) => {
          e.currentTarget.setPointerCapture(e.pointerId);
          hide();
          pick(under(e));
        }}
        onPointerMove={(e) => {
          if (e.buttons & 1) pick(under(e));
          else showSoon(card(under(e)), e);
        }}
        onMouseLeave={leave}
        onKeyDown={(e) => {
          const to = { ArrowLeft: at - 1, ArrowRight: at + 1, Home: 0, End: now }[e.key];
          if (to == null) return;
          e.preventDefault();
          pick(to);
        }}
      >
        {hours.map((h, i) => {
          const date = new Date(h.key * 1000).toDateString();
          const label = date !== day && i - labeled > 6;
          day = date;
          if (label) labeled = i;
          return (
            <span key={h.key} className={"slot " + (i === at ? "at" : "")}>
              {label && <small>{new Date(h.key * 1000).toLocaleDateString([], { day: "numeric", month: "short" })}</small>}
              {/* The square root keeps one huge change from flattening every other bar. */}
              <span className="bar" style={{ height: h.nodes.size ? 4 + 24 * Math.sqrt(h.nodes.size / most) : 2 }}>
                {h.agents.map(([name, n]) => (
                  <i key={name} style={{ flexGrow: n, background: agentColor(name) }} />
                ))}
              </span>
            </span>
          );
        })}
        <span className={"slot now " + (at === now ? "at" : "")}>
          <span className="bar" />
        </span>
      </div>
    </div>
  );
}

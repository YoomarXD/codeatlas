import { BellOff, Check, ChevronRight, Puzzle, X } from "lucide-react";
import { useContext, useEffect, useState } from "react";
import { Facts, Names, Reading, size, Remark, Row, useBox, Who } from "./cards.jsx";
import { Prose, Ref, Source } from "./code.jsx";
import { Atlas } from "./context.js";
import { Dictionary, Legend } from "./dictionary.jsx";
import { Progress } from "./progress.jsx";
import { Disagree, Muted } from "./feedback.jsx";
import { Flames } from "./flames.jsx";
import { Guard, IconButton, tip } from "./hover.jsx";
import { AgentIcon, agentColor, ALERT_KINDS, AlertIcon, boxIcon, KindIcon, kindName } from "./icons.jsx";
import { findName } from "./names.js";
import { KIND_COLORS } from "./paint.js";
import { Asset } from "./previews.jsx";
import { Rename, SendBack } from "./sendback.jsx";
import { ADAPTER_ICONS } from "./switches.jsx";
import { ago, hourName, ms, plural, stamp, until } from "./util.js";

function Jump({ id, children }) {
  const { act, tree } = useContext(Atlas);
  const known = tree.has(id);
  return (
    <button
      type="button"
      className="jump"
      disabled={!known}
      onClick={() => act.go(id)}
      onMouseEnter={() => act.spot(id)}
      onMouseLeave={() => act.spot(null)}
    >
      {children}
    </button>
  );
}

function Alert({ alert, showNode }) {
  const { act, locate } = useContext(Atlas);
  const at = alert.node && locate(alert.node);
  const card = tip(() => (
    <>
      <h4>
        <AlertIcon kind={alert.kind} /> {alert.kind}
      </h4>
      <p><Prose from={at}>{alert.message}</Prose></p>
      <small>
        {alert.node ? <Ref id={alert.node}>{alert.node}</Ref> : (alert.project === "*" ? "All projects" : "Whole project")} · {stamp(alert.ts)}
        {alert.revision && " · commit " + alert.revision.slice(0, 8)}
        {alert.agent && " · " + alert.agent}
      </small>
    </>
  ));
  return (
    <li
      className="alert"
      {...card}
      onMouseEnter={(e) => {
        card.onMouseEnter(e);
        if (at) act.spot(at);
      }}
      onMouseLeave={() => {
        card.onMouseLeave();
        act.spot(null);
      }}
    >
      <AlertIcon kind={alert.kind} />
      <span>
        {showNode && at ? <><Ref id={at} /> in {alert.project} · {alert.kind === "Latency regression" ? "slower" : alert.kind}</> : alert.kind}
        <small>

          <Prose from={at}>{alert.message}</Prose> · {ago(alert.ts)}
        </small>
      </span>
      <Disagree {...alert} />
      <IconButton
        icon={BellOff}
        label="Dismiss"
        hint="Dismiss. It stays quiet until the problem clears and comes back"
        className="small"
        onClick={() => act.dismiss(alert.id)}
      />
    </li>
  );
}

function Alerts() {
  const { live, graph } = useContext(Atlas);
  return (
    <>
      <h2>Alerts</h2>
      <Muted />
      {!live.alerts.length && !graph.errors.length && <p>Nothing needs your attention.</p>}
      <ul>
        {live.alerts.map((a) => (
          <Alert key={a.id} alert={a} showNode />
        ))}
      </ul>
      {graph.errors.length > 0 && <h3>Files that could not be read</h3>}
      {graph.errors.map((e) => (
        <p key={e}><Prose>{e}</Prose></p>
      ))}
    </>
  );
}

function BoxExtras({ id }) {
  const { act } = useContext(Atlas);
  const { alerts, remarks } = useBox(id);
  return (
    <>
      {alerts.length > 0 && (
        <ul>
          {alerts.slice(0, 20).map((a) => (
            <Alert key={a.id} alert={a} />
          ))}
        </ul>
      )}
      {remarks.map((r) => (
        <Remark key={r.id} remark={r} onDelete={() => act.unremark(r.id)} />
      ))}
    </>
  );
}

function Ask({ fn }) {
  const { graph, project, following } = useContext(Atlas);
  const [text, setText] = useState("");
  const [answer, setAnswer] = useState("");
  const [busy, setBusy] = useState(false);
  const [failure, fail] = useState("");
  if (!following || fn.secret) return null;
  const submit = async (e) => {
    e?.preventDefault();
    setBusy(true);
    fail("");
    setAnswer("");
    try {
      const response = await fetch(
        `/api/ask?project=${encodeURIComponent(project)}&id=${graph.id}`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ node: fn.id, question: text, note: fn.note }),
        },
      );
      const result=await response.json();
      if (!response.ok) throw Error(result.explanation);
      setAnswer(result.explanation);
    } catch (error) {
      fail(error.message);
    }
    setBusy(false);
  };
  return (
    <form onSubmit={submit}>
      <input
        aria-label="Ask the local model about this function"
        placeholder="Ask about this function…"
        maxLength={400}
        required
        value={text}
        onChange={(e) => setText(e.target.value)}
      />
      <IconButton icon={ChevronRight} label="Ask the local model" type="submit" disabled={busy} />
      {(busy || failure) && <Progress error={failure} retry={submit}>Reading the code and timings…</Progress>}
      {answer && <div className="note" role="status"><Prose from={fn.id}>{answer}</Prose></div>}
    </form>
  );
}

function Calls({ name, ids }) {
  const { nodes, tree } = useContext(Atlas);
  if (!ids.length) return null;
  return (
    <>
      <h3>{name}</h3>
      {ids.slice(0, 20).map((id) => (
        <Jump key={id} id={id}>
          <KindIcon kind={nodes.get(id)?.icon || (tree.has(id) && boxIcon(tree.get(id)))} size={14} />{" "}
          {nodes.get(id)?.name || tree.get(id)?.name}
        </Jump>
      ))}
      {ids.length > 20 && <p>and {ids.length - 20} more</p>}
    </>
  );
}

/** Assets, services and other codebases on the other end of the arrows of one part of the code. */
function Links({ id }) {
  const { arrows, under } = useContext(Atlas);
  const inside = (end) => end === id || under(end, id);
  const outside = (end) => end.startsWith("@") && !inside(end);
  const uses = arrows.filter(([a, b]) => inside(a) && outside(b)).map(([, b]) => b);
  return <Calls name="Uses" ids={[...new Set(uses)]} />;
}

/** A library, or a link to the file when the import is part of this project. */
function Module({ name, from, first }) {
  const { names } = useContext(Atlas);
  const at = findName(names, name, { from, sure: true, kinds: ["file", "folder"] });
  return (
    <>
      {!first && ", "}
      {at ? <Ref id={at}>{name}</Ref> : name}
    </>
  );
}

function FunctionPanel({ id }) {
  const { graph, live, nodes, tour, act, spots } = useContext(Atlas);
  const fn = nodes.get(id);
  if (!fn) return <p>This function is not in the selected snapshot.</p>;
  if (fn.guest) return <GuestPanel fn={fn} />;
  const m = live.nodes[id];
  const step = tour.on ? tour.at : -1;
  return (
    <>
      {step >= 0 && (
        <button type="button" className="next" onClick={act.tour}>
          Stop {step + 1} of {tour.list.length} <ChevronRight size={16} />
        </button>
      )}
      {step >= 0 && step + 1 < tour.list.length && (
        <small>
          Next: <Names ids={[tour.list[step + 1]]} />
        </small>
      )}
      <h2>
        <KindIcon kind={fn.icon} size={18} /> {fn.name}
      </h2>
      <small>
        <Ref id={fn.path}>
          {fn.path}:{fn.line}
        </Ref>
        {fn.draft ? " · not committed" : ""}
        {fn.status ? " · " + fn.status : ""}
      </small>
      <BoxExtras id={id} />
      <div className="note">
        <Prose from={id}>
          {fn.note?.explanation ||
            (fn.depth ? `Loops ${fn.depth} deep. ` : "") + "No explanation has been written yet."}
        </Prose>
      </div>
      <Row name="Technique"><Prose from={id}>{fn.note?.technique || fn.technique}</Prose></Row>
      <Row name="Estimated cost">{fn.note?.complexity || fn.complexity}</Row>
      <small>
        {fn.note
          ? `${fn.model}, ${fn.note.confidence} confidence${fn.stale ? ", written for an older version" : ""}`
          : "Estimated from loops, without the functions it calls"}
      </small>
      {fn.status !== "removed" && <Source id={id} />}
      <h3>Last 5 minutes</h3>
      {m ? (
        <>
          <Row name="Calls">{m.count}</Row>
          <Row name="Latency p95">{ms(m.p95)}</Row>
          {m.dwell != null && <Row name="Mean dwell">{ms(m.dwell)}</Row>}
          <Row name="Failures">{m.errors}</Row>
          {m.growth != null && <Row name="Measured growth">n^{m.growth}</Row>}
          {m.growth != null && Math.abs(m.growth - fn.depth) > 0.75 && (
            <p className="hot">It scales differently than the loop estimate suggests.</p>
          )}
        </>
      ) : (
        <p>Not seen running.</p>
      )}
      <h3>History</h3>
      <Who fn={fn} />
      <div className="judgements">
        {fn.by?.agent && <Disagree kind="Attribution" node={id}>Disagree with attribution</Disagree>}
        {spots.has(id) && <Disagree kind="Hot spot" node={id}>Disagree with hot spot</Disagree>}
        {fn.uncalled && !fn.test && <Disagree kind="Uncalled" node={id}>Disagree with uncalled</Disagree>}
        {m?.p95 > graph.slow && <Disagree kind="Slow function" node={id}>Disagree with slow rating</Disagree>}
      </div>
      <Row name="Changes in 7 days">{fn.churn}</Row>
      <Row name="Called by">{plural(graph.edges.filter(([a, b]) => b === id && a !== id).length, "function")}</Row>
      <Row name="Tests">
        {fn.covered == null ? "No report" : fn.covered ? "Touched" : "Not touched"}
      </Row>
      <Calls name="Calls" ids={graph.edges.filter(([a]) => a === id).map(([, b]) => b)} />
      <Links id={id} />
      <Calls name="Called by" ids={graph.edges.filter(([, b]) => b === id).map(([a]) => a)} />
      {fn.dependencies.length > 0 && (
        <>
          <h3>Libraries</h3>
          <p>{fn.dependencies.map((d, i) => <Module key={d} name={d} from={id} first={!i} />)}</p>
        </>
      )}
      {fn.external.length > 0 && (
        <>
          <h3>Calls outside this map</h3>
          <p><Prose from={id}>{fn.external.slice(0, 12).map((c) => c.replace(/^\?\./, "")).join(", ")}</Prose></p>
        </>
      )}
      <Ask key={id} fn={fn} />
      {fn.status !== "removed" && !fn.secret && <SendBack key={"send" + id} id={id} unknown={!fn.note || fn.note.confidence === "low"} />}
    </>
  );
}

/** A function in a library, in another project or in a binary. */
function GuestPanel({ fn }) {
  const { arrows, tree } = useContext(Atlas);
  const ends = (test, end) => [...new Set(arrows.filter(test).map((e) => e[end]))];
  const callers = ends(([, b]) => b === fn.id, 0);
  const yours = callers.filter((id) => !id.startsWith("@"));
  return (
    <>
      <h2>
        <KindIcon kind={fn.icon} size={18} /> {fn.name}
      </h2>
      <small>
        <Ref id={fn.guest}>{tree.get(fn.guest)?.name}</Ref>
        {fn.address ? ` · ${fn.address}` : fn.line ? ` · ${fn.path.slice(fn.guest.length + 1)}:${fn.line}` : ""}
      </small>
      {fn.caption && fn.caption !== fn.address && <p>{fn.caption} ago</p>}
      {fn.note && <div className="note">{fn.note.explanation}</div>}
      {fn.gray && <p>Your code does not use this part.</p>}
      {fn.size > 0 && <Row name="Size">{plural(fn.size, "byte")}</Row>}
      {fn.icon !== "part" && <Source id={fn.id} guest />}
      {fn.icon === "part" && (
        <p>{tree.get(fn.guest)?.part.source ? "This is not a function in the package, so there is no code to show." : "Only its name is known, because its source is not on this computer."}</p>
      )}
      <Calls name="Used by your code" ids={yours} />
      <Calls name="Called by" ids={callers.filter((id) => id.startsWith("@"))} />
      <Calls name="Calls" ids={ends(([a]) => a === fn.id, 1)} />
      <SendBack key={"send" + fn.id} id={fn.id} unknown={!fn.note} />
    </>
  );
}

/** An asset, service, database, library, project or binary. */
function PartPanel({ item }) {
  const { act, arrows, live, own, under, registry, faces } = useContext(Atlas);
  const { part, id } = item;
  const status = live.parts[id];
  const inside = (end) => end === id || under(end, id);
  const far = (from, to) => [...new Set(arrows.filter((e) => inside(e[to]) && !inside(e[from])).map((e) => e[from]))];
  const vendor = own.counts.get(id);
  const { whole } = faces.get(id) || {};
  const from = registry.adapters.find((a) => a.name === part.layer);
  return (
    <>
      <h2>
        <KindIcon kind={item.kind} size={18} /> {item.name}
      </h2>
      <small>{kindName(item.kind)}{from ? `, from ${from.title}` : ""}</small>
      {part.note && (
        <>
          <div className="note">{part.note.explanation}</div>
          <small>{part.model}, {part.note.confidence} confidence</small>
        </>
      )}
      <Asset item={item} />
      {status?.text && <Row name="Status"><i className={"tone " + status.tone} /> {status.text}</Row>}
      <Facts part={part} />
      {vendor && <Row name="Used by your code">{vendor.used} of {plural(vendor.all, "function")}</Row>}
      <div className="choices">
        {whole && (
          <button type="button" className="next" onClick={() => act.whole(id)}>
            {whole === "all" ? "Show only the used parts" : "Show the whole codebase"}
          </button>
        )}
        {part.project && (
          <button type="button" className="next" onClick={() => act.project(part.project)}>
            Open its own diagram <ChevronRight size={16} />
          </button>
        )}
      </div>
      {part.kind === "library" && !part.source && !part.holds && (
        <p>
          To see its whole codebase, download its source and run{" "}
          <code>python -m codeatlas.adapters.libraries {part.name} /path/to/it</code>
        </p>
      )}
      <Calls name="Used by" ids={far(0, 1)} />
      <Calls name="Uses" ids={far(1, 0)} />
      {part.service && <Rename key={"name" + id} id={id} name={item.name} given={!part.unknown} guess={part.unknown ? part.note?.name : ""} />}
      {part.kind !== "files" && <SendBack key={"send" + id} id={id} unknown={part.unknown && !part.note} />}
    </>
  );
}

/** Switch whole adapters. One that is off does no work at all. */
function Addons() {
  const { registry, act } = useContext(Atlas);
  return (
    <>
      <h2>Add-ons</h2>
      <p>CodeAtlas works without any of these. One that is off does no work and draws nothing.</p>
      {registry.adapters.map((a) => {
        const Icon = ADAPTER_ICONS[a.name] || Puzzle;
        return (
          <label key={a.name} className="switch">
            <Icon size={16} strokeWidth={1.6} aria-hidden />
            <span>
              {a.title}
              <small>{a.problem || a.about}</small>
            </span>
            <input type="checkbox" checked={a.on && !a.problem} disabled={!!a.problem} onChange={(e) => act.adapter(a.name, e.target.checked)} />
          </label>
        );
      })}
      {!registry.adapters.length && <p>None are installed.</p>}
    </>
  );
}

function BoxPanel({ id }) {
  const { graph, registry, project, act } = useContext(Atlas);
  const box = useBox(id);
  if (!box) return null;
  if (box.item.part) return <PartPanel item={box.item} />;
  const { item, busiest, slowest, agents } = box;
  const split = registry.settings.splits[project]?.[id];
  return (
    <>
      <h2>
        <KindIcon kind={boxIcon(item)} size={18} /> {item.name}
      </h2>
      <small>{size(item)}</small>
      <BoxExtras id={id} />
      <Row name="Busiest">{busiest ? <><Names ids={[busiest.fn.id]} />, {plural(busiest.count, "call")}</> : "—"}</Row>
      <Row name="Slowest">{slowest ? <><Names ids={[slowest.fn.id]} />, {ms(slowest.p95)}</> : "—"}</Row>
      {item.by && <Row name="Last change">{item.by.agent || "Unknown"}, {ago(item.by.ts)}</Row>}
      <Row name="Changed in 7 days">{item.fns.filter((f) => f.churn).length}</Row>
      {agents.map(([name, n]) => (
        <Row key={name} name={name}>
          last changed {n}
        </Row>
      ))}
      {graph.suggestions[id] && !split && (
        <button type="button" className="next" onClick={() => act.panel({ type: "split", id })}>
          See a suggested split <ChevronRight size={16} />
        </button>
      )}
      {split && (
        <button type="button" className="next" onClick={() => act.split(id, null)}>
          Undo the split
        </button>
      )}
      <Links id={id} />
    </>
  );
}

function SplitPanel({ id }) {
  const { graph, tree, act } = useContext(Atlas);
  const groups = graph.suggestions[id];
  const item = tree.get(id);
  if (!groups || !item) return <p>No split to suggest.</p>;
  const inside = groups.reduce((n, g) => n + g.nodes.length, 0);
  return (
    <>
      <h2>Split <Ref id={id} />?</h2>
      <Disagree kind="Suggested split" node={id} />
      <p>
        These functions mostly call each other. Splitting only changes the diagram, never the code.
        {item.children.length > inside &&
          ` The other ${item.children.length - inside} stay where they are.`}
      </p>
      {groups.map((g) => (
        <div key={g.name} className="group">
          <h3>around <Prose from={g.nodes[0]}>{g.name}</Prose></h3>
          <p><Names ids={g.nodes} most={Infinity} /></p>
        </div>
      ))}
      <div className="choices">
        <button type="button" className="next" onClick={() => act.split(id, groups)}>
          <Check size={16} /> Split
        </button>
        <button type="button" className="next" onClick={() => act.split(id, false)}>
          <X size={16} /> Keep together
        </button>
      </div>
    </>
  );
}

function EdgePanel({ id }) {
  const { links, nodes, title } = useContext(Atlas);
  const link = links.find((l) => l.id === id);
  if (!link) return <p>This arrow changed. Pick another one.</p>;
  const pairs = [...link.pairs.values()].sort((a, b) => (b.seen?.count || 0) - (a.seen?.count || 0));
  return (
    <>
      <h2>
        <Ref id={link.from} /> → <Ref id={link.to} />
      </h2>
      <Reading link={link} />
      <Row name="Calls, last 5 min">{link.calls || "—"}</Row>
      <Row name="Latency p95">{ms(link.p95)}</Row>
      <Row name="Failures">{link.calls ? link.errors : "—"}</Row>
      <h3>{plural(pairs.length, "connection")}</h3>
      {pairs.slice(0, 60).map((p) => (
        <div className="pair" key={p.a + p.b}>
          <Jump id={p.a}>{nodes.get(p.a)?.name || title(p.a)}</Jump>→<Jump id={p.b}>{nodes.get(p.b)?.name || title(p.b)}</Jump>
          {p.what && p.what !== "calls" && <small>{p.what}</small>}
          {p.seen && <small>{p.seen.count}×, {ms(p.seen.p95)}</small>}
        </div>
      ))}
    </>
  );
}

function Agents() {
  const { registry, live, agent, act } = useContext(Atlas);
  const names = Object.entries(live.footprint).sort((a, b) => b[1].edits - a[1].edits);
  return (
    <>
      <h2>Agents</h2>
      {names.length === 0 && <p>No agent changes recorded in the last 7 days.</p>}
      {names.map(([name, f]) => (
        <button
          type="button"
          key={name}
          className={"agent " + (agent === name ? "active" : "")}
          aria-pressed={agent === name}
          onClick={() => act.filter(agent === name ? null : name)}
          {...tip(() => (
            <>
              <h4>
                <AgentIcon name={name} /> {name}, last 7 days
              </h4>
              <Row name="Changes">{f.edits}</Row>
              <Row name="Changed again later">{f.reworked}</Row>
              <Row name="Alerts after its changes">{f.alerts}</Row>
              <p>Click to show only its changes on the diagram</p>
            </>
          ))}
        >
          <AgentIcon name={name} />
          <span>{name}</span>
          <span className="meter">
            <i style={{ width: (100 * f.reworked) / Math.max(1, f.edits) + "%", background: agentColor(name) }} />
          </span>
          <small>{Math.round((100 * f.reworked) / Math.max(1, f.edits))}% reworked · {f.reworked} of {plural(f.edits, "change")}</small>
        </button>
      ))}
      <h3>Weekly limits</h3>
      {Object.entries(registry.weekly).map(([name, v]) => (
        <div
          key={name}
          className="budget"
          {...tip(
            v
              ? `${name} has used ${v.percent}% of its week. It resets in ${until(v.reset)}, on ${stamp(v.reset)}`
              : `${name} has not reported its weekly usage`,
          )}
        >
          <span>{name}</span>
          <span className="meter">
            <i className={v?.percent >= 90 ? "hot" : ""} style={{ width: (v?.percent || 0) + "%" }} />
          </span>
          <small>{v ? v.percent + "%" : "—"}</small>
        </div>
      ))}
      <div className="budget" {...tip(`The local model has used ${registry.calls} of its ${registry.cap} background requests in the last 24 hours. What you ask for yourself is not limited`)}>
        <span>Background notes</span>
        <span className="meter">
          <i style={{ width: Math.min(100, (100 * registry.calls) / Math.max(1, registry.cap)) + "%" }} />
        </span>
        <small>
          {registry.calls}/{registry.cap}
        </small>
      </div>
      {live.agents.length > 0 && <h3>Tokens by module, 7 days</h3>}
      {live.agents.map(([name, module, tokens, sessions, context]) => (
        <div key={name + module} className="budget" {...tip(`${plural(sessions, "session")}, largest context ${context.toLocaleString()} tokens`)}>
          <span>
            {name}, <Ref id={module}>{module}</Ref>
          </span>
          <small>{tokens.toLocaleString()}</small>
        </div>
      ))}
    </>
  );
}

function Compare() {
  const { graph, compare, act, difference } = useContext(Atlas);
  if (graph.first)
    return (
      <>
        <h2>Compare</h2>
        <p>This is the first snapshot, so there is nothing before it.</p>
      </>
    );
  const list = (s) => graph.nodes.filter((n) => n.status === s);
  return (
    <>
      <h2>Compare</h2>
      <div className="choices" role="group" aria-label="Which version to show">
        {[["before", "Before"], ["both", "Both"], ["after", "After"]].map(([key, name]) => (
          <button type="button" key={key} className={"next " + (compare === key ? "active" : "")} aria-pressed={compare === key} onClick={() => act.compare(key)}>
            {name}
          </button>
        ))}
      </div>
      {graph.nodes.some((n) => n.status) && (
        <button type="button" className="next" onClick={() => act.compare(compare)}>Zoom to the changes</button>
      )}
      {["added", "changed"].map(
        (s) =>
          list(s).length > 0 && (
            <div key={s}>
              <h3>
                {plural(list(s).length, "function")} {s}
              </h3>
              {list(s).slice(0, 80).map((n) => (
                <Jump key={n.id} id={n.id}>
                  <KindIcon kind={n.icon} size={14} /> {n.name}
                </Jump>
              ))}
            </div>
          ),
      )}
      {graph.removed.length > 0 && <h3>{plural(graph.removed.length, "function")} removed</h3>}
      {graph.removed.slice(0, 80).map((id) => (
        <Jump key={id} id={id}>{id}</Jump>
      ))}
      <h3>Connections</h3>
      <p>
        {difference.added.length} added, {difference.removed.length} removed
      </p>
    </>
  );
}

/** Everything that changed in the picked hour, one snapshot at a time. */
function Step() {
  const { step, picked, act, tree } = useContext(Atlas);
  if (!step) return <p>Pick an hour on the timeline.</p>;
  return (
    <>
      <h2>{hourName(step.key)}</h2>
      <p>{step.nodes.size ? plural(step.nodes.size, "function") + " changed" : "No functions changed"}</p>
      <Authors agents={step.agents} />
      {[...step.steps].reverse().map((s) => (
        <div key={s.id} className={picked.id && picked.id !== s.id ? "faint" : ""}>
          <h3>
            <button
              type="button"
              className="link"
              aria-pressed={picked.id === s.id}
              onClick={() => act.step(step, picked.id === s.id ? undefined : s.id)}
              {...tip(picked.id === s.id ? "Show the whole hour" : "Show only this step")}
            >
              {new Date(s.ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}
            </button>{" "}
            <small>
              {s.rev ? "commit " + s.rev.slice(0, 8) : "no commits yet"}
              {s.draft ? ", with uncommitted changes" : ""}
            </small>
          </h3>
          {!s.nodes.length && <p>No functions changed.</p>}
          {s.nodes.slice(0, 80).map(([id, kind, agent, sure]) => (
            <div className="change" key={id}>
              <i className="mark" style={{ background: KIND_COLORS[kind] }} />
              <span>
                {tree.has(id) ? <Names ids={[id]} /> : id}
                <small>
                  {kind} by {agent ? (sure ? "" : "probably ") + agent : "an unknown author"}, in{" "}
                  <Ref id={id.split(":")[0]}>{id.split(":")[0]}</Ref>
                </small>
              </span>
            </div>
          ))}
          {s.nodes.length > 80 && <p>and {(s.nodes.length - 80).toLocaleString()} more</p>}
        </div>
      ))}
    </>
  );
}

export function Authors({ agents }) {
  return (
    <p className="who wrap">
      {agents.map(([name, n]) => (
        <span key={name}>
          <AgentIcon name={name} size={14} /> {name || "Unknown"} {n}
        </span>
      ))}
    </p>
  );
}

function Settings() {
  const { registry, act } = useContext(Atlas);
  const on = registry.settings.notify;
  return (
    <>
      <h2>Desktop notifications</h2>
      <p>Everything else stays on the dashboard.</p>
      {ALERT_KINDS.map((kind) => (
        <label key={kind} className="switch">
          <AlertIcon kind={kind} />
          <span>{kind}</span>
          <input
            type="checkbox"
            checked={on.includes(kind)}
            onChange={(e) =>
              act.settings({ notify: e.target.checked ? [...on, kind] : on.filter((k) => k !== kind) })
            }
          />
        </label>
      ))}
    </>
  );
}

function Export() {
  const { graph, project, diagram } = useContext(Atlas);
  const save = (ext, text) => {
    const a = document.createElement("a");
    a.download = `${project}-${graph.id}.${ext}`;
    a.href = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  };
  return (
    <>
      <h2>Export</h2>
      <button type="button" className="next" onClick={() => save("mmd", diagram())}>
        Visible diagram as Mermaid
      </button>
      <button type="button" className="next" onClick={() => save("json", JSON.stringify({ project, ...graph }, null, 2))}>
        Whole project as JSON
      </button>
    </>
  );
}

const KEYS = [
  ["+  −", "Zoom"], ["F", "Fit the view"], ["U", "Up a level"], ["H", "Top level"],
  ["L", "What to show"], ["D", "What does it look like? Click anything to see"], ["/", "Search"], ["Space", "Play or pause a tour"], ["Q", "Ask about the stop of a tour"], ["←  →", "Step through a tour"], ["Esc", "Close"], ["?", "This list"],
];
const Shortcuts = () => (
  <>
    <h2>Keyboard</h2>
    {KEYS.map(([k, v]) => (
      <Row key={k} name={v}>
        <kbd>{k}</kbd>
      </Row>
    ))}
  </>
);

const PANELS = {
  function: FunctionPanel, box: BoxPanel, split: SplitPanel, edge: EdgePanel, alerts: Alerts,
  addons: Addons, agents: Agents, compare: Compare, step: Step, flame: Flames, settings: Settings, export: Export, keys: Shortcuts, legend: Legend,
};

const DECODED = { function: false, box: false, edge: true };

/** Slides in next to the canvas, which makes room for it, and keeps its content while it slides out. */
export function Panel({ value }) {
  const { act, on } = useContext(Atlas);
  const [last, setLast] = useState(value);
  useEffect(() => {
    if (value) setLast(value);
  }, [value]);
  const current = value || last;
  const Body = current && PANELS[current.type];
  return (
    <aside
      className={`panel ${value ? "in" : ""} ${current?.type === "flame" ? "wide" : ""}`}
      inert={!value}
      aria-label="Details"
    >
      <IconButton icon={X} label="Close" className="close" onClick={() => act.panel(null)} />
      {Body && (
        <div className="scroll" key={current.type + (current.id || "")}>
          <Guard of={current}>
            <Body id={current.id} />
          </Guard>
        </div>
      )}
      {on("dictionary") && current?.type in DECODED && (
        <Guard of={current}>
          <Dictionary id={current.id} edge={DECODED[current.type]} />
        </Guard>
      )}
    </aside>
  );
}

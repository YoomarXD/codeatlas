import { ChevronLeft, ChevronRight, Pause, Play, RotateCcw, X } from "lucide-react";
import { useContext, useEffect, useLayoutEffect, useRef } from "react";
import { Code, languageOf, Prose, Ref, useSource } from "./code.jsx";
import { Progress } from "./progress.jsx";
import { Atlas } from "./context.js";
import { IconButton } from "./hover.jsx";

const ROW = 18; // The height of a line, as in style.css

/** Time to read a caption, after the glide to it. */
export const readingTime = (step) => 2200 + Math.min(9000, step.caption.length * 55) + (step.lines ? 900 : 0);

/** The code of the function a step is about, with the lines it points at lit up. */
export function Stage({ step }) {
  const { nodes, title } = useContext(Atlas);
  const fn = nodes.get(step.node);
  const id = fn ? step.node : null;
  const found = useSource(id);
  const pane = useRef(null);
  const [from, to] = step.lines || [];
  useLayoutEffect(() => {
    if (!pane.current) return;
    // Worked out from the line numbers, because the band itself is still on its way.
    const first = from ? (from - fn.line) * ROW : 0;
    const tall = from ? (to - from + 1) * ROW : 0;
    const top = from ? first - Math.max(24, (pane.current.clientHeight - tall) / 2) : 0;
    pane.current.scrollTo({ top, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  }, [from, to, found]);
  if (!fn) return <aside className="stage" aria-label="Code"><h2>{title(step.node)}</h2><p>This step is about all of it.</p></aside>;
  const count = found?.code?.split("\n").length || 0;
  return (
    <aside className="stage" aria-label="Code">
      <h2>{fn.name}</h2>
      <small><Ref id={fn.path}>{fn.path}</Ref>{from && `, line${to > from ? "s" : ""} ${from}`}{to > from && `–${to}`}</small>
      {!found && <Progress>Reading source…</Progress>}
      {found && found.code == null && <Progress error={found.reason} retry={found.retry} />}
      {found?.code != null && (
        <div className="lined" ref={pane}>
          {from && <i className="band" style={{ "--row": from - fn.line, "--rows": to - from + 1 }} />}
          <div className="numbers" aria-hidden>
            {Array.from({ length: count }, (_, i) => (
              <span key={i} className={fn.line + i >= from && fn.line + i <= to ? "on" : ""}>{fn.line + i}</span>
            ))}
          </div>
          <Code text={found.code} language={languageOf(id)} from={id} plain />
        </div>
      )}
    </aside>
  );
}

/** Caption and controls of a tour that an agent sent. It glides on by itself until it is paused. */
export function Player({ tour }) {
  const { act, on } = useContext(Atlas);
  const { title, steps, at, playing } = tour;
  const step = steps[at];
  const last = at === steps.length - 1;
  useEffect(() => {
    if (!playing) return;
    const timer = setTimeout(() => act.play(last ? { playing: false } : { at: at + 1 }), readingTime(step));
    return () => clearTimeout(timer);
  }, [playing, at, steps]);
  return (
    <section className="player" aria-label={"Tour: " + title}>
      <header>
        <b>{title}</b>
        <small>{at + 1} of {steps.length}</small>
        <IconButton icon={X} label="End the tour" className="small" onClick={() => act.play(null)} />
      </header>
      {on("captions") && <p aria-live="polite"><Prose from={step.node}>{step.caption}</Prose></p>}
      <footer>
        <IconButton icon={ChevronLeft} label="Step back" disabled={!at} onClick={() => act.play({ at: at - 1, playing: false })} />
        <IconButton
          icon={playing ? Pause : last ? RotateCcw : Play}
          label={playing ? "Pause" : last ? "Play again" : "Play"}
          onClick={() => act.play(playing ? { playing: false } : { playing: true, at: last ? 0 : at })}
        />
        <IconButton icon={ChevronRight} label="Step forward" disabled={last} onClick={() => act.play({ at: at + 1, playing: false })} />
        <span className="track-dots">
          {steps.map((s, i) => (
            <button type="button" key={i} aria-label={`Step ${i + 1}`} aria-current={i === at} onClick={() => act.play({ at: i, playing: false })} />
          ))}
        </span>
      </footer>
    </section>
  );
}

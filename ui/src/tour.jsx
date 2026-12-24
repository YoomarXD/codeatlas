import { ChevronLeft, ChevronRight, MessageCircleQuestionMark, Pause, Play, RotateCcw, SendHorizontal, Volume2, VolumeX, X } from "lucide-react";
import { useContext, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Code, languageOf, Prose, Ref, useSource } from "./code.jsx";
import { Progress } from "./progress.jsx";
import { Atlas } from "./context.js";
import { IconButton } from "./hover.jsx";
import { ask, reading, useReader } from "./speech.js";
import "./speech.css";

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

/** A question about the stop on screen, and its answer. The tour stays paused until it is played again. */
function Question({ tour, step, aloud }) {
  const { act, project } = useContext(Atlas);
  const [said, setSaid] = useState(null);
  const box = useRef(null);
  const quiet = useRef(() => {}); // Ends the request or the voice of the last question
  useEffect(() => box.current.focus(), [tour.asking]);
  useEffect(() => () => quiet.current(), []);
  const send = async (e) => {
    e.preventDefault();
    const question = box.current.value.trim();
    if (!question) return;
    quiet.current();
    box.current.blur(); // So that Space plays the tour again
    const request = new AbortController();
    quiet.current = () => request.abort();
    setSaid({ question });
    const { node, lines, caption } = step;
    try {
      const answer = await ask({ project, tour: tour.title, node, lines, caption, question }, request.signal);
      if (request.signal.aborted) return;
      setSaid({ question, ...answer });
      if (!answer.ok) return;
      box.current.value = "";
      if (aloud) quiet.current = reading(answer.text).play(() => {});
    } catch {
      if (!request.signal.aborted) setSaid({ question, text: "CodeAtlas did not answer" });
    }
  };
  return (
    <div className="asking">
      {said && <small>{said.question}</small>}
      {said && !said.text && <Progress>Looking for an answer…</Progress>}
      {said?.text && <p aria-live="polite"><Prose from={step.node}>{said.text}</Prose></p>}
      {said?.ok && <small>{said.by}. Space plays on, Q asks again</small>}
      <form onSubmit={send}>
        <input
          ref={box} maxLength={400} placeholder="Ask about this stop" aria-label="Ask about this stop"
          onKeyDown={(e) => {
            if (e.key !== "Escape") return;
            e.stopPropagation();
            act.play({ asking: null });
          }}
        />
        <IconButton icon={SendHorizontal} label="Ask" type="submit" />
      </form>
    </div>
  );
}

/** Caption and controls of a tour that an agent sent. It moves on when the voice ends, or on a timer without one. */
export function Player({ tour }) {
  const { act, on } = useContext(Atlas);
  const { title, steps, at, playing, asking } = tour;
  const step = steps[at];
  const last = at === steps.length - 1;
  const voice = useReader(on("speech"));
  const [trouble, setTrouble] = useState("");
  const [tries, retry] = useState(0);
  const texts = useRef({}); // What is being read, and the stop after it
  const latest = useRef(act);
  latest.current = act;
  useEffect(() => {
    if (!playing || !voice) return;
    const next = () => latest.current.play(last ? { playing: false } : { at: at + 1 });
    let timer;
    let pause;
    if (voice.name && step.caption) {
      const before = texts.current.steps === steps ? texts.current : {};
      const made = (i) => before[i] || (steps[i]?.caption ? reading(steps[i].caption) : null);
      texts.current = { steps, [at]: made(at), [at + 1]: made(at + 1) };
      // The camera leaves first, and the voice begins on the way.
      timer = setTimeout(() => {
        pause = texts.current[at].play((how) => {
          setTrouble(how === "ended" ? "" : how);
          timer = setTimeout(next, how === "ended" ? (step.lines ? 1100 : 500) : readingTime(step));
        });
      }, 350);
    } else timer = setTimeout(next, readingTime(step));
    return () => {
      clearTimeout(timer);
      pause?.();
    };
  }, [playing, at, steps, voice, tries]);
  useEffect(() => {
    if (playing && asking) act.play({ asking: null });
  }, [playing, asking]);
  const silent = voice?.why
    || (trouble === "blocked" && "Chrome keeps this quiet until you click. Click here for sound")
    || (trouble && "The voice failed, so this stop ran on a timer");
  return (
    <section className="player" aria-label={"Tour: " + title}>
      <header>
        <b>{title}</b>
        <small>{at + 1} of {steps.length}</small>
        <IconButton
          icon={silent ? VolumeX : Volume2} label={silent || "Reading aloud. Click for silence"} alert={trouble === "blocked"}
          className="small" onClick={() => (trouble ? (setTrouble(""), retry(tries + 1)) : act.layer("speech"))}
        />
        <IconButton icon={X} label="End the tour" className="small" onClick={() => act.play(null)} />
      </header>
      {on("captions") && <p aria-live="polite"><Prose from={step.node}>{step.caption}</Prose></p>}
      {asking && !playing && <Question key={at} tour={tour} step={step} aloud={voice?.name} />}
      <footer>
        <IconButton icon={ChevronLeft} label="Step back" disabled={!at} onClick={() => act.play({ at: at - 1, playing: false })} />
        <IconButton
          icon={playing ? Pause : last ? RotateCcw : Play}
          label={playing ? "Pause" : last ? "Play again" : "Play"}
          onClick={() => act.play(playing ? { playing: false } : { playing: true, at: last ? 0 : at })}
        />
        <IconButton icon={ChevronRight} label="Step forward" disabled={last} onClick={() => act.play({ at: at + 1, playing: false })} />
        <IconButton icon={MessageCircleQuestionMark} label="Ask about this stop" onClick={() => act.play({ playing: false, asking: performance.now() })} />
        <span className="track-dots">
          {steps.map((s, i) => (
            <button type="button" key={i} aria-label={`Step ${i + 1}`} aria-current={i === at} onClick={() => act.play({ at: i, playing: false })} />
          ))}
        </span>
      </footer>
    </section>
  );
}

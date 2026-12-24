import { Component, useLayoutEffect, useRef, useState, useSyncExternalStore } from "react";
import { gap, placeCard } from "./place.js";

// One card for the whole app. The delay stops popups flickering as the mouse crosses the screen.
const DELAY = 380;
let card = null;
let timer = 0;
let pending = null;
let clickable = false;
let quiet = false;
let spread = null; // Where the card is now, to tell a mouse that is on its way to it
let reach = Infinity;
// When the view moves, things slide under a resting mouse. They stay quiet until it really moves.
let mouse = null;
let resting = null;
let waiting = null;
addEventListener("mousemove", (e) => (mouse = { x: e.clientX, y: e.clientY }), true);
export function rest() {
  resting = mouse;
  waiting = null;
}
const asleep = (e) => {
  if (resting && resting.x === e.clientX && resting.y === e.clientY) return true;
  resting = null;
  return false;
};
const listeners = new Set();
const publish = (next) => {
  card = next;
  for (const l of listeners) l();
};

/** While the legend picker is on, pointing at things says nothing. */
export function mute(on) {
  quiet = on;
  hide();
}
/** Show a card right away, and keep it until something else is clicked or the view moves. */
export function pin(content, event, ends) {
  clearTimeout(timer);
  pending = null;
  publish({ content, ends, at: { x: event.clientX, y: event.clientY }, pinned: true });
}
/** Whether the mouse is getting closer to a card that has something to click. */
function nearing(event) {
  if (!card || !clickable || !spread) return false;
  const now = gap(spread, { x: event.clientX, y: event.clientY });
  const closer = now < reach;
  reach = now;
  return closer;
}

/**
 * Show a card for what is under the mouse. `key` is the node it is about, and `ends` are the nodes
 * the card must not cover.
 */
export function showSoon(content, event, key, ends) {
  if (quiet || card?.pinned) return;
  if (asleep(event)) {
    waiting = [content, key, ends];
    return;
  }
  waiting = null;
  const at = { x: event.clientX, y: event.clientY };
  clearTimeout(timer);
  pending = { content, key, at, ends };
  // On the way to a card the mouse can cross other things. They wait longer.
  timer = setTimeout(() => pending && publish(pending), card ? (clickable ? (nearing(event) ? 420 : 160) : 90) : DELAY);
}
export function follow(event) {
  if (waiting && !asleep(event)) showSoon(waiting[0], event, waiting[1], waiting[2]);
  if (pending) pending.at = { x: event.clientX, y: event.clientY };
}
export function hide() {
  clearTimeout(timer);
  pending = null;
  if (card) publish(null);
}
/** The mouse left. A card with links in it waits a moment, so the mouse can reach them. */
export function leave() {
  waiting = null;
  if (card?.pinned) return;
  if (!card || !clickable) return hide();
  clearTimeout(timer);
  pending = null;
  // A card in empty space can be a little away from what it is about.
  const far = spread && mouse ? gap(spread, mouse) : 0;
  timer = setTimeout(hide, 280 + Math.min(700, far * 2.5));
}
const stay = () => {
  if (card?.pinned) return;
  clearTimeout(timer);
  pending = null;
};
const subscribe = (l) => (listeners.add(l), () => listeners.delete(l));
export const useHover = () => useSyncExternalStore(subscribe, () => card);

/** Props that give any element a hover card. Content can be a function, built only when shown. */
export function tip(content, key) {
  return {
    onMouseEnter: (e) => showSoon(content, e, key),
    onMouseMove: follow,
    onMouseLeave: leave,
    onFocus: (e) => {
      if (!e.target.matches(":focus-visible")) return;
      const r = e.currentTarget.getBoundingClientRect();
      showSoon(content, { clientX: r.left, clientY: r.bottom }, key);
    },
    onBlur: hide,
  };
}

const Content = ({ of }) => (typeof of === "function" ? of() : of);

/** A card or panel that fails must not take the diagram with it. */
export class Guard extends Component {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  componentDidCatch(error) {
    console.error(error);
  }
  componentDidUpdate(before) {
    if (this.state.failed && before.of !== this.props.of) this.setState({ failed: false });
  }
  render() {
    return this.state.failed ? <p>This could not be shown.</p> : this.props.children;
  }
}

const boxOf = (e) => {
  const r = e.getBoundingClientRect();
  return { x: r.x, y: r.y, w: r.width, h: r.height };
};
const GROW = 6;
const roomy = (r) => ({ x: r.x - GROW, y: r.y - GROW, w: r.w + 2 * GROW, h: r.h + 2 * GROW });
/** The part of a node that must stay readable: all of it, or only the title of an open box. */
function bodyOf(id) {
  const node = document.querySelector(`.react-flow__node[data-id="${CSS.escape(id)}"]`);
  const part = node && (node.querySelector(".open header") || node);
  return part && roomy(boxOf(part));
}
/** Points along an arrow, so its card does not sit on the line either. */
function along(ends) {
  const line = ends?.length === 2 && document.getElementById(ends.join("\n"));
  if (!line?.getTotalLength) return [];
  const length = line.getTotalLength();
  const m = line.getScreenCTM();
  return Array.from({ length: 15 }, (_, i) => line.getPointAtLength((length * i) / 14).matrixTransform(m));
}
function beside({ width, height }, { at, ends }) {
  const view = { w: innerWidth, h: innerHeight };
  const card = { w: width, h: height };
  const shown = [...document.querySelectorAll(".react-flow__node-leaf, .open header, .onarrow, .corner, .crumbs, .track, .explainer, .react-flow__minimap")]
    .map(boxOf)
    .filter((r) => r.x < view.w && r.y < view.h && r.x + r.w > 0 && r.y + r.h > 0);
  const panel = document.querySelector(".panel.in, .stage");
  const focus = [...document.querySelectorAll(".node.selected,.node.spot")].map(boxOf);
  const never = [...ends.map(bodyOf), ...focus, panel && boxOf(panel)].filter(Boolean);
  const { x, y, covers } = placeCard({ card, at, view, never, avoid: shown, path: along(ends) });
  return { left: x, top: y, covers };
}
/** Try the full card first, then narrower ones, until one fits in empty space. */
function shrink(card, current) {
  let best = null;
  for (const fit of ["", "narrow", "small"]) {
    card.dataset.fit = fit;
    const size = card.getBoundingClientRect();
    const spot = { ...beside(size, current), fit, width: size.width, height: size.height };
    if (!best || spot.covers < best.covers) best = spot;
    if (!best.covers) break;
  }
  card.dataset.fit = best.fit;
  return best;
}

export function HoverCard() {
  const current = useHover();
  const ref = useRef(null);
  const [place, setPlace] = useState(null);
  useLayoutEffect(() => {
    if (!current) return setPlace(null);
    const settle = () => {
      if (!ref.current) return;
      clickable = !!ref.current.querySelector(".ref, audio, video, .model, button");
      let spot;
      if (current.ends) spot = shrink(ref.current, current);
      else {
        ref.current.dataset.fit = "";
        const { width, height } = ref.current.getBoundingClientRect();
        const { x, y } = current.at;
        const left = x + 18 + width > innerWidth - 8 ? x - width - 14 : x + 18;
        const top = y + 18 + height > innerHeight - 8 ? y - height - 14 : y + 18;
        spot = { left: Math.max(8, left), top: Math.max(8, top), width, height };
      }
      reach = Infinity;
      spread = { x: spot.left, y: spot.top, w: spot.width, h: spot.height };
      setPlace({ left: spot.left, top: spot.top });
    };
    settle();
    // A picture or text that arrives later makes the card grow, so it looks for a place again.
    const watch = new ResizeObserver(settle);
    watch.observe(ref.current);
    return () => watch.disconnect();
  }, [current]);
  if (!current) return null;
  const { content } = current;
  return (
    <div
      ref={ref}
      className={"hovercard" + (current.pinned ? " pinned" : "")}
      role="tooltip"
      onMouseEnter={stay}
      onMouseLeave={() => !current.pinned && hide()}
      style={place || { visibility: "hidden", left: 0, top: 0 }}
    >
      <Guard of={current}>
        <Content of={content} />
      </Guard>
    </div>
  );
}

export function IconButton({ icon: Icon, label, hint, active, alert, className = "", ...props }) {
  return (
    <button
      type="button"
      className={`icon ${active ? "active" : ""} ${alert ? "attention" : ""} ${className}`}
      aria-label={label}
      aria-pressed={active}
      {...tip(
        hint ||
          (() => <b>{label}</b>),
      )}
      {...props}
      onClick={(e) => {
        hide();
        props.onClick?.(e);
      }}
    >
      <Icon size={18} strokeWidth={1.6} aria-hidden />
    </button>
  );
}

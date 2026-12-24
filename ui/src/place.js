// Finds a spot for a card where it hides as little of the diagram as possible.

const EDGE = 8;
const STEP = 20;

const shared = (a, b) =>
  Math.max(0, Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x)) *
  Math.max(0, Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y));

/** How far a point is from a box, or 0 inside it. */
export const gap = (box, { x, y }) =>
  Math.hypot(Math.max(box.x - x, 0, x - box.x - box.w), Math.max(box.y - y, 0, y - box.y - box.h));

/**
 * Where to put a card of size `card` for something under the mouse at `at`. It never covers what is
 * in `never`, such as both ends of an arrow, if the window leaves any other place. It avoids the
 * boxes in `avoid` and the points of `path` next, and then stays close to the mouse.
 */
export function placeCard({ card, at, view, never = [], avoid = [], path = [] }) {
  const mouse = { x: at.x - 12, y: at.y - 12, w: 24, h: 24 };
  const hard = [...never, mouse];
  const right = Math.max(EDGE, view.w - card.w - EDGE);
  const bottom = Math.max(EDGE, view.h - card.h - EDGE);
  const xs = [at.x + 18, at.x - card.w - 14, at.x - card.w / 2];
  const ys = [at.y + 18, at.y - card.h - 14, at.y - card.h / 2];
  for (let x = EDGE; x < right; x += STEP) xs.push(x);
  for (let y = EDGE; y < bottom; y += STEP) ys.push(y);
  // Include exact edges of narrow gaps that the coarse grid can step over.
  for (const r of [...never,...avoid].slice(0,80)) {
    xs.push(r.x+r.w+2, r.x-card.w-2);
    ys.push(r.y+r.h+2, r.y-card.h-2);
  }
  xs.push(right);
  ys.push(bottom);
  let best = null;
  for (const wx of xs)
    for (const wy of ys) {
      const box = { x: Math.min(right, Math.max(EDGE, wx)), y: Math.min(bottom, Math.max(EDGE, wy)), w: card.w, h: card.h };
      let cost = 25 * gap(box, at);
      let covers = 0;
      if (best && cost >= best.cost) continue;
      for (const r of hard) {
        const s = shared(box, r);
        if (s) cost += 1e10 + 1e4 * s;
        covers += s > 0;
      }
      for (const r of avoid) {
        const s = shared(box, r);
        if (s) cost += 1e6 + s;
        covers += s > 0;
      }
      for (const p of path) if (!gap(box, p)) cost += 1200;
      if (!best || cost < best.cost) best = { ...box, cost, covers };
    }
  return best;
}

/**
 * Where to put a note at the left or right edge of the window. It never covers what is in focus,
 * then keeps clear of the controls, and then hides as little of the diagram as it can.
 */
export function placeNote({ note, size, focus, controls = [], avoid = [] }) {
  const left = 56; // Next to the zoom buttons
  const sides = [size.w - note.w - 16, left].filter((x) => x >= left);
  const last = size.h - note.h - 76;
  let best = null;
  for (const x of sides.length ? sides : [left])
    for (let y = 76; y <= Math.max(76, last); y += 24) {
      const box = { x, y, w: note.w, h: note.h };
      let cost = Math.min(y - 76, Math.max(0, last - y));
      const over = shared(box, focus);
      if (over) cost += 1e10 + over;
      for (const r of controls) cost += shared(box, r) && 1e8 + shared(box, r);
      for (const r of avoid) cost += shared(box, r);
      if (!best || cost < best.cost) best = { ...box, cost, over: over > 0 };
    }
  return best;
}

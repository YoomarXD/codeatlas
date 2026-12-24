// Where the camera goes. Everything here works on plain numbers, so it can be tested without a browser.

/** Room the mini map takes in the bottom right corner, with its margins. */
export const CORNER = { w: 236, h: 196 };
const SIDE = 56; // The zoom buttons on the left
const PAD = 20;

const around = (boxes) => {
  const x = Math.min(...boxes.map((r) => r.x));
  const y = Math.min(...boxes.map((r) => r.y));
  return { x, y, w: Math.max(...boxes.map((r) => r.x + r.w)) - x, h: Math.max(...boxes.map((r) => r.y + r.h)) - y };
};
export const onScreen = (view, r) => ({
  x: view.x + r.x * view.zoom, y: view.y + r.y * view.zoom, w: r.w * view.zoom, h: r.h * view.zoom,
});

/** Center some boxes in a window, away from its edges. */
function center(boxes, size, most) {
  const { x, y, w, h } = around(boxes);
  const zoom = Math.max(0.3, Math.min(most, (size.w - Math.min(150, size.w / 4)) / w, (size.h - Math.min(150, size.h / 4)) / h));
  return { x: size.w / 2 - (x + w / 2) * zoom, y: size.h / 2 - (y + h / 2) * zoom, zoom };
}

/**
 * Show some boxes. When one of them would end up under the mini map, move everything out of its
 * corner: to the left or up, whichever keeps the text larger.
 */
export function fit(boxes, size, { corner = false, most = 1.25, inner = boxes } = {}) {
  const view = center(boxes, size, most);
  if (!corner || size.w < 700) return view;
  const hits = inner.some((r) => {
    const at = onScreen(view, r);
    return at.x + at.w > size.w - CORNER.w && at.y + at.h > size.h - CORNER.h;
  });
  if (!hits) return view;
  const left = center(boxes, { w: size.w - CORNER.w, h: size.h }, most);
  const up = center(boxes, { w: size.w, h: size.h - CORNER.h }, most);
  return up.zoom > left.zoom ? up : left;
}

/**
 * The view after a side panel narrows the window: what could be read before stays in sight. It
 * shifts when there is room on the left, and shrinks only when there is not, by `least` at most.
 * The box to `keep` is always in sight.
 */
export function squeeze(view, boxes, from, to, keep, least = 0) {
  const seen = boxes.filter((r) => {
    if (r === keep) return true;
    const at = onScreen(view, r);
    const x = at.x + at.w / 2;
    const y = at.y + at.h / 2;
    return x > 0 && x < from.w && y > 0 && y < from.h;
  });
  if (!seen.length) return view;
  const all = onScreen(view, around(seen));
  const limit = to.w - PAD;
  const over = all.x + all.w - limit;
  if (over <= 0) return view;
  if (all.x - over >= SIDE) return { ...view, x: view.x - over };
  const by = Math.max(least, Math.min(1, (limit - SIDE) / all.w));
  const next = {
    x: SIDE + (view.x - all.x) * by,
    y: from.h / 2 + (view.y - from.h / 2) * by,
    zoom: view.zoom * by,
  };
  if (keep) {
    const at = onScreen(next, keep);
    if (at.x + at.w > limit) next.x -= at.x + at.w - limit;
  }
  return next;
}

/** The changed places to look at first: all of them if they stay readable together, or else the largest group. */
export function readable(groups, size, least = 0.6) {
  const all = groups.flat();
  if (!all.length || center(all, size, 1.25).zoom >= least) return all;
  let best = [];
  for (const start of [...groups].sort((a, b) => b.length - a.length)) {
    let list = start;
    // Add neighbors as long as the names stay large enough to read.
    for (const more of groups) if (more !== start && center([...list, ...more], size, 1.25).zoom >= least) list = [...list, ...more];
    if (center(list, size, 1.25).zoom >= least && list.length > best.length) best = list;
  }
  return best.length ? best : [all[0]];
}

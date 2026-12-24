// React Flow places nodes and SVG edges in the same viewport. Keep its automatic
// elevation disabled. Open boxes are backgrounds, with their headers cut out below.
export const Z = { group: 1, background: 100, regular: 200, highlighted: 300, direct: 400, focus: 500, label: 600 };
export const nodeZ = (face, depth) => (face.open ? Z.group + Math.min(90, depth) : face.focused ? Z.focus : Z.regular);
export const edgeZ = (face) => (face.direct ? Z.direct : face.selected || face.halo ? Z.highlighted : Z.background);

export function obstacles(rects, faces) {
  return [...rects].map(([id, r]) => ({ ...r, h: faces.get(id)?.open ? Math.min(r.h, 42) : r.h }));
}

// The same cutout clips paths, their wide hit targets, halos and marker tips.
export function cutouts(boxes) {
  return (
    "M-1000000 -1000000h2000000v2000000h-2000000Z" +
    boxes.map(({ x, y, w, h }) => `M${x} ${y}h${w}v${h}h-${w}Z`).join("")
  );
}

export const intersects = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

// Plan words and measurements together. A measurement belongs to one arrow only.
export function annotations(edges, boxes, scale, hovered, merge, measure) {
  const occupied = [...boxes],
    result = [],
    groups = new Map();
  const visible = edges
    .filter((e) => !e.data.faint || e.id === hovered)
    .sort((a, b) => Number(b.id === hovered) - Number(a.id === hovered) || b.zIndex - a.zIndex);
  for (const edge of visible) {
    const { word } = edge.data;
    if (!word) continue;
    const key = merge ? JSON.stringify([edge.source, word]) : edge.id;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(edge);
  }
  const put = (edge, word, label) => {
    const w = (measure(word, label) + 18) * scale,
      h = 22 * scale;
    const offsets = edge.id === hovered ? [0, -1, 1, -2, 2, -3, 3, -4, 4] : [0, -1, 1, 2, -2];
    for (const offset of offsets)
      for (const t of [edge.data.spot, 0.5, 0.35, 0.65, 0.2, 0.8]) {
        const [x, y] = edge.at(t);
        const box = { x: x - w / 2, y: y - h / 2 + offset * h, w, h };
        if (occupied.some((r) => intersects(box, r))) continue;
        occupied.push(box);
        result.push({ ...box, word, label, pace: edge.data.pace, id: edge.id + (word ? "-word" : "-number") });
        return true;
      }
    return false;
  };
  for (const group of groups.values()) {
    const word = group[0].data.word + (group.length > 1 ? " ×" + group.length : "");
    group.some((edge) => put(edge, word, ""));
  }
  for (const edge of visible) if (edge.data.label) put(edge, "", edge.data.label);
  return result;
}

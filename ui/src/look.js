/** What this window shows, for an assistant that asks. The page draws the picture itself, so nothing else on the
 * computer can end up in it, and it only goes to CodeAtlas's own server. */
const MOST = 2000; // Pixels across
const rest = (ms) => new Promise((done) => setTimeout(done, ms));

/** Wait until the camera stands still. */
async function settled() {
  let last;
  for (let i = 0; i < 30; i++) {
    await rest(120);
    const now = document.querySelector(".react-flow__viewport")?.style.transform;
    if (i && now === last) return;
    last = now;
  }
}

/** The boxes on screen that are large enough to read. */
function inView() {
  const ids = [];
  for (const box of document.querySelectorAll(".react-flow__node")) {
    const r = box.getBoundingClientRect();
    const [x, y] = [r.x + r.width / 2, r.y + r.height / 2];
    if (r.width >= 40 && x > 0 && y > 0 && x < innerWidth && y < innerHeight) ids.push(box.dataset.id);
  }
  return ids.slice(0, 60);
}

async function embedded(url) {
  const blob = await (await fetch(url)).blob();
  return new Promise((done, fail) => {
    const reader = new FileReader();
    reader.onload = () => done(reader.result);
    reader.onerror = fail;
    reader.readAsDataURL(blob);
  });
}

/** A copy of the page with its styles inside an SVG, which the browser can draw like any picture. */
async function picture() {
  const page = document.documentElement;
  const copy = page.cloneNode(true);
  const copies = [...copy.querySelectorAll("*")];
  const jobs = [];
  [...page.querySelectorAll("*")].forEach((el, i) => {
    const twin = copies[i];
    if (el.matches("script,link,style,noscript,iframe")) return twin.remove();
    if (el.scrollTop || el.scrollLeft)
      for (const child of twin.children) child.style.translate = `${-el.scrollLeft}px ${-el.scrollTop}px`;
    if (el.matches("input")) twin.setAttribute("value", el.value);
    if (el.matches("textarea")) twin.textContent = el.value;
    if (el.matches("img") && el.currentSrc)
      jobs.push(embedded(el.currentSrc).then((data) => twin.setAttribute("src", data), () => twin.removeAttribute("src")));
    if (el.matches("canvas")) {
      const still = document.createElement("img");
      still.className = el.className;
      still.style.cssText = `${el.style.cssText};width:${el.clientWidth}px;height:${el.clientHeight}px`;
      still.src = el.toDataURL();
      twin.replaceWith(still);
    }
  });
  await Promise.all(jobs);
  const style = document.createElement("style");
  style.textContent = [...document.styleSheets].flatMap((s) => [...s.cssRules].map((r) => r.cssText)).join("\n")
    + "\n*,::before,::after{animation:none!important;transition:none!important}";
  copy.querySelector("head").append(style);
  copy.style.cssText += `;width:${innerWidth}px;height:${innerHeight}px;overflow:hidden`;
  // Source code can hold control characters, which XML does not allow.
  const xml = new XMLSerializer().serializeToString(copy).replace(/[\0-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]/g, "");
  const image = new Image();
  image.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(
    `<svg xmlns="http://www.w3.org/2000/svg" width="${innerWidth}" height="${innerHeight}"><foreignObject width="100%" height="100%">${xml}</foreignObject></svg>`,
  );
  await image.decode();
  const scale = Math.min(devicePixelRatio, MOST / innerWidth);
  const canvas = document.createElement("canvas");
  canvas.width = innerWidth * scale;
  canvas.height = innerHeight * scale;
  const pen = canvas.getContext("2d");
  pen.fillStyle = getComputedStyle(document.body).backgroundColor;
  pen.fillRect(0, 0, canvas.width, canvas.height);
  pen.drawImage(image, 0, 0, canvas.width, canvas.height);
  return canvas.toDataURL("image/png");
}

/** Say on screen that somebody looked. */
function tell() {
  const note = document.createElement("div");
  note.textContent = "An assistant took a picture of this view";
  note.role = "status";
  note.style.cssText = "position:fixed;z-index:99;top:14px;left:50%;translate:-50%;padding:7px 13px;border-radius:9px;background:var(--raised);color:var(--text);box-shadow:0 6px 20px #0009;pointer-events:none";
  document.body.append(note);
  setTimeout(() => note.remove(), 3500);
}

/** Answer a request. The window in use comes first, then any in view, then a hidden one. */
export async function look(command, view) {
  await rest(document.hidden ? 1500 : document.hasFocus() ? 0 : 300);
  await settled();
  const answer = { look: command.look, view: { ...view(), inView: inView() } };
  if (command.picture) {
    try {
      answer.image = await picture();
    } catch (error) {
      answer.error = String(error.message || error);
    }
  }
  const sent = await fetch("/api/voice/seen", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(answer),
  });
  if (answer.image && sent.ok) tell();
}

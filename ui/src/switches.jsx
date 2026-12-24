import {
  Camera, Check, StickyNote as Bubble, Bell, BookA, Captions, CaseSensitive, ChartNoAxesColumn, Container, Cpu, FileImage, Flashlight, FolderGit2, GalleryThumbnails, Hash,
  Activity, Map as MapIcon, MessageCircleQuestionMark, Mic, MoveUpRight, Package, Palette, Puzzle, Server, Shapes, Tag, UserPen, Volume2, Waypoints, WholeWord,
} from "lucide-react";
import { useContext } from "react";
import { Atlas } from "./context.js";
import { tip } from "./hover.jsx";

const VIEWS = [
  ["rough", MapIcon, "Rough architecture", "Name high-level groups with the local model"],
  ["explainer", Bubble, "Explainer on focus", "Use the local model on click or keyboard focus"],
  ["feedback", Check, "Disagree buttons", "Give the checker feedback on findings"],
  ["foldlibs", Package, "Fold libraries", "Group third-party dependencies at the edge"],
  ["newlibs", Bell, "New packages", "Mark packages added in the last seven days"],
  ["focuslibs", Waypoints, "Libraries in focus", "Reveal the packages used by the selection"],
  ["mergewords", WholeWord, "Group repeated words", "One counted label per source and word"],
  ["quietmodes", Palette, "Dim other signals", "Soften hot spots and latency outside Hot paths"],
  ["zoomdetail", Tag, "Detail by zoom", "Hide secondary text at a distance"],
  ["uncalledshade", Palette, "Shade uncalled share", "Use a stronger tint for a larger share of uncalled code"],
  ["arrows", MoveUpRight, "Arrows", "Who calls whom"],
  ["numbers", Hash, "Numbers on arrows", "Calls and p95 latency of each arrow that ran in the last 5 minutes"],
  ["colors", Palette, "Colors", "Fills, agent stripes and arrow colors"],
  ["icons", Shapes, "Icons", "The icon of each box"],
  ["labels", Tag, "Names", "All text on the boxes. The hover card still says what each one is"],
  ["authors", UserPen, "Who changed it", "The agent and age under each name"],
  ["alerts", Bell, "Alerts", "The red pulse. The bell still counts them"],
  ["spots", Flashlight, "Hot spots", "The glow on code that is rewritten most, or called from the most places"],
  ["hours", ChartNoAxesColumn, "Changes by hour", "The bars at the bottom"],
  ["minimap", MapIcon, "Mini map", "The overview at the bottom right"],
  ["stats", Activity, "Live numbers", "The card with calls, latency and errors"],
  ["words", CaseSensitive, "Words on lit arrows", "One word on each arrow of the node you clicked: calls, reads, writes"],
  ["allwords", WholeWord, "Words on every arrow", "The same words everywhere"],
  ["notes", MessageCircleQuestionMark, "Note markers", "The yellow dot on nodes with notes, and the question mark on ones nobody has explained"],
  ["captions", Captions, "Tour captions", "The text of a tour that an agent plays"],
  ["speech", Volume2, "Spoken tours", "Read each stop of a tour aloud, and move on when the voice is done"],
  ["previews", GalleryThumbnails, "Asset previews", "Pictures, sounds, 3D models and file contents on hover and in the details"],
  ["pictures", Camera, "Pictures for assistants", "An assistant can ask for a picture of this view. CodeAtlas keeps it on this computer, but the assistant sees the code in it"],
  ["dictionary", BookA, "Visual dictionary", "In the details of whatever you select: what its look means"],
];
export const ADAPTER_ICONS = {
  resources: FileImage, projects: FolderGit2, libraries: Package, docker: Container, ghidra: Cpu, codegraph: Waypoints,
  voice: Mic, services: Server,
};

/** Every layer in one place. It stays open, so a few can be switched in a row. */
export function Switches() {
  const { on, act, live, registry, graph } = useContext(Atlas);
  const drawn = new Set(graph.layers.nodes.map((n) => n.layer));
  const added = registry.adapters.filter((a) => drawn.has(a.name));
  const row = ([key, Icon, label, hint]) => (
    <button
      type="button"
      key={key}
      role="switch"
      aria-checked={on(key)}
      onClick={() => act.layer(key)}
      {...tip(key === "numbers" && !live.edges.length ? "No arrow has run in the last 5 minutes, so there are no numbers yet" : hint)}
    >
      <Icon size={16} strokeWidth={1.6} aria-hidden />
      <span>{label}</span>
      <i />
    </button>
  );
  return (
    <section className="switches" aria-label="What to show">
      {VIEWS.map(row)}
      <hr />
      <label>Sketch detail
        <select value={registry.settings.sketchDepth} onChange={e => act.settings({sketchDepth:e.target.value})}>
          <option value="expand">On expand</option><option value="next">Next level</option><option value="all">All levels</option>
        </select>
      </label>
      <label>Hot spots
        <input aria-label="Hot spot count" type="number" min="1" max="25" value={registry.settings.spotCount}
          onChange={e => e.target.validity.valid && e.target.value && act.settings({spotCount:Number(e.target.value)})} />
      </label>
      {added.length > 0 && <hr />}
      {added.map((a) => row([a.name, ADAPTER_ICONS[a.name] || Puzzle, a.title, a.about]))}
    </section>
  );
}

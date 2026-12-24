import {
  AppWindow, Bell, Blocks, Bot, Box, Braces, Clapperboard, Clock, Cloud, Container, CornerDownRight, Cpu, Database, File,
  FileCog, FileStack, Folder, FolderGit2, Gauge, Globe, Image, KeyRound, Layers2, Lock, Music, Orbit, Package, Palette,
  Play, Recycle, Repeat, Settings, Sparkles, SquareFunction, Table2, Terminal, TestTube, TriangleAlert, Type, Unplug,
  Video, Zap, Ellipsis, Network, Server, AlarmClock, PlugZap,
} from "lucide-react";

const KINDS = {
  function: [SquareFunction, "Function"],
  entry: [Play, "Entry point: nothing in the code calls it, so a flow can start here"],
  storage: [Database, "Reads or writes stored data"],
  network: [Globe, "Talks to the network"],
  schedule: [Clock, "Runs on a timer or schedule"],
  setup: [Settings, "Configuration"],
  secret: [Lock, "May contain a secret"],
  test: [TestTube, "Test"],
  folder: [Folder, "Folder"],
  file: [File, "File"],
  class: [Braces, "Class"],
  split: [Layers2, "Group from a split you accepted"],
  group: [Layers2, "Functions that share a namespace or the first word of their name"],
  more: [Ellipsis, "More items"],
  image: [Image, "Image"],
  audio: [Music, "Sound"],
  video: [Video, "Video"],
  model: [Box, "3D model"],
  font: [Type, "Font"],
  scene: [Clapperboard, "Scene"],
  material: [Palette, "Material, shader or animation"],
  page: [AppWindow, "Page or style sheet"],
  data: [Table2, "Data file"],
  config: [FileCog, "Configuration"],
  files: [FileStack, "Group"],
  database: [Database, "Database"],
  external: [Cloud, "Outside service"],
  service: [Container, "Docker service"],
  daemon: [Server, "System service"],
  timer: [AlarmClock, "Timer or scheduled job"],
  symbol: [Blocks, "A name from other code"],
  project: [FolderGit2, "Another project of yours"],
  library: [Package, "Third-party code"],
  binary: [Cpu, "Binary, reversed in Ghidra"],
  part: [Blocks, "A part your code uses"],
  thunk: [CornerDownRight, "Jumps to another function"],
};
export const KIND_LIST = Object.entries(KINDS).map(([kind, [, text]]) => [kind, text]);
export const kindName = (kind) => (KINDS[kind] || KINDS.function)[1];
export function KindIcon({ kind, size = 16 }) {
  const Icon = (KINDS[kind] || KINDS.function)[0];
  return <Icon size={size} strokeWidth={1.6} aria-hidden />;
}
export const boxIcon = (item) =>
  item.kind === "function"
    ? { config: "setup" }[item.fn.icon] || item.fn.icon
    : item.part
      ? item.kind
      : item.fns?.length && item.fns.every((f) => f.test)
        ? "test"
        : item.kind;

const ALERTS = {
  "Possible secret": KeyRound,
  "Deeper loop nesting": Repeat,
  "New cycle": Orbit,
  Churn: Recycle,
  "Large change": Network,
  "Error spike": TriangleAlert,
  "Latency regression": Gauge,
  "Throughput regression": Gauge,
  "New code without coverage": TestTube,
  "Token spike": Zap,
  "Weekly usage": Gauge,
  "Telemetry silent": Unplug,
  "Scan failed": Unplug,
  "Service down": PlugZap,
};
export const ALERT_KINDS = Object.keys(ALERTS);
export function AlertIcon({ kind, size = 16 }) {
  const Icon = ALERTS[kind] || Bell;
  return <Icon size={size} strokeWidth={1.6} aria-hidden />;
}

// Colors belong to the agent, never to its rank, so a filter cannot repaint anyone.
const AGENTS = {
  Codex: ["#338ced", Terminal],
  Claude: ["#e76624", Sparkles],
  Antigravity: ["#00a888", Orbit],
  OpenCode: ["#d28e05", Braces],
};
export const AGENT_NAMES = Object.keys(AGENTS);
export const agentColor = (name) => AGENTS[name]?.[0] || (name ? "#e24d8b" : "#8892a4");
export function AgentIcon({ name, size = 16 }) {
  const Icon = AGENTS[name]?.[1] || Bot;
  return <Icon size={size} strokeWidth={1.6} color={agentColor(name)} aria-hidden />;
}

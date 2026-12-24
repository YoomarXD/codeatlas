import { Maximize2, X } from "lucide-react";
import { useContext, useEffect, useRef, useState } from "react";
import { Code } from "./code.jsx";
import { Atlas } from "./context.js";
import { IconButton } from "./hover.jsx";
import { Progress, useRead } from "./progress.jsx";

const MODELS = /\.(glb|gltf|obj|stl|fbx|dae|3mf|vox)$/i;
const TEXT = new Set(["config", "data", "page", "scene", "material"]);
/** Whether a part of the map is a file whose contents can be shown. */
export const hasPreview = (part) =>
  !!part?.path && (["image", "audio", "video"].includes(part.kind) || TEXT.has(part.kind) || (part.kind === "model" && MODELS.test(part.name)));

const address = (project, id) => `/api/resources/file?${new URLSearchParams({ project, node: id })}`;

let viewer = null;
/** The 3D library is large, so it is only loaded once somebody looks at a model. */
const loadViewer = () => (viewer ??= import(new URL("/static/model.js", location.href).href));

function Model({ src, name, small }) {
  const box = useRef(null);
  const [attempt, retry] = useState(0);
  const [loaded, done] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    setError("");
    done(false);
    let stop = null;
    let gone = false;
    loadViewer()
      .then(({ show }) => !gone && show(box.current, src, name, { turning: small }))
      .then((end) => {
        if (gone) end?.();
        else { stop = end; done(true); }
      })
      .catch((e) => {
        viewer = null;
        if (!gone) setError(e.message || "This model could not be shown");
      });
    return () => {
      gone = true;
      stop?.();
    };
  }, [src, name, small, attempt]);
  return <>{!loaded && <Progress error={error} retry={() => retry(n=>n+1)}>Loading 3D model…</Progress>}<div hidden={!!error} className={"asset model" + (small ? " small" : "")} ref={box} role="img" aria-label={`3D model ${name}. Drag to turn it`} /></>;
}

function Contents({ id, small }) {
  const { project } = useContext(Atlas);
  const {value:found,error,retry} = useRead("/api/resources/text?" + new URLSearchParams({project,node:id}));
  if (!found || found.text == null) return <Progress error={error || found?.reason} retry={retry}>Reading preview…</Progress>;
  const lines = found.text.split("\n");
  const text = small && lines.length > 12 ? lines.slice(0, 12).join("\n") + "\n…" : found.text;
  return (
    <>
      <Code text={text || " "} language={found.language} from={id} plain />
      {found.hidden > 0 && <small>{found.hidden === 1 ? "1 private value is" : `${found.hidden} private values are`} hidden. </small>}
      {!small && found.cut && <small>Only the beginning is shown.</small>}
    </>
  );
}

function Media({ as:Tag, src, ...props }) {
  const [attempt, retry] = useState(0);
  const [state, set] = useState("loading");
  const ready = () => set("loaded");
  return <>
    {state !== "loaded" && <Progress error={state === "failed" && "Could not load this preview."}
      retry={() => {set("loading"); retry(n=>n+1);}}>Loading preview…</Progress>}
    <Tag {...props} key={attempt} src={src} onError={() => set("failed")} onLoadedMetadata={ready}
      onLoad={e=>{ready(); props.onLoad?.(e);}} />
  </>;
}

/** What a file on the map holds: a picture, a player, a model to turn, or its text. */
export function Asset({ item, small }) {
  const { project, on, act } = useContext(Atlas);
  const { part, id } = item;
  if (!on("previews") || !hasPreview(part)) return null;
  const src = address(project, id);
  if (part.kind === "image")
    return small ? (
      <Media as="img" className="asset" src={src} alt="" />
    ) : (
      <button type="button" className="enlarge" aria-label={"Show full size: " + item.name} onClick={() => act.enlarge(id)}>
        <Media as="img" className="asset" src={src} alt={item.name} />
        <Maximize2 size={15} strokeWidth={1.8} aria-hidden />
      </button>
    );
  if (part.kind === "audio") return <Media as="audio" className="asset" controls preload="metadata" src={src} />;
  if (part.kind === "video") return <Media as="video" className="asset" controls={!small} muted={small} autoPlay={small} loop={small} src={src} />;
  if (part.kind === "model") return <Model src={src} name={part.name} small={small} />;
  return <Contents id={id} small={small} />;
}

/** One picture at its full size, over the diagram and next to its details. */
export function Lightbox({ id }) {
  const { project, tree, act } = useContext(Atlas);
  const item = tree.get(id);
  const [size, setSize] = useState("");
  if (!item) return null;
  return (
    <div className="lightbox" role="dialog" aria-label={item.name} onClick={(e) => e.target === e.currentTarget && act.enlarge(null)}>
      <figure>
        <Media as="img"
          src={address(project, id)}
          alt={item.name}
          onLoad={(e) => setSize(`${e.target.naturalWidth} × ${e.target.naturalHeight}`)}
        />
        <figcaption>
          {item.name} <small>{size}</small>
        </figcaption>
      </figure>
      <IconButton icon={X} label="Close the picture" className="close" onClick={() => act.enlarge(null)} />
    </div>
  );
}

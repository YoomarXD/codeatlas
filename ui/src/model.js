// A small viewer for 3D models. It is a bundle of its own, loaded only when a model is shown.
import {
  AmbientLight, Box3, Color, DirectionalLight, DoubleSide, Group, HemisphereLight, LoadingManager, Mesh, MeshStandardMaterial,
  PerspectiveCamera, Scene, Vector3, WebGLRenderer,
} from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { ThreeMFLoader } from "three/examples/jsm/loaders/3MFLoader.js";
import { ColladaLoader } from "three/examples/jsm/loaders/ColladaLoader.js";
import { FBXLoader } from "three/examples/jsm/loaders/FBXLoader.js";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { OBJLoader } from "three/examples/jsm/loaders/OBJLoader.js";
import { STLLoader } from "three/examples/jsm/loaders/STLLoader.js";
import { VOXLoader } from "three/examples/jsm/loaders/VOXLoader.js";

const plain = () => new MeshStandardMaterial({ color: 0xa9b6cc, roughness: 0.75, metalness: 0.05, side: DoubleSide });
const LOADERS = {
  glb: [GLTFLoader, (r) => r.scene],
  gltf: [GLTFLoader, (r) => r.scene],
  obj: [OBJLoader],
  fbx: [FBXLoader],
  dae: [ColladaLoader, (r) => r.scene],
  "3mf": [ThreeMFLoader],
  stl: [STLLoader, (geometry) => new Mesh(geometry, plain())],
  vox: [VOXLoader, (r) => r.scene ?? r],
};

/** Draw a model in a box on the page. Returns what stops it. */
export async function show(box, src, name, { turning } = {}) {
  const [Loader, pick = (r) => r] = LOADERS[name.split(".").pop().toLowerCase()];
  const manager = new LoadingManager();
  // Files that belong to the model are asked for by name, and the server checks that it names them.
  manager.setURLModifier((url) => {
    if (url === src || /^(blob|data):/.test(url)) return url;
    const file = decodeURIComponent(url.split("/api/resources/").pop());
    return `${src}&beside=${encodeURIComponent(file)}`;
  });
  const model = pick(await new Loader(manager).loadAsync(src));
  const holder = new Group();
  holder.add(model);
  model.traverse((part) => {
    if (part.isMesh && !part.material) part.material = plain();
  });
  // Models come in any size and place. Bring each to the middle, at the same size.
  const bounds = new Box3().setFromObject(model);
  const size = bounds.getSize(new Vector3());
  if (!Number.isFinite(size.x) || !Math.max(size.x, size.y, size.z)) throw Error("The model is empty");
  model.position.sub(bounds.getCenter(new Vector3()));
  holder.scale.setScalar(2 / Math.max(size.x, size.y, size.z));

  const scene = new Scene();
  scene.background = new Color(0x161c26);
  const key = new DirectionalLight(0xffffff, 2.4);
  key.position.set(3, 5, 4);
  scene.add(holder, key, new HemisphereLight(0xdfe8ff, 0x39404d, 1.6), new AmbientLight(0xffffff, 0.5));
  const camera = new PerspectiveCamera(38, 1, 0.01, 60);
  camera.position.set(2.3, 1.6, 2.9);
  const renderer = new WebGLRenderer({ antialias: true });
  renderer.setPixelRatio(Math.min(2, devicePixelRatio));
  box.replaceChildren(renderer.domElement);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enablePan = false;
  controls.enableDamping = true;
  controls.minDistance = 1.4;
  controls.maxDistance = 9;
  controls.autoRotate = !!turning && !matchMedia("(prefers-reduced-motion: reduce)").matches;
  controls.addEventListener("start", () => (controls.autoRotate = false));

  const fit = () => {
    const { clientWidth: w, clientHeight: h } = box;
    if (!w || !h) return;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
  };
  fit();
  const watch = new ResizeObserver(fit);
  watch.observe(box);
  renderer.setAnimationLoop(() => {
    controls.update();
    renderer.render(scene, camera);
  });
  return () => {
    watch.disconnect();
    renderer.setAnimationLoop(null);
    controls.dispose();
    scene.traverse((part) => {
      part.geometry?.dispose();
      for (const m of [part.material].flat()) m?.dispose?.();
    });
    renderer.dispose();
    renderer.forceContextLoss();
    renderer.domElement.remove();
  };
}

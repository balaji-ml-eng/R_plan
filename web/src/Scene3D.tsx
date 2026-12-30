import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { makeField, sample, type Field } from "./field";
import { fmt } from "./draw";
import { frameOf, groundTexture, label, planTexture } from "./textures";
import { INK } from "./themes";
import { inside } from "./design";
import { buildModel } from "./model";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import type { Earthwork, Option, Plot, Pt, Site } from "./types";

export const STAGES = ["Survey", "Cleared", "Levelled", "Layout", "Built"];

export interface Layers { numbers: boolean; houses: boolean; contours: boolean; cutfill: boolean; dimensions: boolean }
export interface Cursor { x: number; y: number; z: number; plot: Plot | null }
export interface SceneHandle { zoom(k: number): void; home(): void; top(): void }
interface Props {
  site: Site; earth: Earthwork | null; option: Option | null; stage: number; layers: Layers; stretch: number; theme: string;
  onPick: (no: number | null) => void;
  onCursor: (c: Cursor | null) => void; onHeading: (deg: number) => void;
}

interface Model {
  group: THREE.Group;
  /** Apply the animated state: clearing, levelling, plan fade-in and building rise, each 0..1. */
  apply(s: number[]): void;
  terrain: THREE.Mesh;
  field: Field;
}

/** The colour of the aerial photo at a point on the land. */
function photoColours(site: Site, photo: HTMLImageElement | null) {
  const p = site.photo;
  if (!p || !photo) return null;
  const c = document.createElement("canvas");
  c.width = photo.width;
  c.height = photo.height;
  const ctx = c.getContext("2d")!;
  ctx.drawImage(photo, 0, 0);
  const { data } = ctx.getImageData(0, 0, c.width, c.height);
  return (x: number, y: number, out: THREE.Color) => {
    const i = Math.min(c.width - 1, Math.max(0, Math.floor(((x - p.x0) / (p.x1 - p.x0)) * c.width)));
    const j = Math.min(c.height - 1, Math.max(0, Math.floor(((p.y1 - y) / (p.y1 - p.y0)) * c.height)));
    const k = (j * c.width + i) * 4;
    return out.setRGB(data[k] / 255, data[k + 1] / 255, data[k + 2] / 255, THREE.SRGBColorSpace);
  };
}

function build(site: Site, earth: Earthwork | null, option: Option | null, layers: Layers, stretch: number, photo: HTMLImageElement | null): Model {
  const f = makeField(site, earth);
  const fr = frameOf(f);
  const group = new THREE.Group();
  const cx = fr.x + fr.w / 2, cy = fr.y + fr.h / 2;
  const base = f.low - Math.max(2.5, fr.w * 0.035);
  const up = (z: number) => (z - base) * stretch;
  const at = (x: number, y: number, z: number) => new THREE.Vector3(x - cx, up(z), cy - y);

  const geometry = new THREE.PlaneGeometry(fr.w, fr.h, f.cols - 1, f.rows - 1);
  geometry.rotateX(-Math.PI / 2);
  const position = geometry.attributes.position as THREE.BufferAttribute;

  const drape = (map: THREE.Texture, extra: THREE.MeshStandardMaterialParameters = {}) => {
    const m = new THREE.Mesh(geometry, new THREE.MeshStandardMaterial({ map, roughness: 0.95, alphaTest: 0.02, transparent: true, ...extra }));
    m.receiveShadow = true;
    m.frustumCulled = false;
    group.add(m);
    return m;
  };
  const depth = earth?.max_depth_m ?? 1;
  const survey = drape(groundTexture(f, site, "survey", layers.contours, depth, photo), { transparent: false, alphaTest: 0.5 });
  const soil = drape(groundTexture(f, site, "soil", false, depth), { polygonOffset: true, polygonOffsetFactor: -1, depthWrite: false });
  const cutfill = layers.cutfill && earth ? drape(groundTexture(f, site, "cutfill", false, depth), { polygonOffset: true, polygonOffsetFactor: -3, depthWrite: false }) : null;
  const plan = option ? drape(planTexture(f, site, option), { polygonOffset: true, polygonOffsetFactor: -2, depthWrite: false }) : null;

  // Cut-away soil block under the land.
  const ring: Pt[] = [];
  for (let i = 0; i + 1 < site.boundary.length; i++) {
    const [a, b] = [site.boundary[i], site.boundary[i + 1]];
    const n = Math.max(1, Math.round(Math.hypot(b[0] - a[0], b[1] - a[1])));
    for (let k = 0; k < n; k++) ring.push([a[0] + ((b[0] - a[0]) * k) / n, a[1] + ((b[1] - a[1]) * k) / n]);
  }
  ring.push(ring[0]);
  const wall = new THREE.BufferGeometry();
  const wallPos = new THREE.BufferAttribute(new Float32Array(ring.length * 9), 3);
  const wallCol = new Float32Array(ring.length * 9);
  const index: number[] = [];
  const shades = INK.base.map((c) => new THREE.Color(c));
  ring.forEach((_, n) => shades.forEach((c, row) => c.toArray(wallCol, (n * 3 + row) * 3)));
  for (let n = 0; n + 1 < ring.length; n++)
    for (let row = 0; row < 2; row++) {
      const a = n * 3 + row, b = a + 3;
      index.push(a, b, a + 1, b, b + 1, a + 1);
    }
  wall.setAttribute("position", wallPos);
  wall.setAttribute("color", new THREE.BufferAttribute(wallCol, 3));
  wall.setIndex(index);
  const walls = new THREE.Mesh(wall, new THREE.MeshLambertMaterial({ vertexColors: true, side: THREE.DoubleSide }));
  walls.frustumCulled = false;
  const rim = new THREE.Line(new THREE.BufferGeometry().setAttribute("position", new THREE.BufferAttribute(new Float32Array(ring.length * 3), 3)),
    new THREE.LineBasicMaterial({ color: INK.rim }));
  rim.frustumCulled = false;
  group.add(walls, rim);

  // Existing trees and structures from the surface model; they sink away when the land is cleared.
  const standing = new THREE.Group();
  if (site.terrain?.objects) {
    const cells: [number, number, number][] = [];
    for (let j = 0; j < f.rows; j++)
      for (let i = 0; i < f.cols; i++) {
        const h = f.objects[j * f.cols + i], x = f.x0 + i * f.step, y = f.y0 + j * f.step;
        if (h > 0.6 && inside(site.boundary, x, y)) cells.push([x, y, h]);
      }
    const blocks = new THREE.InstancedMesh(new THREE.IcosahedronGeometry(0.5, 1), new THREE.MeshLambertMaterial({ color: "#ffffff", flatShading: true }), cells.length);
    const colourAt = photoColours(site, photo);
    const m = new THREE.Matrix4(), colour = new THREE.Color();
    cells.forEach(([x, y, h], n) => {
      const g = sample(f, f.ground, x, y);
      // Real heights: only the ground is exaggerated, or trees turn into spikes.
      m.makeScale(f.step * 2.4, h, f.step * 2.4).setPosition(at(x, y, g).add(new THREE.Vector3(0, h / 2, 0)));
      blocks.setMatrixAt(n, m);
      blocks.setColorAt(n, colourAt?.(x, y, colour) ?? colour.set("#5f7d3e"));
    });
    blocks.castShadow = true;
    standing.add(blocks);
  }
  group.add(standing);

  const level = (x: number, y: number) => sample(f, f.finished, x, y);
  const built = new THREE.Group();
  if (option && layers.houses) built.add(buildModel(site, option, (x, y) => at(x, y, sample(f, f.finished, x, y))));
  group.add(built);

  const numbers = new THREE.Group();
  if (option && layers.numbers && option.plots.length <= 300)
    for (const plot of option.plots) {
      const p = plot.rings[0];
      const x = (p[0][0] + p[2][0]) / 2, y = (p[0][1] + p[2][1]) / 2;
      const s = label(String(plot.no), 1.35, "#2b2c28", "rgba(255,255,255,0.92)");
      s.userData.base = up(level(x, y)) + 1.6;
      s.position.copy(at(x, y, level(x, y)));
      numbers.add(s);
    }
  group.add(numbers);

  const notes = new THREE.Group();
  const edgeSize = Math.max(2.4, fr.w / 34);
  if (layers.dimensions)
    for (const [a, b] of site.edges) {
      const length = Math.hypot(b[0] - a[0], b[1] - a[1]);
      const x = (a[0] + b[0]) / 2 + ((b[1] - a[1]) / length) * edgeSize * 1.6;
      const y = (a[1] + b[1]) / 2 - ((b[0] - a[0]) / length) * edgeSize * 1.6;
      const s = label(`${fmt(length, 1)} m`, edgeSize * 0.8, INK.ink);
      s.position.copy(at(x, y, sample(f, f.ground, (a[0] + b[0]) / 2, (a[1] + b[1]) / 2)));
      notes.add(s);
    }
  group.add(notes);

  const apply = ([clear, flat, shown, rise]: number[]) => {
    const height = (x: number, y: number) => sample(f, f.ground, x, y) * (1 - flat) + sample(f, f.finished, x, y) * flat;
    for (let row = 0; row < f.rows; row++)
      for (let i = 0; i < f.cols; i++) {
        const k = (f.rows - 1 - row) * f.cols + i;
        position.setY(row * f.cols + i, up(f.ground[k] * (1 - flat) + f.finished[k] * flat));
      }
    position.needsUpdate = true;
    geometry.computeVertexNormals();
    const rimPos = rim.geometry.attributes.position as THREE.BufferAttribute;
    ring.forEach(([x, y], n) => {
      const top = up(height(x, y));
      [0, top * 0.45, top].forEach((h, row) => wallPos.setXYZ(n * 3 + row, x - cx, h, cy - y));
      rimPos.setXYZ(n, x - cx, top + 0.12, cy - y);
    });
    wallPos.needsUpdate = rimPos.needsUpdate = true;
    wall.computeVertexNormals();
    const fade = (m: THREE.Mesh | null, value: number) => {
      if (!m) return;
      (m.material as THREE.MeshStandardMaterial).opacity = value;
      m.visible = value > 0.02;
    };
    fade(survey, 1);
    fade(soil, clear);
    fade(cutfill, flat);
    fade(plan, cutfill ? shown * 0.35 : shown);
    standing.scale.y = 1;
    standing.visible = clear < 0.98;
    standing.position.y = -clear * 6 * stretch;
    built.visible = rise > 0.01;
    // Rise from the finished ground, not from the bottom of the soil block.
    built.scale.y = Math.max(0.01, rise);
    built.position.y = up(f.low) * (1 - built.scale.y);
    numbers.visible = shown > 0.6;
    for (const s of numbers.children) s.position.y = s.userData.base + rise * (layers.houses ? 6.5 : 0);
  };
  return { group, apply, terrain: survey, field: f };
}

const TARGETS = [[0, 0, 0, 0], [1, 0, 0, 0], [1, 1, 0, 0], [1, 1, 1, 0], [1, 1, 1, 1]];

const Scene3D = forwardRef<SceneHandle, Props>(function Scene3D(props, handle) {
  const host = useRef<HTMLDivElement>(null);
  const world = useRef<{
    scene: THREE.Scene; camera: THREE.PerspectiveCamera; controls: OrbitControls; renderer: THREE.WebGLRenderer;
    sun: THREE.DirectionalLight; model: Model | null; state: number[]; dirty: boolean; size: number; framed: string;
  } | null>(null);
  const latest = useRef(props);
  latest.current = props;

  const frame = (topDown: boolean) => {
    const w = world.current;
    if (!w) return;
    const s = w.size;
    w.controls.target.set(0, s * 0.02, 0);
    w.camera.position.set(topDown ? 0 : -s * 0.6, topDown ? s * 2.35 : s * 1.25, topDown ? 0.01 : s * 1.5);
    w.controls.update();
    w.dirty = true;
  };

  useImperativeHandle(handle, () => ({
    zoom(k) {
      const w = world.current!;
      w.camera.position.sub(w.controls.target).multiplyScalar(k).add(w.controls.target);
      w.controls.update();
      w.dirty = true;
    },
    home: () => frame(false),
    top: () => frame(true),
  }));

  useEffect(() => {
    const el = host.current!;
    const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
    renderer.setPixelRatio(Math.min(2, window.devicePixelRatio));
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    el.appendChild(renderer.domElement);
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 0.9;
    const scene = new THREE.Scene();
    const pmrem = new THREE.PMREMGenerator(renderer);
    scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
    scene.environmentIntensity = 0.3;
    scene.background = new THREE.Color(INK.sky);
    const camera = new THREE.PerspectiveCamera(36, 1, 1, 20000);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.maxPolarAngle = Math.PI * 0.47;
    const sun = new THREE.DirectionalLight("#ffe6bd", 2.7);
    sun.castShadow = true;
    sun.shadow.mapSize.set(4096, 4096);
    sun.shadow.radius = 4;
    sun.shadow.bias = -0.0005;
    scene.add(new THREE.HemisphereLight("#cfe0ff", "#7d6e55", 0.7), sun);
    const w = { scene, camera, controls, renderer, sun, model: null as Model | null, state: [...TARGETS[latest.current.stage]], dirty: true, size: 100, framed: "" };
    world.current = w;

    const ray = new THREE.Raycaster();
    const move = (e: PointerEvent) => {
      if (!w.model) return;
      const r = renderer.domElement.getBoundingClientRect();
      ray.setFromCamera(new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1), camera);
      const hit = ray.intersectObject(w.model.terrain)[0];
      const { site, option, onCursor } = latest.current;
      const fr = frameOf(w.model.field);
      const x = hit ? hit.point.x + fr.x + fr.w / 2 : 0, y = hit ? fr.y + fr.h / 2 - hit.point.z : 0;
      if (!hit || !inside(site.boundary, x, y)) return onCursor(null);
      const z = sample(w.model.field, w.state[1] > 0.5 ? w.model.field.finished : w.model.field.ground, x, y);
      onCursor({ x, y, z, plot: w.state[2] > 0.5 ? option?.plots.find((p) => inside(p.rings[0], x, y)) ?? null : null });
    };
    renderer.domElement.addEventListener("pointermove", move);
    let down = { x: 0, y: 0 };
    renderer.domElement.addEventListener("pointerdown", (e) => { down = { x: e.clientX, y: e.clientY }; });
    renderer.domElement.addEventListener("pointerup", (e) => {
      if (!w.model || Math.hypot(e.clientX - down.x, e.clientY - down.y) > 5) return;
      const r = renderer.domElement.getBoundingClientRect();
      ray.setFromCamera(new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1), camera);
      const hit = ray.intersectObject(w.model.terrain)[0];
      const fr = frameOf(w.model.field);
      const x = hit ? hit.point.x + fr.x + fr.w / 2 : 0, y = hit ? fr.y + fr.h / 2 - hit.point.z : 0;
      const { option, onPick } = latest.current;
      const all = [...(option?.plots ?? []), ...(option?.edited ?? [])];
      onPick(hit && w.state[2] > 0.5 ? all.find((p) => inside(p.rings[0], x, y))?.no ?? null : null);
    });
    controls.addEventListener("change", () => {
      w.dirty = true;
      latest.current.onHeading(THREE.MathUtils.radToDeg(controls.getAzimuthalAngle()));
    });
    const watch = new ResizeObserver(() => {
      renderer.setSize(el.clientWidth, el.clientHeight);
      camera.aspect = el.clientWidth / el.clientHeight;
      camera.updateProjectionMatrix();
      w.dirty = true;
    });
    watch.observe(el);

    let last = performance.now();
    renderer.setAnimationLoop((now) => {
      const step = Math.min(0.1, (now - last) / 900);
      last = now;
      const target = TARGETS[latest.current.stage];
      let moving = false;
      w.state = w.state.map((v, i) => {
        if (v === target[i]) return v;
        moving = true;
        return v < target[i] ? Math.min(target[i], v + step) : Math.max(target[i], v - step);
      });
      if (moving && w.model) w.model.apply(w.state);
      if (moving || w.dirty) renderer.render(scene, camera);
      w.dirty = false;
    });
    return () => {
      renderer.setAnimationLoop(null);
      watch.disconnect();
      controls.dispose();
      pmrem.dispose();
      renderer.dispose();
      renderer.domElement.remove();
    };
  }, []);

  const { site, earth, option, layers, stretch, stage } = props;
  const [photo, setPhoto] = useState<HTMLImageElement | null>(null);
  useEffect(() => {
    setPhoto(null);
    if (!site.photo) return;
    const image = new Image();
    image.onload = () => setPhoto(image);
    image.src = site.photo.url;
    return () => { image.onload = null; };
  }, [site]);

  useEffect(() => {
    const w = world.current!;
    const model = build(site, earth, option, layers, stretch, photo);
    w.model = model;
    w.scene.background = new THREE.Color(INK.sky);
    w.scene.add(model.group);
    model.apply(w.state);
    const fr = frameOf(model.field);
    w.size = Math.max(fr.w, fr.h);
    const s = w.size;
    w.sun.position.set(-s * 0.7, s * 0.9, s * 0.35);
    Object.assign(w.sun.shadow.camera, { left: -s, right: s, top: s, bottom: -s, near: 1, far: s * 4 });
    w.sun.shadow.camera.updateProjectionMatrix();
    const floor = new THREE.Mesh(new THREE.PlaneGeometry(s * 12, s * 12), new THREE.ShadowMaterial({ opacity: 0.14 }));
    floor.rotation.x = -Math.PI / 2;
    floor.position.y = -0.05;
    floor.receiveShadow = true;
    w.scene.add(floor);
    if (w.framed !== site.id) { w.framed = site.id; frame(false); }
    w.dirty = true;
    return () => {
      w.scene.remove(model.group, floor);
      model.group.traverse((o) => {
        const mesh = o as THREE.Mesh;
        mesh.geometry?.dispose();
        const material = mesh.material as THREE.MeshStandardMaterial | undefined;
        if (mesh instanceof THREE.InstancedMesh) mesh.dispose();
        material?.map?.dispose();
        material?.dispose();
      });
      floor.geometry.dispose();
      floor.material.dispose();
    };
  }, [site, earth, option, layers, stretch, props.theme, photo]);

  useEffect(() => { if (world.current) world.current.dirty = true; }, [stage]);

  return <div ref={host} className="gl" />;
});

export default Scene3D;

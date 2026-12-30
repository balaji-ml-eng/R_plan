import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { makeField, sample, type Field } from "./field";
import { fmt } from "./draw";
import { BAND, CUT_BANDS, FILL_BANDS, frameOf, groundTexture, label, levelTexture, planTexture, spotPoints } from "./textures";
import { INK } from "./themes";
import { inside } from "./design";
import { buildModel } from "./model";
import { DEEPER, PIPES, underground } from "./underground";
import { surroundings, treeModels } from "./surroundings";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import type { Earthwork, Option, Plot, Pt, Site } from "./types";

export const STAGES = ["Survey", "Cleared", "Levelled", "Layout", "Built"];

export interface Layers { numbers: boolean; houses: boolean; contours: boolean; cutfill: boolean; dimensions: boolean; around: boolean; underground: boolean }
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

function build(site: Site, earth: Earthwork | null, option: Option | null, layers: Layers, stretch: number, photo: HTMLImageElement | null, aroundPhoto: HTMLImageElement | null): Model {
  const f = makeField(site, earth && option?.finished ? { ...earth, finished: option.finished } : earth);
  const fr = frameOf(f);
  const group = new THREE.Group();
  const cx = fr.x + fr.w / 2, cy = fr.y + fr.h / 2;
  // Under-the-ground view: the surface turns to glass and everything standing on it is put away.
  const under = layers.underground && option ? option : null;
  const deepest = under?.services.underground?.max_depth ?? 1.5;
  const shownAround = layers.around && !under ? site.around : null;
  const nearby = shownAround?.ground.flat().reduce<number>((low, v) => (v === null ? low : Math.min(low, v)), f.low) ?? f.low;
  const base = Math.min(f.low, nearby) - Math.max(2.5, fr.w * 0.035) - (under ? (deepest + 0.5) * DEEPER : 0);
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

  const drawing = earth ? drape(levelTexture(f, site, earth), { polygonOffset: true, polygonOffsetFactor: -4, depthWrite: false }) : null;

  // Cut-away soil block under the land.
  const ring: Pt[] = [];
  for (let i = 0; i + 1 < site.boundary.length; i++) {
    const [a, b] = [site.boundary[i], site.boundary[i + 1]];
    const n = Math.max(1, Math.round(Math.hypot(b[0] - a[0], b[1] - a[1])));
    for (let k = 0; k < n; k++) ring.push([a[0] + ((b[0] - a[0]) * k) / n, a[1] + ((b[1] - a[1]) * k) / n]);
  }
  ring.push(ring[0]);
  // Five rows: three of natural soil up to the old ground, then two for the filled soil above it.
  const wall = new THREE.BufferGeometry();
  const wallPos = new THREE.BufferAttribute(new Float32Array(ring.length * 15), 3);
  const wallCol = new Float32Array(ring.length * 15);
  const index: number[] = [];
  const shades = INK.base.map((c) => new THREE.Color(c));
  const filled = new THREE.Color(FILL_BANDS[3]);
  ring.forEach((_, n) => [...shades, filled, filled].forEach((c, row) => c.toArray(wallCol, (n * 5 + row) * 3)));
  for (let n = 0; n + 1 < ring.length; n++)
    for (let row = 0; row < 4; row++) {
      const a = n * 5 + row, b = a + 5;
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

  // The old ground line on the cut face: above the surface where soil is removed, inside the fill where it is added.
  const outward = ring.map(([x, y], n) => {
    const [ax, ay] = ring[(n + ring.length - 2) % (ring.length - 1)], [bx, by] = ring[(n + 1) % (ring.length - 1)];
    const L = Math.hypot(bx - ax, by - ay) || 1;
    const nx = -(by - ay) / L, ny = (bx - ax) / L;
    const side = inside(site.boundary, x + nx * 0.5, y + ny * 0.5) ? -0.2 : 0.2;
    return [x + nx * side, y + ny * side] as Pt;
  });
  const before = new THREE.Line(new THREE.BufferGeometry().setAttribute("position", new THREE.BufferAttribute(new Float32Array(ring.length * 3), 3)),
    new THREE.LineDashedMaterial({ color: "#2a1d10", dashSize: 1.4, gapSize: 0.9 }));
  before.frustumCulled = false;
  group.add(before);

  const around = shownAround ? surroundings(site, aroundPhoto, cx, cy, up) : null;
  // Where our land is cut below the neighbours, the soil face left standing on their side.
  const face = new THREE.BufferGeometry();
  const facePos = new THREE.BufferAttribute(new Float32Array(ring.length * 6), 3);
  const faceIndex: number[] = [];
  for (let n = 0; n + 1 < ring.length; n++) faceIndex.push(n * 2, n * 2 + 2, n * 2 + 1, n * 2 + 2, n * 2 + 3, n * 2 + 1);
  face.setAttribute("position", facePos);
  face.setIndex(faceIndex);
  if (around) {
    const cutFace = new THREE.Mesh(face, new THREE.MeshLambertMaterial({ color: CUT_BANDS[3], side: THREE.DoubleSide }));
    cutFace.frustumCulled = false;
    group.add(around.group, cutFace);
  }

  // Existing trees and structures from the surface model; they sink away when the land is cleared.
  const standing = new THREE.Group();
  if (site.terrain?.objects) {
    // One tree for the tallest point in each small patch that stands above the ground.
    const found: [number, number, number, number][] = [];
    for (let j = 0; j < f.rows; j++)
      for (let i = 0; i < f.cols; i++) {
        const h = f.objects[j * f.cols + i], x = f.x0 + i * f.step, y = f.y0 + j * f.step;
        if (h > 0.6 && inside(site.boundary, x, y)) found.push([x, y, h, 1]);
      }
    const trees: typeof found = [];
    for (const t of found.sort((a, b) => b[2] - a[2]))
      if (trees.every(([x, y]) => (t[0] - x) ** 2 + (t[1] - y) ** 2 > 7)) trees.push(t);
    // Real heights: only the ground is exaggerated, or trees turn into spikes.
    standing.add(treeModels(trees, (x, y) => up(sample(f, f.ground, x, y)), cx, cy));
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
  if (layers.dimensions && !(layers.underground && option))
    for (const [a, b] of site.edges) {
      const length = Math.hypot(b[0] - a[0], b[1] - a[1]);
      const x = (a[0] + b[0]) / 2 + ((b[1] - a[1]) / length) * edgeSize * 1.6;
      const y = (a[1] + b[1]) / 2 - ((b[0] - a[0]) / length) * edgeSize * 1.6;
      const s = label(`${fmt(length, 1)} m`, edgeSize * 0.8, INK.ink);
      s.position.copy(at(x, y, sample(f, f.ground, (a[0] + b[0]) / 2, (a[1] + b[1]) / 2)));
      notes.add(s);
    }
  group.add(notes);

  // The public road beside the land at its own level, and where rain water leaves.
  const flow = new THREE.Group();
  if (earth) {
    const [a, b] = site.edges[earth.road_edge];
    const length = Math.hypot(b[0] - a[0], b[1] - a[1]);
    let nx = -(b[1] - a[1]) / length, ny = (b[0] - a[0]) / length;
    const mx = (a[0] + b[0]) / 2, my = (a[1] + b[1]) / 2;
    if (inside(site.boundary, mx + nx, my + ny)) [nx, ny] = [-nx, -ny];
    const wide = 7, height = Math.max(0.1, up(earth.road_level_m));
    const side = new THREE.MeshLambertMaterial({ color: INK.base[1] }), top = new THREE.MeshLambertMaterial({ color: "#55585c" });
    // With the real neighbourhood shown, its own road is in the photo, so no road block is drawn.
    const road = new THREE.Mesh(new THREE.BoxGeometry(length * 1.3, height, wide), [side, side, top, side, side, side]);
    road.position.set(mx + nx * (wide / 2 + 0.6) - cx, height / 2, cy - (my + ny * (wide / 2 + 0.6)));
    road.rotation.y = Math.atan2(b[1] - a[1], b[0] - a[0]);
    road.receiveShadow = true;
    const dash = new THREE.Mesh(new THREE.BoxGeometry(2.6, 0.05, 0.22), new THREE.MeshBasicMaterial({ color: "#e8d27a" }));
    if (!around) flow.add(road);
    for (let d = -length * 0.62; d < length * 0.62; d += 5) {
      const mark = dash.clone();
      mark.position.set(road.position.x + Math.cos(road.rotation.y) * d, height + 0.04, road.position.z - Math.sin(road.rotation.y) * d);
      mark.rotation.y = road.rotation.y;
      if (!around) flow.add(mark);
    }
    const name = label(`Public road  ${fmt(earth.road_level_m, 2)} m`, edgeSize * 0.95, "#ffffff", "#2b302c");
    const there = around?.height(mx + nx * 6, my + ny * 6);
    name.position.set(road.position.x, (there == null ? height : up(there)) + edgeSize * 0.9, road.position.z);
    flow.add(name);
    // Set along its side, so it does not cover the road's name.
    const [p, q] = site.edges[earth.outlet.edge];
    const ox = earth.outlet.x + (q[0] - p[0]) * 0.34, oy = earth.outlet.y + (q[1] - p[1]) * 0.34;
    const out = label(`Rain water out  ${fmt(earth.outlet_m, 2)} m`, edgeSize * 0.95, "#ffffff", "#0c3e78");
    out.position.copy(at(ox, oy, level(ox, oy)));
    out.position.y += edgeSize * 1.5;
    flow.add(out);
    for (const r of option?.ramps?.list ?? []) {
      const tag = label(`Ramp ${fmt(r.length_m, 1)} m, rise ${fmt(r.rise_m, 2)} m`, edgeSize * 0.8, "#ffffff", "#6b4a12");
      tag.position.copy(at(r.x, r.y, level(r.x, r.y)));
      tag.position.y += edgeSize * 1.2;
      flow.add(tag);
    }
    // Where rain from the neighbouring land comes in.
    for (const [x, y] of earth.water?.entries ?? []) {
      const tag = label("Water from outside", edgeSize * 0.8, "#ffffff", "#a4561c");
      tag.position.copy(at(x, y, level(x, y)));
      tag.position.y += edgeSize * 2.6;
      flow.add(tag, new THREE.ArrowHelper(new THREE.Vector3(0, -1, 0), tag.position.clone(), edgeSize * 2.4, "#a4561c", edgeSize * 0.7, edgeSize * 0.5));
    }
    // Spot heights stay upright, so they read from any angle.
    for (const [x, y] of spotPoints(f)) {
      if (!inside(site.boundary, x, y)) continue;
      const d = level(x, y) - sample(f, f.ground, x, y);
      const spot = label(`${d >= 0 ? "+" : "\u2212"}${Math.abs(d).toFixed(1)}`, edgeSize * 0.72, "#1c2721", "rgba(255,255,255,0.9)");
      spot.position.copy(at(x, y, level(x, y)));
      spot.position.y += edgeSize * 0.55;
      flow.add(spot);
    }
  }
  group.add(flow);
  if (under) {
    group.add(underground(under, (x, y) => up(sample(f, f.finished, x, y)), DEEPER * stretch, cx, cy, fr.w));
    const soilWall = walls.material as THREE.MeshLambertMaterial;
    Object.assign(soilWall, { transparent: true, opacity: 0.16, depthWrite: false });
  }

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
    const oldPos = before.geometry.attributes.position as THREE.BufferAttribute;
    ring.forEach(([x, y], n) => {
      const top = up(height(x, y)), old = up(sample(f, f.ground, x, y)), natural = Math.min(top, old);
      [0, natural * 0.6, natural, natural, top].forEach((h, row) => wallPos.setXYZ(n * 5 + row, x - cx, h, cy - y));
      rimPos.setXYZ(n, x - cx, top + 0.12, cy - y);
      oldPos.setXYZ(n, outward[n][0] - cx, old, cy - outward[n][1]);
      facePos.setXYZ(n * 2, x - cx, top, cy - y);
      facePos.setXYZ(n * 2 + 1, x - cx, Math.max(top, old), cy - y);
    });
    oldPos.needsUpdate = facePos.needsUpdate = true;
    face.computeVertexNormals();
    before.computeLineDistances();
    before.visible = flat > 0.05 && rise < 0.5;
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
    fade(drawing, flat * (1 - shown));
    flow.visible = flat > 0.9 && shown < 0.5;
    built.visible = rise > 0.01;
    // Rise from the finished ground, not from the bottom of the soil block.
    built.scale.y = Math.max(0.01, rise);
    built.position.y = up(f.low) * (1 - built.scale.y);
    numbers.visible = shown > 0.6;
    for (const s of numbers.children) s.position.y = s.userData.base + rise * (layers.houses ? 6.5 : 0);
    if (under) {
      for (const hidden of [survey, soil, cutfill, drawing, standing, built, numbers, flow, before]) if (hidden) hidden.visible = false;
      fade(plan, 0.42);
    }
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
    // Look down a little more steeply when neighbours stand around the land, so they do not hide it.
    const high = latest.current.site.around ? 1.5 : 1.25;
    w.camera.position.set(topDown ? 0 : -s * 0.6, topDown ? s * 2.35 : s * high, topDown ? 0.01 : s * 1.4);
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

  const [aroundPhoto, setAroundPhoto] = useState<HTMLImageElement | null>(null);
  useEffect(() => {
    setAroundPhoto(null);
    if (!site.around?.photo) return;
    const image = new Image();
    image.onload = () => setAroundPhoto(image);
    image.src = site.around.photo.url;
    return () => { image.onload = null; };
  }, [site]);

  useEffect(() => {
    const w = world.current!;
    const model = build(site, earth, option, layers, stretch, photo, aroundPhoto);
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
        if (mesh instanceof THREE.InstancedMesh) mesh.dispose();
        for (const material of [mesh.material ?? []].flat() as THREE.MeshStandardMaterial[]) {
          material.map?.dispose();
          material.dispose();
        }
      });
      floor.geometry.dispose();
      floor.material.dispose();
    };
  }, [site, earth, option, layers, stretch, props.theme, photo, aroundPhoto]);

  useEffect(() => { if (world.current) world.current.dirty = true; }, [stage]);

  const bands = earth ? Math.min(FILL_BANDS.length, Math.max(1, Math.ceil(earth.max_depth_m / BAND))) : 0;
  return (
    <>
      <div ref={host} className="gl" />
      {layers.underground && option && (
        <div className="legend">
          <div><b>Under the ground</b></div>
          {([["Sewer and manholes", PIPES.sewer], ["Water line", PIPES.water], ["Rain drain", PIPES.drain]] as const).map(([name, colour]) => (
            <div className="pipe" key={name}><i style={{ background: colour }} />{name}</div>
          ))}
          <small>Depths are drawn {DEEPER} times deeper than real, so the pipes can be told apart. Figures are real depths.</small>
        </div>
      )}
      {earth && stage === 2 && !layers.underground && (
        <div className="legend">
          {([["Soil added", FILL_BANDS, earth.fill_m3], ["Soil removed", CUT_BANDS, earth.cut_m3]] as const).filter(([, , v]) => v > 0).map(([name, colours, volume]) => (
            <div key={name}>
              <b>{name}<span>{fmt(volume)} m³</span></b>
              <p>{colours.slice(0, bands).map((c, i) => <i key={c} style={{ background: c }}><em>{fmt(i * BAND, 1)}</em></i>)}<u>m</u></p>
            </div>
          ))}
          <small>Spot heights: + soil added, − removed. Dashed line: ground before levelling.</small>
        </div>
      )}
    </>
  );
});

export default Scene3D;

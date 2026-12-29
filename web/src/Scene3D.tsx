import { forwardRef, useEffect, useImperativeHandle, useRef } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { makeField, sample, type Field } from "./field";
import { fmt } from "./draw";
import { frameOf, groundTexture, label, planTexture } from "./textures";
import { INK } from "./themes";
import type { Earthwork, Option, Plot, Pt, Site } from "./types";

export const STAGES = ["Survey", "Cleared", "Levelled", "Layout", "Built"];

export interface Layers { numbers: boolean; houses: boolean; contours: boolean; cutfill: boolean; dimensions: boolean }
export interface Cursor { x: number; y: number; z: number; plot: Plot | null }
export interface SceneHandle { zoom(k: number): void; home(): void; top(): void }
interface Props {
  site: Site; earth: Earthwork | null; option: Option | null; stage: number; layers: Layers; stretch: number; theme: string;
  onPick: (no: number | null) => void;
  panelWidth: number; onCursor: (c: Cursor | null) => void; onHeading: (deg: number) => void;
}

const inside = (ring: Pt[], x: number, y: number) => {
  let hit = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [ax, ay] = ring[i], [bx, by] = ring[j];
    if (ay > y !== by > y && x < ((bx - ax) * (y - ay)) / (by - ay) + ax) hit = !hit;
  }
  return hit;
};

interface Model {
  group: THREE.Group;
  /** Apply the animated state: clearing, levelling, plan fade-in and building rise, each 0..1. */
  apply(s: number[]): void;
  terrain: THREE.Mesh;
  field: Field;
}

function build(site: Site, earth: Earthwork | null, option: Option | null, layers: Layers, stretch: number): Model {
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
  const survey = drape(groundTexture(f, site, "survey", layers.contours, depth), { transparent: false, alphaTest: 0.5 });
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
  const shades = ["#3f3128", "#6e5440", "#a37e57"].map((c) => new THREE.Color(c));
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
    const blocks = new THREE.InstancedMesh(new THREE.BoxGeometry(1, 1, 1), new THREE.MeshLambertMaterial({ color: INK.leaves }), cells.length);
    const m = new THREE.Matrix4();
    cells.forEach(([x, y, h], n) => {
      const g = sample(f, f.ground, x, y);
      m.makeScale(f.step, h * stretch, f.step).setPosition(at(x, y, g).add(new THREE.Vector3(0, (h * stretch) / 2, 0)));
      blocks.setMatrixAt(n, m);
    });
    blocks.castShadow = true;
    standing.add(blocks);
  }
  group.add(standing);

  // Houses, park trees and the amenity block: an illustration of the finished layout.
  const built = new THREE.Group();
  const level = (x: number, y: number) => sample(f, f.finished, x, y);
  const block = (w: number, h: number, d: number, colour: string, x: number, y: number, lift: number, angle: number, parent: THREE.Group) => {
    const mesh = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), new THREE.MeshStandardMaterial({ color: colour, roughness: 0.8 }));
    mesh.position.set(x - cx, lift + h / 2, cy - y);
    mesh.rotation.y = angle;
    mesh.castShadow = mesh.receiveShadow = true;
    parent.add(mesh);
  };
  const house = (plot: Plot, n: number) => {
    const p = plot.rings[0];
    const x = (p[0][0] + p[1][0] + p[2][0] + p[3][0]) / 4, y = (p[0][1] + p[1][1] + p[2][1] + p[3][1]) / 4;
    const angle = Math.atan2(p[1][1] - p[0][1], p[1][0] - p[0][0]);
    const a = Math.hypot(p[1][0] - p[0][0], p[1][1] - p[0][1]), b = Math.hypot(p[2][0] - p[1][0], p[2][1] - p[1][1]);
    const walls = INK.walls[n % INK.walls.length], trim = INK.roofs[n % INK.roofs.length];
    const floors = 1 + (n * 7) % 3 % 2;
    const h = 3.1 * floors, w = a * 0.68, d = b * 0.66;
    const holder = new THREE.Group();
    holder.position.y = up(level(x, y));
    block(w, h, d, walls, x, y, 0, angle, holder);
    block(w * 1.05, 0.35, d * 1.05, trim, x, y, h, angle, holder);
    block(w * 0.32, 1.4, d * 0.34, walls, x + Math.cos(angle) * w * 0.2, y + Math.sin(angle) * w * 0.2, h + 0.35, angle, holder);
    block(w * 0.18, 2.1, d * 1.012, "#54463a", x - Math.cos(angle) * w * 0.22, y - Math.sin(angle) * w * 0.22, 0, angle, holder);
    block(w * 1.008, 1.1, d * 0.3, "#4c6378", x, y, 1.1, angle, holder);
    built.add(holder);
  };
  if (option && layers.houses) {
    option.plots.slice(0, 400).forEach(house);
    const trunk = new THREE.CylinderGeometry(0.18, 0.25, 1.6, 6), crown = new THREE.IcosahedronGeometry(1.5, 1);
    const spots: Pt[] = [];
    const xs = site.boundary.map((p) => p[0]), ys = site.boundary.map((p) => p[1]);
    const gap = Math.max(4.5, Math.sqrt(site.area_sqm) / 14);
    for (let x = Math.min(...xs) + 2; x < Math.max(...xs); x += gap)
      for (let y = Math.min(...ys) + 2; y < Math.max(...ys); y += gap) {
        const jitter = ((x * 13 + y * 7) % 3) - 1;
        const p: Pt = [x + jitter * 0.8, y - jitter * 0.6];
        const fits = option.park.some((r) => [[0, 0], [1.6, 0], [-1.6, 0], [0, 1.6], [0, -1.6]].every(([dx, dy]) => inside(r[0], p[0] + dx, p[1] + dy)));
        if (fits) spots.push(p);
      }
    const bark = new THREE.MeshLambertMaterial({ color: "#6b4a2f" }), leaves = new THREE.MeshLambertMaterial({ color: INK.leaves });
    for (const [x, y] of spots) {
      const tree = new THREE.Group();
      tree.position.copy(at(x, y, level(x, y)));
      const t = new THREE.Mesh(trunk, bark), c = new THREE.Mesh(crown, leaves);
      t.position.y = 0.8;
      c.position.y = 2.5;
      c.castShadow = true;
      tree.add(t, c);
      built.add(tree);
    }
    for (const rings of option.amenity.slice(0, 12)) {
      const p = rings[0].slice(0, -1);
      const x = p.reduce((s, q) => s + q[0], 0) / p.length, y = p.reduce((s, q) => s + q[1], 0) / p.length;
      const angle = Math.atan2(p[1][1] - p[0][1], p[1][0] - p[0][0]);
      const size = Math.sqrt(p.length > 3 ? 90 : 40);
      const holder = new THREE.Group();
      holder.position.y = up(level(x, y));
      block(size, 3.6, size * 0.7, INK.amenityWall, x, y, 0, angle, holder);
      block(size * 1.15, 0.3, size * 0.85, INK.amenityRoof, x, y, 3.6, angle, holder);
      built.add(holder);
    }
  }
  group.add(built);

  const numbers = new THREE.Group();
  if (option && layers.numbers && option.plots.length <= 300)
    for (const plot of option.plots) {
      const p = plot.rings[0];
      const x = (p[0][0] + p[2][0]) / 2, y = (p[0][1] + p[2][1]) / 2;
      const s = label(String(plot.no), 2.1, "#1b2733", "rgba(255,255,255,0.95)");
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
      const s = label(`${fmt(length, 1)} m`, edgeSize * 0.9, "#e8eaee", "rgba(20,23,29,0.78)");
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
    for (const item of built.children) item.scale.y = Math.max(0.01, rise);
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
    const scene = new THREE.Scene();
    scene.background = new THREE.Color(INK.sky);
    const camera = new THREE.PerspectiveCamera(36, 1, 1, 20000);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.maxPolarAngle = Math.PI * 0.47;
    const sun = new THREE.DirectionalLight("#fff4e0", 2.1);
    sun.castShadow = true;
    sun.shadow.mapSize.set(2048, 2048);
    sun.shadow.bias = -0.0005;
    scene.add(new THREE.HemisphereLight("#dfe8ff", "#6a5b46", 1.25), sun);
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
      // Centre the land in the space not covered by the panel and the bottom bar.
      const panel = latest.current.panelWidth;
      camera.setViewOffset(el.clientWidth, el.clientHeight, -panel / 2, 55, el.clientWidth, el.clientHeight);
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
      renderer.dispose();
      renderer.domElement.remove();
    };
  }, []);

  const { site, earth, option, layers, stretch, stage } = props;
  useEffect(() => {
    const w = world.current!;
    const model = build(site, earth, option, layers, stretch);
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
    const grid = new THREE.GridHelper(s * 6, 60, INK.grid, INK.gridMinor);
    grid.position.y = -0.2;
    w.scene.add(grid);
    if (w.framed !== site.id) { w.framed = site.id; frame(false); }
    w.dirty = true;
    return () => {
      w.scene.remove(model.group, grid);
      model.group.traverse((o) => {
        const mesh = o as THREE.Mesh;
        mesh.geometry?.dispose();
        const material = mesh.material as THREE.MeshStandardMaterial | undefined;
        material?.map?.dispose();
        material?.dispose();
      });
      grid.geometry.dispose();
    };
  }, [site, earth, option, layers, stretch, props.theme]);

  useEffect(() => { if (world.current) world.current.dirty = true; }, [stage]);

  useEffect(() => {
    const w = world.current!, el = host.current!;
    if (!el.clientWidth) return;
    w.camera.setViewOffset(el.clientWidth, el.clientHeight, -props.panelWidth / 2, 55, el.clientWidth, el.clientHeight);
    w.dirty = true;
  }, [props.panelWidth]);

  return <div ref={host} className="gl" />;
});

export default Scene3D;

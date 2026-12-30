import type { SceneHighlight, CameraRequest } from "./types";
import { buildGeneratedObject } from "./generative";
import type { GeneratedObject } from "./types";
import { forwardRef, useEffect, useImperativeHandle, useRef } from "react";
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
  generated: GeneratedObject[];
  houseFilter: number[] | null;
  highlight: SceneHighlight;
  cameraRequest: CameraRequest | null;
  site: Site; earth: Earthwork | null; option: Option | null; stage: number; layers: Layers; stretch: number; theme: string;
  onPick: (no: number | null) => void;
  panelWidth: number; onCursor: (c: Cursor | null) => void; onHeading: (deg: number) => void;
}

interface Model {
  group: THREE.Group;
  /** Apply the animated state: clearing, levelling, plan fade-in and building rise, each 0..1. */
  apply(s: number[]): void;
  terrain: THREE.Mesh;
  field: Field;
}

function build(site: Site, earth: Earthwork | null, option: Option | null, layers: Layers, stretch: number,
    generated: GeneratedObject[],
    houseFilter: number[] | null,
    highlight: SceneHighlight): Model {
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
    const blocks = new THREE.InstancedMesh(new THREE.IcosahedronGeometry(0.5, 1), new THREE.MeshLambertMaterial({ color: "#5f7d3e", flatShading: true }), cells.length);
    const m = new THREE.Matrix4();
    cells.forEach(([x, y, h], n) => {
      const g = sample(f, f.ground, x, y);
      m.makeScale(f.step * 1.5, h * stretch, f.step * 1.5).setPosition(at(x, y, g).add(new THREE.Vector3(0, (h * stretch) / 2, 0)));
      blocks.setMatrixAt(n, m);
    });
    blocks.castShadow = true;
    standing.add(blocks);
  }
  group.add(standing);

  const level = (x: number, y: number) => sample(f, f.finished, x, y);
  const highlights = new THREE.Group();

  if (option) {
    for (const plot of option.plots) {

      if (!highlight.plots.includes(plot.no)) continue;

      const points = plot.rings[0].map(([x, y]) =>
        at(x, y, sample(f, f.finished, x, y))
          .add(new THREE.Vector3(0, 0.25, 0))
      );

      const geometry =
        new THREE.BufferGeometry().setFromPoints(points);

      const material = new THREE.LineBasicMaterial({
        color: highlight.color,
        depthTest: false
      });

      const outline = new THREE.LineLoop(
        geometry, material
      );

      outline.renderOrder = 20;
      highlights.add(outline);
    }
  }

  group.add(highlights);

  const built = new THREE.Group();
  if (option && layers.houses) {
    const replaced = new Set(
      generated.map(object => object.plot_no)
    );

    const baseOption = {
      ...option,
      plots: option.plots.filter(
        plot => !replaced.has(plot.no)
          && (houseFilter === null
            || houseFilter.includes(plot.no))
      )
    };

    built.add(
      buildModel(
        site,
        baseOption,
        (x, y) => at(x, y, sample(f, f.finished, x, y))
      )
    );

    for (const object of generated) {
      if (
        houseFilter !== null &&
        !houseFilter.includes(object.plot_no)
      ) continue;

      const ground = at(
        object.x,
        object.y,
        sample(f, f.finished, object.x, object.y)
      );

      built.add(buildGeneratedObject(object, ground));
    }
  }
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
    highlights.visible = shown > 0.6;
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
      pmrem.dispose();
      renderer.dispose();
      renderer.domElement.remove();
    };
  }, []);

  const { site, earth, option, layers, stretch, stage } = props;
  useEffect(() => {
    const w = world.current!;
    const model = build(site, earth, option, layers, stretch, props.generated, props.houseFilter, props.highlight);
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
  }, [site, earth, option, layers, stretch, props.theme, props.generated, props.houseFilter, props.highlight]);

  useEffect(() => {
    if (world.current) world.current.dirty = true;
  }, [stage]);

  useEffect(() => {
    const request = props.cameraRequest;
    const w = world.current;

    if (!request || !w || !w.model) return;

    if (request.mode === "home") {
      frame(false);
      return;
    }

    if (request.mode === "top") {
      frame(true);
      return;
    }

    const plot = props.option?.plots.find(
      p => p.no === request.plot_no
    );

    if (!plot) return;

    const ring = plot.rings[0];

    const xs = ring.map(p => p[0]);
    const ys = ring.map(p => p[1]);

    const minX = Math.min(...xs);
    const maxX = Math.max(...xs);
    const minY = Math.min(...ys);
    const maxY = Math.max(...ys);

    const x = (minX + maxX) / 2;
    const y = (minY + maxY) / 2;

    const field = w.model.field;
    const fr = frameOf(field);

    const base =
      field.low - Math.max(2.5, fr.w * 0.035);

    const elevation = sample(
      field, field.finished, x, y
    );

    const size = Math.max(
      4, maxX - minX, maxY - minY
    );

    const target = new THREE.Vector3(
      x - fr.x - fr.w / 2,
      (elevation - base) * props.stretch + size * 0.3,
      fr.y + fr.h / 2 - y
    );

    w.controls.target.copy(target);

    w.camera.position.copy(target).add(
      new THREE.Vector3(
        -size * 1.4,
        size * 1.8,
        size * 1.8
      )
    );

    w.controls.update();
    w.dirty = true;

  }, [props.cameraRequest]);

  useEffect(() => {
    const w = world.current!, el = host.current!;
    if (!el.clientWidth) return;
    w.camera.setViewOffset(el.clientWidth, el.clientHeight, -props.panelWidth / 2, 55, el.clientWidth, el.clientHeight);
    w.dirty = true;
  }, [props.panelWidth]);

  return <div ref={host} className="gl" />;
});

export default Scene3D;

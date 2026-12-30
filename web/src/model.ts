/** Buildings, planting and services standing on the finished ground. An illustration of the layout. */
import * as THREE from "three";
import { centre, houseOf, treesOf } from "./design";
import { label } from "./textures";
import type { Option, Pt, Site } from "./types";

type Finish = "paint" | "glass" | "metal" | "lamp" | "water";
const FINISH: Record<Finish, THREE.MeshStandardMaterialParameters> = {
  paint: { roughness: 0.85 },
  glass: { roughness: 0.08, metalness: 0.7, envMapIntensity: 1.6 },
  metal: { roughness: 0.4, metalness: 0.6 },
  lamp: { roughness: 0.4, emissive: "#ffd98a", emissiveIntensity: 0.9 },
  water: { roughness: 0.05, metalness: 0.5, envMapIntensity: 1.5 },
};
const WALL = "#f1ece2", STONE = "#8d8578", DARK = "#2f3236", WOOD = "#7a5232", GLASS = "#27435a", SLAB = "#d9d3c7";
const ACCENTS = ["#b4563a", "#c8963e", "#5c6f7c", "#8a6a54", "#6f7f5a"];
const BODIES = ["#efe6d4", "#e8cfa6", "#f1ece2", "#dfb49a", "#d9dccd"];
const CARS = ["#e9e9e7", "#9a2f2a", "#2d4d6e", "#3b3f44", "#b8bcc0"];

/** Collects identical shapes and draws each finish in one instanced mesh. */
class Batch {
  private items = new Map<string, { geometry: THREE.BufferGeometry; finish: Finish; matrices: THREE.Matrix4[]; colours: THREE.Color[] }>();
  private dummy = new THREE.Object3D();
  add(key: string, geometry: THREE.BufferGeometry, colour: string | THREE.Color, position: THREE.Vector3, scale: [number, number, number],
      rotation: THREE.Euler, finish: Finish = "paint") {
    const id = `${key}:${finish}`;
    let item = this.items.get(id);
    if (!item) this.items.set(id, (item = { geometry, finish, matrices: [], colours: [] }));
    this.dummy.position.copy(position);
    this.dummy.rotation.copy(rotation);
    this.dummy.scale.set(...scale);
    this.dummy.updateMatrix();
    item.matrices.push(this.dummy.matrix.clone());
    item.colours.push(new THREE.Color(colour));
  }
  build(into: THREE.Group) {
    for (const { geometry, finish, matrices, colours } of this.items.values()) {
      const mesh = new THREE.InstancedMesh(geometry, new THREE.MeshStandardMaterial({ ...FINISH[finish], side: THREE.DoubleSide }), matrices.length);
      matrices.forEach((m, i) => { mesh.setMatrixAt(i, m); mesh.setColorAt(i, colours[i]); });
      mesh.castShadow = mesh.receiveShadow = true;
      mesh.frustumCulled = false;
      into.add(mesh);
    }
  }
}

let seed = 7;
const random = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);

export function buildModel(site: Site, option: Option, toScene: (x: number, y: number) => THREE.Vector3): THREE.Group {
  seed = 7;
  const group = new THREE.Group();
  const batch = new Batch();
  const cube = new THREE.BoxGeometry(1, 1, 1);
  const tube = new THREE.CylinderGeometry(0.5, 0.5, 1, 14);
  const taper = new THREE.CylinderGeometry(0.32, 0.5, 1, 7);
  // A leaf is a small pointed blade: real geometry, so light and shadow behave.
  const leaf = new THREE.BufferGeometry();
  leaf.setAttribute("position", new THREE.Float32BufferAttribute([0, 0, 0.5, 0.28, 0.06, 0, 0, 0, -0.5, 0, 0, -0.5, -0.28, 0.06, 0, 0, 0, 0.5], 3));
  leaf.computeVertexNormals();

  /** A box standing on the ground at plan position (x, y), turned by `angle`. */
  const box = (x: number, y: number, lift: number, w: number, h: number, d: number, angle: number, colour: string, finish: Finish = "paint") => {
    const p = toScene(x, y);
    p.y += lift + h / 2;
    batch.add("box", cube, colour, p, [w, h, d], new THREE.Euler(0, angle, 0), finish);
  };
  const cylinder = (x: number, y: number, lift: number, r: number, h: number, colour: string, finish: Finish = "paint") => {
    const p = toScene(x, y);
    p.y += lift + h / 2;
    batch.add("tube", tube, colour, p, [r * 2, h, r * 2], new THREE.Euler(), finish);
  };

  const tree = (x: number, y: number, r: number, hue = random()) => {
    const base = toScene(x, y);
    const trunk = r * 1.7;
    batch.add("trunk", taper, "#6b4f36", base.clone().setY(base.y + trunk / 2), [r * 0.28, trunk, r * 0.28], new THREE.Euler());
    const flower = hue > 0.9;
    for (let n = 0; n < Math.round(260 + r * 260); n++) {
      // Leaves in a few overlapping clumps make an uneven, natural crown.
      const clump = n % 5, a = clump * 1.26 + hue * 6, off = clump ? r * 0.55 : 0;
      const u = random() * 2 - 1, t = random() * Math.PI * 2, k = Math.cbrt(random()) * r * (clump ? 0.62 : 0.85);
      const flat = Math.sqrt(1 - u * u);
      const at = new THREE.Vector3(base.x + Math.cos(a) * off + Math.cos(t) * flat * k, base.y + trunk + r * 0.45 + (clump === 0 ? r * 0.35 : 0) + u * k * 0.85,
        base.z + Math.sin(a) * off + Math.sin(t) * flat * k);
      const colour = flower && random() > 0.45 ? new THREE.Color().setHSL(0.02 + random() * 0.04, 0.72, 0.5)
        : new THREE.Color().setHSL(0.23 + hue * 0.07 + random() * 0.03, 0.48 + random() * 0.2, 0.13 + random() * 0.14 + u * 0.05);
      const size = 0.34 + random() * 0.24;
      batch.add("leaf", leaf, colour, at, [size, size, size], new THREE.Euler(random() * 1.6 - 0.8, random() * 6.3, random() * 1.6 - 0.8));
    }
  };
  const palm = (x: number, y: number) => {
    const base = toScene(x, y);
    for (let i = 0; i < 7; i++)
      batch.add("trunk", taper, i % 2 ? "#8a7558" : "#7a664c", base.clone().setY(base.y + 0.4 + i * 0.75), [0.36 - i * 0.02, 0.8, 0.36 - i * 0.02], new THREE.Euler());
    for (let f = 0; f < 9; f++) {
      const a = (f / 9) * Math.PI * 2 + random();
      for (let i = 1; i < 13; i++) {
        const out = i * 0.22, top = base.y + 5.4 + Math.sin((i / 12) * 2.6) * 0.9 - (i / 12) ** 2 * 0.9;
        const at = new THREE.Vector3(base.x + Math.cos(a) * out, top, base.z + Math.sin(a) * out);
        batch.add("leaf", leaf, new THREE.Color().setHSL(0.24, 0.5, 0.24 + random() * 0.12), at,
          [1.6 - i * 0.09, 1, 0.5], new THREE.Euler(random() * 0.3, -a, 0));
      }
    }
  };
  const car = (x: number, y: number, angle: number, colour: string) => {
    const ux = Math.cos(angle), uy = Math.sin(angle);
    box(x, y, 0.35, 4, 0.6, 1.75, angle, colour, "metal");
    box(x - ux * 0.25, y - uy * 0.25, 0.95, 2.1, 0.55, 1.65, angle, GLASS, "glass");
    box(x - ux * 0.3, y - uy * 0.3, 1.5, 1.7, 0.08, 1.6, angle, colour, "metal");
    for (const [i, j] of [[1, 1], [1, -1], [-1, 1], [-1, -1]]) {
      const p = toScene(x + ux * i * 1.3 - uy * j * 0.85, y + uy * i * 1.3 + ux * j * 0.85);
      p.y += 0.34;
      batch.add("tube", tube, "#1b1c1e", p, [0.68, 0.26, 0.68], new THREE.Euler(Math.PI / 2, 0, -angle, "YXZ"));
    }
  };

  // Houses, each inside its own compound wall.
  option.plots.slice(0, 250).forEach((plot, n) => {
    const h = houseOf(plot, [...option.roads, ...option.front]);
    if (!h) return;
    const [ux, uy] = h.front, vx = -uy, vy = ux, mirror = n % 2 ? 1 : -1;
    const accent = ACCENTS[(n * 3) % ACCENTS.length], body = BODIES[(n * 2) % BODIES.length];
    /** a runs along the road, b towards it; both measured from the house centre. */
    const at = (a: number, b: number): Pt => [h.x + vx * a * mirror + ux * b, h.y + vy * a * mirror + uy * b];
    const part = (a: number, b: number, lift: number, wa: number, hh: number, db: number, colour: string, finish?: Finish) =>
      box(...at(a, b), lift, wa, hh, db, h.angle, colour, finish);
    const window = (a: number, b: number, lift: number, wa: number, hh: number, side = false) => {
      part(a, b, lift - 0.07, side ? 0.08 : wa + 0.16, hh + 0.14, side ? wa + 0.16 : 0.08, "#fbf9f4");
      part(a, b, lift, side ? 0.14 : wa, hh, side ? wa : 0.14, GLASS, "glass");
      part(a, b, lift, side ? 0.18 : 0.06, hh, side ? 0.06 : 0.18, "#e8e4da");
    };
    const { w, d } = h, porch = d * 0.24, back = -porch / 2, front = d / 2 - porch;
    const two = n % 4 !== 3;

    part(0, back, 0, w, 0.35, d - porch, STONE);
    part(0, back, 0.35, w - 0.2, 2.9, d - porch - 0.2, body);
    // Porch: slab on two columns over the car, entrance beside it.
    part(0, d / 2 - porch / 2, 3.05, w, 0.22, porch, SLAB);
    part(w / 2 - 0.15, d / 2 - 0.15, 0, 0.22, 3.05, 0.22, accent);
    part(-w * 0.06, d / 2 - 0.15, 0, 0.18, 3.05, 0.18, SLAB);
    part(-w * 0.18, front, 0.35, 1.1, 2.25, 0.1, WOOD);
    window(-w * 0.37, front, 1.2, w * 0.18, 1.25);
    window(w * 0.24, front, 1.2, w * 0.3, 1.25);
    window(w / 2 - 0.1, back, 1.2, d * 0.3, 1.2, true);
    window(-w / 2 + 0.1, back, 1.2, d * 0.22, 1.2, true);
    window(0, -d / 2 + 0.1, 1.2, w * 0.4, 1.2);

    const roofAt = (top: number, a: number, b: number, wa: number, db: number) => {
      part(a, b, top, wa + 0.3, 0.16, db + 0.3, SLAB);
      for (const [pa, pb, pw, pd] of [[0, db / 2, wa, 0.14], [0, -db / 2, wa, 0.14], [wa / 2, 0, 0.14, db], [-wa / 2, 0, 0.14, db]])
        part(a + pa, b + pb, top + 0.16, pw, 0.7, pd, body);
    };
    if (two) {
      const uw = w * 0.64, ua = -(w - uw) / 2, ub = back + 0.25, ud = d - porch + 0.5;
      part(ua, ub, 3.25, uw, 2.9, ud, body);
      part(ua - uw / 2 + 0.3, ub + ud / 2, 3.25, 0.6, 3.6, 0.24, accent);
      window(ua + uw * 0.12, ub + ud / 2, 3.95, uw * 0.52, 1.55);
      window(ua - uw / 2, ub, 4.1, ud * 0.25, 1.2, true);
      window(ua, ub - ud / 2, 4.1, uw * 0.4, 1.2);
      roofAt(6.15, ua, ub, uw, ud);
      // Terrace over the rest, with a glass rail and pergola.
      const ta = ua + uw / 2 + (w - uw) / 2, tw = w - uw;
      part(ta, back, 3.25, tw, 0.14, d - porch, SLAB);
      part(ta, front, 3.39, tw, 0.95, 0.06, "#7fa3b8", "glass");
      part(ta, front, 4.34, tw, 0.07, 0.09, DARK, "metal");
      for (let i = 0; i < 5; i++) part(ta, back - 0.9 + i * 0.45, 5.75, tw, 0.09, 0.14, WOOD);
      for (const [pa, pb] of [[tw / 2 - 0.1, 1], [tw / 2 - 0.1, -1]]) part(ta + pa, back + pb, 3.39, 0.1, 2.4, 0.1, WOOD);
      const tank = at(ua - uw * 0.22, ub - ud * 0.25);
      cylinder(...tank, 6.31, 0.55, 1, "#2a2c2f");
      part(ua + uw * 0.2, ub - ud * 0.1, 6.5, uw * 0.34, 0.08, ud * 0.34, "#1d3557", "glass");
    } else {
      roofAt(3.25, 0, back, w, d - porch);
      part(-w * 0.2, back - d * 0.12, 3.41, w * 0.36, 2.3, d * 0.3, accent);
      part(-w * 0.2, back - d * 0.12, 5.71, w * 0.42, 0.14, d * 0.36, SLAB);
      cylinder(...at(w * 0.24, back), 3.41, 0.55, 1, "#2a2c2f");
    }
    if (n % 3 !== 2) car(...at(w * 0.22, d / 2 - 0.4), Math.atan2(uy, ux), CARS[n % CARS.length]);

    // Compound wall along the plot, open in front for the gate.
    const ring = plot.core.slice(0, 4), mid = centre(plot.core);
    ring.forEach((a, i) => {
      const b = ring[(i + 1) % 4];
      const mx = (a[0] + b[0]) / 2, my = (a[1] + b[1]) / 2, len = Math.hypot(b[0] - a[0], b[1] - a[1]);
      const angle = Math.atan2(b[1] - a[1], b[0] - a[0]);
      const facing = (mx - mid[0]) * ux + (my - mid[1]) * uy > len * 0.3;
      // Pull the wall just inside the plot so neighbours do not share a face.
      const inX = (mid[0] - mx) * 0.012, inY = (mid[1] - my) * 0.012;
      const run = (from: number, to: number, height: number, colour: string, finish?: Finish) => {
        const k = (from + to) / 2;
        box(a[0] + (b[0] - a[0]) * k + inX, a[1] + (b[1] - a[1]) * k + inY, 0, len * (to - from), height, 0.14, angle, colour, finish);
      };
      if (!facing) return run(0, 1, 1.25, WALL);
      run(0, 0.3, 1.1, WALL);
      run(0.78, 1, 1.1, WALL);
      run(0.3, 0.33, 1.6, accent);
      run(0.75, 0.78, 1.6, accent);
      run(0.34, 0.74, 1.15, DARK, "metal");
    });
  });

  for (const t of treesOf(option)) tree(t.x, t.y, t.r * 1.05);

  const s = option.services;
  // Street lights: pole, arm over the road, lamp.
  for (const [x, y, a] of s.poles) {
    cylinder(x, y, 0, 0.09, 6.4, "#4a4f55", "metal");
    box(x + Math.cos(a) * 0.6, y + Math.sin(a) * 0.6, 6.3, 1.3, 0.08, 0.08, a, "#4a4f55", "metal");
    box(x + Math.cos(a) * 1.25, y + Math.sin(a) * 1.25, 6.16, 0.55, 0.14, 0.3, a, "#fff3cf", "lamp");
  }

  // Boundary wall with pillars.
  for (const line of s.wall)
    for (let i = 1; i < line.length; i++) {
      const [ax, ay] = line[i - 1], [bx, by] = line[i];
      const len = Math.hypot(bx - ax, by - ay), angle = Math.atan2(by - ay, bx - ax);
      box((ax + bx) / 2, (ay + by) / 2, 0, len, 1.8, 0.22, angle, "#e6ddcb");
      box((ax + bx) / 2, (ay + by) / 2, 1.8, len, 0.12, 0.32, angle, "#a4553a");
      for (let k = 0; k <= len; k += 3.2) box(ax + ((bx - ax) * k) / len, ay + ((by - ay) * k) / len, 0, 0.38, 2.05, 0.38, angle, "#c9bfaa");
    }

  // Entrance: stone pillars, beam with the project name, palms inside.
  for (const g of s.gates) {
    const ux = Math.cos(g.angle), uy = Math.sin(g.angle), half = g.width / 2;
    for (const k of [-1, 1]) {
      const px = g.x + ux * half * k, py = g.y + uy * half * k;
      box(px, py, 0, 1.1, 4.6, 1.1, g.angle, "#9c5a41");
      box(px, py, 4.6, 1.35, 0.3, 1.35, g.angle, SLAB);
      palm(g.x + ux * (half + 1) * k - uy * 2, g.y + uy * (half + 1) * k + ux * 2);
    }
    box(g.x, g.y, 4.9, g.width + 1.6, 0.85, 0.5, g.angle, "#2f4a3c");
  }
  for (const g of s.gates) {
    const map = label("AAKAR ENCLAVE", 1, "#f4efe2").material.map!;
    const image = map.image as HTMLCanvasElement;
    const height = Math.min(0.7, ((g.width + 1) * image.height) / image.width);
    const sign = new THREE.PlaneGeometry((height * image.width) / image.height, height);
    for (const side of [1, -1]) {
      const board = new THREE.Mesh(sign, new THREE.MeshBasicMaterial({ map, transparent: true }));
      board.position.copy(toScene(g.x + Math.sin(g.angle) * 0.27 * side, g.y - Math.cos(g.angle) * 0.27 * side)).y += 5.33;
      board.rotation.y = g.angle + (side > 0 ? 0 : Math.PI);
      group.add(board);
    }
  }

  for (const u of s.utilities) {
    const { x, y, w, d, angle } = u;
    const cos = Math.cos(angle), sin = Math.sin(angle);
    const at = (a: number, b: number): Pt => [x + cos * a - sin * b, y + sin * a + cos * b];
    const part = (a: number, b: number, lift: number, wa: number, h: number, db: number, colour: string, finish?: Finish) =>
      box(...at(a, b), lift, wa, h, db, angle, colour, finish);
    if (u.kind === "club") {
      part(0, 0, 0, w, 0.4, d, STONE);
      part(0, -d * 0.08, 0.4, w * 0.9, 3.1, d * 0.72, WALL);
      part(0, d * 0.28 + 0.02, 0.6, w * 0.74, 2.4, 0.08, GLASS, "glass");
      for (let i = -3; i <= 3; i++) part((i * w * 0.74) / 6, d * 0.3, 0.6, 0.09, 2.4, 0.1, "#eeeae0");
      part(0, 0, 3.5, w * 1.04, 0.28, d * 1.02, "#a4553a");
      part(-w * 0.2, -d * 0.1, 3.78, w * 0.46, 2.7, d * 0.56, WALL);
      part(-w * 0.2, d * 0.19, 4.3, w * 0.3, 1.5, 0.08, GLASS, "glass");
      part(-w * 0.2, -d * 0.1, 6.48, w * 0.54, 0.2, d * 0.66, SLAB);
      for (const i of [-1, 0, 1]) part(i * w * 0.46, d * 0.47, 0.4, 0.2, 3.1, 0.2, WOOD);
    } else if (u.kind === "tank") {
      for (const [i, j] of [[1, 1], [1, -1], [-1, 1], [-1, -1]]) cylinder(...at(i * w * 0.24, j * d * 0.24), 0, 0.18, 7, SLAB);
      for (const h of [2.4, 4.8]) { part(0, 0, h, w * 0.52, 0.14, 0.14, SLAB); part(0, 0, h, 0.14, 0.14, d * 0.52, SLAB); }
      cylinder(x, y, 7, w * 0.42, 2.6, "#cfd6d8");
      cylinder(x, y, 9.6, w * 0.46, 0.22, "#8b979c");
      cylinder(x, y, 7.9, w * 0.425, 0.5, "#3f7f93");
    } else if (u.kind === "sump") {
      // Covered underground tank with its hatch, and the borewell head beside it.
      part(0, 0, 0, w, 0.3, d, "#aaa69c");
      part(-w * 0.18, -d * 0.15, 0.3, w * 0.3, 0.14, d * 0.3, DARK, "metal");
      cylinder(...at(w * 0.25, d * 0.2), 0.3, 0.22, 0.7, "#3f7f93");
      cylinder(...at(w * 0.25, d * 0.2), 1, 0.3, 0.12, DARK);
    } else if (u.kind === "stp") {
      part(0, 0, 0, w, 0.25, d, "#aaa69c");
      for (const i of [-1, 0, 1]) {
        part(i * w * 0.31, -d * 0.12, 0.25, w * 0.27, 1, d * 0.62, "#c4bfb2");
        part(i * w * 0.31, -d * 0.12, 1.26, w * 0.22, 0.03, d * 0.54, "#4d7a74", "water");
      }
      part(w * 0.3, d * 0.33, 0.25, w * 0.34, 2.2, d * 0.26, WALL);
      part(w * 0.3, d * 0.33, 2.45, w * 0.38, 0.16, d * 0.3, DARK);
    } else if (u.kind === "transformer") {
      part(0, 0, 0, w, 0.2, d, "#aaa69c");
      part(0, 0, 0.2, 1.4, 1.5, 1.1, "#6d7a80", "metal");
      for (let i = -3; i <= 3; i++) part(i * 0.2, 0.68, 0.35, 0.07, 1.15, 0.25, "#59656b", "metal");
      for (const i of [-0.4, 0, 0.4]) cylinder(...at(i, 0), 1.7, 0.08, 0.45, "#d8cdb4");
      for (let a = -w / 2; a <= w / 2; a += 0.35) for (const b of [-d / 2, d / 2]) part(a, b, 0.2, 0.04, 1.6, 0.04, DARK, "metal");
      for (let b = -d / 2; b <= d / 2; b += 0.35) for (const a of [-w / 2, w / 2]) part(a, b, 0.2, 0.04, 1.6, 0.04, DARK, "metal");
    } else if (u.kind === "cabin") {
      part(0, 0, 0, w * 0.9, 2.6, d * 0.9, WALL);
      part(0, d * 0.45 + 0.02, 1.1, w * 0.6, 0.95, 0.06, GLASS, "glass");
      part(0, 0, 2.6, w * 1.15, 0.18, d * 1.15, "#a4553a");
    } else if (u.kind === "play") {
      // Slide.
      part(-w * 0.22, -d * 0.2, 0, 0.9, 1.5, 0.9, "#c8963e");
      for (let i = 0; i < 7; i++) part(-w * 0.22, -d * 0.2 + 0.55 + i * 0.3, 1.35 - i * 0.2, 0.55, 0.1, 0.34, "#b4563a", "metal");
      // Swings.
      for (const a of [-1.3, 1.3]) part(w * 0.18 + a, d * 0.15, 0, 0.12, 2.3, 0.12, "#2d4d6e", "metal");
      part(w * 0.18, d * 0.15, 2.3, 2.75, 0.12, 0.12, "#2d4d6e", "metal");
      for (const a of [-0.6, 0.6]) {
        for (const e of [-0.2, 0.2]) part(w * 0.18 + a + e, d * 0.15, 0.7, 0.03, 1.6, 0.03, DARK, "metal");
        part(w * 0.18 + a, d * 0.15, 0.65, 0.5, 0.08, 0.24, "#b4563a");
      }
    }
  }

  // Hedge around each park.
  for (const rings of option.park) {
    const p = rings[0];
    for (let i = 1; i < p.length; i++) {
      const [ax, ay] = p[i - 1], [bx, by] = p[i];
      const len = Math.hypot(bx - ax, by - ay);
      if (len > 2) box((ax + bx) / 2, (ay + by) / 2, 0, len - 1, 0.55, 0.45, Math.atan2(by - ay, bx - ax), "#4f6f36");
    }
  }

  batch.build(group);
  return group;
}

/** The real land around the boundary as an architect's context model: photo ground, building blocks and trees. */
import * as THREE from "three";
import { INK } from "./themes";
import type { Site } from "./types";

/** Repeatable scatter, so trees keep their shape between redraws. */
function scatter() {
  let seed = 41;
  return () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
}

/** Trees as a trunk and a crown of many small leaf clumps. Each is x, y, height and green (1) or dry (0). */
export function treeModels(trees: [number, number, number, number][], groundAt: (x: number, y: number) => number, cx: number, cy: number) {
  const group = new THREE.Group();
  const dummy = new THREE.Object3D();
  const instances = (geo: THREE.BufferGeometry, count: number) => {
    const mesh = new THREE.InstancedMesh(geo, new THREE.MeshStandardMaterial({ roughness: 0.9 }), count);
    mesh.castShadow = mesh.receiveShadow = true;
    mesh.frustumCulled = false;
    group.add(mesh);
    return mesh;
  };
  const put = (mesh: THREE.InstancedMesh, n: number, x: number, lift: number, y: number, sx: number, sy: number, sz: number, turn: number, colour: THREE.Color) => {
    dummy.position.set(x - cx, lift, cy - y);
    dummy.rotation.set(0, turn, 0);
    dummy.scale.set(sx, sy, sz);
    dummy.updateMatrix();
    mesh.setMatrixAt(n, dummy.matrix);
    mesh.setColorAt(n, colour);
  };
  const random = scatter();
  const PUFFS = 42;
  const trunk = instances(new THREE.CylinderGeometry(0.35, 0.5, 1, 6), trees.length);
  const crown = instances(new THREE.IcosahedronGeometry(0.5, 0), trees.length * PUFFS);
  const bark = new THREE.Color("#6b5240"), leaf = new THREE.Color();
  let n = 0;
  trees.forEach(([x, y, tall, green], t) => {
    const ground = groundAt(x, y);
    const r = Math.min(2.6, Math.max(0.9, tall * 0.34));
    put(trunk, t, x, ground + tall * 0.3, y, r * 0.22, tall * 0.6, r * 0.22, 0, bark);
    const hue = green ? 0.22 + random() * 0.07 : 0.09 + random() * 0.04;
    for (let i = 0; i < PUFFS; i++) {
      const angle = random() * Math.PI * 2, lift = random() * 2 - 1;
      const reach = Math.sqrt(1 - lift * lift) * r * (0.45 + random() * 0.55);
      const size = r * (0.34 + random() * 0.3);
      leaf.setHSL(hue, green ? 0.36 : 0.28, 0.17 + random() * 0.08 + lift * 0.06);
      put(crown, n++, x + Math.cos(angle) * reach, ground + tall - r * 0.75 + lift * r * 0.75, y + Math.sin(angle) * reach,
        size, size * 0.85, size, random() * 6.3, leaf);
    }
  });
  return group;
}

export function surroundings(site: Site, photo: HTMLImageElement | null, cx: number, cy: number, up: (z: number) => number) {
  const a = site.around!;
  const cols = a.xs.length, rows = a.ys.length;
  const x0 = a.xs[0], y0 = a.ys[0], w = a.xs[cols - 1] - x0, h = a.ys[rows - 1] - y0;
  const z = (i: number, j: number) => a.ground[j][i];
  /** Ground height of the neighbouring land nearest a point. */
  const height = (x: number, y: number) => z(
    Math.min(cols - 1, Math.max(0, Math.round((x - x0) / (w / (cols - 1))))),
    Math.min(rows - 1, Math.max(0, Math.round((y - y0) / (h / (rows - 1))))));
  const group = new THREE.Group();

  // The photo, a little muted so our own land stands out, with the boundary left open.
  const k = 2048 / Math.max(w, h);
  const c = document.createElement("canvas");
  c.width = Math.round(w * k);
  c.height = Math.round(h * k);
  const ctx = c.getContext("2d")!;
  const X = (x: number) => (x - x0) * k, Y = (y: number) => c.height - (y - y0) * k;
  ctx.fillStyle = "#b4ad94";
  ctx.fillRect(0, 0, c.width, c.height);
  const p = a.photo;
  if (photo && p) {
    ctx.filter = "saturate(0.72) brightness(1.08) contrast(0.94)";
    ctx.drawImage(photo, X(p.x0), Y(p.y1), (p.x1 - p.x0) * k, (p.y1 - p.y0) * k);
    ctx.filter = "none";
  }
  ctx.globalCompositeOperation = "destination-out";
  ctx.beginPath();
  site.boundary.forEach(([x, y], i) => ctx[i ? "lineTo" : "moveTo"](X(x), Y(y)));
  ctx.fill();
  const map = new THREE.CanvasTexture(c);
  map.colorSpace = THREE.SRGBColorSpace;
  map.anisotropy = 8;

  const geometry = new THREE.PlaneGeometry(w, h, cols - 1, rows - 1);
  geometry.rotateX(-Math.PI / 2);
  const position = geometry.attributes.position as THREE.BufferAttribute;
  for (let r = 0; r < rows; r++)
    for (let i = 0; i < cols; i++) {
      const j = rows - 1 - r;
      position.setXYZ(r * cols + i, a.xs[i] - cx, up(z(i, j) ?? 0), cy - a.ys[j]);
    }
  const index: number[] = [];
  for (let r = 0; r + 1 < rows; r++)
    for (let i = 0; i + 1 < cols; i++) {
      const j = rows - 1 - r;
      if ([z(i, j), z(i + 1, j), z(i, j - 1), z(i + 1, j - 1)].includes(null)) continue;
      const q = r * cols + i;
      index.push(q, q + cols, q + 1, q + cols, q + cols + 1, q + 1);
    }
  geometry.setIndex(index);
  geometry.computeVertexNormals();
  const land = new THREE.Mesh(geometry, new THREE.MeshStandardMaterial({ map, roughness: 0.96, alphaTest: 0.5 }));
  land.receiveShadow = true;
  group.add(land);

  // Soil sides of the whole block.
  const rim: [number, number][] = [];
  for (let i = 0; i < cols; i++) rim.push([i, 0]);
  for (let j = 1; j < rows; j++) rim.push([cols - 1, j]);
  for (let i = cols - 2; i >= 0; i--) rim.push([i, rows - 1]);
  for (let j = rows - 2; j >= 0; j--) rim.push([0, j]);
  const side: number[] = [], shade: number[] = [];
  const top = new THREE.Color(INK.base[2]), low = new THREE.Color(INK.base[0]);
  for (let n = 0; n + 1 < rim.length; n++) {
    const [one, two] = [rim[n], rim[n + 1]];
    const za = z(one[0], one[1]), zb = z(two[0], two[1]);
    if (za === null || zb === null) continue;
    const A = [a.xs[one[0]] - cx, cy - a.ys[one[1]]], B = [a.xs[two[0]] - cx, cy - a.ys[two[1]]];
    side.push(A[0], 0, A[1], B[0], 0, B[1], A[0], up(za), A[1], B[0], 0, B[1], B[0], up(zb), B[1], A[0], up(za), A[1]);
    for (const colour of [low, low, top, low, top, top]) shade.push(colour.r, colour.g, colour.b);
  }
  const skirt = new THREE.BufferGeometry();
  skirt.setAttribute("position", new THREE.Float32BufferAttribute(side, 3));
  skirt.setAttribute("color", new THREE.Float32BufferAttribute(shade, 3));
  skirt.computeVertexNormals();
  group.add(new THREE.Mesh(skirt, new THREE.MeshLambertMaterial({ vertexColors: true, side: THREE.DoubleSide })));

  const dummy = new THREE.Object3D();
  const instances = (geo: THREE.BufferGeometry, count: number, rough = 0.9) => {
    const mesh = new THREE.InstancedMesh(geo, new THREE.MeshStandardMaterial({ roughness: rough }), count);
    mesh.castShadow = mesh.receiveShadow = true;
    mesh.frustumCulled = false;
    group.add(mesh);
    return mesh;
  };
  const put = (mesh: THREE.InstancedMesh, n: number, x: number, lift: number, y: number, sx: number, sy: number, sz: number, turn: number, colour: THREE.Color) => {
    dummy.position.set(x - cx, lift, cy - y);
    dummy.rotation.set(0, turn, 0);
    dummy.scale.set(sx, sy, sz);
    dummy.updateMatrix();
    mesh.setMatrixAt(n, dummy.matrix);
    mesh.setColorAt(n, colour);
  };

  // Buildings: pale massing blocks with a roof slab tinted from the photo.
  const cube = new THREE.BoxGeometry(1, 1, 1);
  const walls = instances(cube, a.buildings.length), roofs = instances(cube, a.buildings.length);
  const white = new THREE.Color("#ebe7de"), tint = new THREE.Color();
  a.buildings.forEach((b, n) => {
    const ground = up(height(b.x, b.y) ?? 0);
    put(walls, n, b.x, ground + b.h / 2, b.y, b.w, b.h, b.d, b.angle, white);
    put(roofs, n, b.x, ground + b.h + 0.18, b.y, b.w + 0.35, 0.36, b.d + 0.35, b.angle, tint.set(b.colour).lerp(white, 0.4));
  });

  group.add(treeModels(a.trees, (x, y) => up(height(x, y) ?? 0), cx, cy));

  return { group, height };
}

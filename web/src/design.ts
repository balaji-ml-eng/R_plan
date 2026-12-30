/** Where buildings and trees sit in a layout. The 2D sheet, the 3D model and the ground drawing all use this. */
import type { Option, Plot, Pt, Rings } from "./types";

export interface House {
  x: number; y: number; angle: number; w: number; d: number; quad: Pt[];
  /** Unit vector from the house towards its road. */
  front: Pt;
}
export interface Tree { x: number; y: number; r: number; seed: number }

export const inside = (ring: Pt[], x: number, y: number) => {
  let hit = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [ax, ay] = ring[i], [bx, by] = ring[j];
    if (ay > y !== by > y && x < ((bx - ax) * (y - ay)) / (by - ay) + ax) hit = !hit;
  }
  return hit;
};
const within = (rings: Rings, x: number, y: number) => inside(rings[0], x, y) && !rings.slice(1).some((h) => inside(h, x, y));

export const centre = (ring: Pt[]): Pt => {
  const pts = ring.slice(0, -1);
  return [pts.reduce((s, p) => s + p[0], 0) / pts.length, pts.reduce((s, p) => s + p[1], 0) / pts.length];
};

/** Width and depth of a plot's rectangle in whole feet, shorter side first. */
export function plotFeet(plot: Plot): [number, number] {
  const [a, b, c] = plot.core;
  const feet = (u: Pt, v: Pt) => Math.round(Math.hypot(v[0] - u[0], v[1] - u[1]) * 3.28084);
  const [w, d] = [feet(a, b), feet(b, c)].sort((m, n) => m - n);
  return [w, d];
}

/** A house set back inside its plot, facing whichever side touches a road. */
export function houseOf(plot: Plot, roads: Rings[]): House | null {
  const p = plot.core.slice(0, 4);
  const c = centre(plot.core);
  const sides = p.map((a, i) => {
    const b = p[(i + 1) % 4];
    const mx = (a[0] + b[0]) / 2, my = (a[1] + b[1]) / 2;
    const depth = Math.hypot(mx - c[0], my - c[1]);
    const out: Pt = [(mx - c[0]) / depth, (my - c[1]) / depth];
    return { out, depth: depth * 2, width: Math.hypot(b[0] - a[0], b[1] - a[1]), road: roads.some((r) => within(r, mx + out[0] * 2, my + out[1] * 2)) };
  });
  const s = sides.find((e) => e.road) ?? sides[0];
  const [ux, uy] = s.out, vx = -uy, vy = ux;
  const gapFront = s.depth * 0.2, gapRear = s.depth * 0.1, gapSide = s.width * 0.11;
  const w = s.width - 2 * gapSide, d = s.depth - gapFront - gapRear;
  if (w < 2 || d < 2) return null;
  const x = c[0] - (ux * (gapFront - gapRear)) / 2, y = c[1] - (uy * (gapFront - gapRear)) / 2;
  const quad: Pt[] = [[-1, -1], [1, -1], [1, 1], [-1, 1]].map(([i, j]) => [x + (vx * w * i) / 2 + (ux * d * j) / 2, y + (vy * w * i) / 2 + (uy * d * j) / 2]);
  return { x, y, angle: Math.atan2(vy, vx), w, d, quad: [...quad, quad[0]], front: [ux, uy] };
}

/** Repeatable variation from a position, so a drawing looks the same every time. */
const noise = (a: number, b: number) => {
  const v = Math.sin(a * 12.9898 + b * 78.233) * 43758.5453;
  return v - Math.floor(v);
};

/** Trees in clusters over the park, and one in front of every other house. */
export function treesOf(option: Option): Tree[] {
  const trees: Tree[] = [];
  for (const rings of option.park) {
    const xs = rings[0].map((p) => p[0]), ys = rings[0].map((p) => p[1]);
    for (let x = Math.min(...xs); x < Math.max(...xs); x += 4)
      for (let y = Math.min(...ys); y < Math.max(...ys); y += 4) {
        const n = noise(x, y), r = 0.9 + noise(y, x) * 1.3;
        const tx = x + (noise(x + 1, y) - 0.5) * 3, ty = y + (noise(x, y + 1) - 0.5) * 3;
        if (n < 0.62 && [[0, 0], [r, 0], [-r, 0], [0, r], [0, -r]].every(([dx, dy]) => within(rings, tx + dx * 0.8, ty + dy * 0.8)))
          trees.push({ x: tx, y: ty, r, seed: n });
      }
  }
  option.plots.forEach((plot, i) => {
    const h = i % 2 ? null : houseOf(plot, [...option.roads, ...option.front]);
    if (!h) return;
    const [ux, uy] = h.front, out = h.d / 2 + 1.1, side = h.w / 2 - 0.6;
    trees.push({ x: h.x + ux * out - uy * side, y: h.y + uy * out + ux * side, r: 0.95, seed: noise(plot.no, i) });
  });
  const structures = option.services?.utilities ?? [];
  const clear = (t: Tree) => structures.every((u) => Math.hypot(t.x - u.x, t.y - u.y) > Math.max(u.w, u.d) / 2 + t.r);
  return trees.filter(clear);
}

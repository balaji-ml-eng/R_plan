/** A height field over the site, padded so it covers the whole boundary. */
import type { Earthwork, Site } from "./types";

export interface Field {
  x0: number; y0: number; step: number; cols: number; rows: number;
  ground: Float32Array; finished: Float32Array; objects: Float32Array;
  low: number; high: number;
}

/** Replace gaps with the nearest known value, spreading outwards. */
function fill(grid: (number | null)[][], rows: number, cols: number, fallback: number) {
  const out = new Float32Array(rows * cols).fill(NaN);
  const queue: number[] = [];
  for (let j = 0; j < rows; j++)
    for (let i = 0; i < cols; i++) {
      const v = grid[Math.min(grid.length - 1, Math.max(0, j - 1))]?.[Math.min(cols - 3, Math.max(0, i - 1))];
      if (v != null) { out[j * cols + i] = v; queue.push(j * cols + i); }
    }
  for (let head = 0; head < queue.length; head++) {
    const n = queue[head], i = n % cols, j = (n - i) / cols;
    for (const [a, b] of [[i + 1, j], [i - 1, j], [i, j + 1], [i, j - 1]]) {
      const m = b * cols + a;
      if (a >= 0 && a < cols && b >= 0 && b < rows && Number.isNaN(out[m])) { out[m] = out[n]; queue.push(m); }
    }
  }
  return out.map((v) => (Number.isNaN(v) ? fallback : v));
}

export function makeField(site: Site, earth: Earthwork | null): Field {
  const t = site.terrain;
  if (!t || !earth) {
    const xs = site.boundary.map((p) => p[0]), ys = site.boundary.map((p) => p[1]);
    const step = Math.max(...xs, ...ys) / 100;
    const cols = Math.ceil(Math.max(...xs) / step) + 3, rows = Math.ceil(Math.max(...ys) / step) + 3;
    const flat = new Float32Array(cols * rows);
    return { x0: -step, y0: -step, step, cols, rows, ground: flat, finished: flat, objects: flat, low: 0, high: 0 };
  }
  const step = t.xs[1] - t.xs[0];
  const cols = t.xs.length + 2, rows = t.ys.length + 2;
  return {
    x0: t.xs[0] - step, y0: t.ys[0] - step, step, cols, rows,
    ground: fill(t.ground, rows, cols, t.low_m),
    finished: fill(earth.finished, rows, cols, t.low_m),
    objects: t.objects ? fill(t.objects, rows, cols, 0) : new Float32Array(rows * cols),
    low: t.low_m, high: t.high_m,
  };
}

export function sample(f: Field, data: Float32Array, x: number, y: number) {
  const u = Math.min(f.cols - 1.001, Math.max(0, (x - f.x0) / f.step));
  const v = Math.min(f.rows - 1.001, Math.max(0, (y - f.y0) / f.step));
  const i = Math.floor(u), j = Math.floor(v), a = u - i, b = v - j;
  const at = (p: number, q: number) => data[q * f.cols + p];
  return (at(i, j) * (1 - a) + at(i + 1, j) * a) * (1 - b) + (at(i, j + 1) * (1 - a) + at(i + 1, j + 1) * a) * b;
}

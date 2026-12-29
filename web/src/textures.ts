/** Canvas drawings that are draped over the 3D ground. */
import * as THREE from "three";
import { sample, type Field } from "./field";
import { INK } from "./themes";
import type { Option, Pt, Rings, Site } from "./types";

interface Frame { x: number; y: number; w: number; h: number; k: number }

export function frameOf(f: Field): Frame {
  const w = (f.cols - 1) * f.step, h = (f.rows - 1) * f.step;
  return { x: f.x0, y: f.y0, w, h, k: 2048 / Math.max(w, h) };
}

function surface(fr: Frame, boundary: Pt[]) {
  const c = document.createElement("canvas");
  c.width = Math.round(fr.w * fr.k);
  c.height = Math.round(fr.h * fr.k);
  const ctx = c.getContext("2d")!;
  const X = (x: number) => (x - fr.x) * fr.k, Y = (y: number) => c.height - (y - fr.y) * fr.k;
  const trace = (rings: Rings) => {
    ctx.beginPath();
    for (const r of rings) r.forEach(([x, y], i) => ctx[i ? "lineTo" : "moveTo"](X(x), Y(y)));
  };
  trace([boundary]);
  ctx.clip();
  return { c, ctx, X, Y, trace };
}

function toTexture(c: HTMLCanvasElement) {
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 8;
  return t;
}

/** Small repeatable noise so ground and grass do not look like flat paint. */
function speckle(ctx: CanvasRenderingContext2D, w: number, h: number, count: number, size: number) {
  let seed = 11;
  const next = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
  for (let i = 0; i < count; i++) {
    ctx.fillStyle = next() > 0.5 ? "rgba(255,245,215,0.10)" : "rgba(60,40,15,0.10)";
    ctx.fillRect(next() * w, next() * h, size * (0.4 + next()), size * (0.4 + next()));
  }
}

export function groundTexture(f: Field, site: Site, mode: "survey" | "soil" | "cutfill", contours: boolean, depth: number) {
  const fr = frameOf(f);
  const { c, ctx, X, Y } = surface(fr, site.boundary);
  const image = document.createElement("canvas");
  image.width = 256;
  image.height = 256;
  const small = image.getContext("2d")!;
  const data = small.createImageData(256, 256);
  const span = Math.max(0.1, f.high - f.low);
  const lerp = (a: number[], b: number[], t: number) => a.map((v, i) => v + (b[i] - v) * t);
  for (let j = 0; j < 256; j++)
    for (let i = 0; i < 256; i++) {
      const x = fr.x + ((i + 0.5) / 256) * fr.w, y = fr.y + fr.h - ((j + 0.5) / 256) * fr.h;
      const g = sample(f, f.ground, x, y);
      let rgb: number[];
      if (mode === "survey") {
        rgb = lerp([104, 118, 74], [170, 146, 104], (g - f.low) / span);
        if (sample(f, f.objects, x, y) > 0.6) rgb = [72, 96, 56];
      } else if (mode === "soil") rgb = [176, 140, 101];
      else {
        const d = (g - sample(f, f.finished, x, y)) / Math.max(0.25, depth);
        rgb = lerp([236, 232, 222], d > 0 ? [196, 66, 44] : [44, 108, 190], Math.min(1, Math.abs(d)));
      }
      data.data.set([rgb[0], rgb[1], rgb[2], 255], (j * 256 + i) * 4);
    }
  small.putImageData(data, 0, 0);
  ctx.drawImage(image, 0, 0, c.width, c.height);
  if (mode !== "cutfill") speckle(ctx, c.width, c.height, 14000, 7);

  if (contours && f.high > f.low) {
    // Marching squares over the survey ground, one line every 0.25 m.
    ctx.lineWidth = 2;
    for (let level = Math.ceil(f.low * 4) / 4; level <= f.high; level += 0.25) {
      ctx.strokeStyle = Math.abs(level - Math.round(level)) < 0.01 ? "rgba(255,255,255,0.85)" : "rgba(255,255,255,0.35)";
      ctx.beginPath();
      for (let j = 0; j < f.rows - 1; j++)
        for (let i = 0; i < f.cols - 1; i++) {
          const at = (a: number, b: number) => f.ground[b * f.cols + a] - level;
          const corners: [number, number, number][] = [[i, j, at(i, j)], [i + 1, j, at(i + 1, j)], [i + 1, j + 1, at(i + 1, j + 1)], [i, j + 1, at(i, j + 1)]];
          const cross: Pt[] = [];
          corners.forEach(([a, b, v], n) => {
            const [a2, b2, v2] = corners[(n + 1) % 4];
            if (v < 0 !== v2 < 0) {
              const t = v / (v - v2);
              cross.push([f.x0 + (a + (a2 - a) * t) * f.step, f.y0 + (b + (b2 - b) * t) * f.step]);
            }
          });
          for (let n = 0; n + 1 < cross.length; n += 2) {
            ctx.moveTo(X(cross[n][0]), Y(cross[n][1]));
            ctx.lineTo(X(cross[n + 1][0]), Y(cross[n + 1][1]));
          }
        }
      ctx.stroke();
    }
  }
  return toTexture(c);
}

export function planTexture(f: Field, site: Site, option: Option) {
  const fr = frameOf(f);
  const { c, ctx, X, Y, trace } = surface(fr, site.boundary);
  const paint = (rings: Rings, fill: string, line?: string, width = 0.12) => {
    trace(rings);
    ctx.fillStyle = fill;
    ctx.fill("evenodd");
    if (line) { ctx.strokeStyle = line; ctx.lineWidth = width * fr.k; ctx.stroke(); }
  };
  ctx.fillStyle = INK.ground;
  ctx.fillRect(0, 0, c.width, c.height);
  option.roads.forEach((r) => paint(r, INK.road, INK.roadEdge, 0.35));
  option.plots.forEach((p) => paint(p.rings, INK.plot, INK.plotLine, 0.18));
  option.park.forEach((r) => paint(r, INK.park, INK.roadEdge, 0.25));
  option.amenity.forEach((r) => paint(r, INK.amenity, INK.roadEdge, 0.25));
  // Centre line along each road piece that is long and simple.
  ctx.setLineDash([2.2 * fr.k, 1.6 * fr.k]);
  ctx.strokeStyle = INK.centre;
  ctx.lineWidth = 0.18 * fr.k;
  for (const [outer] of option.roads) {
    const open = outer.slice(0, -1);
    if (open.length > 6) continue;
    const sides = open.map((p, i) => ({ a: p, b: open[(i + 1) % open.length] }))
      .sort((p, q) => Math.hypot(q.b[0] - q.a[0], q.b[1] - q.a[1]) - Math.hypot(p.b[0] - p.a[0], p.b[1] - p.a[1]));
    const [s, t] = sides;
    if (!t) continue;
    ctx.beginPath();
    ctx.moveTo(X((s.a[0] + t.b[0]) / 2), Y((s.a[1] + t.b[1]) / 2));
    ctx.lineTo(X((s.b[0] + t.a[0]) / 2), Y((s.b[1] + t.a[1]) / 2));
    ctx.stroke();
  }
  return toTexture(c);
}

export function label(text: string, size: number, fill: string, back?: string) {
  const c = document.createElement("canvas");
  const ctx = c.getContext("2d")!;
  const font = "600 44px 'IBM Plex Sans', sans-serif";
  ctx.font = font;
  c.width = Math.ceil(ctx.measureText(text).width) + 36;
  c.height = 68;
  if (back) {
    ctx.fillStyle = back;
    ctx.beginPath();
    ctx.roundRect(0, 0, c.width, c.height, 12);
    ctx.fill();
  }
  ctx.font = font;
  ctx.fillStyle = fill;
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillText(text, c.width / 2, c.height / 2 + 2);
  const sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: toTexture(c), depthTest: false, transparent: true }));
  sprite.scale.set((size * c.width) / c.height, size, 1);
  sprite.renderOrder = 10;
  return sprite;
}

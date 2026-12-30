/** Canvas drawings that are draped over the 3D ground. */
import * as THREE from "three";
import { sample, type Field } from "./field";
import { INK } from "./themes";
import { centre, houseOf } from "./design";
import type { Earthwork, Option, Pt, Rings, Site } from "./types";

interface Frame { x: number; y: number; w: number; h: number; k: number }

export function frameOf(f: Field): Frame {
  const w = (f.cols - 1) * f.step, h = (f.rows - 1) * f.step;
  return { x: f.x0, y: f.y0, w, h, k: 3072 / Math.max(w, h) };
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

export function groundTexture(f: Field, site: Site, mode: "survey" | "soil" | "cutfill", contours: boolean, depth: number, photo: HTMLImageElement | null = null) {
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
        rgb = lerp([139, 154, 110], [196, 176, 138], (g - f.low) / span);
        // Light from the north-west, as on a survey relief map.
        const slope = (sample(f, f.ground, x + 0.8, y - 0.8) - sample(f, f.ground, x - 0.8, y + 0.8)) / 2.26;
        const shade = Math.min(1.25, Math.max(0.62, 1 + slope * 1.1));
        rgb = rgb.map((v) => Math.min(255, v * shade));
      } else if (mode === "soil") rgb = [198, 176, 146];
      else {
        const d = (g - sample(f, f.finished, x, y)) / Math.max(0.25, depth);
        rgb = lerp([236, 232, 222], d > 0 ? [196, 66, 44] : [44, 108, 190], Math.min(1, Math.abs(d)));
      }
      data.data.set([rgb[0], rgb[1], rgb[2], 255], (j * 256 + i) * 4);
    }
  small.putImageData(data, 0, 0);
  ctx.drawImage(image, 0, 0, c.width, c.height);
  // The survey stage shows the land as it was photographed.
  const real = mode === "survey" && photo && site.photo;
  if (real) ctx.drawImage(photo, X(site.photo!.x0), Y(site.photo!.y1), (site.photo!.x1 - site.photo!.x0) * fr.k, (site.photo!.y1 - site.photo!.y0) * fr.k);
  else if (mode !== "cutfill") speckle(ctx, c.width, c.height, 14000, 7);

  if (contours && f.high > f.low) {
    // Marching squares over the survey ground, one line every 0.25 m.
    ctx.lineWidth = 2;
    for (let level = Math.ceil(f.low * 4) / 4; level <= f.high; level += 0.25) {
      const major = Math.abs(level - Math.round(level)) < 0.01;
      ctx.strokeStyle = real ? `rgba(255,250,235,${major ? 0.6 : 0.25})` : `rgba(92,72,45,${major ? 0.75 : 0.38})`;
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

/** Fill and cut colours of the levelling drawing, light to strong, one band per half metre. */
export const FILL_BANDS = ["#d6e3ee", "#b4cce3", "#8fb2d6", "#6a96c6", "#4a7ab1", "#345f94"];
export const CUT_BANDS = ["#f1ddd3", "#e6bcaa", "#d99780", "#c8745c", "#b05642", "#8f3d30"];
export const BAND = 0.5;

const spacingOf = (fr: Frame) => Math.max(1, Math.ceil(Math.max(fr.w, fr.h) / 120)) * 10;

/** Points of the level grid. */
export function spotPoints(f: Field): Pt[] {
  const fr = frameOf(f), grid = spacingOf(fr), out: Pt[] = [];
  for (let x = Math.ceil(fr.x / grid) * grid; x < fr.x + fr.w; x += grid)
    for (let y = Math.ceil(fr.y / grid) * grid; y < fr.y + fr.h; y += grid) out.push([x, y]);
  return out;
}

/** The levelled ground drawn as an engineer sets it out: depth bands, level grid, spot heights and water flow. */
export function levelTexture(f: Field, site: Site, earth: Earthwork) {
  const fr = frameOf(f);
  const { c, ctx, X, Y, trace } = surface(fr, site.boundary);
  const change = (x: number, y: number) => sample(f, f.finished, x, y) - sample(f, f.ground, x, y);
  const image = document.createElement("canvas");
  image.width = image.height = 384;
  const small = image.getContext("2d")!;
  const data = small.createImageData(384, 384);
  const rgb = (hex: string) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
  const fills = FILL_BANDS.map(rgb), cuts = CUT_BANDS.map(rgb);
  for (let j = 0; j < 384; j++)
    for (let i = 0; i < 384; i++) {
      const d = change(fr.x + ((i + 0.5) / 384) * fr.w, fr.y + fr.h - ((j + 0.5) / 384) * fr.h);
      const bands = d >= 0 ? fills : cuts;
      const [r, g, b] = bands[Math.min(bands.length - 1, Math.floor(Math.abs(d) / BAND))];
      data.data.set([r, g, b, 255], (j * 384 + i) * 4);
    }
  small.putImageData(data, 0, 0);
  ctx.drawImage(image, 0, 0, c.width, c.height);

  const k = fr.k;
  const grid = spacingOf(fr);
  ctx.strokeStyle = "rgba(30,40,35,0.30)";
  ctx.lineWidth = 0.06 * k;
  for (let x = Math.ceil(fr.x / grid) * grid; x < fr.x + fr.w; x += grid) { ctx.beginPath(); ctx.moveTo(X(x), 0); ctx.lineTo(X(x), c.height); ctx.stroke(); }
  for (let y = Math.ceil(fr.y / grid) * grid; y < fr.y + fr.h; y += grid) { ctx.beginPath(); ctx.moveTo(0, Y(y)); ctx.lineTo(c.width, Y(y)); ctx.stroke(); }

  // Rain water direction, as flat chevrons between the grid points.
  ctx.strokeStyle = "rgba(12,62,120,0.75)";
  ctx.lineWidth = 0.22 * k;
  ctx.lineCap = ctx.lineJoin = "round";
  for (const [x, y, dx, dy] of earth.arrows) {
    const to = (a: number, b: number): Pt => [X(x + dx * a - dy * b), Y(y + dy * a + dx * b)];
    ctx.beginPath();
    for (const [i, [a, b]] of ([[-1.4, 0], [1.4, 0]] as Pt[]).entries()) ctx[i ? "lineTo" : "moveTo"](...to(a, b));
    ctx.moveTo(...to(0.4, 0.75));
    ctx.lineTo(...to(1.4, 0));
    ctx.lineTo(...to(0.4, -0.75));
    ctx.stroke();
  }

  // Grid points where the spot heights stand.
  ctx.fillStyle = "#1c2721";
  for (const [x, y] of spotPoints(f)) {
    ctx.beginPath();
    ctx.arc(X(x), Y(y), 0.32 * k, 0, Math.PI * 2);
    ctx.fill();
  }

  trace([site.boundary]);
  ctx.strokeStyle = "#1c2721";
  ctx.lineWidth = 0.7 * k;
  ctx.stroke();
  return toTexture(c);
}

export function planTexture(f: Field, site: Site, option: Option) {
  const fr = frameOf(f);
  const { c, ctx, X, Y, trace } = surface(fr, site.boundary);
  const k = fr.k, s = option.services;
  let seed = 3;
  const random = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
  const paint = (rings: Rings, fill: string | CanvasPattern, line?: string, width = 0.12) => {
    trace(rings);
    ctx.fillStyle = fill;
    ctx.fill("evenodd");
    if (line) { ctx.strokeStyle = line; ctx.lineWidth = width * k; ctx.stroke(); }
  };
  /** A repeatable surface: base colour with many small darker and lighter grains. */
  const grain = (base: string, tones: string[], count: number, size: number) => {
    const tile = document.createElement("canvas");
    tile.width = tile.height = 256;
    const g = tile.getContext("2d")!;
    g.fillStyle = base;
    g.fillRect(0, 0, 256, 256);
    for (let i = 0; i < count; i++) {
      g.fillStyle = tones[Math.floor(random() * tones.length)];
      g.fillRect(random() * 256, random() * 256, size * (0.5 + random()), size * (0.5 + random()));
    }
    return ctx.createPattern(tile, "repeat")!;
  };
  const lawn = grain("#7f9a4b", ["#6f8a3d", "#8faa58", "#62802f", "#9ab462"], 5200, 3);
  const asphalt = grain("#55585c", ["#494c50", "#62656a", "#404347"], 5000, 2);
  const earth = grain("#c3b294", ["#b4a283", "#d0c1a5", "#a99677"], 3000, 3);
  const paver = document.createElement("canvas");
  paver.width = paver.height = Math.max(8, Math.round(0.6 * k));
  const pg = paver.getContext("2d")!;
  pg.fillStyle = "#b98c72";
  pg.fillRect(0, 0, paver.width, paver.height);
  pg.strokeStyle = "#96705a";
  pg.lineWidth = 2;
  pg.strokeRect(0, 0, paver.width, paver.height / 2);
  pg.strokeRect(paver.width / 2, paver.height / 2, paver.width, paver.height / 2);
  const paving = ctx.createPattern(paver, "repeat")!;

  ctx.fillStyle = earth;
  ctx.fillRect(0, 0, c.width, c.height);
  option.plots.forEach((p) => {
    paint(p.rings, "#cfc4ae", "#efe9da", 0.14);
    const h = houseOf(p, [...option.roads, ...option.front]);
    if (!h) return;
    // Lawn behind and beside the house, paved drive in front.
    paint(p.rings, lawn);
    const [ux, uy] = h.front, vx = -uy, vy = ux, reach = h.d / 2 + 2.6, half = h.w / 2 + 0.3;
    const q = (a: number, b: number): Pt => [h.x + vx * a + ux * b, h.y + vy * a + uy * b];
    paint([[q(-half, -h.d / 2 - 0.3), q(half, -h.d / 2 - 0.3), q(half, reach), q(-half, reach)]], "#c9c0b0");
  });
  option.roads.forEach((r) => paint(r, asphalt));
  s.footpaths.forEach((r) => paint(r, paving, "#ded8ca", 0.16));
  option.park.forEach((r) => paint(r, lawn, "#e4ddcb", 0.3));
  option.amenity.forEach((r) => paint(r, lawn, "#e4ddcb", 0.3));

  // Walking path round each park.
  ctx.strokeStyle = "#d8cbb0";
  ctx.lineWidth = 1.1 * k;
  ctx.lineJoin = "round";
  for (const rings of option.park) {
    const [mx, my] = centre(rings[0]);
    trace([rings[0].map(([x, y]) => [x + Math.sign(mx - x) * 1.3, y + Math.sign(my - y) * 1.3] as Pt)]);
    ctx.stroke();
  }
  for (const u of s.utilities)
    paint(u.rings, u.kind === "play" ? "#d9a066" : "#b7b1a4", "#eee8d9", 0.25);

  // Lane markings, drains, manholes and recharge pits.
  ctx.setLineDash([2.4 * k, 1.8 * k]);
  ctx.strokeStyle = "#e8d27a";
  ctx.lineWidth = 0.14 * k;
  for (const [outer] of option.roads) {
    const open = outer.slice(0, -1);
    if (open.length > 6) continue;
    const sides = open.map((p, i) => ({ a: p, b: open[(i + 1) % open.length] }))
      .sort((p, q) => Math.hypot(q.b[0] - q.a[0], q.b[1] - q.a[1]) - Math.hypot(p.b[0] - p.a[0], p.b[1] - p.a[1]));
    const [one, two] = sides;
    if (!two) continue;
    ctx.beginPath();
    ctx.moveTo(X((one.a[0] + two.b[0]) / 2), Y((one.a[1] + two.b[1]) / 2));
    ctx.lineTo(X((one.b[0] + two.a[0]) / 2), Y((one.b[1] + two.a[1]) / 2));
    ctx.stroke();
  }
  ctx.setLineDash([]);
  ctx.strokeStyle = "#3c3f42";
  ctx.lineWidth = 0.22 * k;
  for (const line of s.drains) { trace([line]); ctx.stroke(); }
  const disc = ([x, y]: Pt, r: number, fill: string) => {
    ctx.beginPath();
    ctx.arc(X(x), Y(y), r * k, 0, Math.PI * 2);
    ctx.fillStyle = fill;
    ctx.fill();
  };
  s.manholes.forEach((p) => { disc(p, 0.45, "#2f3134"); disc(p, 0.3, "#6d7175"); });
  s.pits.forEach((p) => { disc(p, 0.6, "#b9b3a6"); disc(p, 0.4, "#3f6b78"); });
  // Zebra crossing just inside each entrance.
  ctx.fillStyle = "#e9e7e0";
  for (const g of s.gates) {
    const ux = Math.cos(g.angle), uy = Math.sin(g.angle);
    for (let a = -g.width / 2 + 1.6; a < g.width / 2 - 1.8; a += 0.9) {
      const q = (i: number, j: number): Pt => [g.x + ux * (a + i) - uy * j, g.y + uy * (a + i) + ux * j];
      trace([[q(0, 2.6), q(0.45, 2.6), q(0.45, 4.6), q(0, 4.6)]]);
      ctx.fill();
    }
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

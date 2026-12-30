import { useEffect, useMemo, useRef, useState } from "react";
import { centre, houseOf, treesOf, type Tree, plotFeet } from "./design";
import { INK, fmt, pathOf } from "./draw";
import type { Option, Pt, Rings, Site } from "./types";

interface Props { site: Site; option: Option | null; edge: number; onEdge: (i: number) => void; onPick: (no: number) => void }

function bounds(points: Pt[]) {
  const xs = points.map((p) => p[0]), ys = points.map((p) => -p[1]);
  const x = Math.min(...xs), y = Math.min(...ys);
  return { x, y, w: Math.max(...xs) - x, h: Math.max(...ys) - y };
}

export default function PlanView({ site, option, edge, onEdge, onPick }: Props) {
  const box = useMemo(() => bounds(site.boundary), [site]);
  const fitted = useMemo(() => {
    const pad = Math.max(box.w, box.h) * 0.1;
    return { x: box.x - pad, y: box.y - pad, w: box.w + pad * 2, h: box.h + pad * 2 };
  }, [box]);
  const [view, setView] = useState(fitted);
  const [hover, setHover] = useState<number | null>(null);
  const [px, setPx] = useState(1);
  const svg = useRef<SVGSVGElement>(null);
  const drag = useRef<{ x: number; y: number } | null>(null);
  const houses = useMemo(() => option?.plots.map((p) => houseOf(p, [...option.roads, ...option.front])) ?? [], [option]);
  const trees = useMemo(() => (option ? treesOf(option) : []), [option]);

  useEffect(() => setView(fitted), [fitted]);

  useEffect(() => {
    const el = svg.current!;
    const measure = () => setPx(Math.max(view.w / el.clientWidth, view.h / el.clientHeight));
    measure();
    const watch = new ResizeObserver(measure);
    watch.observe(el);
    const wheel = (e: WheelEvent) => {
      e.preventDefault();
      const m = el.getScreenCTM()!.inverse();
      const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(m);
      const k = e.deltaY > 0 ? 1.15 : 1 / 1.15;
      setView((v) => ({ x: p.x - (p.x - v.x) * k, y: p.y - (p.y - v.y) * k, w: v.w * k, h: v.h * k }));
    };
    el.addEventListener("wheel", wheel, { passive: false });
    return () => { watch.disconnect(); el.removeEventListener("wheel", wheel); };
  }, [view.w, view.h]);

  const move = (e: React.PointerEvent) => {
    if (!drag.current) return;
    const dx = (e.clientX - drag.current.x) * px, dy = (e.clientY - drag.current.y) * px;
    drag.current = { x: e.clientX, y: e.clientY };
    setView((v) => ({ ...v, x: v.x - dx, y: v.y - dy }));
  };

  const scale = [1, 2, 5, 10, 20, 50, 100, 200].find((s) => s / px >= 70) ?? 500;
  const plot = hover == null ? null : option?.plots.find((p) => p.no === hover);
  const size = option?.plot_size.split(",").map((s) => s.split("x").join("' × ") + "'").join(", ");
  const line = (width: number) => ({ stroke: INK.ink, strokeWidth: width * px });

  return (
    <div className="stage" style={{ "--sheet-paper": INK.land, "--sheet-ink": INK.ink } as React.CSSProperties}>
      <div className="sheetframe">
        <svg ref={svg} viewBox={`${view.x} ${view.y} ${view.w} ${view.h}`}
          onPointerDown={(e) => { drag.current = { x: e.clientX, y: e.clientY }; }}
          onPointerMove={move} onPointerUp={() => (drag.current = null)} onPointerLeave={() => (drag.current = null)}>
          <defs>
            <pattern id="hatch" width="0.7" height="0.7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
              <line y2="0.7" stroke={INK.amenityLine} strokeWidth="0.1" />
            </pattern>
            <pattern id="lawn" width="2.2" height="2.2" patternUnits="userSpaceOnUse">
              <circle cx="0.5" cy="0.6" r="0.09" fill={INK.parkLine} /><circle cx="1.6" cy="1.7" r="0.07" fill={INK.parkLine} />
            </pattern>
          </defs>

          {option?.roads.map((r, i) => <path key={i} d={pathOf(r)} fill={INK.road} fillRule="evenodd" stroke={INK.roadEdge} strokeWidth={px * 1.2} />)}
          {option?.services.footpaths.map((r, i) => <path key={i} d={pathOf(r)} fill={INK.footpath} fillRule="evenodd" stroke={INK.roadEdge} strokeWidth={px * 0.5} />)}
          {option && roadLabels(option.roads).map((l, i) => (
            <g key={i} transform={`translate(${l.x} ${l.y}) rotate(${l.angle})`} pointerEvents="none">
              <line x1={-l.length / 2} x2={l.length / 2} stroke={INK.centre} strokeWidth={px * 1.2} strokeDasharray="2.4 1.8" />
              <rect x={-8} y={-1.3} width={16} height={2.6} fill={INK.road} />
              <text fontSize={1.6} letterSpacing={0.25} fill="#fff" textAnchor="middle" dominantBaseline="central">{fmt(option.road_width, 1)} M WIDE ROAD</text>
            </g>
          ))}

          {option?.park.map((r, i) => (
            <g key={i}>
              <path d={pathOf(r)} fill={INK.park} fillRule="evenodd" stroke={INK.parkLine} strokeWidth={px} />
              <path d={pathOf(r)} fill="url(#lawn)" fillRule="evenodd" />
            </g>
          ))}
          {option?.amenity.map((r, i) => (
            <g key={i}>
              <path d={pathOf(r)} fill={INK.amenity} fillRule="evenodd" stroke={INK.amenityLine} strokeWidth={px} />
              <path d={pathOf(r)} fill="url(#hatch)" fillRule="evenodd" opacity={0.55} />
              <Label ring={r[0]} title="AMENITY" back={INK.amenity} />
            </g>
          ))}

          {option?.plots.map((p, i) => {
            const h = houses[i];
            const [x, y] = h ? [h.x, h.y] : centre(p.rings[0]);
            return (
              <g key={p.no} onClick={() => onPick(p.no)} onPointerEnter={() => setHover(p.no)} onPointerLeave={() => setHover(null)}>
                <path d={pathOf(p.rings)} fill={hover === p.no ? "#cfe0f2" : INK.plot} {...line(0.8)} />
                {h && <>
                  <path d={pathOf([h.quad])} fill={INK.ink} opacity={0.14} transform="translate(0.7 0.7)" />
                  <path d={pathOf([h.quad])} fill={INK.house} {...line(1.1)} />
                  {/* Roof seen from above: parapet line. */}
                  <path d={pathOf([h.quad.map(([a, b]) => [a + (h.x - a) * 0.09, b + (h.y - b) * 0.09] as Pt)])} fill="none" {...line(0.5)} />
                </>}
                <circle cx={x} cy={-y} r={1.5} fill={INK.land} {...line(0.7)} />
                <text x={x} y={-y} fontSize={1.6} fontWeight={600} textAnchor="middle" dominantBaseline="central" fill={INK.ink}>{p.no}</text>
                {px < 0.3 && <text x={x} y={-y + 2.6} fontSize={1.1} textAnchor="middle" fill={INK.ink}>{`${plotFeet(p)[0]}' × ${plotFeet(p)[1]}'${p.odd ? " +" : ""}${option.vastu && p.faces ? ` · ${p.faces[0]}` : ""}`}</text>}
              </g>
            );
          })}
          {option?.edited.map((p) => (
            <path key={p.no} d={pathOf(p.rings)} fill="transparent" {...line(1)} strokeDasharray={`${px * 5} ${px * 4}`} onClick={() => onPick(p.no)} />
          ))}

          <g pointerEvents="none">{trees.map((t, i) => <Canopy key={i} tree={t} px={px} />)}</g>
          {option?.park.map((r, i) => <Label key={i} ring={r[0]} title="PARK" back={INK.park} />)}

          {option && <Services option={option} px={px} />}
          {option?.ramps?.list.map((r, i) => (
            <g key={i} transform={`translate(${inward(site.boundary, r).join(" ")})`} pointerEvents="none">
              <rect x={-5.2} y={-1.3} width={10.4} height={2.6} rx={0.4} fill="#6b4a12" />
              <text fontSize={1.3} fontWeight={600} fill="#fff" textAnchor="middle" dominantBaseline="central">RAMP 1:{option.ramps!.grade}</text>
            </g>
          ))}

          <path d={pathOf([site.boundary])} fill="none" stroke={INK.boundary} strokeWidth={px * 2.2} strokeDasharray={`${px * 16} ${px * 4} ${px * 3} ${px * 4}`} />
          {site.edges.map((e, i) => (
            <g key={i} className="edge" onClick={() => onEdge(i)}>
              <line x1={e[0][0]} y1={-e[0][1]} x2={e[1][0]} y2={-e[1][1]} strokeWidth={px * 14} className="hit" />
              <line x1={e[0][0]} y1={-e[0][1]} x2={e[1][0]} y2={-e[1][1]} strokeWidth={px * 7} className="mark" />
              <Dimension a={e[0]} b={e[1]} px={px} road={i === edge} />
            </g>
          ))}
        </svg>
        <div className="key">
          <svg className="north" viewBox="-12 -16 24 32" aria-label="North is up"><circle r="10" fill="none" stroke="currentColor" /><path d="M0-10 5 6 0 3Z" fill="currentColor" /><path d="M0-10-5 6 0 3Z" fill="none" stroke="currentColor" /><text y="-11" fill="currentColor">N</text></svg>
          <div className="scale"><i style={{ width: scale / px }} />{scale} m</div>
        </div>
        {plot && <div className="readout"><b>Plot {plot.no}</b>{fmt(plot.sqft)} sq ft · {fmt(plot.sqft / 10.7639, 1)} m²{plot.faces ? ` · faces ${plot.faces.toLowerCase()}` : ""}</div>}
      </div>
      {option && <ul className="mapkey">
        {LEGEND.map(([name, mark]) => <li key={name}><svg viewBox="0 0 16 10">{mark}</svg>{name}</li>)}
      </ul>}
      <div className="titleblock">
        <div><small>Proposed layout plan</small><b>{site.name}</b></div>
        <div><small>Site area</small><b>{fmt(site.area_sqm)} m² · {fmt(site.acres, 2)} ac</b></div>
        {option && <div><small>Scheme</small><b>{option.label} · {option.count} plots, {option.mix.some((m) => m.count) ? `mostly ${size}` : "sized to fill the land"}</b></div>}
        {option && <div><small>Land use</small><b>Plots {fmt(option.areas[0].pct, 0)}% · Roads {fmt(option.areas[1].pct, 0)}% · Park {fmt(option.areas[2].pct, 0)}%</b></div>}
      </div>
    </div>
  );
}

/** A point 5 m from a ramp towards the middle of the land, in drawing coordinates. */
function inward(ring: [number, number][], r: { x: number; y: number }): [number, number] {
  const cx = ring.reduce((a, p) => a + p[0], 0) / ring.length, cy = ring.reduce((a, p) => a + p[1], 0) / ring.length;
  const d = Math.hypot(cx - r.x, cy - r.y) || 1;
  return [r.x + ((cx - r.x) / d) * 5, -(r.y + ((cy - r.y) / d) * 5)];
}

const UTILITY_FILL: Record<string, string> = { club: "#d39378", cabin: "#d39378", transformer: "#ecd08a", tank: "#b5d4e6", stp: "#b9cdc4", play: "#eed3ae", sump: "#8fc1dd" };
const UTILITY_CODE: Record<string, string> = { club: "CLUB", cabin: "SEC", transformer: "TC", tank: "OHT", stp: "STP", play: "PLAY", sump: "SUMP" };

/** Wall, gates, drains, pipes, lights and utility structures. */
function Services({ option, px }: { option: Option; px: number }) {
  const s = option.services;
  const line = (points: Pt[]) => "M" + points.map(([x, y]) => `${x} ${-y}`).join("L");
  return (
    <g pointerEvents="none">
      {s.drains.map((l, i) => <path key={i} d={line(l)} fill="none" stroke="#2f3a44" strokeWidth={px * 1.4} />)}
      {s.water.map((l, i) => <path key={i} d={line(l)} fill="none" stroke="#3aa0e0" strokeWidth={px * 1.3} strokeDasharray={`${px * 7} ${px * 4}`} />)}
      {s.sewer.map((l, i) => <path key={i} d={line(l)} fill="none" stroke="#c2703a" strokeWidth={px * 1.3} strokeDasharray={`${px * 2} ${px * 3}`} />)}
      {s.manholes.map(([x, y], i) => <circle key={i} cx={x} cy={-y} r={0.5} fill="#c2703a" stroke="#fff" strokeWidth={px * 0.6} />)}
      {s.pits.map(([x, y], i) => <rect key={i} x={x - 0.55} y={-y - 0.55} width={1.1} height={1.1} fill="#3aa0e0" stroke="#fff" strokeWidth={px * 0.6} />)}
      {s.wall.map((l, i) => <path key={i} d={line(l)} fill="none" stroke="#7a4a36" strokeWidth={px * 3.5} />)}
      {s.gates.map((g, i) => (
        <g key={i} transform={`translate(${g.x} ${-g.y}) rotate(${(-g.angle * 180) / Math.PI})`}>
          {[-1, 1].map((k) => <rect key={k} x={(k * g.width) / 2 - 0.6} y={-0.6} width={1.2} height={1.2} fill="#9c5a41" />)}
          <text y={2.2} fontSize={1.3} textAnchor="middle" fill={INK.ink} fontWeight={600}>ENTRANCE</text>
        </g>
      ))}
      {s.utilities.map((u) => (
        <g key={u.kind}>
          <path d={pathOf(u.rings)} fill={UTILITY_FILL[u.kind]} stroke={INK.ink} strokeWidth={px} />
          <text x={u.x} y={-u.y} fontSize={Math.min(1.3, u.w / 3)} fontWeight={600} textAnchor="middle" dominantBaseline="central" fill="#23241f">{UTILITY_CODE[u.kind]}</text>
        </g>
      ))}
      {s.poles.map(([x, y, a], i) => (
        <g key={i}>
          <line x1={x} y1={-y} x2={x + Math.cos(a) * 1.3} y2={-(y + Math.sin(a) * 1.3)} stroke="#1d1f22" strokeWidth={px * 1.5} />
          <circle cx={x} cy={-y} r={0.45} fill="#ffd34d" stroke="#1d1f22" strokeWidth={px} />
        </g>
      ))}
    </g>
  );
}

const stroke = (colour: string, dash?: string) => <line x1="0" x2="16" y1="5" y2="5" stroke={colour} strokeWidth="2" strokeDasharray={dash} />;
const LEGEND: [string, React.ReactNode][] = [
  ["Street light", <circle cx="8" cy="5" r="3.5" fill="#ffd34d" stroke="#1d1f22" />],
  ["Drain", stroke("#2f3a44")],
  ["Water line", stroke("#3aa0e0", "5 3")],
  ["Sewer, manhole", stroke("#c2703a", "2 2")],
  ["Recharge pit", <rect x="5" y="2" width="6" height="6" fill="#3aa0e0" />],
  ["Compound wall", stroke("#7a4a36")],
];

/** A tree as drafted: soft shadow, uneven canopy outline, trunk dot. */
function Canopy({ tree: { x, y, r, seed }, px }: { tree: Tree; px: number }) {
  const n = 11;
  const at = (i: number, k: number) => {
    const a = (i / n) * Math.PI * 2 + seed * 6;
    return `${x + Math.cos(a) * r * k} ${-y + Math.sin(a) * r * k}`;
  };
  let d = `M${at(0, 1)}`;
  for (let i = 0; i < n; i++) d += `Q${at(i + 0.5, 1.2)} ${at(i + 1, 1)}`;
  return (
    <g>
      <circle cx={x + r * 0.35} cy={-y + r * 0.35} r={r} fill={INK.ink} opacity={0.13} />
      <path d={d} fill={INK.tree} fillOpacity={0.72} stroke={INK.treeLine} strokeWidth={px * 0.8} />
      <circle cx={x} cy={-y} r={r * 0.1} fill={INK.treeLine} />
    </g>
  );
}

function Label({ ring, title, back }: { ring: Pt[]; title: string; back?: string }) {
  const [x, y] = centre(ring);
  // On a narrow strip the name turns to run along it, and shrinks if it still does not fit.
  const across = Math.max(...ring.map((p) => p[0])) - Math.min(...ring.map((p) => p[0]));
  const up = Math.max(...ring.map((p) => p[1])) - Math.min(...ring.map((p) => p[1]));
  const need = title.length * 1.44 + 0.6;
  const turned = across < need && up > across;
  const scale = Math.min(1, (turned ? up : across) / need);
  return (
    <g pointerEvents="none" transform={`translate(${x} ${-y}) rotate(${turned ? -90 : 0}) scale(${scale}) translate(${-x} ${y})`}>
      {back && <rect x={x - title.length * 0.72} y={-y - 1.3} width={title.length * 1.44} height={2.6} fill={back} />}
      <text x={x} y={-y} fontSize={1.6} letterSpacing={0.3} fontWeight={600} textAnchor="middle" dominantBaseline="central" fill={INK.ink}>{title}</text>
    </g>
  );
}

/** A dimension line outside one side of the land, with witness lines and end ticks. */
function Dimension({ a, b, px, road }: { a: Pt; b: Pt; px: number; road: boolean }) {
  const length = Math.hypot(b[0] - a[0], b[1] - a[1]);
  let angle = (Math.atan2(-(b[1] - a[1]), b[0] - a[0]) * 180) / Math.PI;
  if (angle > 90) angle -= 180;
  if (angle < -90) angle += 180;
  // Boundary runs anticlockwise, so the outward side is to the right of travel.
  const ox = (b[1] - a[1]) / length, oy = -(b[0] - a[0]) / length;
  const at = (p: Pt, k: number): Pt => [p[0] + ox * px * k, -(p[1] + oy * px * k)];
  const [s, e] = [at(a, 20), at(b, 20)];
  const [tx, ty] = at([(a[0] + b[0]) / 2, (a[1] + b[1]) / 2], 30);
  const thin = { stroke: INK.ink, strokeWidth: px * 0.7 };
  return (
    <g>
      {[a, b].map((p, i) => <line key={i} x1={at(p, 5)[0]} y1={at(p, 5)[1]} x2={at(p, 25)[0]} y2={at(p, 25)[1]} {...thin} />)}
      <line x1={s[0]} y1={s[1]} x2={e[0]} y2={e[1]} {...thin} />
      {[s, e].map(([x, y], i) => <line key={i} x1={x - px * 4} y1={y + px * 4} x2={x + px * 4} y2={y - px * 4} stroke={INK.ink} strokeWidth={px * 1.6} />)}
      <text transform={`translate(${tx} ${ty}) rotate(${angle})`} fontSize={px * 11} textAnchor="middle" dominantBaseline="central" fill={road ? INK.boundary : INK.ink} fontWeight={road ? 600 : 400}>
        {road ? "PUBLIC ROAD · " : ""}{fmt(length, 2)} m
      </text>
    </g>
  );
}

/** A centre line and width note for each straight road, along its longer direction. */
function roadLabels(roads: Rings[]) {
  return roads.flatMap((rings) => {
    const pts = rings[0];
    let best = { len: 0, angle: 0 };
    for (let i = 1; i < pts.length; i++) {
      const len = Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]);
      if (len > best.len) best = { len, angle: Math.atan2(pts[i][1] - pts[i - 1][1], pts[i][0] - pts[i - 1][0]) };
    }
    if (rings.length > 1 || pts.length > 7 || best.len < 20) return [];
    const [x, y] = centre(pts);
    let angle = (-best.angle * 180) / Math.PI;
    if (angle >= 90) angle -= 180;
    if (angle < -90) angle += 180;
    return [{ x, y: -y, angle, length: best.len }];
  });
}

import { useEffect, useMemo, useRef, useState } from "react";
import { INK, fmt, pathOf } from "./draw";
import type { Option, Pt, Site } from "./types";

interface Props { site: Site; option: Option | null; edge: number; onEdge: (i: number) => void; onPick: (no: number) => void }

function bounds(points: Pt[]) {
  const xs = points.map((p) => p[0]), ys = points.map((p) => -p[1]);
  const x = Math.min(...xs), y = Math.min(...ys);
  return { x, y, w: Math.max(...xs) - x, h: Math.max(...ys) - y };
}

export default function PlanView({ site, option, edge, onEdge, onPick }: Props) {
  const box = useMemo(() => bounds(site.boundary), [site]);
  const fitted = useMemo(() => {
    const pad = Math.max(box.w, box.h) * 0.11;
    return { x: box.x - pad, y: box.y - pad, w: box.w + pad * 2, h: box.h + pad * 2 };
  }, [box]);
  const [view, setView] = useState(fitted);
  const [hover, setHover] = useState<number | null>(null);
  const [px, setPx] = useState(1);
  const svg = useRef<SVGSVGElement>(null);
  const drag = useRef<{ x: number; y: number } | null>(null);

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

  return (
    <div className="stage">
      <svg ref={svg} viewBox={`${view.x} ${view.y} ${view.w} ${view.h}`}
        onPointerDown={(e) => { drag.current = { x: e.clientX, y: e.clientY }; }}
        onPointerMove={move} onPointerUp={() => (drag.current = null)} onPointerLeave={() => (drag.current = null)}>
        <path d={pathOf([site.boundary])} fill={INK.land} />
        {option?.park.map((r, i) => <path key={i} d={pathOf(r)} fill={INK.park} stroke={INK.parkLine} strokeWidth={px} fillRule="evenodd" />)}
        {option?.amenity.map((r, i) => <path key={i} d={pathOf(r)} fill={INK.amenity} stroke={INK.amenityLine} strokeWidth={px} fillRule="evenodd" />)}
        {option?.roads.map((r, i) => <path key={i} d={pathOf(r)} fill={INK.road} fillRule="evenodd" />)}
        {option && roadLabels(option).map((l, i) => (
          <g key={i} transform={`translate(${l.x} ${l.y}) rotate(${l.angle})`}>
            <line x1={-l.length / 2 + 1} x2={l.length / 2 - 1} stroke="#fff" strokeWidth={px} strokeDasharray="2.5 2" opacity={0.55} />
            <rect x={-5.5} y={-1.4} width={11} height={2.8} fill={INK.road} />
            <text fontSize={1.8} fill="#fff" textAnchor="middle" dominantBaseline="central">{fmt(option.road_width)} m road</text>
          </g>
        ))}
        {option?.plots.map((p) => {
          const pts = p.rings[0].slice(0, -1);
          const cx = pts.reduce((s, q) => s + q[0], 0) / pts.length, cy = pts.reduce((s, q) => s + q[1], 0) / pts.length;
          return (
            <g key={p.no} onClick={() => onPick(p.no)} onPointerEnter={() => setHover(p.no)} onPointerLeave={() => setHover(null)}>
              <path d={pathOf(p.rings)} fill={hover === p.no ? "#e3c766" : INK.plot} stroke={INK.plotLine} strokeWidth={px * 0.9} />
              {px < 0.45 && <text x={cx} y={-cy} fontSize={2.6} textAnchor="middle" dominantBaseline="central" fill="#4a3f19">{p.no}</text>}
            </g>
          );
        })}
        {option?.edited.map((p) => (
          <path key={p.no} d={pathOf(p.rings)} fill="transparent" stroke={INK.plotLine} strokeWidth={px} strokeDasharray={`${px * 5} ${px * 4}`} onClick={() => onPick(p.no)} />
        ))}
        <path d={pathOf([site.boundary])} fill="none" stroke={INK.boundary} strokeWidth={px * 1.8} />
        {site.edges.map((e, i) => (
          <g key={i} className={i === edge ? "edge on" : "edge"} onClick={() => onEdge(i)}>
            <line x1={e[0][0]} y1={-e[0][1]} x2={e[1][0]} y2={-e[1][1]} strokeWidth={px * 12} className="hit" />
            <line x1={e[0][0]} y1={-e[0][1]} x2={e[1][0]} y2={-e[1][1]} strokeWidth={px * 5} className="mark" />
            <EdgeLabel a={e[0]} b={e[1]} px={px} road={i === edge} />
          </g>
        ))}
      </svg>
      <div className="north" aria-label="North is up"><svg viewBox="-12 -16 24 32"><path d="M0-12 6 8 0 4-6 8Z" /><text y="15">N</text></svg></div>
      <div className="scale"><i style={{ width: scale / px }} />{scale} m</div>
      {plot && <div className="readout"><b>Plot {plot.no}</b>{fmt(plot.sqft)} sq ft · {fmt(plot.sqft / 10.7639, 1)} m²</div>}
    </div>
  );
}

function EdgeLabel({ a, b, px, road }: { a: Pt; b: Pt; px: number; road: boolean }) {
  const length = Math.hypot(b[0] - a[0], b[1] - a[1]);
  let angle = (Math.atan2(-(b[1] - a[1]), b[0] - a[0]) * 180) / Math.PI;
  if (angle > 90) angle -= 180;
  if (angle < -90) angle += 180;
  // Boundary runs anticlockwise, so the outward side is to the right of travel.
  const out = [(b[1] - a[1]) / length, -(b[0] - a[0]) / length];
  const x = (a[0] + b[0]) / 2 + out[0] * px * 16, y = (a[1] + b[1]) / 2 + out[1] * px * 16;
  return (
    <text transform={`translate(${x} ${-y}) rotate(${angle})`} fontSize={px * 11.5} textAnchor="middle" dominantBaseline="central">
      {road ? "Public road · " : ""}{fmt(length, 1)} m
    </text>
  );
}

/** One label per straight road, along its longer direction. */
function roadLabels(option: Option) {
  return option.roads.flatMap((rings) => {
    const pts = rings[0];
    let best = { len: 0, angle: 0 };
    for (let i = 1; i < pts.length; i++) {
      const len = Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]);
      if (len > best.len) best = { len, angle: Math.atan2(pts[i][1] - pts[i - 1][1], pts[i][0] - pts[i - 1][0]) };
    }
    if (rings.length > 1 || pts.length > 7 || best.len < 20) return [];
    const open = pts.slice(0, -1);
    let angle = (-best.angle * 180) / Math.PI;
    if (angle >= 90) angle -= 180;
    if (angle < -90) angle += 180;
    return [{
      x: open.reduce((s, p) => s + p[0], 0) / open.length,
      y: -open.reduce((s, p) => s + p[1], 0) / open.length,
      angle, length: best.len,
    }];
  });
}

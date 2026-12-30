import { useState } from "react";
import { fmt } from "./draw";
import type { Pt, Site } from "./types";

/** Asked once for each piece of land: levels, drains and costs all depend on which side the road is. */
export default function RoadPicker({ site, guess, name, onPick }: { site: Site; guess: number; name: (e: number[][]) => string; onPick: (i: number) => void }) {
  const [over, setOver] = useState<number | null>(null);
  const [chosen, setChosen] = useState(guess);
  const xs = site.boundary.map((p) => p[0]), ys = site.boundary.map((p) => p[1]);
  const pad = Math.max(Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys)) * 0.3;
  const x0 = Math.min(...xs) - pad, x1 = Math.max(...xs) + pad, y0 = Math.min(...ys) - pad, y1 = Math.max(...ys) + pad;
  const photo = site.around?.photo ?? site.photo;
  const at = (p: Pt) => `${p[0]},${-p[1]}`;
  const length = (e: Pt[]) => Math.hypot(e[1][0] - e[0][0], e[1][1] - e[0][1]);

  return (
    <div className="pick" role="dialog" aria-label="Choose the road side">
      <div>
        <h2>Which side is the public road?</h2>
        <p>Click that side of your land. Levels, drains and costs are all worked out from it.</p>
        <svg viewBox={`${x0} ${-y1} ${x1 - x0} ${y1 - y0}`}>
          {photo && <image href={photo.url} x={photo.x0} y={-photo.y1} width={photo.x1 - photo.x0} height={photo.y1 - photo.y0} preserveAspectRatio="none" />}
          <polygon points={site.boundary.map(at).join(" ")} />
          {site.edges.map((e, i) => (
            <g key={i} className={i === chosen ? "on" : i === over ? "over" : ""} onClick={() => setChosen(i)} onPointerEnter={() => setOver(i)} onPointerLeave={() => setOver(null)}>
              <line className="hit" x1={e[0][0]} y1={-e[0][1]} x2={e[1][0]} y2={-e[1][1]} />
              <line x1={e[0][0]} y1={-e[0][1]} x2={e[1][0]} y2={-e[1][1]} />
            </g>
          ))}
        </svg>
        <div className="pickbar">
          <span><b>{name(site.edges[chosen])} side</b>, {fmt(length(site.edges[chosen]), 1)} m{chosen === guess && " (the app's guess)"}</span>
          <button className="bar-button solid" onClick={() => onPick(chosen)}>Use this side</button>
        </div>
      </div>
    </div>
  );
}

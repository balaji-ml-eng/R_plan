import { Fragment } from "react";
import type { Rates } from "./App";
import { fmt } from "./draw";
import type { Earthwork, Levelling, Ramps, Settings } from "./types";

/** Money for one way of levelling, from the rates typed under Cost. */
export function earthCost(c: Levelling, rates: Rates) {
  const n = (k: keyof Rates) => Number(rates[k]) || 0;
  return c.cut_m3 * n("cut") + c.fill_m3 * n("fill") + c.buy_m3 * n("buy") + c.spare_m3 * n("cart") + c.topsoil_m3 * n("topsoil") + c.wall_area_sqm * n("wall") + c.drain_length_m * n("drain");
}

const ORDER = { act: 0, unknown: 1, ok: 2 };

interface Props {
  siteId: string; option: number; ramps: Ramps | null; earth: Earthwork; settings: Settings; rates: Rates;
  set: <K extends keyof Settings>(key: K, value: Settings[K]) => void;
  colours: boolean; onColours: (v: boolean) => void;
}

/** The levelling tab: the three choices, what the chosen one needs, and the levels it is fixed from. */
export default function Levels({ siteId, option, ramps, earth, settings, rates, set, colours, onColours }: Props) {
  // Money is compared only when every rate that differs between the choices is known.
  const priced = ((earth.around ? ["cut", "fill", "buy", "wall", "drain"] as const : ["cut", "fill", "buy", "wall"] as const)).every((k) => Number(rates[k]) > 0);
  const weight = (c: Levelling) => (priced ? earthCost(c, rates) : c.cut_m3 + c.fill_m3 + c.buy_m3 * 3 + c.spare_m3 * 2 + c.wall_area_sqm * 3 + c.drain_length_m * 3);
  const best = earth.choices.filter((c) => c.safe).sort((a, b) => weight(a) - weight(b))[0];

  // One row for each compass side, weighting parts of the same side by their length.
  const sides = Object.values((earth.around?.sides ?? []).reduce<Record<string, { side: string; length: number; step: number; road: boolean }>>((all, r) => {
    const s = (all[r.side] ??= { side: r.side, length: 0, step: 0, road: false });
    s.step = (s.step * s.length + (r.ours_m - r.outside_m) * r.length_m) / (s.length + r.length_m || 1);
    s.length += r.length_m;
    s.road ||= r.road;
    return all;
  }, {}));

  const field = (label: string, key: "road_level" | "flood_level", placeholder: string) => (
    <label className="num">
      <span>{label}</span>
      <input type="number" step={0.05} value={settings[key] ?? ""} placeholder={placeholder}
        onChange={(e) => set(key, e.target.value === "" ? null : Number(e.target.value))} />
      <i>m</i>
    </label>
  );
  const rule = (label: string, unit: string, key: "above_road" | "slope_pct" | "rain_mm" | "max_depth" | "bulking" | "topsoil_m", min: number, max: number, step: number) => (
    <label className="num">
      <span>{label}</span>
      <input type="number" value={settings[key]} min={min} max={max} step={step}
        onChange={(e) => e.target.value !== "" && set(key, Math.min(max, Number(e.target.value)))} />
      <i>{unit}</i>
    </label>
  );

  return (
    <>
      <h2>How to level</h2>
      <div className="choices">{earth.choices.map((c) => (
        <button key={c.id} className={c.id === earth.choice ? "on" : ""} onClick={() => set("level_choice", c.id)} title={c.about}>
          <b>{c.label}<i className={c.safe ? "" : "bad"}>{c.safe ? "✓ drains" : "✕ floods"}</i></b>
          <span>{c.buy_m3 > 0 ? `${fmt(c.buy_m3)} m³ soil to buy` : c.spare_m3 > 0 ? `${fmt(c.spare_m3)} m³ spare soil` : "No soil bought or carted"}</span>
          <small>Cut {fmt(c.cut_m3)} · Fill {fmt(c.fill_m3)} · Wall {fmt(c.wall_length_m)} m</small>
          {c.water && <small>{c.drain_length_m > 0 ? `Outside rain ${fmt(c.water.flow_lps)} l/s · drain ${fmt(c.drain_length_m)} m` : "No outside rain runs in"}</small>}
          {priced && <small>Levelling cost ₹ {fmt(earthCost(c, rates))}</small>}
          {best?.id === c.id && <em>{priced ? "Cheapest safe choice" : "Least work, safe"}</em>}
        </button>
      ))}</div>
      <p className="hint">{earth.about}{!priced && " Type cutting, filling, bought soil and wall rates under Cost to compare money."}</p>
      {earth.problems.map((p) => <p className="note" key={p}>{p}</p>)}

      <h2>Engineer's site check</h2>
      <p className="hint">{earth.checks.filter((c) => c.status === "act").length} need action · {earth.checks.filter((c) => c.status === "unknown").length} need more information</p>
      <div className="sitecheck">{[...earth.checks].sort((a, b) => ORDER[a.status] - ORDER[b.status]).map((c) => (
        <details key={c.title} className={c.status}>
          <summary><i>{c.status === "ok" ? "✓" : c.status === "act" ? "!" : "?"}</i>{c.title}</summary>
          <p>{c.text}</p>
        </details>
      ))}</div>

      <h2>Land around you</h2>
      {earth.around && earth.water ? <>
        {earth.water.drain_length_m > 0
          ? <p className="note">Rain from {fmt(earth.water.area_sqm)} m² of neighbouring land runs in from the {earth.water.sides.join(", ")}. Build a drain {fmt(earth.water.drain_width_m, 2)} × {fmt(earth.water.drain_width_m, 2)} m, {fmt(earth.water.drain_length_m)} m long, along those sides.</p>
          : <p className="hint">The finished land is high enough: rain from outside does not run in.</p>}
        <dl>{sides.map((s) => (
          <Fragment key={s.side}>
            <dt>{s.side[0].toUpperCase() + s.side.slice(1)}{s.road ? " (road)" : ""}</dt>
            <dd>{fmt(Math.abs(s.step), 1)} m {s.step >= 0 ? "above" : "below"} outside</dd>
          </Fragment>
        ))}</dl>
        {earth.water.reaches_edge && <p className="note">Some water starts beyond the edge of the terrain file, so more may arrive. Ask for a wider DTM.</p>}
      </> : <p className="note">The terrain file stops at the boundary, so rain and levels from neighbouring land are not checked. Ask the surveyor for a DTM reaching 100 m or more beyond it.</p>}

      <h2>Quantities</h2>
      <dl>
        <dt>Topsoil to remove first</dt><dd>{fmt(earth.topsoil_m3)} m³</dd>
        <dt>Soil to cut</dt><dd>{fmt(earth.cut_m3)} m³</dd>
        <dt>Soil to fill, compacted</dt><dd>{fmt(earth.fill_m3)} m³</dd>
        <dt>{earth.spare_m3 > 0 ? "Spare soil" : "Soil to buy"}</dt><dd>{fmt(earth.spare_m3 > 0 ? earth.spare_m3 : earth.buy_m3)} m³</dd>
        <dt>Finished level{earth.steps > 1 ? "s" : ""}</dt><dd>{earth.levels_m.map((l) => fmt(l, 2)).join(", ")} m</dd>
        <dt>Deepest change</dt><dd>{fmt(earth.max_depth_m, 2)} m</dd>
        <dt>Retaining wall</dt><dd>{fmt(earth.wall_length_m)} of {fmt(earth.boundary_m)} m</dd>
      </dl>
      <label className="check"><input type="checkbox" checked={colours} onChange={(e) => onColours(e.target.checked)} />Show cut and fill on the land</label>
      {colours && <div className="ramp"><i /><span>Fill {fmt(earth.max_depth_m, 2)} m</span><span>Cut {fmt(earth.max_depth_m, 2)} m</span></div>}
      <div className="two">
        <a className="button" href={`/api/levels/${siteId}.csv?spacing=5&option=${option}`}>Sheet, 5 m</a>
        <a className="button" href={`/api/levels/${siteId}.csv?spacing=10&option=${option}`}>Sheet, 10 m</a>
      </div>

      <h2>Road ramps</h2>
      {ramps && ramps.list.length > 0 ? <>
        <dl>{ramps.list.map((r, i) => (
          <Fragment key={i}>
            <dt>{r.entrance ? "At the entrance" : `Ramp ${i + 1}`}</dt>
            <dd>{fmt(r.length_m, 1)} m long, {fmt(r.rise_m, 2)} m rise</dd>
          </Fragment>
        ))}</dl>
        <p className="hint">Slope 1 in {ramps.grade}. Adds {fmt(ramps.fill_m3)} m³ fill and {fmt(ramps.cut_m3)} m³ cut to the figures above. Plots beside a ramp need a low edge wall.</p>
      </> : <p className="hint">The roads meet the public road and each other at one level, so no ramp is needed.</p>}

      <h2>Levels to fix from</h2>
      {field("Road level", "road_level", earth.road_level_entered ? "" : fmt(earth.road_level_m, 2).replace(/,/g, ""))}
      {field("Highest flood level", "flood_level", "none")}
      {rule("Land above road", "m", "above_road", 0, 1.5, 0.05)}
      {!earth.road_level_entered && <p className="note">Road level {fmt(earth.road_level_m, 2)} m is read from the DTM along the road side. Check the road side, and enter a surveyed level.</p>}

      <h2>Rain water</h2>
      <dl>
        <dt>Peak flow leaving the land</dt><dd>{fmt(earth.drain.flow_lps)} l/s</dd>
        <dt>Outlet drain</dt><dd>{fmt(earth.drain.width_m, 2)} × {fmt(earth.drain.width_m, 2)} m</dd>
        <dt>Water leaves at</dt><dd>{fmt(earth.outlet_m, 2)} m</dd>
      </dl>
      {rule("Ground slope", "%", "slope_pct", 0, 3, 0.1)}
      {rule("Heaviest rain", "mm/h", "rain_mm", 10, 200, 5)}

      <h2>Site rules</h2>
      {rule("Topsoil depth", "m", "topsoil_m", 0, 0.5, 0.05)}
      {rule("Deepest cut or fill", "m", "max_depth", 0.5, 6, 0.5)}
      {rule("Soil shrinking factor", "×", "bulking", 1, 1.5, 0.05)}
      {earth.steps > 1 && <p className="note">The land is split into {earth.steps} steps. Roads crossing a step are ramped.</p>}
      <p className="hint">For planning and budget. An engineer must confirm levels, drain size and walls on site.</p>
    </>
  );
}

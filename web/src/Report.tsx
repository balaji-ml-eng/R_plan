/** The client report: one printable document, saved as PDF from the browser's print window. */
import { useEffect } from "react";
import { createPortal } from "react-dom";
import type { Rates } from "./App";
import { centre, plotFeet } from "./design";
import { fmt, pathOf } from "./draw";
import { earthCost } from "./Levels";
import { priceOf } from "./sales";
import type { Earthwork, Option, Sales, Site } from "./types";

interface Props { site: Site; option: Option; earth: Earthwork | null; rates: Rates; sales: Sales; name: string; roadSide: string; onClose: () => void }

const STATUS = { ok: "Passed", act: "Needs action", unknown: "Information needed" };
const UTILITY: Record<string, string> = { club: "CLUB", cabin: "SEC", transformer: "TC", tank: "OHT", stp: "STP", play: "PLAY", sump: "SUMP" };
const rupees = (v: number) => `₹ ${fmt(v)}`;

export default function Report({ site, option, earth, rates, sales, name, roadSide, onClose }: Props) {
  // The print window suggests the page title as the file name.
  useEffect(() => {
    const before = document.title;
    document.title = `${name} - layout report`;
    document.body.classList.add("reporting");
    return () => { document.title = before; document.body.classList.remove("reporting"); };
  }, [name]);

  const n = (k: keyof Rates) => Number(rates[k]) || 0;
  const plots = [...option.plots].sort((a, b) => a.no - b.no);
  const sale = n("sale"), corner = n("corner");
  const income = plots.reduce((sum, p) => sum + priceOf(p, sales, sale, corner), 0);
  const roads = option.road_sqm * n("road"), levelling = earth ? earthCost(earth, rates) : 0;
  const costs = n("land") + roads + levelling;
  const marked = Object.values(sales);
  const sewer = option.services.underground;
  const todo = earth?.checks.filter((c) => c.status !== "ok").length ?? 0;

  return createPortal(
    <div className="report">
      <div className="bar">
        <button className="button" onClick={onClose}>Close</button>
        <span>In the print window choose “Save as PDF”.</span>
        <button className="button primary" onClick={() => window.print()}>Print / Save as PDF</button>
      </div>

      <article>
        <header>
          <small>Proposed layout report</small>
          <h1>{name}</h1>
          <p>{fmt(site.area_sqm)} m² · {fmt(site.acres, 2)} acres · public road on the {roadSide.toLowerCase()} side · {new Date().toLocaleDateString("en-IN", { day: "numeric", month: "long", year: "numeric" })}</p>
        </header>

        <dl className="figures">
          <div><dt>House plots</dt><dd>{option.count}</dd></div>
          <div><dt>Sq ft to sell</dt><dd>{fmt(option.saleable_sqm * 10.7639)}</dd></div>
          <div><dt>Plots / roads / park</dt><dd>{[0, 1, 2].map((i) => `${fmt(option.areas[i].pct, 0)}%`).join(" / ")}</dd></div>
          {sale > 0 ? <div><dt>Value of all plots</dt><dd>{rupees(income)}</dd></div> : <div><dt>Road width</dt><dd>{fmt(option.road_width, 1)} m</dd></div>}
        </dl>

        <h2>Layout drawing</h2>
        <Drawing site={site} option={option} />

        <section>
          <h2>Land use</h2>
          <table>
            <thead><tr><th>Use</th><th>m²</th><th>%</th></tr></thead>
            <tbody>{option.areas.map((a) => <tr key={a.use}><td>{a.use}</td><td>{fmt(a.sqm)}</td><td>{fmt(a.pct, 1)}</td></tr>)}</tbody>
          </table>
          <p className="list">{option.checks.map((c) => `${c.ok ? "✓" : "✕"} ${c.name}`).join("   ")}</p>
        </section>

        <h2>Plot schedule</h2>
        <table>
          <thead><tr><th>Plot</th><th>Size, ft</th><th>Sq ft</th><th>Faces</th><th>Corner</th><th>Status</th>{sale > 0 && <th>Price</th>}</tr></thead>
          <tbody>{plots.map((p) => {
            const [w, d] = plotFeet(p);
            const status = sales[p.no]?.status;
            return (
              <tr key={p.no}>
                <td>{p.no}</td><td>{w} × {d}{p.odd ? " + extra" : ""}</td><td>{fmt(p.sqft)}</td><td>{p.faces ?? "—"}</td><td>{p.corner ? "Yes" : ""}</td>
                <td>{status === "sold" ? "Sold" : status === "booked" ? "Booked" : "Available"}</td>{sale > 0 && <td>{rupees(priceOf(p, sales, sale, corner))}</td>}
              </tr>
            );
          })}</tbody>
        </table>
        {marked.length > 0 && <p>{marked.filter((s) => s.status === "sold").length} sold, {marked.filter((s) => s.status === "booked").length} booked, {plots.length - marked.length} available.</p>}

        {earth && <>
          <section>
            <h2>Levelling the land</h2>
            <p>Chosen way: <b>{earth.label}</b>. {earth.about}</p>
            <table>
              <thead><tr><th>Way of levelling</th><th>Cut, m³</th><th>Fill, m³</th><th>Soil to buy, m³</th><th>Wall, m</th><th>Rain drains away</th></tr></thead>
              <tbody>{earth.choices.map((c) => (
                <tr key={c.id} className={c.id === earth.choice ? "chosen" : ""}>
                  <td>{c.label}</td><td>{fmt(c.cut_m3)}</td><td>{fmt(c.fill_m3)}</td><td>{fmt(c.buy_m3)}</td><td>{fmt(c.wall_length_m)}</td><td>{c.safe ? "Yes" : "No"}</td>
                </tr>
              ))}</tbody>
            </table>
            <table className="pairs">
              <tbody>
                <tr><td>Road level{earth.road_level_entered ? " (given)" : " (read from the survey)"}</td><td>{fmt(earth.road_level_m, 2)} m</td></tr>
                <tr><td>Finished level{earth.steps > 1 ? "s" : ""}</td><td>{earth.levels_m.map((l) => fmt(l, 2)).join(", ")} m</td></tr>
                <tr><td>Topsoil to remove first</td><td>{fmt(earth.topsoil_m3)} m³</td></tr>
                <tr><td>Deepest cut or fill</td><td>{fmt(earth.max_depth_m, 2)} m</td></tr>
                <tr><td>Rain water leaving the land</td><td>{fmt(earth.drain.flow_lps)} l/s, drain {fmt(earth.drain.width_m, 2)} × {fmt(earth.drain.width_m, 2)} m</td></tr>
                {option.ramps && option.ramps.list.length > 0 && <tr><td>Road ramps at 1 in {option.ramps.grade}</td><td>{option.ramps.list.map((r) => `${fmt(r.length_m, 1)} m`).join(", ")}; adds {fmt(option.ramps.fill_m3)} m³ fill, {fmt(option.ramps.cut_m3)} m³ cut</td></tr>}
                {earth.water && earth.water.drain_length_m > 0 && <tr><td>Drain against neighbouring rain</td><td>{fmt(earth.water.drain_length_m)} m on the {earth.water.sides.join(", ")}</td></tr>}
              </tbody>
            </table>
            {earth.problems.map((p) => <p className="warn" key={p}>{p}</p>)}
          </section>

          <section>
            <h2>Site check</h2>
            <p>{todo === 0 ? "Every check passed." : `${todo} points need action or more information.`}</p>
            <table className="words">
              <thead><tr><th>Check</th><th>Result</th><th>What it means</th></tr></thead>
              <tbody>{earth.checks.map((c) => <tr key={c.title} className={c.status}><td>{c.title}</td><td>{STATUS[c.status]}</td><td>{c.text}</td></tr>)}</tbody>
            </table>
          </section>
        </>}

        <section>
          <h2>Site services</h2>
          <table className="pairs">
            <tbody>{option.services.schedule.map((r) => <tr key={r.item}><td>{r.item}</td><td>{r.qty ? `${fmt(r.qty)} ${r.unit}` : "—"}</td></tr>)}</tbody>
          </table>
          {sewer && <p>The sewer falls 1 in 150 to the {sewer.to}, with {sewer.manholes.length} manholes, the deepest {fmt(sewer.max_depth, 2)} m.
            {sewer.across_plots > 0.5 ? ` ${fmt(sewer.across_plots, 1)} m passes under plot land and needs an easement.` : ""}</p>}
          {option.services.missing.length > 0 && <p className="warn">No free space for: {option.services.missing.join(", ")}.</p>}
        </section>

        {option.vastu && <section>
          <h2>Vastu: {option.vastu.score} out of 100</h2>
          <table className="words">
            <tbody>{option.vastu.items.map((c) => <tr key={c.title} className={c.ok ? "ok" : "act"}><td>{c.title}</td><td>{c.ok ? "Passed" : "Not met"}</td><td>{c.text}</td></tr>)}</tbody>
          </table>
        </section>}

        {(sale > 0 || costs > 0) && <section>
          <h2>Money estimate</h2>
          <table className="pairs">
            <tbody>
              {sale > 0 && <tr><td>Value of all plots at {rupees(sale)} a sq ft{corner ? `, corner plots ${corner}% more` : ""}</td><td>{rupees(income)}</td></tr>}
              {n("land") > 0 && <tr><td>Land</td><td>{rupees(n("land"))}</td></tr>}
              {roads > 0 && <tr><td>Road works</td><td>{rupees(roads)}</td></tr>}
              {levelling > 0 && <tr><td>Levelling, walls and drains</td><td>{rupees(levelling)}</td></tr>}
              {sale > 0 && costs > 0 && <tr className="chosen"><td>Value less the costs entered</td><td>{rupees(income - costs)}</td></tr>}
            </tbody>
          </table>
          <p>Only the costs listed are counted. Buildings, pipes, power, approvals, tax and finance are not.</p>
        </section>}

        <div className="basis">
          <p><b>Survey files used:</b> {site.sources.join(", ")}.</p>
          {site.notes.map((t) => <p key={t}>{t}</p>)}
          <p>This is a planning study, not an approval or a construction drawing. An engineer must confirm the boundary, levels, soil, drains, walls and pipes on site, and the local authority decides road widths, open space and plot rules.</p>
        </div>
      </article>
    </div>,
    document.body,
  );
}

function Drawing({ site, option }: { site: Site; option: Option }) {
  const xs = site.boundary.map((p) => p[0]), ys = site.boundary.map((p) => -p[1]);
  const pad = 4;
  const x = Math.min(...xs) - pad, y = Math.min(...ys) - pad, w = Math.max(...xs) - x + pad, h = Math.max(...ys) - y + pad;
  const unit = Math.max(w, h) / 100;
  const bar = [5, 10, 20, 50, 100, 200].find((s) => s >= w / 6) ?? 500;
  return (
    <svg className="drawing" viewBox={`${x} ${y} ${w} ${h + unit * 6}`} role="img" aria-label="Layout drawing, north up">
      {option.roads.map((r, i) => <path key={i} d={pathOf(r)} fill="#b9bcc0" fillRule="evenodd" />)}
      {option.park.map((r, i) => <path key={i} d={pathOf(r)} fill="#c9dcae" fillRule="evenodd" />)}
      {option.amenity.map((r, i) => <path key={i} d={pathOf(r)} fill="#e4d2ba" fillRule="evenodd" />)}
      {option.plots.map((p) => {
        const [px, py] = centre(p.rings[0]);
        return (
          <g key={p.no}>
            <path d={pathOf(p.rings)} fill="#fff" stroke="#22241f" strokeWidth={unit * 0.18} />
            <text x={px} y={-py} fontSize={unit * 2} fontWeight={600} textAnchor="middle" dominantBaseline="central">{p.no}</text>
          </g>
        );
      })}
      {option.services.utilities.map((u) => (
        <g key={u.kind}>
          <path d={pathOf(u.rings)} fill="#d9b48f" stroke="#22241f" strokeWidth={unit * 0.12} />
          <text x={u.x} y={-u.y} fontSize={unit * 1.1} textAnchor="middle" dominantBaseline="central">{UTILITY[u.kind]}</text>
        </g>
      ))}
      <path d={pathOf([site.boundary])} fill="none" stroke="#8a3b22" strokeWidth={unit * 0.45} />
      <g transform={`translate(${x + w - unit * 5} ${y + unit * 6})`}>
        <path d={`M0 ${-unit * 4}L${unit * 1.8} ${unit * 2}L0 ${unit}L${-unit * 1.8} ${unit * 2}Z`} fill="#22241f" />
        <text y={unit * 4.6} fontSize={unit * 2.2} textAnchor="middle">N</text>
      </g>
      <g transform={`translate(${x + pad} ${y + h + unit * 2})`}>
        <rect width={bar} height={unit * 0.8} fill="#22241f" />
        <text x={bar + unit} y={unit * 1.1} fontSize={unit * 2}>{bar} m</text>
      </g>
    </svg>
  );
}

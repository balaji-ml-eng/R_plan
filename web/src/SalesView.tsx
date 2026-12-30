import { useState } from "react";
import type { Rates } from "./App";
import { centre, plotFeet } from "./design";
import { fmt, pathOf } from "./draw";
import { COLOURS, csvOf, mismatched, priceOf, type Status } from "./sales";
import type { Option, Plot, Sales, Site } from "./types";

interface Props {
  site: Site; option: Option; stale: boolean; sales: Sales; rates: Rates; name: string; saved: string;
  onName: (name: string) => void; onSave: () => void;
  onRates: (rates: Rates) => void; onSales: (sales: Sales) => void;
}

const NAMES: Record<Status, string> = { available: "Available", booked: "Booked", sold: "Sold" };

/** The sales register: every plot with its buyer and price, and what the land has earned. */
export default function SalesView({ site, option, stale, sales, rates, name, saved, onName, onSave, onRates, onSales }: Props) {
  const [hover, setHover] = useState<number | null>(null);
  const [only, setOnly] = useState<Status | null>(null);
  const rate = Number(rates.sale) || 0, corner = Number(rates.corner) || 0;
  const status = (p: Plot): Status => sales[p.no]?.status ?? "available";
  const plots = [...option.plots].sort((a, b) => a.no - b.no);
  const lost = stale ? [] : mismatched(plots, sales);

  const mark = (p: Plot, next: Status) => {
    const all = { ...sales };
    if (next === "available") delete all[p.no];
    else {
      const [x, y] = centre(p.rings[0]);
      all[p.no] = { buyer: all[p.no]?.buyer ?? "", rate: all[p.no]?.rate ?? null, status: next, x, y };
    }
    onSales(all);
  };
  const edit = (no: number, change: { buyer?: string; rate?: number | null }) => onSales({ ...sales, [no]: { ...sales[no], ...change } });

  const total = (list: Plot[]) => list.reduce((sum, p) => sum + priceOf(p, sales, rate, corner), 0);
  const cards = (["available", "booked", "sold"] as Status[]).map((s) => ({ s, list: plots.filter((p) => status(p) === s) }));

  const download = () => {
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob(["\ufeff" + csvOf(plots, sales, rate, corner)], { type: "text/csv" }));
    link.download = "plot-sales.csv";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  };

  const xs = site.boundary.map((p) => p[0]), ys = site.boundary.map((p) => -p[1]);
  const x = Math.min(...xs) - 3, y = Math.min(...ys) - 3, w = Math.max(...xs) - x + 3, h = Math.max(...ys) - y + 3;

  return (
    <div className="salesview">
      <header>
        <label>Project name<input value={name} maxLength={80} onChange={(e) => onName(e.target.value)} /></label>
        <label>Price, ₹ per sq ft<input type="number" min={0} value={rates.sale ?? ""} onChange={(e) => onRates({ ...rates, sale: e.target.value })} /></label>
        <label>Extra for a corner plot, %<input type="number" min={0} value={rates.corner ?? ""} onChange={(e) => onRates({ ...rates, corner: e.target.value })} /></label>
        <span>{saved}</span>
        <button className="button" onClick={download}>Download list</button>
        <button className="button primary" onClick={onSave} disabled={stale}>Save project</button>
      </header>

      <div className="cards">
        {cards.map(({ s, list }) => (
          <button key={s} className={only === s ? "on" : ""} onClick={() => setOnly(only === s ? null : s)}>
            <small><i style={{ background: COLOURS[s] }} />{NAMES[s]}</small>
            <b>{list.length}</b>
            <span>{rate || total(list) ? `₹ ${fmt(total(list))}` : "Enter a price"}</span>
          </button>
        ))}
        <div>
          <small>All plots</small>
          <b>{plots.length}</b>
          <span>{rate ? `₹ ${fmt(total(plots))}` : "Enter a price"}</span>
        </div>
      </div>

      {stale && <p className="note">The drawing is being updated. Plots can be marked when it is ready.</p>}
      {lost.length > 0 && <p className="note">Plot {lost.join(", ")}: marked on an earlier drawing that does not match this one. Check these with your records.</p>}

      <div className="split">
        <svg viewBox={`${x} ${y} ${w} ${h}`} role="img" aria-label="Plots coloured by status">
          <path d={pathOf([site.boundary])} className="land" />
          {option.roads.map((r, i) => <path key={i} d={pathOf(r)} fill="#8b8f94" fillRule="evenodd" />)}
          {option.park.map((r, i) => <path key={i} d={pathOf(r)} fill="#bcd3a2" fillRule="evenodd" />)}
          {option.amenity.map((r, i) => <path key={i} d={pathOf(r)} fill="#d8c3a8" fillRule="evenodd" />)}
          {plots.map((p) => {
            const [px, py] = centre(p.rings[0]);
            return (
              <g key={p.no} onPointerEnter={() => setHover(p.no)} onPointerLeave={() => setHover(null)}
                onClick={() => document.getElementById(`sale-${p.no}`)?.scrollIntoView({ block: "center" })}>
                <path d={pathOf(p.rings)} fill={COLOURS[status(p)]} className={hover === p.no ? "plot on" : "plot"} />
                <text x={px} y={-py} fontSize={2.4} textAnchor="middle" dominantBaseline="central">{p.no}</text>
              </g>
            );
          })}
        </svg>
        <div className="register">
          <table>
            <thead><tr><th>Plot</th><th>Size</th><th>Sq ft</th><th>Status</th><th>Buyer</th><th>Rate</th><th>Amount, ₹</th></tr></thead>
            <tbody>{plots.filter((p) => !only || status(p) === only).map((p) => {
              const sale = sales[p.no];
              const money = priceOf(p, sales, rate, corner);
              const [pw, pd] = plotFeet(p);
              return (
                <tr key={p.no} id={`sale-${p.no}`} className={hover === p.no ? "on" : ""} onPointerEnter={() => setHover(p.no)} onPointerLeave={() => setHover(null)}>
                  <td><i style={{ background: COLOURS[status(p)] }} />{p.no}{p.corner ? " · corner" : ""}</td>
                  <td>{pw}' × {pd}'{p.odd ? " +" : ""}</td>
                  <td>{fmt(p.sqft)}</td>
                  <td><select aria-label={`Status of plot ${p.no}`} disabled={stale} value={status(p)} onChange={(e) => mark(p, e.target.value as Status)}>
                    {(Object.keys(NAMES) as Status[]).map((s) => <option key={s} value={s}>{NAMES[s]}</option>)}
                  </select></td>
                  <td><input aria-label={`Buyer of plot ${p.no}`} disabled={!sale} maxLength={80} value={sale?.buyer ?? ""} onChange={(e) => edit(p.no, { buyer: e.target.value })} /></td>
                  <td><input type="number" min={0} aria-label={`Rate of plot ${p.no}`} disabled={!sale} value={sale?.rate ?? ""} placeholder={rates.sale ?? ""}
                    onChange={(e) => edit(p.no, { rate: e.target.value === "" ? null : Number(e.target.value) })} /></td>
                  <td>{money ? fmt(money) : "—"}</td>
                </tr>
              );
            })}</tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

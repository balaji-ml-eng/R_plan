/** Money and totals for plots that are available, booked or sold. */
import { centre } from "./design";
import type { Plot, Sales } from "./types";

export type Status = "available" | "booked" | "sold";
export const COLOURS: Record<Status, string> = { available: "#f4f0e4", booked: "#e8ae45", sold: "#3f9562" };

/** Price of a plot: its own rate or the common one, plus the extra asked for a corner. */
export function priceOf(plot: Plot, sales: Sales, rate: number, cornerPct: number): number {
  const own = sales[plot.no]?.rate ?? rate;
  return plot.sqft * own * (plot.corner ? 1 + cornerPct / 100 : 1);
}

/** Plots marked earlier that the current drawing no longer has in the same place. */
export function mismatched(plots: Plot[], sales: Sales): number[] {
  return Object.entries(sales).filter(([no, s]) => {
    const plot = plots.find((p) => p.no === Number(no));
    if (!plot) return true;
    const [x, y] = centre(plot.rings[0]);
    return Math.hypot(x - s.x, y - s.y) > 1.5;
  }).map(([no]) => Number(no));
}

export function csvOf(plots: Plot[], sales: Sales, rate: number, cornerPct: number): string {
  // A leading =, +, - or @ would be run as a formula by a spreadsheet.
  const text = (v: string) => `"${(/^[=+\-@]/.test(v) ? "'" + v : v).replace(/"/g, '""')}"`;
  const rows = plots.map((p) => {
    const s = sales[p.no];
    const money = priceOf(p, sales, rate, cornerPct);
    return [p.no, p.sqft, p.faces ?? "", p.corner ? "Yes" : "", s?.status ?? "available", text(s?.buyer ?? ""),
      s?.rate ?? (rate || ""), money ? Math.round(money) : ""].join(",");
  });
  return ["Plot,Sq ft,Faces,Corner,Status,Buyer,Rate per sq ft,Amount", ...rows].join("\r\n") + "\r\n";
}

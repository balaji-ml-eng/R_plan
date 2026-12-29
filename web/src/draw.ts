import type { Rings } from "./types";

export { INK } from "./themes";

/** SVG path in screen orientation (north up). */
export const pathOf = (rings: Rings) =>
  rings.map((r) => "M" + r.map(([x, y]) => `${x} ${-y}`).join("L") + "Z").join("");

export const fmt = (n: number, digits = 0) =>
  n.toLocaleString("en-IN", { maximumFractionDigits: digits, minimumFractionDigits: digits });

/** Colour sets. INK is the live set used by every drawing; setTheme swaps it. */
const day = {
  plot: "#ffffff", plotLine: "#46525f", road: "#6d747d", roadEdge: "#3d444d", centre: "#ffffff",
  park: "#b5d3a0", parkLine: "#46703a", amenity: "#d3dfee", amenityLine: "#4a6488", land: "#ffffff",
  boundary: "#b23a2b", ground: "#e6e9ed", sky: "#e8ecf1", rim: "#b23a2b", ink: "#101a26",
  house: "#d8957a", footpath: "#dfe2e6", tree: "#6f9a5b", treeLine: "#3c6131",
  base: ["#7f858c", "#9aa0a7", "#bdc2c8"],
};
export type Ink = typeof day;

export const THEMES: { id: string; name: string; swatch: string; ink: Ink }[] = [
  { id: "day", name: "Light", swatch: "#ffffff", ink: day },
  {
    id: "night", name: "Dark", swatch: "#0b0d10", ink: {
      ...day, plot: "#2b333e", plotLine: "#8b98a9", road: "#171c23", roadEdge: "#8b98a9", centre: "#d7dde5",
      park: "#2a4434", parkLine: "#7aa886", amenity: "#2d3f36", amenityLine: "#7aa886", land: "#202731",
      boundary: "#ec8a72", ground: "#232a34", sky: "#0e1014", rim: "#ec8a72", ink: "#e8edf3",
      house: "#96614f", footpath: "#4d4540", tree: "#568259", treeLine: "#a9d1ab",
      base: ["#2f2d2a", "#3f3c37", "#514d46"],
    },
  },
];

export const INK: Ink = { ...day };

export function setTheme(id: string) {
  const theme = THEMES.find((t) => t.id === id) ?? THEMES[0];
  Object.assign(INK, theme.ink);
  document.documentElement.dataset.theme = theme.id;
  return theme.id;
}

/** Colour sets. INK is the live set used by every drawing; setTheme swaps it. */
const day = {
  plot: "#f7f4ec", plotLine: "#56606b", road: "#737a83", roadEdge: "#454c55", centre: "#ffffff",
  park: "#bdd4a4", parkLine: "#5f7d48", amenity: "#d5e4c4", amenityLine: "#5f7d48", land: "#ffffff",
  boundary: "#b4432f", ground: "#e8e6df", sky: "#e9e7e2", rim: "#b4432f", ink: "#1f2a37",
  house: "#dda68c", footpath: "#e6d3c5", tree: "#7fa15c", treeLine: "#486634",
  base: ["#8c8274", "#a89e8e", "#c6bdac"],
};
export type Ink = typeof day;

export const THEMES: { id: string; name: string; swatch: string; ink: Ink }[] = [
  { id: "day", name: "Light", swatch: "#ffffff", ink: day },
  {
    id: "sand", name: "Warm paper", swatch: "#e6d3b3", ink: {
      ...day, plot: "#faf1dd", plotLine: "#6b5a45", road: "#857a6c", roadEdge: "#554b3f", park: "#c6cd9c", amenity: "#dbe0bb",
      land: "#fbf6ea", ground: "#eadfca", sky: "#efe8da", ink: "#33291d", house: "#cf9372", footpath: "#e2c9a8", tree: "#8c9a55",
    },
  },
  {
    id: "night", name: "Dark", swatch: "#161c24", ink: {
      ...day, plot: "#2b333e", plotLine: "#8b98a9", road: "#171c23", roadEdge: "#8b98a9", centre: "#d7dde5",
      park: "#2a4434", parkLine: "#7aa886", amenity: "#2d3f36", amenityLine: "#7aa886", land: "#202731",
      boundary: "#ec8a72", ground: "#232a34", sky: "#131920", rim: "#ec8a72", ink: "#e8edf3",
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

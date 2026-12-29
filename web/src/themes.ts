/** Colour sets. INK is the live set used by every drawing; setTheme swaps it. */
const day = {
  plot: "#f6e8bf", plotLine: "#a88a3c", road: "#59616b", roadEdge: "#f4f2ec", centre: "#ffd766",
  park: "#7fb56a", parkLine: "#4c7d3c", amenity: "#86b6d9", amenityLine: "#3d6d94", land: "#ffffff",
  boundary: "#1b2733", ground: "#cfc3a5", sky: "#dce6ee", grid: "#c3ced9", gridMinor: "#d0dae3",
  rim: "#e8590c", leaves: "#3f8f4e", amenityWall: "#e6f0f6", amenityRoof: "#2f6f8f",
  roofs: ["#c65f3d", "#2f6f7a", "#b4863f"], walls: ["#fbf7ee", "#f3e7d3", "#eef1f2", "#f6ead6"],
};
export type Ink = typeof day;

export const THEMES: { id: string; name: string; swatch: string; ink: Ink }[] = [
  { id: "day", name: "Daylight", swatch: "#0f766e", ink: day },
  {
    id: "sand", name: "Sandstone", swatch: "#b4532a", ink: {
      ...day, plot: "#f3e2c2", plotLine: "#9c7440", road: "#6a6058", park: "#96ad66", parkLine: "#66793d",
      amenity: "#a9c3c4", amenityLine: "#53787a", sky: "#ece3d3", grid: "#d5c8b0", gridMinor: "#ded3bf",
      rim: "#b4532a", leaves: "#718c42", amenityRoof: "#4f7f81", roofs: ["#b4532a", "#8a5a3b", "#c98a3d"],
    },
  },
  {
    id: "night", name: "Night", swatch: "#111821", ink: {
      ...day, plot: "#d9cfa8", plotLine: "#8a7b45", road: "#353c46", park: "#4f9466", parkLine: "#2f6b45",
      amenity: "#5f8fb5", sky: "#10151d", grid: "#2b3440", gridMinor: "#1d242e", rim: "#4fd1a5",
      leaves: "#3a8a58", ground: "#7d735f", roofs: ["#d2724f", "#3c8c94", "#c39a4a"],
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

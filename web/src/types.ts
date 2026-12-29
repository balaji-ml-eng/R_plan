export type Pt = [number, number];
export type Rings = Pt[][];

export interface Terrain {
  low_m: number; high_m: number; clear_sqm: number;
  xs: number[]; ys: number[]; ground: (number | null)[][]; objects: (number | null)[][] | null;
}
export interface Site {
  id: string; name: string; geo: { lon: number; lat: number; dlon: number; dlat: number }; boundary: Pt[]; edges: Pt[][]; default_edge: number;
  area_sqm: number; acres: number; sources: string[]; notes: string[]; terrain: Terrain | null;
}
export interface Plot { no: number; rings: Rings; sqft: number }
export interface Edited extends Plot { to: "park" | "amenity" | "empty" }
export interface Option {
  edited: Edited[];
  label: string; plot_size: string; count: number; saleable_sqm: number; road_sqm: number;
  road_width: number; link_width: number;
  areas: { use: string; sqm: number; pct: number }[];
  checks: { name: string; ok: boolean }[];
  plots: Plot[]; roads: Rings[]; park: Rings[]; amenity: Rings[];
}
export interface Earthwork {
  cut_m3: number; fill_m3: number; spare_m3: number; steps: number; levels_m: number[];
  max_depth_m: number; within_depth_limit: boolean; wall_length_m: number; edge_max_m: number;
  boundary_m: number; finished: (number | null)[][];
}
export interface Plan { earthwork: Earthwork | null; options: Option[]; message: string | null }
export interface Settings {
  plot_size: string; road_width: number; park_pct: number; amenity_pct: number; edge_gap: number;
  slope_pct: number; max_depth: number; bulking: number; road_edge: number | null;
}

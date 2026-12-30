export type Pt = [number, number];
export type Rings = Pt[][];

export interface Terrain {
  low_m: number; high_m: number; clear_sqm: number;
  xs: number[]; ys: number[]; ground: (number | null)[][]; objects: (number | null)[][] | null;
}
export interface Site {
  id: string; name: string; geo: { lon: number; lat: number; dlon: number; dlat: number }; boundary: Pt[]; edges: Pt[][]; default_edge: number;
  area_sqm: number; acres: number; sources: string[]; notes: string[]; terrain: Terrain | null;
  /** Aerial photo of the land, north up, placed in local metres. */
  photo: { url: string; x0: number; y0: number; x1: number; y1: number } | null;
  around: Around | null;
}
export interface Plot { no: number; rings: Rings; sqft: number; /** The rectangle a house stands on. */ core: Pt[]; corner: boolean; odd: boolean; /** Side of the plot the door faces, from the road it touches. */ faces: string | null }
export interface Vastu { score: number; facing: Record<string, number>; items: { title: string; ok: boolean; text: string }[] }
export interface Edited extends Plot { to: "park" | "amenity" | "empty" }
export interface Utility { kind: string; name: string; w: number; d: number; x: number; y: number; angle: number; rings: Rings }
export interface Sewer {
  /** x, y and depth at the upper end, then the same at the lower end. */
  pipes: [number, number, number, number, number, number][];
  manholes: { x: number; y: number; depth: number; invert: number }[];
  length: number; max_depth: number; to: string; across_plots: number;
  outfall: { x: number; y: number; depth: number; invert: number };
}
export interface Sale { status: "booked" | "sold"; buyer: string; rate: number | null; /** Middle of the plot when it was marked. */ x: number; y: number }
export type Sales = Record<number, Sale>;
export interface Summary { plots: number; booked: number; sold: number }
export interface Project extends Partial<Summary> { id: string; name: string; saved: number }
export interface Services {
  underground: Sewer | null;
  footpaths: Rings[]; drains: Pt[][]; water: Pt[][]; sewer: Pt[][]; wall: Pt[][];
  /** x, y and the direction the lamp arm points, in radians. */
  poles: [number, number, number][];
  manholes: Pt[]; pits: Pt[]; gates: { x: number; y: number; angle: number; width: number }[];
  utilities: Utility[]; schedule: { item: string; qty: number; unit: string }[]; missing: string[];
}
export interface Ramps { list: { x: number; y: number; rise_m: number; length_m: number; entrance: boolean }[]; fill_m3: number; cut_m3: number; grade: number }
export interface Option {
  ramps: Ramps | null;
  /** Finished ground with the road ramps of this layout. */
  finished: (number | null)[][] | null;
  services: Services;
  vastu: Vastu | null;
  edited: Edited[];
  label: string; /** The public road, when every plot opens straight onto it. */ front: Rings[]; plot_size: string; mix: { size: string; count: number }[]; count: number; saleable_sqm: number; road_sqm: number;
  road_width: number; link_width: number;
  areas: { use: string; sqm: number; pct: number }[];
  checks: { name: string; ok: boolean }[];
  plots: Plot[]; roads: Rings[]; park: Rings[]; amenity: Rings[];
}
export type LevelChoice = "road" | "balanced" | "low_side";
/** One way of levelling the land, with what it costs in soil and walls. */
export interface Levelling {
  id: LevelChoice; label: string; about: string;
  cut_m3: number; fill_m3: number; buy_m3: number; spare_m3: number; topsoil_m3: number;
  wall_length_m: number; wall_area_sqm: number; edge_max_m: number;
  steps: number; levels_m: number[]; max_depth_m: number; within_depth_limit: boolean; outlet_m: number;
  safe: boolean; problems: string[];
  /** Rain from outside that reaches the finished land; null when the survey stops at the boundary. */
  water: { area_sqm: number; flow_lps: number; sides: string[]; entries: [number, number][]; drain_length_m: number; drain_width_m: number; reaches_edge: boolean } | null;
  drain_length_m: number;
}
export interface Earthwork extends Levelling {
  choice: LevelChoice; choices: Levelling[];
  checks: Check[];
  around: { today_sqm: number; sides: { side: string; length_m: number; outside_m: number; ours_m: number; road: boolean }[] } | null;
  boundary_m: number; finished: (number | null)[][];
  road_level_m: number; road_level_entered: boolean; road_edge: number;
  outlet: { x: number; y: number; edge: number };
  /** x, y and the direction rain water runs. */
  arrows: [number, number, number, number][];
  drain: { flow_lps: number; width_m: number; fall_pct: number; enough: boolean };
}
export interface Plan { earthwork: Earthwork | null; options: Option[]; message: string | null }
/** The neighbouring land, for the 3D view. */
export interface Around {
  xs: number[]; ys: number[]; ground: (number | null)[][];
  photo: { url: string; x0: number; y0: number; x1: number; y1: number } | null;
  /** x, y, height, green (1) or dry (0). */
  trees: [number, number, number, number][];
  buildings: { x: number; y: number; w: number; d: number; angle: number; h: number; colour: string }[];
}
export interface Check { title: string; status: "ok" | "act" | "unknown"; text: string }
export interface Settings {
  plot_size: string; road_width: number; park_pct: number; amenity_pct: number; edge_gap: number;
  slope_pct: number; max_depth: number; bulking: number; road_edge: number | null;
  topsoil_m: number; above_road: number; road_level: number | null; flood_level: number | null;
  rain_mm: number; level_choice: LevelChoice; fill_leftover: boolean; vastu: boolean;
}

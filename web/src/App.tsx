import { useCallback, useEffect, useRef, useState } from "react";
import Chat, { type Message } from "./Chat";
import Home from "./Home";
import Load, { type Progress } from "./Load";
import { INK, fmt, pathOf } from "./draw";
import PlanView from "./PlanView";
import Scene3D, { STAGES, type Cursor, type Layers, type SceneHandle } from "./Scene3D";
import { setTheme } from "./themes";
import Levels, { earthCost } from "./Levels";
import RoadPicker from "./RoadPicker";
import { plotFeet } from "./design";
import SalesView from "./SalesView";
import Report from "./Report";
import { priceOf } from "./sales";
import type { Earthwork, Option, Plan, Project, Sales, Settings, Site, Plot } from "./types";

const START: Settings = {
  plot_size: "30x40", road_width: 9, park_pct: 10, amenity_pct: 5, edge_gap: 1,
  slope_pct: 0.5, max_depth: 2, bulking: 1.15, road_edge: null, fill_leftover: true, vastu: false,
  topsoil_m: 0.15, above_road: 0.15, road_level: null, flood_level: null, rain_mm: 50, level_choice: "road",
};
/** Settings that change the ground only, so plot changes stay. */
const GROUND = ["slope_pct", "max_depth", "bulking", "topsoil_m", "above_road", "road_level", "flood_level", "rain_mm", "level_choice"];
const RATES = { sale: "Selling price, ₹ per sq ft", land: "Land cost, ₹ total", road: "Road works, ₹ per m²", cut: "Cutting, ₹ per m³", fill: "Filling and compacting, ₹ per m³",
  buy: "Soil bought and brought in, ₹ per m³", cart: "Spare soil carted away, ₹ per m³", topsoil: "Topsoil removal, ₹ per m³", wall: "Retaining wall, ₹ per m² of face",
  drain: "Rain drain along the edge, ₹ per m", corner: "Extra price for a corner plot, %" };
interface Edit { option: string; no: number; to: "park" | "amenity" | "empty" }
interface Design { settings: Settings; edits: Edit[] }
export type Rates = Partial<Record<keyof typeof RATES, string>>;
type View = "3d" | "plan" | "sales";
type Section = "areas" | "design" | "level" | "services" | "cost" | "data" | "ai";
const SECTIONS: [Section, string, string][] = [
  ["design", "Design", "Design rules"], ["level", "Levelling", "Levelling"], ["services", "Services", "Services"],
  ["areas", "Areas", "Areas and checks"], ["cost", "Cost", "Money estimate"], ["data", "Survey", "Survey data"], ["ai", "Ask", "Ask for a change"],
];
const params = new URLSearchParams(location.search);

async function call<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(body?.detail ?? `The server returned an error (${response.status}).`);
  }
  return response.json();
}

export default function App() {
  const [site, setSite] = useState<Site | null>(null);
  const [design, setDesign] = useState<Design>({ settings: START, edits: [] });
  const [history, setHistory] = useState<Design[]>([]);
  const { settings, edits } = design;
  const change = useCallback((next: (d: Design) => Design) => setDesign((d) => {
    setHistory((h) => [...h.slice(-30), d]);
    return next(d);
  }), []);
  const undo = () => setHistory((h) => {
    if (h.length) setDesign(h[h.length - 1]);
    return h.slice(0, -1);
  });
  const [theme, setThemeId] = useState(() => setTheme(params.get("theme") || localStorage.getItem("theme") || "day"));
  const [dialog, setDialog] = useState(params.has("load"));
  const [files, setFiles] = useState<File[]>([]);
  const [epsg, setEpsg] = useState("");
  const [progress, setProgress] = useState<Progress>("idle");
  const [messages, setMessages] = useState<Message[]>([]);
  const [waiting, setWaiting] = useState(false);
  const [picked, setPicked] = useState<number | null>(null);
  const [plan, setPlan] = useState<Plan | null>(null);
  // The settings the shown drawing was made from.
  const [planFor, setPlanFor] = useState<Design | null>(null);
  const [chosen, setChosen] = useState(0);
  const [view, setView] = useState<View>((params.get("view") as View) || "3d");
  const [panel, setPanel] = useState<Section | null>((params.get("tab") as Section) || null);
  const [stage, setStage] = useState(Math.min(STAGES.length - 1, Math.max(0, Number(params.get("stage")) || 0)));
  const [playing, setPlaying] = useState(!params.has("stage"));
  const [stretch, setStretch] = useState(2);
  const [layers, setLayers] = useState<Layers>({ numbers: true, houses: true, contours: true, cutfill: params.has("cutfill"), dimensions: true, around: true, underground: false });
  const [cursor, setCursor] = useState<Cursor | null>(null);
  const [heading, setHeading] = useState(-23);
  const scene = useRef<SceneHandle>(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [rates, setRates] = useState<Rates>({});
  const [sales, setSales] = useState<Sales>({});
  // The saved project this land belongs to, if it has been saved.
  const projectId = useRef<string | null>(null);
  const saving = useRef<Promise<void>>(Promise.resolve());
  const loaded = useRef("");
  const [name, setName] = useState("");
  const [saved, setSaved] = useState("");
  const [projects, setProjects] = useState<Project[]>([]);
  const wanted = useRef("");
  const [report, setReport] = useState(false);
  // Booked and sold plots are known by number, so the drawing must not change under them.
  const locked = Object.keys(sales).length > 0;
  const latest = useRef(0);

  const load = useCallback(async (chosenFiles?: File[], code?: string, project?: string) => {
    setError("");
    setDialog(true);
    setProgress("reading");
    try {
      const body = new FormData();
      chosenFiles?.forEach((f) => body.append("uploads", f));
      if (code) body.append("epsg", code);
      const next = await call<Site & { project?: string; saved?: any }>(project ? `/api/open/${project}` : chosenFiles ? "/api/site" : "/api/sample",
        { method: "POST", body: chosenFiles ? body : undefined });
      const state = next.saved;
      wanted.current = state?.layout ?? "";
      projectId.current = next.project ?? null;
      loaded.current = next.id;
      setName(next.name);
      setSaved(project ? "Saved" : "");
      setSales(state?.sales ?? {});
      if (state?.rates) setRates(state.rates);
      setProgress("designing");
      setPlan(null);
      setChosen(0);
      setPicked(null);
      if (!params.has("stage")) { setStage(0); setPlaying(true); }
      setDesign((d) => state?.settings ? { settings: { ...START, ...state.settings }, edits: state.edits ?? [] }
        : { settings: { ...d.settings, road_edge: null, road_level: null, flood_level: null, level_choice: "road" }, edits: [] });
      setHistory([]);
      setSite(next);
    } catch (e) {
      setError((e as Error).message);
      setProgress("idle");
    }
  }, []);

  // "?sample" opens the sample land directly.
  useEffect(() => { if (new URLSearchParams(location.search).has("sample")) load(); }, [load]);

  // Levelling and layout run by themselves whenever the land or a setting changes.
  useEffect(() => {
    if (!site) return;
    const ticket = ++latest.current;
    const timer = setTimeout(async () => {
      setBusy(site.terrain ? "Levelling the land and drawing layouts" : "Drawing layouts");
      try {
        const next = await call<Plan>(`/api/plan/${site.id}`, {
          method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...settings, edits }),
        });
        if (ticket !== latest.current) return;
        setPlan(next);
        setPlanFor(design);
        const reopened = next.options.findIndex((o) => o.label === wanted.current);
        wanted.current = "";
        setChosen((c) => reopened >= 0 ? reopened : Math.min(c, Math.max(0, next.options.length - 1)));
        setProgress("idle");
        setDialog(params.has("load"));
        setFiles([]);
        setError("");
        setBusy("");
      } catch (e) {
        if (ticket !== latest.current) return;
        setError((e as Error).message);
        setBusy("");
        setProgress("idle");
      }
    }, 350);
    return () => clearTimeout(timer);
  }, [site, design]);

  // Walk through the stages once the design is ready.
  useEffect(() => {
    if (!playing || !plan) return;
    if (stage >= STAGES.length - 1) { setPlaying(false); return; }
    const timer = setTimeout(() => setStage(stage + 1), 1600);
    return () => clearTimeout(timer);
  }, [playing, stage, plan]);

  const refuse = () => {
    setError("Some plots are booked or sold, so the design is locked. Mark them available under Sales to change it.");
    setTimeout(() => setError(""), 6000);
  };

  const save = (quiet = false) => {
    if (!site || stale || !plan?.options[chosen]) return;
    const plots = plan.options[chosen].count;
    const marks = Object.values(sales);
    setSaved("Saving…");
    const state = { settings, edits, layout: plan.options[chosen].label, rates, sales,
      summary: { plots, booked: marks.filter((s) => s.status === "booked").length, sold: marks.filter((s) => s.status === "sold").length } };
    saving.current = saving.current.then(async () => {
      if (loaded.current !== site.id) return;
      try {
        const result = await call<{ id: string }>(`/api/save/${site.id}`, {
          method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: projectId.current, name, state }),
        });
        if (loaded.current !== site.id) return;
        projectId.current = result.id;
        setSaved("Saved");
      } catch (e) {
        setSaved("Not saved");
        if (!quiet) setError((e as Error).message);
      }
    });
  };

  // A saved project keeps itself up to date, and the first booking saves a new one.
  useEffect(() => {
    if (!plan || (!projectId.current && !locked)) return;
    const timer = setTimeout(() => save(true), 800);
    return () => clearTimeout(timer);
  }, [design, chosen, rates, sales, name, plan, planFor]);

  // The opening page lists what has been saved.
  useEffect(() => {
    if (!site) call<Project[]>("/api/projects").then(setProjects).catch(() => setProjects([]));
  }, [site]);

  const remove = async (project: Project) => {
    if (!confirm(`Delete the saved project "${project.name}" and its sales records? This cannot be undone.`)) return;
    await call(`/api/projects/${project.id}`, { method: "DELETE" });
    setProjects((list) => list.filter((p) => p.id !== project.id));
  };

  // A new layout rule renumbers the plots, so plot edits are cleared with it.
  const set = <K extends keyof Settings>(key: K, value: Settings[K]) =>
    locked && !GROUND.includes(key) ? refuse() :
    change((d) => ({ settings: { ...d.settings, [key]: value }, edits: GROUND.includes(key) ? d.edits : [] }));
  const option = plan?.options[chosen] ?? null;
  // While a new drawing is being made, the plot numbers on screen are about to change.
  const stale = planFor !== design;
  // Looking under the ground needs the finished layout in the 3D view.
  useEffect(() => {
    if (layers.underground) { setView("3d"); setPlaying(false); setStage(4); }
  }, [layers.underground]);
  const earth = plan?.earthwork ?? null;
  const edge = settings.road_edge ?? site?.default_edge ?? 0;

  const editPlot = (no: number, to: Edit["to"] | "plot") => {
    if (!option) return;
    if (sales[no] && to !== "plot") return refuse();
    change((d) => ({ ...d, edits: [...d.edits.filter((e) => !(e.option === option.label && e.no === no)),
      ...(to === "plot" ? [] : [{ option: option.label, no, to }])] }));
    setPicked(null);
  };

  const ask = async (text: string) => {
    if (!site || !option) return;
    setMessages((m) => [...m, { from: "you", text }]);
    setWaiting(true);
    try {
      const result = await call<{ reply: string; actions: any[] }>("/api/chat", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: text, context: {
          plot_numbers: [...option.plots, ...option.edited].map((p) => p.no).sort((a, b) => a - b),
          plots: option.count, settings, areas: option.areas,
          earthwork: earth && { cut_m3: earth.cut_m3, fill_m3: earth.fill_m3 }, acres: site.acres,
        } }),
      });
      for (const a of result.actions) {
        if (a.type === "set") set(a.key, a.value);
        else if (a.type === "road_side") {
          const found = site.edges.findIndex((e) => side(e).toLowerCase() === a.value);
          if (found >= 0) set("road_edge", found);
        } else if (a.type === "plot") editPlot(a.no, a.to);
        else if (a.type === "layer") setLayers((l) => ({ ...l, [a.key]: a.value }));
        else if (locked && ["option", "undo", "reset"].includes(a.type)) refuse();
        else if (a.type === "option") setChosen(Math.min(a.value - 1, (plan?.options.length ?? 1) - 1));
        else if (a.type === "undo") undo();
        else if (a.type === "reset") change((d) => ({ ...d, edits: [] }));
      }
      if (result.actions.some((a) => a.type === "plot" || a.type === "set")) { setPlaying(false); setStage((v) => Math.max(v, 3)); }
      setMessages((m) => [...m, { from: "ai", text: result.reply }]);
    } catch (e) {
      setMessages((m) => [...m, { from: "ai", text: (e as Error).message }]);
    } finally {
      setWaiting(false);
    }
  };

  const loader = <Load files={files} setFiles={setFiles} epsg={epsg} setEpsg={setEpsg} progress={progress} error={error} onCreate={() => load(files, epsg)} onSample={() => load()} />;
  const openLoad = () => { setError(""); setDialog(true); };
  const current = option && [...option.plots, ...option.edited].find((p) => p.no === picked);
  const currentUse = option?.edited.find((p) => p.no === picked)?.to;

  const toggle = (key: keyof Layers, text: string) => (
    <label className="check">
      <input type="checkbox" checked={layers[key]} onChange={(e) => setLayers({ ...layers, [key]: e.target.checked })} />{text}
    </label>
  );

  const sheet = dialog && (
    <div className="scrim" onClick={(e) => e.target === e.currentTarget && progress === "idle" && setDialog(false)}>
      <aside className="sheet" role="dialog" aria-label="Load land data">
        <header><h1>Load land data</h1>{progress === "idle" && <button className="close" title="Close" onClick={() => setDialog(false)}>×</button>}</header>
        <p>Add the files of one piece of land. A boundary is needed; ground files make it level the land first.</p>
        {loader}
      </aside>
    </div>
  );

  if (!site || (!plan && progress !== "idle")) return (
    <div className="start"
      onDragOver={(e) => { e.preventDefault(); if (!dialog && e.dataTransfer.types.includes("Files")) openLoad(); }}
      onDrop={(e) => e.preventDefault()}>
      <Home onLoad={openLoad} onSample={() => load()} busy={progress !== "idle"} saved={projects.length > 0 && (
        <ul className="saved">{projects.slice(0, 5).map((p) => (
          <li key={p.id}>
            <button onClick={() => load(undefined, undefined, p.id)} disabled={progress !== "idle"}><b>{p.name}</b><span>{p.plots ?? 0} plots · {p.sold ?? 0} sold · {p.booked ?? 0} booked</span></button>
            <button title="Delete this saved project" onClick={() => remove(p)}>×</button>
          </li>
        ))}</ul>
      )} />
      {sheet}
    </div>
  );

  const geo = cursor && { lat: site.geo.lat + cursor.y * site.geo.dlat, lon: site.geo.lon + cursor.x * site.geo.dlon };

  return (
    <div className={`app view-${view}${panel ? " drawer" : ""}`}
      onDragOver={(e) => { e.preventDefault(); if (!dialog && e.dataTransfer.types.includes("Files")) openLoad(); }}
      onDrop={(e) => e.preventDefault()}>
      <div className="map">
        {view === "3d"
          ? (plan && <Scene3D ref={scene} site={site} earth={earth} option={option} stage={stage} layers={layers} stretch={stretch} theme={theme} onPick={setPicked}
              onCursor={setCursor} onHeading={setHeading} />)
          : view === "plan" ? <PlanView site={site} option={option} edge={edge} onEdge={(i) => set("road_edge", i)} onPick={setPicked} />
          : option && <SalesView site={site} option={option} stale={stale} sales={sales} rates={rates} name={name} saved={saved} onName={setName} onSave={() => save()} onRates={setRates} onSales={setSales} />}
      </div>

      {panel && <aside className="panel">
        <header className="lead">
          <h1>{SECTIONS.find(([id]) => id === panel)![2]}</h1>
          <button title="Close" onClick={() => setPanel(null)}><Icon d="M6 6l12 12M18 6 6 18" /></button>
        </header>
        {panel === "ai" ? <Chat messages={messages} waiting={waiting} onSend={ask} /> : <div className="body" key={panel}>
          {panel === "data" && <>
            <button className="button primary" onClick={openLoad}>Load new land data</button>
            <h2>Survey files</h2>
            <ul className="files">{site.sources.map((f) => <li key={f}><i>{f.split(".").pop()}</i>{f}</li>)}</ul>
            {site.terrain && <dl>
              <dt>Ground level</dt><dd>{fmt(site.terrain.low_m, 2)} – {fmt(site.terrain.high_m, 2)} m</dd>
              <dt>To be cleared</dt><dd>{fmt(site.terrain.clear_sqm)} m²</dd>
            </dl>}
            {site.notes.map((n) => <p className="note" key={n}>{n}</p>)}
            <h2>Map layers</h2>
            {toggle("houses", "Buildings, trees and services")}
            {toggle("numbers", "Plot numbers")}
            {toggle("contours", "Contours, every 0.25 m")}
            {toggle("cutfill", "Cut and fill colours")}
            {toggle("dimensions", "Boundary lengths")}
            <label className="slider">Height exaggeration <b>×{stretch}</b>
              <input type="range" min={1} max={6} value={stretch} onChange={(e) => setStretch(+e.target.value)} />
            </label>
          </>}

          {panel === "design" && <>
            <h2>Plot size, feet</h2>
            {option && !option.roads.length && <p className="note">These plots open straight onto the public road, so no road is made inside the land. Check that your local authority allows this.</p>}
            <PlotSizes value={settings.plot_size} onChange={(v) => set("plot_size", v)} />
            {option && <ul className="mix">{option.mix.map((m) => <li key={m.size}><span>{m.size.replace("x", " × ")}</span><b>{m.count}</b></li>)}
              <li><span>Other sizes</span><b>{option.count - option.mix.reduce((sum, m) => sum + m.count, 0)}</b></li></ul>}
            {option && !option.roads.length && !option.mix.some((m) => m.count) && <p className="note">These plots run from the road to the back, so no ground is left unsold. Pick Most plots below to see your exact size.</p>}
            {option?.roads.length && option.mix.some((m) => !m.count) ? <p className="note">A size with 0 plots does not fit together with the others on this land. Try fewer sizes, or a narrower road.</p> : null}
            <label className="check"><input type="checkbox" checked={settings.fill_leftover} onChange={(e) => set("fill_leftover", e.target.checked)} />Use leftover land for odd and small plots</label>
            {option && <p className="hint">Corner plots: {option.plots.filter((p) => p.corner).length}. Odd-shaped plots: {option.plots.filter((p) => p.odd).length}. Corner plots usually sell for more.</p>}
            <h2>Vastu</h2>
            <label className="check"><input type="checkbox" checked={settings.vastu} onChange={(e) => set("vastu", e.target.checked)} />Plan by Vastu</label>
            {option?.vastu ? <>
              <p className="score"><b>{option.vastu.score}</b> out of 100</p>
              <div className="sitecheck">{option.vastu.items.map((c) => (
                <details key={c.title} className={c.ok ? "ok" : "act"}><summary><i>{c.ok ? "✓" : "!"}</i>{c.title}</summary><p>{c.text}</p></details>
              ))}</div>
              <p className="hint">Vastu is a traditional preference and consultants differ. Levelling, rain drains and sewage still follow the ground.</p>
            </> : <p className="hint">Turns plots towards east and north, and places park, water and power by direction.</p>}
            <h2>Rules</h2>
            <Num label="Road width" unit="m" value={settings.road_width} min={6} max={18} step={0.5} onChange={(v) => set("road_width", v)} />
            <Num label="Park" unit="%" value={settings.park_pct} min={0} max={30} step={1} onChange={(v) => set("park_pct", v)} />
            <Num label="Amenity" unit="%" value={settings.amenity_pct} min={0} max={20} step={1} onChange={(v) => set("amenity_pct", v)} />
            <Num label="Gap at boundary" unit="m" value={settings.edge_gap} min={0} max={6} step={0.5} onChange={(v) => set("edge_gap", v)} />
            <h2>Public road side</h2>
            <select value={edge} onChange={(e) => set("road_edge", Number(e.target.value))}>
              {site.edges.map((e, i) => <option key={i} value={i}>{side(e)} side, {fmt(Math.hypot(e[1][0] - e[0][0], e[1][1] - e[0][1]), 1)} m</option>)}
            </select>
            <p className="hint">In the 2D plan you can also click a side of the land. A narrower road or a smaller gap at the boundary leaves more land for plots, if your local rules allow it.</p>
          </>}

          {panel === "level" && (earth ? <Levels siteId={site.id} option={chosen} ramps={option?.ramps ?? null} earth={earth} settings={settings} set={set} rates={rates}
            colours={layers.cutfill} onColours={(v) => setLayers({ ...layers, cutfill: v })} />
            : <p className="hint">Add a DTM or LAZ file to level this land.</p>)}

          {panel === "services" && option && <>
            <h2>Under the ground</h2>
            {toggle("underground", "See sewer, water and drains in 3D")}
            {option.services.underground && <>
              <dl>
                <dt>Sewer pipe</dt><dd>{fmt(option.services.underground.length)} m</dd>
                <dt>Manholes</dt><dd>{option.services.underground.manholes.length}</dd>
                <dt>Deepest</dt><dd>{fmt(option.services.underground.max_depth, 2)} m</dd>
                <dt>Flows to</dt><dd>{option.services.underground.to}</dd>
              </dl>
              {option.services.underground.max_depth > 3 && <p className="note">The sewer is more than 3 m deep. Ask your engineer about a pump or a second outfall.</p>}
              {option.services.underground.across_plots > 0.5 && <p className="note">{fmt(option.services.underground.across_plots, 1)} m of sewer passes under plot land to join two roads. Keep that strip as an easement.</p>}
              <p className="hint">Pipe falls 1 in 150, at least 1.05 m deep, with a manhole every 30 m or less.</p>
            </>}
            <h2>Services and quantities</h2>
            <table>
              <tbody>{option.services.schedule.map((r) => (
                <tr key={r.item}><td>{r.item}</td><td>{r.qty ? `${fmt(r.qty)} ${r.unit}` : "—"}</td></tr>
              ))}</tbody>
            </table>
            {option.services.missing.length > 0 && <p className="note">No free space for: {option.services.missing.join(", ")}. Make a plot into amenity to add room.</p>}
            <p className="note">Planning positions for budgeting. Pipe sizes, drain gradients, electrical load and plant capacity need an engineer.</p>
          </>}

          {panel === "areas" && option && <>
            <h2>Area schedule</h2>
            <div className="share">{option.areas.map((a, i) => <i key={a.use} title={`${a.use} ${fmt(a.pct, 1)}%`} style={{ flexGrow: a.pct, background: SWATCH[i] }} />)}</div>
            <table>
              <thead><tr><th>Use</th><th>m²</th><th>%</th></tr></thead>
              <tbody>{option.areas.map((a, i) => (
                <tr key={a.use}><td><i style={{ background: SWATCH[i] }} />{a.use}</td><td>{fmt(a.sqm)}</td><td>{fmt(a.pct, 1)}</td></tr>
              ))}</tbody>
              <tfoot><tr><td>Total</td><td>{fmt(site.area_sqm)}</td><td>100</td></tr></tfoot>
            </table>
            <h2>Checks</h2>
            <ul className="checks">{option.checks.map((c) => <li key={c.name} className={c.ok ? "ok" : "bad"}>{c.name}</li>)}</ul>
            <p className="note">A design pre-check, not a planning approval. Confirm park, amenity and road rules with your authority.</p>
            <div className="downloads">
              <a className="button primary" href={`/api/export/${site.id}/${chosen}.dxf`}>Download DXF</a>
              <a className="button" href={`/api/export/${site.id}/${chosen}.geojson`}>GeoJSON</a>
            </div>
          </>}

          {panel === "cost" && option && <>
            {(Object.keys(RATES) as (keyof typeof RATES)[]).map((k) => (
              <label className="rate" key={k}>{RATES[k]}
                <input type="number" min={0} value={rates[k] ?? ""} onChange={(e) => setRates({ ...rates, [k]: e.target.value })} />
              </label>
            ))}
            <Money rates={rates} option={option} earth={earth} sales={sales} />
          </>}
        </div>}
      </aside>}

      <nav className="dock">
        <div className="sections">{SECTIONS.map(([id, name]) => (
          <button key={id} className={panel === id ? "on" : ""} onClick={() => setPanel(panel === id ? null : id)}>{name}</button>
        ))}</div>
        <div className="layouts">
          {plan?.options.map((o, i) => (
            <button key={o.label} className={i === chosen ? "on" : ""} onClick={() => (locked && i !== chosen ? refuse() : setChosen(i))}>
              <Thumb site={site} option={o} />
              <span><b>{o.count} plots</b><small>{o.label}</small></span>
            </button>
          ))}
        </div>
        {option && <dl className="dockfigures">
          <div><dt>Sq ft to sell</dt><dd>{fmt(option.saleable_sqm * 10.7639)}</dd></div>
          <div><dt>Roads</dt><dd>{fmt(option.areas[1].pct, 0)}%</dd></div>
          <div><dt>Park</dt><dd>{fmt(option.areas[2].pct, 0)}%</dd></div>
        </dl>}
      </nav>

      <header className="appbar">
        <button className="wordmark" title="Back to the opening page" onClick={() => { setSite(null); setPlan(null); }}>Aakar</button>
        <div className="project"><b>{site.name}</b><span>{fmt(site.acres, 2)} acres · {fmt(site.area_sqm)} m²</span></div>
        <div className="pill">
          <button className={view === "3d" ? "on" : ""} onClick={() => setView("3d")}>Model</button>
          <button className={view === "plan" ? "on" : ""} onClick={() => setView("plan")}>Drawing</button>
          <button className={view === "sales" ? "on" : ""} onClick={() => setView("sales")}>Sales</button>
        </div>
        <div className="actions">
          <button className="bar-button" onClick={() => { const next = theme === "night" ? "day" : "night"; setThemeId(setTheme(next)); localStorage.setItem("theme", next); }}>{theme === "night" ? "Light" : "Dark"}</button>
          <button className="bar-button" onClick={() => setReport(true)} disabled={!option || stale}>Report</button>
          <button className="bar-button" onClick={undo} disabled={!history.length || locked}>Undo</button>
          <button className="bar-button" onClick={() => save()} disabled={!plan || stale}>{saved === "Saved" ? "Saved" : "Save"}</button>
          <button className="bar-button solid" onClick={openLoad}>Load land</button>
        </div>
      </header>

      {view === "3d" && <div className="tools">
        <button title="Reset view" onClick={() => scene.current?.home()}><span className="compass" style={{ transform: `rotate(${heading}deg)` }}><i />N</span></button>
        <div>
          <button title="Zoom in" onClick={() => scene.current?.zoom(0.8)}><Icon d="M12 5v14M5 12h14" /></button>
          <button title="Zoom out" onClick={() => scene.current?.zoom(1.25)}><Icon d="M5 12h14" /></button>
        </div>
        <button title="Look straight down" onClick={() => scene.current?.top()}><Icon d="M4 4h16v16H4zM4 12h16M12 4v16" /></button>
        <button title="Cut and fill colours" className={layers.cutfill ? "on" : ""} onClick={() => setLayers({ ...layers, cutfill: !layers.cutfill })}><Icon d="M12 3c4 5 6 8 6 11a6 6 0 1 1-12 0c0-3 2-6 6-11Z" /></button>
        {site.around && <button title="Land around you" className={layers.around ? "on" : ""} onClick={() => setLayers({ ...layers, around: !layers.around })}><Icon d="M3 18l5-7 4 5 3-4 6 6ZM16 7a2 2 0 1 0 .1 0" /></button>}
        <button title="Under the ground" className={layers.underground ? "on" : ""} onClick={() => setLayers({ ...layers, underground: !layers.underground })}><Icon d="M3 7h18M7 7v7h10V7M10 14v4h8" /></button>
        <button title="Houses and trees" className={layers.houses ? "on" : ""} onClick={() => setLayers({ ...layers, houses: !layers.houses })}><Icon d="M4 11 12 4l8 7M6 10v10h12V10" /></button>
      </div>}

      {view === "3d" && <div className="stagebar">
        <button className="play" title="Play" onClick={() => { setStage(0); setPlaying(true); }}><Icon d="M8 5v14l11-7Z" /></button>
        {STAGES.map((name, i) => (
          <button key={name} className={i === stage ? "step on" : i < stage ? "step done" : "step"} onClick={() => { setPlaying(false); setStage(i); }}>
            <i />{name}
          </button>
        ))}
      </div>}

      {(busy || error || plan?.message) && <div className={error || plan?.message ? "toast error" : "toast"}>{error || plan?.message || `${busy}…`}</div>}
      {plan && settings.road_edge === null && <RoadPicker key={site.id} site={site} guess={edge} name={side} onPick={(n) => set("road_edge", n)} />}
      {current && <div className="plotmenu">
        <header><b>Plot {current.no}</b><span>{fmt(current.sqft)} sq ft{current.faces ? ` · faces ${current.faces.toLowerCase()}` : ""}{currentUse ? ` · now ${currentUse === "empty" ? "empty" : currentUse}` : ""}</span><button onClick={() => setPicked(null)}>×</button></header>
        <div>
          <button className="button" onClick={() => editPlot(current.no, "park")}>Make park</button>
          <button className="button" onClick={() => editPlot(current.no, "amenity")}>Make amenity</button>
          <button className="button" onClick={() => editPlot(current.no, "empty")}>Remove</button>
          {currentUse && <button className="button primary" onClick={() => editPlot(current.no, "plot")}>Restore plot</button>}
        </div>
      </div>}

      {report && option && <Report site={site} option={option} earth={earth} rates={rates} sales={sales} name={name || site.name}
        roadSide={side(site.edges[edge])} onClose={() => setReport(false)} />}
      {sheet}

      {cursor?.plot && !current && <div className="readout"><b>Plot {cursor.plot.no}{cursor.plot.corner ? " · corner" : ""}</b><span>{plotSize(cursor.plot)}</span><span>{fmt(cursor.plot.sqft)} sq ft</span><span>{fmt(cursor.plot.sqft / 10.7639, 1)} m²</span></div>}

      <footer>
        <span>WGS 84 / UTM</span>
        {geo ? <><span>Lat {geo.lat.toFixed(6)}</span><span>Lon {geo.lon.toFixed(6)}</span><span>Elev {cursor!.z.toFixed(2)} m</span></>
          : <span>{site.geo.lat.toFixed(5)}, {site.geo.lon.toFixed(5)}</span>}
        <span className="end">Click a plot to change it · drag to rotate · scroll to zoom</span>
      </footer>
    </div>
  );
}

const SWATCH = [INK.plot, INK.road, INK.park, INK.amenity, "#fff"];

/** Compass name of the side of the land an edge is on. The boundary runs anticlockwise. */
/** Size shown for a plot; odd ones are larger than their rectangle. */
const SIZES = ["20x30", "20x40", "30x40", "30x50", "30x60", "40x60", "50x80"];
const MOST_SIZES = 4;

/** Choose one or several plot sizes, in feet: the common ones, or one typed in. */
function PlotSizes({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const chosen = value.split(",");
  const [wide, setWide] = useState("");
  const [deep, setDeep] = useState("");
  const own = `${wide}x${deep}`;
  const fits = +wide >= 15 && +wide <= 100 && +deep >= 20 && +deep <= 120;
  const toggle = (size: string) => {
    const next = chosen.includes(size) ? chosen.filter((s) => s !== size) : [...chosen, size];
    if (next.length && next.length <= MOST_SIZES) onChange(next.join(","));
  };
  return (<>
    <div className="sizes">{[...SIZES, ...chosen.filter((s) => !SIZES.includes(s))].map((v) =>
      <button key={v} className={chosen.includes(v) ? "on" : ""} aria-pressed={chosen.includes(v)}
        disabled={!chosen.includes(v) && chosen.length >= MOST_SIZES} onClick={() => toggle(v)}>{v.replace("x", " × ")}</button>)}</div>
    <form className="own" onSubmit={(e) => {
      e.preventDefault();
      if (fits && !chosen.includes(own) && chosen.length < MOST_SIZES) { toggle(own); setWide(""); setDeep(""); }
    }}>
      <input type="number" aria-label="Width in feet" placeholder="Width" value={wide} onChange={(e) => setWide(e.target.value)} />
      <span>×</span>
      <input type="number" aria-label="Depth in feet" placeholder="Depth" value={deep} onChange={(e) => setDeep(e.target.value)} />
      <button disabled={!fits || chosen.length >= MOST_SIZES}>Add size</button>
    </form>
    <p className="hint">Pick up to {MOST_SIZES} sizes to mix them in one layout.</p>
  </>);
}

function plotSize(p: Plot) {
  const [w, d] = plotFeet(p);
  return `${p.odd ? "Odd, about " : ""}${w} × ${d} ft`;
}

function side([a, b]: number[][]) {
  const angle = (Math.atan2(-(b[0] - a[0]), b[1] - a[1]) * 180) / Math.PI;
  return ["East", "North", "West", "South"][((Math.round(angle / 90) % 4) + 4) % 4];
}

function Icon({ d }: { d: string }) {
  return <svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinejoin="round" strokeLinecap="round"><path d={d} /></svg>;
}

function Money({ rates, option, earth, sales: marks }: { rates: Rates; option: Option; earth: Earthwork | null; sales: Sales }) {
  const n = (k: keyof Rates) => Number(rates[k]) || 0;
  if (!n("sale")) return <p className="hint">Enter a selling price to see the estimate.</p>;
  const sales = option.plots.reduce((sum, p) => sum + priceOf(p, marks, n("sale"), n("corner")), 0);
  const soil = earth ? earthCost(earth, rates) : 0;
  const cost = n("land") + option.road_sqm * n("road") + soil;
  return (
    <table>
      <tbody>
        <tr><td>Sales</td><td>₹ {fmt(sales)}</td></tr>
        <tr><td>Levelling</td><td>₹ {fmt(soil)}</td></tr>
        <tr><td>All costs entered</td><td>₹ {fmt(cost)}</td></tr>
        <tr className="total"><td>Difference</td><td>₹ {fmt(sales - cost)}</td></tr>
      </tbody>
    </table>
  );
}

function Num({ label, unit, value, min, max, step, onChange }: {
  label: string; unit: string; value: number; min: number; max: number; step: number; onChange: (v: number) => void;
}) {
  return (
    <label className="num">
      <span>{label}</span>
      <input type="number" value={value} min={min} max={max} step={step}
        onChange={(e) => e.target.value !== "" && onChange(Math.min(max, Number(e.target.value)))} />
      <i>{unit}</i>
    </label>
  );
}

function Thumb({ site, option }: { site: Site; option: Option }) {
  const xs = site.boundary.map((p) => p[0]), ys = site.boundary.map((p) => -p[1]);
  const x = Math.min(...xs), y = Math.min(...ys), w = Math.max(...xs) - x, h = Math.max(...ys) - y;
  return (
    <svg viewBox={`${x} ${y} ${w} ${h}`}>
      <path d={pathOf([site.boundary])} fill="#fff" />
      {option.park.map((r, i) => <path key={i} d={pathOf(r)} fill={INK.park} />)}
      {option.amenity.map((r, i) => <path key={i} d={pathOf(r)} fill={INK.amenity} />)}
      {option.roads.map((r, i) => <path key={i} d={pathOf(r)} fill={INK.road} />)}
      {option.plots.map((p) => <path key={p.no} d={pathOf(p.rings)} fill={INK.plot} stroke={INK.plotLine} strokeWidth={w / 300} />)}
    </svg>
  );
}

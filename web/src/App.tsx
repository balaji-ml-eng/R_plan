import type { SceneHighlight, CameraRequest } from "./types";
import type { GeneratedObject, GeometryAction } from "./types";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Chat, { type Message } from "./Chat";
import Home from "./Home";
import Load, { type Progress } from "./Load";
import { INK, fmt, pathOf } from "./draw";
import PlanView from "./PlanView";
import Scene3D, { STAGES, type Cursor, type Layers, type SceneHandle } from "./Scene3D";
import { setTheme, THEMES } from "./themes";
import type { Option, Plan, Settings, Site } from "./types";

const EMPTY_GENERATED: GeneratedObject[] = [];

const START: Settings = {
  plot_size: "30x40", road_width: 9, park_pct: 10, amenity_pct: 5, edge_gap: 1,
  slope_pct: 0.5, max_depth: 2, bulking: 1.15, road_edge: null,
};
const RATES = { sale: "Selling price, ₹ per sq ft", land: "Land cost, ₹ total", road: "Road works, ₹ per m²", cut: "Cutting, ₹ per m³", fill: "Filling, ₹ per m³" };
interface Edit { option: string; no: number; to: "park" | "amenity" | "empty" }
interface Design { settings: Settings; edits: Edit[] }
type Rates = Partial<Record<keyof typeof RATES, string>>;
type View = "3d" | "plan";
type Tab = "data" | "design" | "level" | "services" | "report";
const TABS: [Tab, string, string][] = [
  ["data", "Data", "M12 3 3 8l9 5 9-5ZM3 12l9 5 9-5M3 16l9 5 9-5"],
  ["design", "Design", "M4 4h16v16H4zM10 4v16M10 12h10"],
  ["level", "Levelling", "M3 18c4-9 7-9 9-4s5 4 9-4M3 21h18"],
  ["services", "Services", "M12 3v18M12 4h6v3M7 21h10M15 7h6"],
  ["report", "Report", "M5 3h10l4 4v14H5zM8 12h8M8 16h8M8 8h4"],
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
  const [progress, setProgress] = useState<Progress>("idle");
  const [chatOpen, setChatOpen] = useState(window.innerWidth > 1300);
  const [messages, setMessages] = useState<Message[]>([]);
  const [waiting, setWaiting] = useState(false);
  const [picked, setPicked] = useState<number | null>(null);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [chosen, setChosen] = useState(0);
  const [view, setView] = useState<View>((params.get("view") as View) || "3d");
  const [tab, setTab] = useState<Tab>((params.get("tab") as Tab) || "design");
  const [open, setOpen] = useState(true);
  const [stage, setStage] = useState(params.has("stage") ? Number(params.get("stage")) : 0);
  const [playing, setPlaying] = useState(!params.has("stage"));
  const [stretch, setStretch] = useState(2);
  const [layers, setLayers] = useState<Layers>({ numbers: true, houses: true, contours: true, cutfill: params.has("cutfill"), dimensions: true });
  const [cursor, setCursor] = useState<Cursor | null>(null);
  const [heading, setHeading] = useState(-23);
  const scene = useRef<SceneHandle>(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [rates, setRates] = useState<Rates>({});
  const latest = useRef(0);

  const load = useCallback(async (chosenFiles?: File[]) => {
    setError("");
    setDialog(true);
    setProgress("reading");
    try {
      const body = new FormData();
      chosenFiles?.forEach((f) => body.append("uploads", f));
      const next = await call<Site>(chosenFiles ? "/api/site" : "/api/sample", { method: "POST", body: chosenFiles ? body : undefined });
      setProgress("designing");
      setPlan(null);
      setChosen(0);
      setPicked(null);
      if (!params.has("stage")) { setStage(0); setPlaying(true); }
      setDesign((d) => ({ settings: { ...d.settings, road_edge: null }, edits: [] }));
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
        setChosen((c) => Math.min(c, Math.max(0, next.options.length - 1)));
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

  // A new layout rule renumbers the plots, so plot edits are cleared with it.
  const set = <K extends keyof Settings>(key: K, value: Settings[K]) =>
    change((d) => ({ settings: { ...d.settings, [key]: value }, edits: ["slope_pct", "max_depth", "bulking"].includes(key) ? d.edits : [] }));
  const option = plan?.options[chosen] ?? null;

  const geometryScope = JSON.stringify([
    site?.id,
    chosen,
    design
  ]);

  const [highlight, setHighlight] =
    useState<SceneHighlight>({
      plots: [],
      color: "#1688ff"
    });

  const [cameraRequest, setCameraRequest] =
    useState<CameraRequest | null>(null);

  const [plotFilter, setPlotFilter] =
    useState<number[] | null>(null);

  const [houseFilter, setHouseFilter] =
    useState<number[] | null>(null);

  const [generatedState, setGeneratedState] = useState<{
    scope: string;
    objects: GeneratedObject[];
  }>({ scope: "", objects: [] });

  const generated = generatedState.scope === geometryScope
    ? generatedState.objects
    : EMPTY_GENERATED;

  const visualOption = useMemo(() => {
    if (!option || plotFilter === null) return option;

    return {
      ...option,
      plots: option.plots.filter(
        p => plotFilter.includes(p.no)
      )
    };
  }, [option, plotFilter]);

  const visibleGenerated = useMemo(() => {
    if (plotFilter === null) return generated;

    return generated.filter(
      o => plotFilter.includes(o.plot_no)
    );
  }, [generated, plotFilter]);

  const latestGeometryScope = useRef(geometryScope);
  latestGeometryScope.current = geometryScope;

  useEffect(() => {
    setHouseFilter(null);
    setPlotFilter(null);

    setHighlight({
      plots: [],
      color: "#1688ff"
    });

    setCameraRequest(null);

    setGeneratedState({
      scope: geometryScope,
      objects: []
    });
  }, [geometryScope]);
  const earth = plan?.earthwork ?? null;
  const edge = settings.road_edge ?? site?.default_edge ?? 0;

  const editPlot = (no: number, to: Edit["to"] | "plot") => {
    if (!option) return;
    change((d) => ({ ...d, edits: [...d.edits.filter((e) => !(e.option === option.label && e.no === no)),
      ...(to === "plot" ? [] : [{ option: option.label, no, to }])] }));
    setPicked(null);
  };

  const ask = async (text: string) => {
    if (!site || !option || busy) return;
    setMessages((m) => [...m, { from: "you", text }]);
    setWaiting(true);
    try {
      const result = await call<{ reply: string; actions: any[] }>("/api/chat", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: text, context: {
          plot_numbers: [...option.plots, ...option.edited].map((p) => p.no).sort((a, b) => a - b),
          plots: option.count, settings, areas: option.areas,

          plot_geometry: option.plots.map(p => ({
            no: p.no,
            rings: p.rings
          })),

          generated_objects: generated,
          selected_plot: picked,
          recent_messages: messages.slice(-8),
          earthwork: earth && { cut_m3: earth.cut_m3, fill_m3: earth.fill_m3 }, acres: site.acres,
        } }),
      });
      if (latestGeometryScope.current !== geometryScope) {
        throw new Error(
          "The design changed while AI was planning. Please retry."
        );
      }

      const geometryActions = result.actions.filter(a =>
        ["create_object", "update_object", "delete_object"]
          .includes(a.type)
      ) as GeometryAction[];

      if (geometryActions.length > 0) {
        const action = geometryActions[0];

        setGeneratedState(previous => {
          const objects = previous.scope === geometryScope
            ? previous.objects
            : [];

          let updated: GeneratedObject[];

          if (action.type === "delete_object") {
            updated = objects.filter(o => o.id !== action.id);
          } else {
            updated = [
              ...objects.filter(o => o.id !== action.object.id),
              action.object
            ];
          }

          return {
            scope: geometryScope,
            objects: updated
          };
        });

        setView("3d");
        setPlaying(false);
        setStage(4);
        setLayers(l => ({ ...l, houses: true }));

        setMessages(m => [
          ...m,
          {
            from: "ai",
            text: action.type === "delete_object"
              ? "AI-generated object removed from the scene."
              : `${action.object.name} prepared for 3D display on plot ${action.object.plot_no}.`
          }
        ]);

        return;
      }

      for (const a of result.actions) {
        if (a.type === "highlight") {

          if (
            plotFilter !== null &&
            a.plots.some((no: number) =>
              !plotFilter.includes(no)
            )
          ) {
            setPlotFilter(null);
          }

          setHighlight({
            plots: a.plots,
            color: a.color
          });

          setView("3d");
          setPlaying(false);
          setStage(4);
        }
        else if (a.type === "camera") {

          if (a.mode === "plot") {
            setPlotFilter(null);
            setHouseFilter(null);
            setLayers(l => ({ ...l, houses: true }));
          }

          setView("3d");
          setPlaying(false);
          setStage(4);

          setCameraRequest({
            mode: a.mode,
            plot_no: a.plot_no
          });
        }
        else if (a.type === "filter_plots") {
          setPlotFilter(a.plots);
          setPlaying(false);
          setStage(4);
        }
        else if (a.type === "filter_houses") {
          setHouseFilter(a.plots);
          setView("3d");
          setPlaying(false);
          setStage(4);
          setLayers(l => ({ ...l, houses: true }));
        }
        else if (a.type === "set") set(a.key, a.value);
        else if (a.type === "road_side") {
          const found = site.edges.findIndex((e) => side(e).toLowerCase() === a.value);
          if (found >= 0) set("road_edge", found);
        } else if (a.type === "plot") editPlot(a.no, a.to);
        else if (a.type === "layer") setLayers((l) => ({ ...l, [a.key]: a.value }));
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

  const loader = <Load files={files} setFiles={setFiles} progress={progress} error={error} onCreate={() => load(files)} onSample={() => load()} />;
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
      <Home onLoad={openLoad} onSample={() => load()} busy={progress !== "idle"} />
      {sheet}
    </div>
  );

  const geo = cursor && { lat: site.geo.lat + cursor.y * site.geo.dlat, lon: site.geo.lon + cursor.x * site.geo.dlon };

  return (
    <div className={`app${open ? "" : " closed"}${chatOpen ? " chatting" : ""}`}
      onDragOver={(e) => { e.preventDefault(); if (!dialog && e.dataTransfer.types.includes("Files")) openLoad(); }}
      onDrop={(e) => e.preventDefault()}>
      <div className="map">
        {view === "3d"
          ? (plan && <Scene3D
              highlight={highlight}
              cameraRequest={cameraRequest}
              houseFilter={houseFilter} generated={visibleGenerated} ref={scene} site={site} earth={earth} option={visualOption} stage={stage} layers={layers} stretch={stretch} theme={theme} onPick={setPicked}
              panelWidth={(open ? 312 : 0) - (chatOpen ? 300 : 0)} onCursor={setCursor} onHeading={setHeading} />)
          : <PlanView site={site} option={visualOption} edge={edge} onEdge={(i) => set("road_edge", i)} onPick={setPicked} />}
      </div>

      {open && <aside className="panel">
        <div className="head">
          <div className="brand"><Mark />TerraPlot</div>
          <b>{site.name}</b>
          <span>{fmt(site.acres, 2)} acres · {fmt(site.area_sqm)} m²</span>
        </div>
        <div className="tabs">{TABS.map(([id, name, path]) => (
          <button key={id} className={tab === id ? "on" : ""} onClick={() => setTab(id)}><Icon d={path} />{name}</button>
        ))}</div>
        <div className="body">
          {tab === "data" && <>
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

          {tab === "design" && <>
            <h2>Plot size, feet</h2>
            <div className="seg">{["30x40", "30x50", "40x60"].map((v) =>
              <button key={v} className={settings.plot_size === v ? "on" : ""} onClick={() => set("plot_size", v)}>{v.replace("x", " × ")}</button>)}</div>
            <h2>Rules</h2>
            <Num label="Road width" unit="m" value={settings.road_width} min={6} max={18} step={0.5} onChange={(v) => set("road_width", v)} />
            <Num label="Park" unit="%" value={settings.park_pct} min={0} max={30} step={1} onChange={(v) => set("park_pct", v)} />
            <Num label="Amenity" unit="%" value={settings.amenity_pct} min={0} max={20} step={1} onChange={(v) => set("amenity_pct", v)} />
            <Num label="Gap at boundary" unit="m" value={settings.edge_gap} min={0} max={6} step={0.5} onChange={(v) => set("edge_gap", v)} />
            <h2>Public road side</h2>
            <select value={edge} onChange={(e) => set("road_edge", Number(e.target.value))}>
              {site.edges.map((e, i) => <option key={i} value={i}>{side(e)} side, {fmt(Math.hypot(e[1][0] - e[0][0], e[1][1] - e[0][1]), 1)} m</option>)}
            </select>
            <p className="hint">In the 2D plan you can also click a side of the land.</p>
          </>}

          {tab === "level" && (earth ? <>
            <div className="stats">
              <div><span>Soil to cut</span><b>{fmt(earth.cut_m3)}<i>m³</i></b></div>
              <div><span>Soil to fill</span><b>{fmt(earth.fill_m3)}<i>m³</i></b></div>
            </div>
            <dl>
              <dt>{earth.spare_m3 >= 0 ? "Spare soil" : "Soil to bring in"}</dt><dd>{fmt(Math.abs(earth.spare_m3))} m³</dd>
              <dt>Finished level{earth.steps > 1 ? "s" : ""}</dt><dd>{earth.levels_m.map((l) => fmt(l, 2)).join(", ")} m</dd>
              <dt>Deepest change</dt><dd>{fmt(earth.max_depth_m, 2)} m</dd>
              <dt>Retaining wall</dt><dd>{fmt(earth.wall_length_m)} of {fmt(earth.boundary_m)} m</dd>
            </dl>
            {toggle("cutfill", "Show cut and fill on the land")}
            {layers.cutfill && <div className="ramp"><i /><span>Fill {fmt(earth.max_depth_m, 2)} m</span><span>Cut {fmt(earth.max_depth_m, 2)} m</span></div>}
            <h2>Levelling rules</h2>
            <Num label="Drain slope" unit="%" value={settings.slope_pct} min={0} max={3} step={0.1} onChange={(v) => set("slope_pct", v)} />
            <Num label="Deepest cut or fill" unit="m" value={settings.max_depth} min={0.5} max={6} step={0.5} onChange={(v) => set("max_depth", v)} />
            <Num label="Soil settling factor" unit="×" value={settings.bulking} min={1} max={1.5} step={0.05} onChange={(v) => set("bulking", v)} />
            {earth.steps > 1 && <p className="note">The land is split into {earth.steps} steps. Roads crossing a step need ramps, which are not designed yet.</p>}
            {!earth.within_depth_limit && <p className="note">Even with {earth.steps} steps the change is deeper than your limit.</p>}
          </> : <p className="hint">Add a DTM or LAZ file to level this land.</p>)}

          {tab === "services" && option && <>
            <h2>Services and quantities</h2>
            <table>
              <tbody>{option.services.schedule.map((r) => (
                <tr key={r.item}><td>{r.item}</td><td>{r.qty ? `${fmt(r.qty)} ${r.unit}` : "—"}</td></tr>
              ))}</tbody>
            </table>
            {option.services.missing.length > 0 && <p className="note">No free space for: {option.services.missing.join(", ")}. Make a plot into amenity to add room.</p>}
            <p className="note">Planning positions for budgeting. Pipe sizes, drain gradients, electrical load and plant capacity need an engineer.</p>
          </>}

          {tab === "report" && option && <>
            <h2>Area schedule</h2>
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
            <h2>Money estimate</h2>
            {(Object.keys(RATES) as (keyof typeof RATES)[]).map((k) => (
              <label className="rate" key={k}>{RATES[k]}
                <input type="number" min={0} value={rates[k] ?? ""} onChange={(e) => setRates({ ...rates, [k]: e.target.value })} />
              </label>
            ))}
            <Money rates={rates} option={option} cut={earth?.cut_m3 ?? 0} fill={earth?.fill_m3 ?? 0} />
          </>}
        </div>
        {option && <div className="foot">
          <a className="button primary" href={`/api/export/${site.id}/${chosen}.dxf`}>Download DXF</a>
          <a className="button" href={`/api/export/${site.id}/${chosen}.geojson`}>GeoJSON</a>
        </div>}
      </aside>}
      <button className="collapse" onClick={() => setOpen(!open)} title={open ? "Hide panel" : "Show panel"}><Icon d={open ? "m15 6-6 6 6 6" : "m9 6 6 6-6 6"} /></button>

      <div className="topbar">
        <div className="pill">
          <button className={view === "3d" ? "on" : ""} onClick={() => setView("3d")}>3D scene</button>
          <button className={view === "plan" ? "on" : ""} onClick={() => setView("plan")}>2D plan</button>
        </div>
        <button className="button primary" onClick={openLoad}>Load land data</button>
        <button className="button" onClick={undo} disabled={!history.length}>Undo</button>
        <div className="themes">{THEMES.map((t) => (
          <button key={t.id} title={t.name} className={theme === t.id ? "on" : ""} style={{ background: t.swatch }}
            onClick={() => { setThemeId(setTheme(t.id)); localStorage.setItem("theme", t.id); }} />
        ))}</div>
      </div>

      {option && <div className="kpis">
        <div><b>{option.count}</b><span>plots</span></div>
        <div><b>{fmt(option.saleable_sqm * 10.7639)}</b><span>sq ft to sell</span></div>
        <div><b>{fmt(option.areas[1].pct, 0)}%</b><span>roads</span></div>
        <div><b>{fmt(option.areas[2].pct, 0)}%</b><span>park</span></div>
      </div>}

      {view === "3d" && <div className="tools">
        <button title="Reset view" onClick={() => scene.current?.home()}><span className="compass" style={{ transform: `rotate(${heading}deg)` }}><i />N</span></button>
        <div>
          <button title="Zoom in" onClick={() => scene.current?.zoom(0.8)}><Icon d="M12 5v14M5 12h14" /></button>
          <button title="Zoom out" onClick={() => scene.current?.zoom(1.25)}><Icon d="M5 12h14" /></button>
        </div>
        <button title="Look straight down" onClick={() => scene.current?.top()}><Icon d="M4 4h16v16H4zM4 12h16M12 4v16" /></button>
        <button title="Cut and fill colours" className={layers.cutfill ? "on" : ""} onClick={() => setLayers({ ...layers, cutfill: !layers.cutfill })}><Icon d="M12 3c4 5 6 8 6 11a6 6 0 1 1-12 0c0-3 2-6 6-11Z" /></button>
        <button title="Houses and trees" className={layers.houses ? "on" : ""} onClick={() => setLayers({ ...layers, houses: !layers.houses })}><Icon d="M4 11 12 4l8 7M6 10v10h12V10" /></button>
      </div>}

      <div className="dock">
        {view === "3d" && <div className="stages">
          <button className="play" title="Play" onClick={() => { setStage(0); setPlaying(true); }}><Icon d="M8 5v14l11-7Z" /></button>
          {STAGES.map((name, i) => (
            <button key={name} className={i === stage ? "step on" : i < stage ? "step done" : "step"} onClick={() => { setPlaying(false); setStage(i); }}>
              <i />{name}
            </button>
          ))}
        </div>}
        <div className="options">
          {plan?.options.map((o, i) => (
            <button key={o.label} className={i === chosen ? "on" : ""} onClick={() => setChosen(i)}>
              <Thumb site={site} option={o} />
              <span><b>{o.label}</b><em>{o.count} plots</em><small>{o.areas[0].pct}% plots · {o.areas[1].pct}% roads</small></span>
            </button>
          ))}
        </div>
      </div>

      {(busy || error || plan?.message) && <div className={error || plan?.message ? "toast error" : "toast"}>{error || plan?.message || `${busy}…`}</div>}
      {current && <div className="plotmenu">
        <header><b>Plot {current.no}</b><span>{fmt(current.sqft)} sq ft{currentUse ? ` · now ${currentUse === "empty" ? "empty" : currentUse}` : ""}</span><button onClick={() => setPicked(null)}>×</button></header>
        <div>
          <button className="button" onClick={() => editPlot(current.no, "park")}>Make park</button>
          <button className="button" onClick={() => editPlot(current.no, "amenity")}>Make amenity</button>
          <button className="button" onClick={() => editPlot(current.no, "empty")}>Remove</button>
          {currentUse && <button className="button primary" onClick={() => editPlot(current.no, "plot")}>Restore plot</button>}
        </div>
      </div>}

      {chatOpen
        ? <Chat messages={messages} waiting={waiting} onSend={ask} onClose={() => setChatOpen(false)} />
        : <button className="button primary askai" onClick={() => setChatOpen(true)}>Ask AI to change the design</button>}

      {sheet}

      {cursor?.plot && !current && <div className="readout"><b>Plot {cursor.plot.no}</b><span>{settings.plot_size.replace("x", " × ")} ft</span><span>{fmt(cursor.plot.sqft)} sq ft</span><span>{fmt(cursor.plot.sqft / 10.7639, 1)} m²</span></div>}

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
function side([a, b]: number[][]) {
  const angle = (Math.atan2(-(b[0] - a[0]), b[1] - a[1]) * 180) / Math.PI;
  return ["East", "North", "West", "South"][((Math.round(angle / 90) % 4) + 4) % 4];
}

function Icon({ d }: { d: string }) {
  return <svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinejoin="round" strokeLinecap="round"><path d={d} /></svg>;
}

function Money({ rates, option, cut, fill }: { rates: Rates; option: Option; cut: number; fill: number }) {
  const n = (k: keyof Rates) => Number(rates[k]) || 0;
  if (!n("sale")) return <p className="hint">Enter a selling price to see the estimate.</p>;
  const sales = option.saleable_sqm * 10.7639 * n("sale");
  const cost = n("land") + option.road_sqm * n("road") + cut * n("cut") + fill * n("fill");
  return (
    <table>
      <tbody>
        <tr><td>Sales</td><td>₹ {fmt(sales)}</td></tr>
        <tr><td>Costs entered</td><td>₹ {fmt(cost)}</td></tr>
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

function Mark() {
  return <svg viewBox="0 0 16 16" width="16" height="16"><path d="M1 1h14v14H1zM7 1v14M9 1v14M1 5.5h6M1 10.5h6M9 8h6" fill="none" stroke="currentColor" strokeWidth="1.2" /></svg>;
}

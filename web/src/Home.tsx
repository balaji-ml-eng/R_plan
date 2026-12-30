import "@fontsource/cormorant-garamond/300.css";
import "@fontsource/cormorant-garamond/300-italic.css";
import "@fontsource/cormorant-garamond/400.css";
import { useEffect, useRef, useState } from "react";

/** The chapters of the film, with the second each one starts. */
const STEPS: [number, string, string][] = [
  [0, "The land as it is", "Uneven ground beside the road"],
  [2.4, "Survey read", "Boundary, DTM, DSM, point cloud"],
  [6.8, "Cleared and levelled", "Cut and fill balanced"],
  [12.4, "Layout set out", "Roads, plots, park"],
  [15, "Development planned", "Houses and site services"],
];
const LENGTH = 24;

const HOW = [
  ["Read the survey", "scan", "Add the files of your land. The height of every part of the plot is read, with everything standing on it.",
    [["Boundary", "KML or GeoJSON"], ["Ground height", "DTM GeoTIFF, or LAZ / LAS point cloud"], ["Trees and buildings", "DSM, if you have it"]]],
  ["Level the ground", "level", "The ground is levelled first, before any road or plot is drawn. The choices are compared by cost.",
    [["Soil quantity", "Cut, fill and topsoil, in cubic metres"], ["Rain water", "Levels set from the road and flood height, so water drains away"], ["Site sheet", "Where to cut and where to fill, for your site team"]]],
  ["Set out the layout", "layout", "Roads, house plots, park and amenity land are fitted to the shape of your plot.",
    [["Three choices", "Most land to sell, most plots, or all your sizes"], ["Every plot", "Number, size and area"], ["Easy changes", "Click a plot, or type what you want"]]],
] as const;

const INSIDE = [
  ["Roads", "Carriageway, footpaths and storm water drains"],
  ["Water and sewer", "Supply lines, sewer lines and manholes"],
  ["Power and light", "Street light poles and transformer yard"],
  ["Water harvesting", "Recharge pits and an overhead tank"],
  ["Entrance", "Compound wall, gates and security cabin"],
  ["Shared spaces", "Park, club house and children's play area"],
];

/** What the app works out for the built-in sample land with its default rules. */
const FIGURES = [
  ["0.96", "acres", "Land surveyed"],
  ["16", "plots", "House plots set out"],
  ["20,002", "sq ft", "Land to sell"],
  ["1,503", "m³", "Soil cut"],
  ["1,307", "m³", "Soil filled"],
  ["13", "%", "Kept as park"],
];

/** Fades a section in the first time it is scrolled into view. */
function useReveal() {
  const root = useRef<HTMLElement>(null);
  useEffect(() => {
    const watch = new IntersectionObserver((entries) => entries.forEach((e) => {
      if (e.isIntersecting) { e.target.classList.add("in"); watch.unobserve(e.target); }
    }), { threshold: 0.15 });
    root.current!.querySelectorAll(".reveal").forEach((el) => watch.observe(el));
    return () => watch.disconnect();
  }, []);
  return root;
}

/** The same view before and after, with a divider to drag between them. */
function Compare() {
  const [at, setAt] = useState(50);
  return (
    <figure className="compare reveal">
      <img src="/after.jpg" alt="The same land as a planned layout with houses and roads" />
      <img src="/before.jpg" alt="Uneven land with trees and rock before any work" style={{ clipPath: `inset(0 ${100 - at}% 0 0)` }} />
      <i style={{ left: `${at}%` }} />
      <span className="left">Before</span><span className="right">After</span>
      <input type="range" min="0" max="100" value={at} aria-label="Compare before and after" onChange={(e) => setAt(Number(e.target.value))} />
    </figure>
  );
}

/** Opening page: the product film, what the product does, and the two ways to start. */
export default function Home({ onLoad, onSample, busy, saved }: { onLoad: () => void; onSample: () => void; busy: boolean; saved?: React.ReactNode }) {
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const [time, setTime] = useState(still ? LENGTH : 0);
  const [solid, setSolid] = useState(false);
  const root = useReveal();
  const now = STEPS.reduce((found, [start], i) => (time >= start ? i : found), 0);
  const to = (id: string) => () => document.getElementById(id)?.scrollIntoView({ behavior: still ? "auto" : "smooth" });
  const start = (
    <div className="row">
      <button className="cta" onClick={onSample} disabled={busy}>Try with sample land</button>
      <button className="cta ghost" onClick={onLoad}>Load land data</button>
    </div>
  );
  return (
    <main className="home" ref={root} data-theme="day" onScroll={(e) => setSolid(e.currentTarget.scrollTop > 40)}>
      <nav className={solid ? "solid" : ""}>
        <button className="wordmark" onClick={() => root.current!.scrollTo({ top: 0, behavior: "smooth" })}>Aakar</button>
        <span>
          <button onClick={to("how")}>How it works</button>
          <button onClick={to("drawing")}>The drawing</button>
          <button onClick={to("inside")}>What is planned</button>
        </span>
        <div className="end">
          {saved && <details className="savedmenu"><summary>Saved projects</summary>{saved}</details>}
          <button className="cta" onClick={onLoad}>Load land data</button>
        </div>
      </nav>

      <header className="hero">
        <video src={window.innerWidth * window.devicePixelRatio > 2200 ? "/intro-2k.mp4" : "/intro.mp4"} poster={still ? "/intro.jpg" : "/before.jpg"} muted loop playsInline autoPlay={!still}
          onTimeUpdate={(e) => setTime(e.currentTarget.currentTime)} />
        <div className="words">
          <h1>Where land becomes <em>a neighbourhood.</em></h1>
          <div>
            <p>Give it the survey of one piece of land. It levels the ground, then draws the roads, house plots, park and site services.</p>
            {start}
          </div>
        </div>
        <ol>{STEPS.map(([from, name, detail], i) => {
          const end = STEPS[i + 1]?.[0] ?? LENGTH;
          return (
            <li key={name} className={i === now ? "now" : ""}>
              <i style={{ width: `${Math.min(100, Math.max(0, ((time - from) / (end - from)) * 100))}%` }} />
              <b>{name}</b><span>{detail}</span>
            </li>
          );
        })}</ol>
      </header>

      <section className="intro">
        <div className="heading reveal">
          <h2>Drag across the same piece of land, before and after.</h2>
        </div>
        <Compare />
        <p className="caption">Film and pictures show the built-in sample land. The city, lake, fields and countryside around it are illustrative, and ground heights are exaggerated.</p>
      </section>

      <section className="figures">
        <div className="heading reveal">
          <h2>One acre, fully worked out.</h2>
        </div>
        <dl className="reveal">{FIGURES.map(([value, unit, label]) => (
          <div key={label}><dt>{label}</dt><dd>{value}<i>{unit}</i></dd></div>
        ))}</dl>
        <p className="caption">Figures for the built-in sample land, with 30 × 40 ft plots and 9 m roads. Your land will give its own.</p>
      </section>

      <section id="how">
        {HOW.map(([title, image, text, points], i) => (
          <article key={title} className="chapter">
            <img src={`/${image}.jpg`} alt={title} loading="lazy" />
            <div className="reveal">
              {i === 0 && <h2>Level the land first. Design it second.</h2>}
              <h3>{title}</h3>
              <p>{text}</p>
              <ul>{points.map(([name, detail]) => <li key={name}><b>{name}</b><span>{detail}</span></li>)}</ul>
            </div>
          </article>
        ))}
      </section>

      <section id="drawing" className="drawing">
        <div className="heading reveal">
          <h2>A layout sheet you can take to your surveyor and engineer.</h2>
          <p>Plot numbers and dimensions, road widths, site services and their quantities. Download it as DXF for CAD, or as GeoJSON.</p>
        </div>
        <img className="reveal" src="/plan.jpg" alt="A 2D layout sheet with numbered plots, roads, park and services" loading="lazy" />
      </section>

      <section id="inside" className="inside">
        <div className="heading reveal">
          <h2>More than roads and plots.</h2>
        </div>
        <ul>{INSIDE.map(([name, detail]) => <li key={name} className="reveal"><h3>{name}</h3><p>{detail}</p></li>)}</ul>
        <p className="caption">Service positions are for budgeting and discussion. Engineering design and planning approval need your engineer and the local authority.</p>
      </section>

      <footer>
        <div className="ask">
          <h2>Bring the survey of your land.</h2>
          <p>Or see the whole result first on the built-in sample land.</p>
          {start}
        </div>
        <div className="base">
          <div>
            <h4>Files you bring</h4>
            <ul>
              <li>Boundary: KML or GeoJSON</li>
              <li>Ground: DTM GeoTIFF, or LAZ / LAS</li>
              <li>Surface: DSM (optional)</li>
            </ul>
          </div>
          <div>
            <h4>What you get</h4>
            <ul>
              <li>Layout drawing as DXF for CAD</li>
              <li>Layout as GeoJSON</li>
              <li>Area schedule and cost estimate</li>
            </ul>
          </div>
          <div>
            <h4>On this page</h4>
            <ul>
              <li><button onClick={to("how")}>How it works</button></li>
              <li><button onClick={to("drawing")}>The drawing</button></li>
              <li><button onClick={to("inside")}>What is planned</button></li>
            </ul>
          </div>
          <span>Aakar · Land development planning</span>
        </div>
      </footer>
    </main>
  );
}

import "@fontsource/cormorant-garamond/300.css";
import "@fontsource/cormorant-garamond/400.css";
import "@fontsource/cormorant-garamond/400-italic.css";
import { useState } from "react";

/** The chapters of the film, with the second each one starts. */
const STEPS: [number, string, string][] = [
  [0, "Survey data loaded", "Boundary, DTM, DSM, point cloud"],
  [4.6, "Ground read", "Surface and existing trees"],
  [7.2, "Land levelled", "Cut and fill balanced"],
  [11.2, "Layout set out", "Roads, plots, park"],
  [15.2, "Development planned", "Houses and site services"],
];
const LENGTH = 24;

/** Opening page: the product film, with the two ways to start. */
export default function Home({ onLoad, onSample, busy }: { onLoad: () => void; onSample: () => void; busy: boolean }) {
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const [time, setTime] = useState(still ? LENGTH : 0);
  const now = STEPS.reduce((found, [start], i) => (time >= start ? i : found), 0);
  return (
    <main className="home" data-theme="day">
      <video src="/intro.mp4" poster={still ? "/intro.jpg" : undefined} muted loop playsInline autoPlay={!still}
        onTimeUpdate={(e) => setTime(e.currentTarget.currentTime)} />
      <header className="brand">
        <span><b>TerraPlot</b><small>Land development planning</small></span>
      </header>
      <section>
        <h1><span>Where land becomes</span> <em>a neighbourhood.</em></h1>
        <p>From the survey of one piece of land to a finished layout: ground levels, roads, house plots, park and site services, drawn for you.</p>
        <div className="row">
          <button className="button primary" onClick={onLoad}>Load land data</button>
          <button className="button" onClick={onSample} disabled={busy}>Try with sample land</button>
        </div>
      </section>
      <ol>{STEPS.map(([start, name, detail], i) => {
        const end = STEPS[i + 1]?.[0] ?? LENGTH;
        return (
          <li key={name} className={i === now ? "now" : i < now ? "done" : ""}>
            <i style={{ width: `${Math.min(100, Math.max(0, ((time - start) / (end - start)) * 100))}%` }} />
            <b>{name}</b><span>{detail}</span>
          </li>
        );
      })}</ol>
    </main>
  );
}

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
        <svg viewBox="0 0 16 16" width="20" height="20"><path d="M1 1h14v14H1zM7 1v14M9 1v14M1 5.5h6M1 10.5h6M9 8h6" fill="none" stroke="currentColor" strokeWidth="1.2" /></svg>
        TerraPlot
      </header>
      <section>
        <h1>Level the land,<br />then plan it.</h1>
        <p>Give it the survey of one piece of land. It works out the finished ground, the roads, the house plots and the park.</p>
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

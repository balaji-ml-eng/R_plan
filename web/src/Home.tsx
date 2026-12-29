const STEPS = ["Add the survey files", "The land is levelled", "Roads, plots and park are drawn"];

/** Opening page: the product film, with the two ways to start. */
export default function Home({ onLoad, onSample, busy }: { onLoad: () => void; onSample: () => void; busy: boolean }) {
  return (
    <main className="home" data-theme="night">
      <video src="/intro.mp4" poster="/intro.jpg" muted loop playsInline autoPlay={!matchMedia("(prefers-reduced-motion: reduce)").matches} />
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
      <ol>{STEPS.map((s) => <li key={s}>{s}</li>)}</ol>
    </main>
  );
}

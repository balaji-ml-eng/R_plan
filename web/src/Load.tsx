import { useState } from "react";

export type Progress = "idle" | "reading" | "designing";

/** What each selected file will be used for, decided the same way as the server. */
function role(name: string) {
  const low = name.toLowerCase(), ext = low.slice(low.lastIndexOf(".") + 1);
  if (["kml", "geojson", "json"].includes(ext)) return "Boundary";
  if (ext === "laz" || ext === "las") return "Point cloud";
  if ((ext === "tif" || ext === "tiff") && low.includes("dsm")) return "Surface (DSM)";
  if ((ext === "tif" || ext === "tiff") && (low.includes("dtm") || low.includes("dem"))) return "Ground (DTM)";
  if ((ext === "tif" || ext === "tiff") && low.includes("ortho")) return "Aerial photo";
  return null;
}

interface Props {
  files: File[]; setFiles: (f: File[]) => void; epsg: string; setEpsg: (v: string) => void;
  progress: Progress; error: string; onCreate: () => void; onSample: () => void;
}

export default function Load({ files, setFiles, epsg, setEpsg, progress, error, onCreate, onSample }: Props) {
  const [over, setOver] = useState(false);
  const roles: (string | null)[] = files.map((f) => role(f.name));
  const has = (r: string) => roles.includes(r);
  const ready = has("Boundary") && roles.every(Boolean);
  const add = (list: FileList | null) => {
    if (list?.length) setFiles([...files.filter((f) => !Array.from(list).some((n) => n.name === f.name)), ...Array.from(list)]);
  };
  const busy = progress !== "idle";
  const steps = ["Read the survey files", "Level the land and draw layouts", "Show it in 3D"];
  const at = progress === "reading" ? 0 : 1;

  return (
    <>
      <label className={over ? "drop over" : "drop"}
        onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); e.stopPropagation(); setOver(false); add(e.dataTransfer.files); }}>
        <svg viewBox="0 0 24 24" width="30" height="30" fill="none" stroke="currentColor" strokeWidth="1.5"><path d="M12 16V4m0 0L7 9m5-5 5 5M4 16v4h16v-4" /></svg>
        <b>Drop your land files here</b>
        <span>or click to choose: KML, DTM, DSM, LAZ, ortho</span>
        <input type="file" multiple hidden accept=".kml,.geojson,.json,.tif,.tiff,.laz,.las" onChange={(e) => { add(e.target.files); e.target.value = ""; }} />
      </label>
      <div className="needs">
        <span className={has("Boundary") ? "got" : ""}>Boundary <i>required</i></span>
        <span className={has("Ground (DTM)") || has("Point cloud") ? "got" : ""}>Ground <i>DTM or LAZ</i></span>
        <span className={has("Surface (DSM)") ? "got" : ""}>Surface <i>optional</i></span>
      </div>
      {files.length > 0 && <ul className="files">
        {files.map((f, i) => (
          <li key={f.name}>
            <em className={roles[i] ? "" : "bad"}>{roles[i] ?? "Not usable"}</em>{f.name}
            <button onClick={() => setFiles(files.filter((x) => x !== f))} title="Remove">×</button>
          </li>
        ))}
      </ul>}
      {roles.some((r) => !r) && <p className="note">Put “dtm”, “dsm” or “ortho” in a GeoTIFF file name. ECW photos must be saved as GeoTIFF first.</p>}
      {has("Point cloud") && <label className="epsg">Coordinate system of the point cloud (EPSG)
        <input inputMode="numeric" value={epsg} onChange={(e) => setEpsg(e.target.value.replace(/\D/g, ""))} placeholder="only if the file has none" />
      </label>}
      {busy && <ol className="progress">{steps.map((s, i) => <li key={s} className={i < at ? "done" : i === at ? "now" : ""}>{s}</li>)}</ol>}
      {error && <p className="error">{error}</p>}
      <div className="row">
        <button className="button primary" disabled={!ready || busy} onClick={onCreate}>Create design</button>
        <button className="button" disabled={busy} onClick={onSample}>Try with sample land</button>
      </div>
    </>
  );
}

import { useEffect, useRef, useState } from "react";

const API = import.meta.env.VITE_API_URL || "http://localhost:8000";
const WS_URL = API.replace(/^http/, "ws") + "/ws";

const SOURCES = [
  { label: "Video file: traffic.mp4", kind: "video", value: "traffic.mp4" },
  { label: "Video file: traffic1.mp4", kind: "video", value: "traffic1.mp4" },
  { label: "Live camera stream (RTSP)", kind: "rtsp", value: "rtsp://127.0.0.1:8554/traffic" },
];
const COLOURS = ["white", "black", "grey", "red", "blue", "green", "yellow", "orange", "brown"];
const TYPES = ["car", "motorcycle", "bus", "truck"];

const COLOUR_CSS = {
  white: "#ffffff", black: "#25303b", grey: "#9aa5b1", gray: "#9aa5b1", silver: "#c5ccd3",
  red: "#e04b4b", blue: "#2f6fed", green: "#2fa66a", yellow: "#f5c211", orange: "#f08a24",
  brown: "#8d6244", unknown: "#d5dce4",
};

/* ---------- small vehicle icons ---------- */
const svgProps = {
  viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 1.7,
  strokeLinecap: "round", strokeLinejoin: "round", className: "icon", "aria-hidden": true,
};
const CarIcon = () => (
  <svg {...svgProps}><path d="M3.5 15.5h17v-3.2a2 2 0 0 0-.4-1.2L18 7.5H6l-2.1 3.6a2 2 0 0 0-.4 1.2z" /><circle cx="7.5" cy="17.5" r="1.7" /><circle cx="16.5" cy="17.5" r="1.7" /></svg>
);
const TruckIcon = () => (
  <svg {...svgProps}><path d="M2 7h11v9H2z" /><path d="M13 10h4l3 3v3h-7z" /><circle cx="6" cy="17.5" r="1.7" /><circle cx="17" cy="17.5" r="1.7" /></svg>
);
const BusIcon = () => (
  <svg {...svgProps}><rect x="3" y="4" width="18" height="13" rx="2" /><path d="M3 11h18M12 4v7" /><circle cx="7.5" cy="19" r="1.5" /><circle cx="16.5" cy="19" r="1.5" /></svg>
);
const BikeIcon = () => (
  <svg {...svgProps}><circle cx="6" cy="16" r="3" /><circle cx="18" cy="16" r="3" /><path d="M6 16l4-7h4l4 7M10 9l2 7" /></svg>
);
function VehicleIcon({ type }) {
  const t = String(type || "").toLowerCase();
  if (t.includes("motor") || t.includes("bike")) return <BikeIcon />;
  if (t.includes("bus")) return <BusIcon />;
  if (t.includes("truck")) return <TruckIcon />;
  return <CarIcon />;
}

/* ---------- helpers that tolerate different response shapes ---------- */
function deepFind(obj, names, depth = 0) {
  if (!obj || typeof obj !== "object" || depth > 4) return undefined;
  for (const k of Object.keys(obj)) if (names.includes(k.toLowerCase())) return obj[k];
  for (const k of Object.keys(obj)) {
    const v = deepFind(obj[k], names, depth + 1);
    if (v !== undefined) return v;
  }
  return undefined;
}

function toPairs(v) {
  if (!v) return [];
  let out = [];
  if (Array.isArray(v)) {
    out = v.filter(Boolean).map((it) => {
      if (Array.isArray(it)) return [String(it[0]), Number(it[1])];
      const name = it.name ?? it.label ?? it.colour ?? it.color ?? it.vehicle_type ?? it.type ?? it.direction ?? it.key;
      const count = it.count ?? it.value ?? it.n ?? it.total;
      return [String(name), Number(count)];
    });
  } else if (typeof v === "object") {
    out = Object.entries(v).map(([k, c]) => [
      k,
      Number(c !== null && typeof c === "object" ? c.count ?? c.value ?? 0 : c),
    ]);
  }
  return out.filter(([n, c]) => n !== "undefined" && Number.isFinite(c) && c > 0).sort((a, b) => b[1] - a[1]);
}

const fmt = (v) => (v === undefined || v === null || v === "" ? "–" : typeof v === "number" ? v.toLocaleString() : String(v));

function cropUrl(ev) {
  const keys = Object.keys(ev);
  const key = keys.find((k) => /crop/i.test(k) && /url|path|file/i.test(k)) || keys.find((k) => /crop/i.test(k));
  const v = key && ev[key];
  if (!v) return null;
  const s = String(v);
  if (/^https?:/i.test(s)) return s;
  if (s.startsWith("/")) return API + s;
  return `${API}/crops/${s.split(/[\\/]/).pop()}`;
}

function timeText(ts) {
  if (!ts) return "–";
  const d = new Date(ts);
  return Number.isNaN(d.getTime()) ? String(ts) : d.toLocaleTimeString();
}

async function errorText(r) {
  const t = await r.text();
  try {
    const j = JSON.parse(t);
    const d = j.detail ?? j;
    return typeof d === "string" ? d : JSON.stringify(d);
  } catch {
    return t.slice(0, 300) || `HTTP ${r.status}`;
  }
}

/* ---------- start/stop: read the backend's own API description ---------- */
const resolveRef = (spec, s) => {
  if (s && s.$ref) return spec.components?.schemas?.[s.$ref.split("/").pop()] || {};
  return s || {};
};
function findOp(spec, method, re) {
  for (const [path, item] of Object.entries(spec.paths || {})) {
    if (item[method] && re.test(path)) return { path, op: item[method] };
  }
  return null;
}
function valueFor(name, sch, src) {
  const n = name.toLowerCase();
  const isRtsp = src.kind === "rtsp";
  const en = sch?.enum || (sch?.anyOf || []).flatMap((s) => s.enum || []);
  if (/(type|kind|mode)/.test(n)) {
    if (en && en.length) {
      const re = isRtsp ? /rtsp|live|stream|camera/i : /video|file|mp4/i;
      return en.find((e) => re.test(String(e))) ?? en[0];
    }
    return src.kind;
  }
  if (/(source|src|input|url|path|video|file|stream|uri)/.test(n)) return src.value;
  return undefined;
}
function buildRequest(spec, found, src) {
  const body = {};
  const query = new URLSearchParams();
  const sch = resolveRef(spec, found.op.requestBody?.content?.["application/json"]?.schema);
  for (const [name, raw] of Object.entries(sch.properties || {})) {
    const v = valueFor(name, resolveRef(spec, raw), src);
    if (v !== undefined) body[name] = v;
  }
  for (const p of found.op.parameters || []) {
    if (p.in !== "query") continue;
    const v = valueFor(p.name, resolveRef(spec, p.schema), src);
    if (v !== undefined) query.set(p.name, v);
  }
  if (!Object.keys(body).length && !query.toString()) {
    body.source = src.value;
    body.kind = src.kind;
  }
  return { body, query };
}

/* ---------- UI pieces ---------- */
function Bars({ pairs, colour }) {
  if (!pairs.length) return <p className="empty">Nothing counted yet. Start a session to see results.</p>;
  const max = Math.max(...pairs.map((p) => p[1]), 1);
  return (
    <ul className="bars">
      {pairs.map(([name, count]) => (
        <li key={name}>
          <span className="bar-label">
            {colour && <i className="dot" style={{ background: COLOUR_CSS[name.toLowerCase()] || COLOUR_CSS.unknown }} />}
            {name}
          </span>
          <div className="bar-track"><div className="bar-fill" style={{ width: `${(count / max) * 100}%` }} /></div>
          <b>{count}</b>
        </li>
      ))}
    </ul>
  );
}

export default function App() {
  const [srcIdx, setSrcIdx] = useState(0);
  const [srcValue, setSrcValue] = useState(SOURCES[0].value);
  const [health, setHealth] = useState(null);
  const [online, setOnline] = useState(true);
  const [live, setLive] = useState(null);
  const [stats, setStats] = useState(null);
  const [events, setEvents] = useState([]);
  const [fColour, setFColour] = useState("");
  const [fType, setFType] = useState("");
  const [fDir, setFDir] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState(null);
  const [streamKey, setStreamKey] = useState(0);
  const specRef = useRef(null);

  /* live updates over WebSocket (reconnects by itself) */
  useEffect(() => {
    let ws, timer, closed = false;
    const connect = () => {
      ws = new WebSocket(WS_URL);
      ws.onmessage = (e) => { try { setLive(JSON.parse(e.data)); } catch { /* ignore */ } };
      ws.onclose = () => { if (!closed) timer = setTimeout(connect, 2000); };
    };
    connect();
    return () => { closed = true; clearTimeout(timer); if (ws) ws.close(); };
  }, []);

  /* health and stats polling */
  useEffect(() => {
    let stop = false;
    const tick = async () => {
      try {
        const r = await fetch(`${API}/api/health`);
        const d = await r.json();
        if (!stop) { setHealth(d); setOnline(true); }
      } catch { if (!stop) setOnline(false); }
      try {
        const r = await fetch(`${API}/api/stats`);
        if (r.ok) { const d = await r.json(); if (!stop) setStats(d); }
      } catch { /* ignore */ }
    };
    tick();
    const id = setInterval(tick, 2000);
    return () => { stop = true; clearInterval(id); };
  }, []);

  /* events table */
  useEffect(() => {
    let stop = false;
    const load = async () => {
      try {
        const q = new URLSearchParams({ limit: "25" });
        if (fColour) q.set("colour", fColour);
        if (fType) q.set("vehicle_type", fType);
        if (fDir) q.set("direction", fDir);
        const r = await fetch(`${API}/api/events?${q}`);
        if (!r.ok) return;
        const d = await r.json();
        const list = Array.isArray(d) ? d : d.events || d.items || [];
        if (!stop) setEvents(list);
      } catch { /* ignore */ }
    };
    load();
    const id = setInterval(load, 3000);
    return () => { stop = true; clearInterval(id); };
  }, [fColour, fType, fDir]);

  const sources = [live, stats, health];
  const get = (names) => {
    for (const s of sources) {
      const v = deepFind(s, names);
      if (v !== undefined && v !== null) return v;
    }
    return undefined;
  };

  const status = String(health?.ai_engine ?? get(["status", "state"]) ?? "idle");
  const running = !["idle", "stopped", "offline", "error"].includes(status.toLowerCase());
  const congestion = String(get(["congestion", "congestion_level"]) ?? "").toUpperCase();
  const congClass = congestion === "HIGH" ? "bad" : congestion === "MEDIUM" ? "mid" : "good";
  const fps = get(["fps"]);
  const latency = get(["latency_ms", "latency"]);
  const alertsRaw = get(["alerts"]);
  const alerts = Array.isArray(alertsRaw)
    ? alertsRaw.slice(0, 6).map((a) => (typeof a === "string" ? a : a?.message ?? a?.text ?? JSON.stringify(a)))
    : [];

  const kpis = [
    { label: "Counted, all time", value: fmt(get(["total_all_time", "total_counted", "total_count", "all_time", "total"])) },
    { label: "Entering (IN)", value: fmt(get(["in_count", "in_session", "count_in", "in_this_session", "in"])) },
    { label: "Leaving (OUT)", value: fmt(get(["out_count", "out_session", "count_out", "out_this_session", "out"])) },
    { label: "Vehicles in view", value: fmt(get(["in_view", "vehicles_in_view", "active_tracks", "active", "tracks", "current"])) },
    { label: "Traffic level", value: congestion || "–", cls: congestion ? congClass : "" },
    { label: "Speed of analysis", value: fps !== undefined ? `${Number(fps).toFixed(1)} fps` : "–", sub: latency ? `${Math.round(latency)} ms per frame` : "" },
  ];

  /* actions */
  async function discover() {
    if (specRef.current) return specRef.current;
    const r = await fetch(`${API}/openapi.json`);
    if (!r.ok) throw new Error("Could not read the backend's API description.");
    specRef.current = await r.json();
    return specRef.current;
  }

  async function startSession() {
    setBusy(true);
    setNotice(null);
    try {
      const spec = await discover();
      const found = findOp(spec, "post", /start/i);
      if (!found) throw new Error("The backend has no start endpoint.");
      const src = { kind: SOURCES[srcIdx].kind, value: srcValue.trim() || SOURCES[srcIdx].value };
      const { body, query } = buildRequest(spec, found, src);
      const hasBody = Object.keys(body).length > 0;
      const url = `${API}${found.path}${query.toString() ? "?" + query : ""}`;
      const r = await fetch(url, {
        method: "POST",
        headers: hasBody ? { "Content-Type": "application/json" } : {},
        body: hasBody ? JSON.stringify(body) : undefined,
      });
      if (!r.ok) throw new Error(await errorText(r));
      setStreamKey(Date.now());
      setNotice({ type: "ok", text: "Session started. The first frames can take a few seconds while the model loads." });
    } catch (e) {
      setNotice({ type: "bad", text: `Could not start: ${e.message}` });
    }
    setBusy(false);
  }

  async function stopSession() {
    setBusy(true);
    setNotice(null);
    try {
      const spec = await discover();
      const found = findOp(spec, "post", /stop/i);
      if (!found) throw new Error("The backend has no stop endpoint.");
      const r = await fetch(`${API}${found.path}`, { method: "POST" });
      if (!r.ok) throw new Error(await errorText(r));
      setNotice({ type: "ok", text: "Session stopped." });
    } catch (e) {
      setNotice({ type: "bad", text: `Could not stop: ${e.message}` });
    }
    setBusy(false);
  }

  async function exportCsv() {
    let rows = events;
    try {
      const q = new URLSearchParams({ limit: "1000" });
      if (fColour) q.set("colour", fColour);
      if (fType) q.set("vehicle_type", fType);
      if (fDir) q.set("direction", fDir);
      const r = await fetch(`${API}/api/events?${q}`);
      if (r.ok) {
        const d = await r.json();
        const list = Array.isArray(d) ? d : d.events || d.items;
        if (Array.isArray(list)) rows = list;
      }
    } catch { /* use the rows already on screen */ }
    if (!rows.length) { setNotice({ type: "warn", text: "There are no events to export yet." }); return; }
    const cols = Object.keys(rows[0]);
    const esc = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;
    const csv = [cols.join(","), ...rows.map((r) => cols.map((c) => esc(r[c])).join(","))].join("\r\n");
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
    a.download = "traffiq_events.csv";
    a.click();
    URL.revokeObjectURL(a.href);
  }

  const problem = !online
    ? "Cannot reach the backend on port 8000. Start it, then this page will reconnect by itself."
    : health && health.database === false
    ? "The database is not reachable, so events cannot be saved or listed. Check that the traffiq-postgres container is running."
    : "";

  return (
    <div className="page">
      <header className="top">
        <div className="brand">
          <span className="brand-mark"><CarIcon /></span>
          <div>
            <h1>TRAFFIQ</h1>
            <p>Real-Time Vehicle Analytics Pipeline</p>
          </div>
        </div>
      </header>
      <div className="lane" aria-hidden="true" />

      <main>
        {problem && <div className="banner bad">{problem}</div>}

        <section className="card controls">
          <label className="field">
            <span>Video source</span>
            <select
              value={srcIdx}
              onChange={(e) => { const i = Number(e.target.value); setSrcIdx(i); setSrcValue(SOURCES[i].value); }}
            >
              {SOURCES.map((s, i) => <option key={s.label} value={i}>{s.label}</option>)}
            </select>
          </label>
          <label className="field grow">
            <span>Source address</span>
            <input value={srcValue} onChange={(e) => setSrcValue(e.target.value)} spellCheck="false" />
          </label>
          <div className="actions">
            <button className="btn primary" onClick={startSession} disabled={busy}>Start counting</button>
            <button className="btn" onClick={stopSession} disabled={busy || !running}>Stop</button>
          </div>
          {notice && <p className={`notice ${notice.type}`}>{notice.text}</p>}
        </section>

        <div className="main-grid">
          <section className="card video-card">
            <div className="card-head">
              <h2>Live camera view</h2>
              <span className={`badge ${running ? "live" : ""}`}>{running ? "Live" : "Idle"}</span>
            </div>
            <div className="video">
              {running ? (
                <img src={`${API}/api/video?t=${streamKey}`} alt="Annotated live traffic feed" />
              ) : (
                <div className="video-empty">
                  <CarIcon />
                  <p>No session running</p>
                  <small>Pick a source above and press Start counting.</small>
                </div>
              )}
            </div>
          </section>

          <section className="kpis">
            {kpis.map((k) => (
              <div className="kpi" key={k.label}>
                <strong className={k.cls || ""}>{k.value}</strong>
                <span>{k.label}</span>
                {k.sub && <small>{k.sub}</small>}
              </div>
            ))}
          </section>
        </div>

        <div className="trio">
          <section className="card">
            <h2>Colours</h2>
            <Bars pairs={toPairs(get(["by_colour", "by_color", "colours", "colors"]))} colour />
          </section>
          <section className="card">
            <h2>Vehicle types</h2>
            <Bars pairs={toPairs(get(["by_type", "by_vehicle_type", "types", "vehicle_types"]))} />
          </section>
          <section className="card">
            <h2>Direction</h2>
            <Bars pairs={toPairs(get(["by_direction", "directions"]))} />
          </section>
        </div>

        <section className="card">
          <h2>Alerts</h2>
          {alerts.length ? (
            <ul className="alerts">{alerts.map((a, i) => <li key={i}>{a}</li>)}</ul>
          ) : (
            <p className="empty">All clear. Alerts for low speed or a lost stream will appear here.</p>
          )}
        </section>

        <section className="card">
          <div className="card-head wrap">
            <h2>Recent vehicles</h2>
            <div className="filters">
              <select value={fColour} onChange={(e) => setFColour(e.target.value)} aria-label="Filter by colour">
                <option value="">Any colour</option>
                {COLOURS.map((c) => <option key={c} value={c}>{c}</option>)}
              </select>
              <select value={fType} onChange={(e) => setFType(e.target.value)} aria-label="Filter by type">
                <option value="">Any type</option>
                {TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
              </select>
              <select value={fDir} onChange={(e) => setFDir(e.target.value)} aria-label="Filter by direction">
                <option value="">Both directions</option>
                <option value="IN">IN</option>
                <option value="OUT">OUT</option>
              </select>
              <button className="btn" onClick={exportCsv}>Download CSV</button>
            </div>
          </div>

          <div className="table-wrap">
            <table>
              <thead>
                <tr><th>Photo</th><th>Track ID</th><th>Type</th><th>Colour</th><th>Direction</th><th>Confidence</th><th>Time</th></tr>
              </thead>
              <tbody>
                {events.length === 0 && (
                  <tr><td colSpan="7" className="empty-row">No vehicles recorded yet. Start a session and they will appear here.</td></tr>
                )}
                {events.map((ev, i) => {
                  const type = ev.vehicle_type ?? ev.type;
                  const colour = ev.colour ?? ev.color;
                  const dir = String(ev.direction ?? "").toUpperCase();
                  const conf = Number(ev.confidence);
                  const img = cropUrl(ev);
                  return (
                    <tr key={ev.id ?? `${ev.vehicle_id}-${i}`}>
                      <td>
                        {img ? (
                          <img className="thumb" src={img} alt="" onError={(e) => { e.currentTarget.style.visibility = "hidden"; }} />
                        ) : <span className="thumb ph"><VehicleIcon type={type} /></span>}
                      </td>
                      <td>#{ev.vehicle_id ?? ev.track_id ?? "–"}</td>
                      <td><span className="type"><VehicleIcon type={type} />{type ?? "–"}</span></td>
                      <td>
                        <span className="type">
                          <i className="dot" style={{ background: COLOUR_CSS[String(colour).toLowerCase()] || COLOUR_CSS.unknown }} />
                          {colour ?? "–"}
                        </span>
                      </td>
                      <td><span className={`dir ${dir === "IN" ? "in" : "out"}`}>{dir || "–"}</span></td>
                      <td>{Number.isFinite(conf) ? `${Math.round(conf <= 1 ? conf * 100 : conf)}%` : "–"}</td>
                      <td>{timeText(ev.event_ts ?? ev.created_at ?? ev.timestamp)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      </main>
    </div>
  );
}
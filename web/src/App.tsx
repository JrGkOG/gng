import { useEffect, useRef, useState } from "react";
import { Fetched, get, ProfileResult, Results, RunRecord, RunSummary, timeline } from "./api";

const POLL_MS = 3000;

function usePoll<T>(path: string | null): Fetched<T> | null {
  const [value, setValue] = useState<Fetched<T> | null>(null);
  useEffect(() => {
    if (!path) return setValue(null);
    let live = true;
    const tick = async () => { const v = await get<T>(path); if (live) setValue(v); };
    tick();
    const id = setInterval(tick, POLL_MS);
    return () => { live = false; clearInterval(id); };
  }, [path]);
  return value;
}

/** Soft light that follows the pointer. Pure decoration. */
function CursorGlow() {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const move = (e: PointerEvent) => ref.current?.style.setProperty("transform", `translate(${e.clientX}px, ${e.clientY}px)`);
    window.addEventListener("pointermove", move);
    return () => window.removeEventListener("pointermove", move);
  }, []);
  return <div ref={ref} className="glow" aria-hidden />;
}

function Marquee() {
  const text = "SIMULATED TRAFFIC ✶ NOT REAL USERS ✶ SAMPLE SERVICE ON KIND ✶ ";
  return (
    <div className="marquee" role="note" aria-label="Simulated traffic: generated requests against a sample service, not real users.">
      <div className="marquee-track" aria-hidden>{text.repeat(6)}</div>
    </div>
  );
}

const Err = ({ error }: { error: string }) => <p className="err">⚠ {error}</p>;

const MODE_HUE: Record<string, string> = {
  none: "var(--red)", prestop_sleep: "var(--sky)", sleep_then_drain: "var(--lime)", drain_then_exit: "var(--pink)",
};
const hue = (mode: string) => MODE_HUE[mode] ?? "var(--fg)";

function Hero({ runs }: { runs: RunSummary[] }) {
  const total = runs.reduce((n, r) => n + r.requests_total, 0);
  const lost = runs.reduce((n, r) => n + r.requests_failed + r.requests_unobserved, 0);
  return (
    <header className="hero">
      <p className="kicker">Kubernetes shutdown lab · Flagsmith decides at preStop</p>
      <h1>
        Every rollout <em>drops</em> someone.<br />
        <span className="outline">Find who.</span>
      </h1>
      <div className="stats">
        <Stat label="runs" value={runs.length} />
        <Stat label="requests offered" value={total} />
        <Stat label="lost (failed + not observed)" value={lost} warn={lost > 0} />
      </div>
    </header>
  );
}

const Stat = ({ label, value, warn }: { label: string; value: number; warn?: boolean }) => (
  <div className={`stat ${warn ? "warn" : ""}`}><b>{value}</b><span>{label}</span></div>
);

function RunCard({ r, active, onPick }: { r: RunSummary; active: boolean; onPick: () => void }) {
  const ok = r.requests_total ? r.requests_completed / r.requests_total : 0;
  return (
    <button className={`card ${active ? "active" : ""}`} onClick={onPick} style={{ ["--c" as string]: hue(r.assigned_mode) }}>
      <div className="card-top">
        <span className={`dot state-${r.state}`} />{r.state}
        {r.synthetic && <span className="tag">synthetic</span>}
      </div>
      <h3>{r.run_id}</h3>
      <p className="mono">{r.profile} → <span style={{ color: "var(--c)" }}>{r.assigned_mode}</span></p>
      <div className="bar"><i style={{ width: `${ok * 100}%` }} /></div>
      <p className="mono small">{r.requests_completed} ok · {r.requests_failed} failed · {r.requests_unobserved} not observed</p>
    </button>
  );
}

function Timeline({ run }: { run: RunRecord }) {
  const rows = timeline(run);
  const seen = rows.filter((t) => t.offset_ms !== null).map((t) => t.offset_ms as number);
  const max = Math.max(1, ...seen);
  return (
    <section className="panel reveal">
      <div className="panel-head">
        <h2><span className="num">02</span> Timeline <em>{run.run_id}</em></h2>
        {run.synthetic && <span className="tag">synthetic fixture · not a measured run</span>}
      </div>
      <p className="mono small">identity {run.assignment.identity} · assigned <b style={{ color: hue(run.assignment.assigned_mode) }}>{run.assignment.assigned_mode}</b> · seed {run.seed}</p>
      {run.errors.map((e) => <Err key={e} error={e} />)}
      {run.exclusions.length > 0 && <p className="mono small">excluded: {run.exclusions.join("; ")}</p>}
      <div className="track">
        <div className="rail" />
        {rows.map((t, i) => t.offset_ms === null ? null : (
          <div key={i} className={`pin ${t.kind}`} style={{ left: `${(t.offset_ms / max) * 100}%` }} title={t.label}>
            <span className="pin-label">{t.label}</span>
          </div>
        ))}
        <span className="axis left">0 ms</span><span className="axis right">{max} ms</span>
      </div>
      <ol className="events">
        {rows.map((t, i) => (
          <li key={i} className={t.kind}>
            <code>{t.offset_ms === null ? "not observed" : `${t.offset_ms} ms`}</code><span>{t.label}</span>
          </li>
        ))}
      </ol>
    </section>
  );
}

function Profile({ p }: { p: ProfileResult }) {
  const most = Math.max(1, ...p.arms.map((a) => a.runs));
  return (
    <article className="profile">
      <div className="verdict" data-d={p.decision}>
        <span className="mono small">{p.profile}</span>
        <strong>{p.decision}</strong>
        {p.winner_mode && <span>→ {p.winner_mode}</span>}
      </div>
      <p className="reason">{p.decision_reason}</p>
      <div className="arms">
        {p.arms.map((a) => (
          <div key={a.mode} className="arm" style={{ ["--c" as string]: hue(a.mode) }}>
            <div className="arm-name mono">{a.mode}</div>
            <div className="arm-bar"><i style={{ width: `${(a.runs / most) * 100}%` }} /><s style={{ width: `${(a.eligible_runs / most) * 100}%` }} /></div>
            <div className="mono small">{a.eligible_runs}/{a.runs} eligible · {a.dropped_requests} dropped</div>
          </div>
        ))}
      </div>
      <dl className="meta mono small">
        <dt>native statistics</dt><dd>{p.native_statistics ? JSON.stringify(p.native_statistics) : "not available from Flagsmith"}</dd>
        <dt>guardrail source</dt><dd>{p.guardrail_source ?? "none"}</dd>
        <dt>tie-break</dt><dd>{p.tie_break ?? "none"}</dd>
      </dl>
    </article>
  );
}

export default function App() {
  const runs = usePoll<{ runs: RunSummary[] }>("/api/v1/runs");
  const results = usePoll<Results>("/api/v1/results");
  const [selected, setSelected] = useState<string | null>(null);
  const run = usePoll<RunRecord>(selected && `/api/v1/runs/${encodeURIComponent(selected)}`);
  const list = runs?.ok ? runs.data.runs : [];

  return (
    <>
      <CursorGlow />
      <div className="grain" aria-hidden />
      <Marquee />
      <nav className="nav">
        <span className="logo">DR<span>/</span>DOOM</span>
        <span className="mono small">{runs?.ok ? "api connected" : runs ? "api unreachable" : "connecting…"}<span className={`dot ${runs?.ok ? "state-completed" : "state-error"}`} /></span>
      </nav>
      <main>
        <Hero runs={list} />

        <section className="panel reveal">
          <div className="panel-head"><h2><span className="num">01</span> Runs</h2><span className="mono small">pick one to replay its timeline</span></div>
          {!runs ? <p className="mono">loading…</p> : !runs.ok ? <Err error={runs.error} /> : list.length === 0 ? <p className="mono">No runs yet.</p> : (
            <div className="cards">
              {list.map((r) => <RunCard key={r.run_id} r={r} active={r.run_id === selected} onPick={() => setSelected(r.run_id)} />)}
            </div>
          )}
        </section>

        {selected && (!run ? <p className="mono">loading…</p> : !run.ok ? <Err error={run.error} /> : <Timeline run={run.data} />)}

        <section className="panel reveal">
          <div className="panel-head">
            <h2><span className="num">03</span> Verdict</h2>
            {results?.ok && <span className="tag">{results.data.source}{results.data.synthetic && results.data.source !== "synthetic" ? " · synthetic" : ""}</span>}
          </div>
          {!results ? <p className="mono">loading…</p> : !results.ok ? (
            <p className="empty">No results yet <span className="mono small">({results.error})</span>. Nothing is shown until real data exists.</p>
          ) : (
            <>
              {results.data.profiles.map((p) => <Profile key={p.profile} p={p} />)}
              {results.data.exclusions.length > 0 && <p className="mono small">exclusions: {results.data.exclusions.join("; ")}</p>}
              <a className="cta" download="dr-doom-results.json" href={`data:application/json,${encodeURIComponent(JSON.stringify(results.data, null, 2))}`}>Download results bundle ↓</a>
            </>
          )}
        </section>
      </main>
      <footer className="foot mono small">Dr Doom · observed failure → bounded reproducer → tested settings → CI</footer>
    </>
  );
}

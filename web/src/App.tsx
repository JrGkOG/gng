import { useEffect, useState } from "react";
import { Fetched, get, Results, RunRecord, RunSummary, timeline } from "./api";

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

const Err = ({ error }: { error: string }) => <p className="err">Error: {error}</p>;

export default function App() {
  const runs = usePoll<{ runs: RunSummary[] }>("/api/v1/runs");
  const results = usePoll<Results>("/api/v1/results");
  const [selected, setSelected] = useState<string | null>(null);
  const run = usePoll<RunRecord>(selected && `/api/v1/runs/${encodeURIComponent(selected)}`);

  return (
    <main>
      <header>
        <h1>Dr Doom</h1>
        <p className="banner">SIMULATED TRAFFIC: generated requests against a sample service, not real users.</p>
      </header>

      <section>
        <h2>Runs</h2>
        {!runs ? <p>Loading…</p> : !runs.ok ? <Err error={runs.error} /> : runs.data.runs.length === 0 ? <p>No runs yet.</p> : (
          <table>
            <thead><tr><th>Run</th><th>State</th><th>Profile</th><th>Mode</th><th>OK / failed / not observed</th><th>Data</th></tr></thead>
            <tbody>
              {runs.data.runs.map((r) => (
                <tr key={r.run_id} onClick={() => setSelected(r.run_id)} className={r.run_id === selected ? "sel" : ""}>
                  <td>{r.run_id}</td><td className={`state-${r.state}`}>{r.state}</td><td>{r.profile}</td><td>{r.assigned_mode}</td>
                  <td>{r.requests_completed} / {r.requests_failed} / {r.requests_unobserved}</td>
                  <td>{r.synthetic ? <span className="tag">SYNTHETIC</span> : "measured"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      {selected && (
        <section>
          <h2>Timeline: {selected}</h2>
          {!run ? <p>Loading…</p> : !run.ok ? <Err error={run.error} /> : (
            <>
              {run.data.synthetic && <p className="tag">SYNTHETIC FIXTURE, not a measured run</p>}
              <p>Identity {run.data.assignment.identity} · assigned {run.data.assignment.assigned_mode} · seed {run.data.seed}</p>
              {run.data.errors.map((e) => <Err key={e} error={e} />)}
              {run.data.exclusions.length > 0 && <p>Excluded: {run.data.exclusions.join("; ")}</p>}
              <ol className="timeline">
                {timeline(run.data).map((t, i) => (
                  <li key={i} className={t.kind}>
                    <code>{t.offset_ms === null ? "not observed" : `${t.offset_ms} ms`}</code> {t.label}
                  </li>
                ))}
              </ol>
            </>
          )}
        </section>
      )}

      <section>
        <h2>Results</h2>
        {!results ? <p>Loading…</p> : !results.ok ? <p>No results available yet ({results.error}). Nothing is shown until real data exists.</p> : (
          <>
            <p><span className="tag">{results.data.source.toUpperCase()}</span>{results.data.synthetic && results.data.source !== "synthetic" && <span className="tag">SYNTHETIC</span>}</p>
            {results.data.profiles.map((p) => (
              <div key={p.profile} className="profile">
                <h3>{p.profile}: {p.decision.toUpperCase()}{p.winner_mode ? ` → ${p.winner_mode}` : ""}</h3>
                <p>{p.decision_reason}</p>
                <table>
                  <thead><tr><th>Mode</th><th>Runs</th><th>Eligible</th><th>Dropped requests</th></tr></thead>
                  <tbody>{p.arms.map((a) => <tr key={a.mode}><td>{a.mode}</td><td>{a.runs}</td><td>{a.eligible_runs}</td><td>{a.dropped_requests}</td></tr>)}</tbody>
                </table>
                <p>Native statistics: {p.native_statistics ? <code>{JSON.stringify(p.native_statistics)}</code> : "not available from Flagsmith"}</p>
                <p>Guardrail source: {p.guardrail_source ?? "none"} · tie-break: {p.tie_break ?? "none"}</p>
              </div>
            ))}
            {results.data.exclusions.length > 0 && <p>Exclusions: {results.data.exclusions.join("; ")}</p>}
            <a download="dr-doom-results.json" href={`data:application/json,${encodeURIComponent(JSON.stringify(results.data, null, 2))}`}>Download results bundle</a>
          </>
        )}
      </section>
    </main>
  );
}

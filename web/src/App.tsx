import React, { useEffect, useRef, useState } from "react";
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

/** Dot + lagging ring cursor; the ring grows over clickable things. */
function Cursor() {
  const dot = useRef<HTMLDivElement>(null), ring = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (matchMedia("(pointer: coarse), (prefers-reduced-motion: reduce)").matches) return;
    document.body.classList.add("custom-cursor");
    let x = innerWidth / 2, y = innerHeight / 2, rx = x, ry = y, raf = 0;
    const move = (e: PointerEvent) => {
      x = e.clientX; y = e.clientY;
      const hot = (e.target as Element).closest?.("button, a, .pin");
      ring.current?.classList.toggle("hot", !!hot);
    };
    const loop = () => {
      rx += (x - rx) * 0.16; ry += (y - ry) * 0.16;
      if (dot.current) dot.current.style.transform = `translate(${x}px, ${y}px)`;
      if (ring.current) ring.current.style.transform = `translate(${rx}px, ${ry}px)`;
      raf = requestAnimationFrame(loop);
    };
    const down = () => ring.current?.classList.add("down"), up = () => ring.current?.classList.remove("down");
    addEventListener("pointermove", move); addEventListener("pointerdown", down); addEventListener("pointerup", up);
    raf = requestAnimationFrame(loop);
    return () => {
      cancelAnimationFrame(raf); document.body.classList.remove("custom-cursor");
      removeEventListener("pointermove", move); removeEventListener("pointerdown", down); removeEventListener("pointerup", up);
    };
  }, []);
  return <><div ref={dot} className="cur-dot" aria-hidden /><div ref={ring} className="cur-ring" aria-hidden /></>;
}

/** Writes scroll progress, hero parallax and scroll speed into CSS variables. */
function useScrollFx() {
  useEffect(() => {
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const root = document.documentElement.style;
    let last = scrollY, queued = false, rate = 1, settle = 0;
    const apply = () => {
      queued = false;
      const max = Math.max(1, document.documentElement.scrollHeight - innerHeight);
      const v = Math.min(40, Math.abs(scrollY - last)); last = scrollY;
      root.setProperty("--progress", (scrollY / max).toFixed(3));
      root.setProperty("--hero", Math.min(1, scrollY / (innerHeight * 0.8)).toFixed(3));
      const next = 1 + v / 8;
      if (Math.abs(next - rate) > 0.2) {
        rate = next;
        document.querySelector<HTMLElement>(".marquee-track")?.getAnimations().forEach((a) => (a.playbackRate = rate));
      }
      clearTimeout(settle);
      settle = window.setTimeout(() => { rate = 1; document.querySelector<HTMLElement>(".marquee-track")?.getAnimations().forEach((a) => (a.playbackRate = 1)); }, 200);
    };
    const onScroll = () => { if (!queued) { queued = true; requestAnimationFrame(apply); } };
    addEventListener("scroll", onScroll, { passive: true });
    apply();
    return () => { removeEventListener("scroll", onScroll); clearTimeout(settle); };
  }, []);
}

/** 3D tilt toward the pointer. */
const tilt = (e: React.PointerEvent<HTMLElement>) => {
  const r = e.currentTarget.getBoundingClientRect();
  const px = (e.clientX - r.left) / r.width - 0.5, py = (e.clientY - r.top) / r.height - 0.5;
  e.currentTarget.style.transform = `perspective(700px) rotateY(${px * 10}deg) rotateX(${-py * 10}deg) translateY(-4px)`;
  e.currentTarget.style.setProperty("--mx", `${(px + 0.5) * 100}%`);
  e.currentTarget.style.setProperty("--my", `${(py + 0.5) * 100}%`);
};
const untilt = (e: React.PointerEvent<HTMLElement>) => (e.currentTarget.style.transform = "");

/** Canvas of electric sparks: a trail while moving, a burst on click. */
function Sparks() {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    if (matchMedia("(pointer: coarse), (prefers-reduced-motion: reduce)").matches) return;
    const cv = ref.current!, ctx = cv.getContext("2d")!;
    type P = { x: number; y: number; vx: number; vy: number; life: number; hue: string };
    let ps: P[] = [], raf = 0, lx = 0, ly = 0;
    const size = () => { cv.width = innerWidth * devicePixelRatio; cv.height = innerHeight * devicePixelRatio; ctx.setTransform(devicePixelRatio, 0, 0, devicePixelRatio, 0, 0); };
    const emit = (x: number, y: number, n: number, force: number) => {
      for (let i = 0; i < n; i++) {
        const a = Math.random() * Math.PI * 2, v = Math.random() * force;
        ps.push({ x, y, vx: Math.cos(a) * v, vy: Math.sin(a) * v, life: 1, hue: Math.random() < 0.6 ? "255,46,136" : "255,176,59" });
      }
    };
    const move = (e: PointerEvent) => {
      const d = Math.hypot(e.clientX - lx, e.clientY - ly); lx = e.clientX; ly = e.clientY;
      if (d > 10 && ps.length < 80) emit(e.clientX, e.clientY, 2, 2.2);
      if (!raf) raf = requestAnimationFrame(loop);
    };
    const click = (e: PointerEvent) => { emit(e.clientX, e.clientY, 24, 7); if (!raf) raf = requestAnimationFrame(loop); };
    const loop = () => {
      ctx.clearRect(0, 0, innerWidth, innerHeight);
      ctx.globalCompositeOperation = "lighter";
      ps = ps.filter((p) => (p.life -= 0.03) > 0);
      for (const p of ps) {
        const px = p.x, py = p.y;
        p.vx += (Math.random() - 0.5) * 1.4; p.vy += (Math.random() - 0.5) * 1.4 + 0.05; // jittery, electric path
        p.x += p.vx; p.y += p.vy;
        ctx.strokeStyle = `rgba(${p.hue},${p.life})`; ctx.lineWidth = 1.5 * p.life;
        ctx.beginPath(); ctx.moveTo(px, py); ctx.lineTo(p.x, p.y); ctx.stroke();
      }
      raf = ps.length ? requestAnimationFrame(loop) : 0;
    };
    size(); addEventListener("resize", size); addEventListener("pointermove", move); addEventListener("pointerdown", click);
    return () => { cancelAnimationFrame(raf); removeEventListener("resize", size); removeEventListener("pointermove", move); removeEventListener("pointerdown", click); };
  }, []);
  return <canvas ref={ref} className="sparks" aria-hidden />;
}

/** Jagged arc redrawn every few frames along the timeline rail. */
function Arc() {
  const ref = useRef<SVGPathElement>(null);
  useEffect(() => {
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    let raf = 0, f = 0;
    const loop = () => {
      if (f++ % 6 === 0 && ref.current) {
        let d = "M0 50";
        for (let x = 4; x <= 100; x += 4) d += ` L${x} ${50 + (Math.random() - 0.5) * (x % 20 === 0 ? 70 : 36)}`;
        ref.current.setAttribute("d", d);
      }
      raf = requestAnimationFrame(loop);
    };
    raf = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(raf);
  }, []);
  return (
    <svg className="arc" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden>
      <path ref={ref} d="M0 50 L100 50" />
    </svg>
  );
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
  const text = "📻 NOW PLAYING · SIMULATED TRAFFIC FM ✶ NOT REAL USERS ✶ SAMPLE SERVICE ON KIND ✶ STAY TUNED FOR THE ROLLOUT ✶ ";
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

/** Original retro sunset: striped sun, sea lines, palm silhouettes. */
const Sunset = () => (
  <svg className="sunset" viewBox="0 0 1200 520" preserveAspectRatio="xMidYMax slice" aria-hidden>
    <defs>
      <linearGradient id="sun" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#ffe14d" /><stop offset=".55" stopColor="#ff8a3d" /><stop offset="1" stopColor="#ff2e88" /></linearGradient>
      <mask id="stripes"><rect width="1200" height="520" fill="#fff" />{[0, 1, 2, 3, 4, 5].map((i) => <rect key={i} y={300 + i * 22} width="1200" height={3 + i * 2} fill="#000" />)}</mask>
    </defs>
    <circle cx="820" cy="330" r="190" fill="url(#sun)" mask="url(#stripes)" />
    <g className="sea">{[0, 1, 2, 3, 4, 5, 6].map((i) => <rect key={i} x={-50} y={432 + i * 13} width="1300" height="2" />)}</g>
    <g className="palms" fill="#14051f">
      <path d="M150 520 C160 420 170 330 200 250 L210 252 C185 330 178 420 172 520Z" />
      <path d="M205 250 C160 210 110 215 60 245 C110 225 160 228 200 258Z M205 250 C230 195 280 180 330 190 C285 195 245 215 210 258Z M205 250 C170 180 140 160 100 160 C140 175 170 205 200 255Z M205 250 C260 230 310 250 340 290 C300 260 255 250 210 258Z M205 250 C200 200 215 170 240 145 C222 180 215 215 212 255Z" />
      <path d="M1040 520 C1035 450 1030 390 1010 330 L1018 328 C1040 390 1046 450 1050 520Z" />
      <path d="M1014 330 C980 300 945 300 910 320 C945 308 980 312 1010 336Z M1014 330 C1035 290 1075 282 1110 292 C1075 294 1045 308 1018 338Z M1014 330 C990 285 965 272 935 272 C965 284 990 304 1010 336Z M1014 330 C1055 318 1090 334 1110 362 C1080 342 1050 336 1018 338Z" />
    </g>
  </svg>
);

/** 0–5 stars that light up as requests get lost. */
function Wanted({ lost, total }: { lost: number; total: number }) {
  const stars = total === 0 ? 0 : lost === 0 ? 0 : Math.min(5, Math.ceil((lost / total) * 10));
  return (
    <div className={`wanted ${stars ? "hot" : ""}`} aria-label={`${stars} of 5 heat stars: ${lost} of ${total} requests lost`}>
      {[0, 1, 2, 3, 4].map((i) => <span key={i} className={i < stars ? "on" : ""} style={{ animationDelay: `${i * 120}ms` }}>★</span>)}
      <small className="mono">heat</small>
    </div>
  );
}

/** Corner radar: one blip per pod in the run; deleted pods fade out. */
function Radar({ run }: { run: RunRecord }) {
  const pods = [...new Set(run.pod_events.map((e) => e.pod_uid))];
  const gone = new Set(run.pod_events.filter((e) => e.kind === "deleted").map((e) => e.pod_uid));
  return (
    <div className="radar" aria-label={`${pods.length} pods, ${gone.size} removed`}>
      <div className="sweep" />
      {pods.map((uid, i) => {
        const a = (i / Math.max(1, pods.length)) * Math.PI * 2 + 0.6, r = 28 + (i % 2) * 14;
        return <i key={uid} className={gone.has(uid) ? "gone" : ""} style={{ left: `${50 + Math.cos(a) * r}%`, top: `${50 + Math.sin(a) * r}%` }} title={uid} />;
      })}
      <span className="mono">{pods.length - gone.size}/{pods.length} pods</span>
    </div>
  );
}

/** Banner that slams in once when the verdict scrolls into view. */
function Slam({ text, tone }: { text: string; tone: "good" | "bad" | "meh" }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = ref.current; if (!el) return;
    const io = new IntersectionObserver(([e]) => {
      if (e.isIntersecting) { el.classList.add("go"); document.body.classList.add("shake"); setTimeout(() => document.body.classList.remove("shake"), 450); io.disconnect(); }
    }, { threshold: 0.6 });
    io.observe(el);
    return () => io.disconnect();
  }, []);
  return <div ref={ref} className={`slam ${tone}`}><span>{text}</span></div>;
}

function Hero({ runs }: { runs: RunSummary[] }) {
  const total = runs.reduce((n, r) => n + r.requests_total, 0);
  const lost = runs.reduce((n, r) => n + r.requests_failed + r.requests_unobserved, 0);
  return (
    <header className="hero">
      <Sunset />
      <p className="kicker">Kubernetes shutdown lab · Flagsmith decides at preStop · live from kind</p>
      <h1>
        <span className="line"><span>Every rollout <em className="neon">drops</em> someone.</span></span>
        <span className="line"><span className="outline">Find who.</span></span>
      </h1>
      <Wanted lost={lost} total={total} />
      <div className="stats">
        <Stat label="runs" value={runs.length} />
        <Stat label="requests offered" value={total} />
        <Stat label="lost (failed + not observed)" value={lost} warn={lost > 0} />
      </div>
    </header>
  );
}

function useCountUp(target: number, ms = 1200) {
  const [n, setN] = useState(0);
  useEffect(() => {
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) return setN(target);
    let raf = 0; const start = performance.now();
    const step = (t: number) => {
      const k = Math.min(1, (t - start) / ms);
      setN(Math.round(target * (1 - Math.pow(1 - k, 3))));
      if (k < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [target, ms]);
  return n;
}

const Stat = ({ label, value, warn }: { label: string; value: number; warn?: boolean }) => (
  <div className={`stat ${warn ? "warn" : ""}`}><b>{useCountUp(value)}</b><span>{label}</span></div>
);

/** Adds .in to every .reveal element once it scrolls into view. */
function useScrollReveal() {
  useEffect(() => {
    const io = new IntersectionObserver((es) => es.forEach((e) => e.isIntersecting && e.target.classList.add("in")), { threshold: 0.12 });
    const scan = () => document.querySelectorAll(".reveal:not(.in)").forEach((el) => io.observe(el));
    scan();
    const mo = new MutationObserver(scan);
    mo.observe(document.body, { childList: true, subtree: true });
    return () => { io.disconnect(); mo.disconnect(); };
  }, []);
}

const Letters = ({ text }: { text: string }) => (
  <>{[...text].map((c, i) => <span key={i} className="letter" style={{ animationDelay: `${i * 45}ms` }}>{c}</span>)}</>
);

function RunCard({ r, active, onPick, i }: { r: RunSummary; active: boolean; onPick: () => void; i: number }) {
  const ok = r.requests_total ? r.requests_completed / r.requests_total : 0;
  return (
    <button className={`card ${active ? "active electric" : ""}`} onClick={onPick} onPointerMove={tilt} onPointerLeave={untilt} style={{ ["--c" as string]: hue(r.assigned_mode), animationDelay: `${i * 90}ms` }}>
      <div className="mission mono">mission</div>
      <div className="card-top">
        <span className={`dot state-${r.state}`} />{r.state}
        {r.synthetic && <span className="tag">synthetic</span>}
      </div>
      <h3>{r.run_id}</h3>
      <p className="mono">{r.profile} → <span style={{ color: "var(--c)" }}>{r.assigned_mode}</span></p>
      <div className="bar"><i style={{ width: `${ok * 100}%` }} /></div>
      <p className="mono small">{r.requests_completed} ok · {r.requests_failed} failed · {r.requests_unobserved} not observed</p>
      <ul className="objectives mono">
        <li className={r.requests_failed + r.requests_unobserved === 0 ? "done" : "fail"}>Keep every request alive</li>
        <li className={r.state === "completed" ? "done" : r.state === "error" ? "fail" : ""}>Finish the rollout</li>
      </ul>
    </button>
  );
}

function Timeline({ run }: { run: RunRecord }) {
  const rows = timeline(run);
  const seen = rows.filter((t) => t.offset_ms !== null).map((t) => t.offset_ms as number);
  const max = Math.max(1, ...seen);
  return (
    <section className="panel reveal cinematic" key={run.run_id}>
      <div className="letterbox top" /><div className="letterbox bottom" />
      <Radar run={run} />
      <div className="panel-head">
        <h2><span className="num">02</span> Timeline <em>{run.run_id}</em></h2>
        {run.synthetic && <span className="tag">synthetic fixture · not a measured run</span>}
      </div>
      <p className="mono small">identity {run.assignment.identity} · assigned <b style={{ color: hue(run.assignment.assigned_mode) }}>{run.assignment.assigned_mode}</b> · seed {run.seed}</p>
      {run.errors.map((e) => <Err key={e} error={e} />)}
      {run.exclusions.length > 0 && <p className="mono small">excluded: {run.exclusions.join("; ")}</p>}
      <div className="track">
        <div className="rail" /><Arc /><div className="pulse" />
        {rows.map((t, i) => t.offset_ms === null ? null : (
          <div key={`${run.run_id}-${i}`} className={`pin ${t.kind}`} style={{ left: `${(t.offset_ms / max) * 100}%`, animationDelay: `${200 + i * 160}ms` }} title={t.label}>
            <span className="pin-label">{t.label}</span>
          </div>
        ))}
        <span className="axis left">0 ms</span><span className="axis right">{max} ms</span>
      </div>
      <ol className="events">
        {rows.map((t, i) => (
          <li key={`${run.run_id}-${i}`} className={t.kind} style={{ animationDelay: `${300 + i * 90}ms` }}>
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
    <article className="profile electric">
      <Slam text={p.decision === "winner" ? `${p.profile}: winner found` : p.decision === "inconclusive" ? `${p.profile}: inconclusive` : `${p.profile}: ${p.decision}`}
        tone={p.decision === "winner" ? "good" : p.decision === "unavailable" ? "bad" : "meh"} />
      <div className="verdict" data-d={p.decision}>
        <span className="mono small">{p.profile}</span>
        <strong aria-label={p.decision}><Letters text={p.decision} /></strong>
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

const magnet = (e: React.PointerEvent<HTMLElement>) => {
  const r = e.currentTarget.getBoundingClientRect();
  e.currentTarget.style.transform = `translate(${(e.clientX - r.left - r.width / 2) * 0.25}px, ${(e.clientY - r.top - r.height / 2) * 0.35}px)`;
};

export default function App() {
  const runs = usePoll<{ runs: RunSummary[] }>("/api/v1/runs");
  const results = usePoll<Results>("/api/v1/results");
  const [selected, setSelected] = useState<string | null>(null);
  const run = usePoll<RunRecord>(selected && `/api/v1/runs/${encodeURIComponent(selected)}`);
  const list = runs?.ok ? runs.data.runs : [];
  useScrollReveal();
  useScrollFx();

  return (
    <>
      <Sparks />
      <div className="progress" aria-hidden />
      <Cursor />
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
              {list.map((r, i) => <RunCard key={r.run_id} i={i} r={r} active={r.run_id === selected} onPick={() => setSelected(r.run_id)} />)}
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
              <a className="cta" onPointerMove={magnet} onPointerLeave={(e) => (e.currentTarget.style.transform = "")} download="dr-doom-results.json" href={`data:application/json,${encodeURIComponent(JSON.stringify(results.data, null, 2))}`}>Download results bundle ↓</a>
            </>
          )}
        </section>
      </main>
      <footer className="foot mono small">Dr Doom · observed failure → bounded reproducer → tested settings → CI</footer>
    </>
  );
}

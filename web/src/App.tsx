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
    let last = scrollY, speed = 0, raf = 0;
    const root = document.documentElement.style;
    const loop = () => {
      const max = Math.max(1, document.documentElement.scrollHeight - innerHeight);
      const dy = scrollY - last; last = scrollY;
      speed += (Math.min(40, Math.abs(dy)) - speed) * 0.1;
      root.setProperty("--progress", String(scrollY / max));
      root.setProperty("--hero", String(Math.min(1, scrollY / (innerHeight * 0.8))));
      root.setProperty("--speed", String(1 + speed / 6));
      document.querySelector<HTMLElement>(".marquee-track")?.getAnimations().forEach((a) => (a.playbackRate = 1 + speed / 6));
      raf = requestAnimationFrame(loop);
    };
    raf = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(raf);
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
        ps.push({ x, y, vx: Math.cos(a) * v, vy: Math.sin(a) * v, life: 1, hue: Math.random() < 0.75 ? "212,255,58" : "111,211,255" });
      }
    };
    const move = (e: PointerEvent) => {
      const d = Math.hypot(e.clientX - lx, e.clientY - ly); lx = e.clientX; ly = e.clientY;
      if (d > 6) emit(e.clientX, e.clientY, Math.min(4, d / 10), 2.2);
    };
    const click = (e: PointerEvent) => emit(e.clientX, e.clientY, 36, 7);
    const loop = () => {
      ctx.clearRect(0, 0, innerWidth, innerHeight);
      ctx.globalCompositeOperation = "lighter";
      ps = ps.filter((p) => (p.life -= 0.03) > 0);
      for (const p of ps) {
        const px = p.x, py = p.y;
        p.vx += (Math.random() - 0.5) * 1.4; p.vy += (Math.random() - 0.5) * 1.4 + 0.05; // jittery, electric path
        p.x += p.vx; p.y += p.vy;
        ctx.strokeStyle = `rgba(${p.hue},${p.life})`; ctx.lineWidth = 1.5 * p.life;
        ctx.shadowBlur = 12; ctx.shadowColor = `rgba(${p.hue},1)`;
        ctx.beginPath(); ctx.moveTo(px, py); ctx.lineTo(p.x, p.y); ctx.stroke();
      }
      raf = requestAnimationFrame(loop);
    };
    size(); addEventListener("resize", size); addEventListener("pointermove", move); addEventListener("pointerdown", click);
    raf = requestAnimationFrame(loop);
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
      if (f++ % 4 === 0 && ref.current) {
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

/** Shared SVG filter that makes outlines crackle like electricity. */
const ElectricFilter = () => (
  <svg width="0" height="0" style={{ position: "absolute" }} aria-hidden>
    <filter id="electric" x="-20%" y="-20%" width="140%" height="140%">
      <feTurbulence type="turbulence" baseFrequency="0.03" numOctaves="2" seed="2" result="noise">
        <animate attributeName="seed" values="1;2;3;4;5;6;7;8" dur="0.5s" repeatCount="indefinite" calcMode="discrete" />
      </feTurbulence>
      <feDisplacementMap in="SourceGraphic" in2="noise" scale="8" xChannelSelector="R" yChannelSelector="G" />
    </filter>
  </svg>
);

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
        <span className="line"><span>Every rollout <em className="neon">drops</em> someone.</span></span>
        <span className="line"><span className="outline">Find who.</span></span>
      </h1>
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
      <ElectricFilter />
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

import React, { useEffect, useRef, useState } from "react";
import DoomHero from "./DoomHero";
import ReplayRun3D from "./ReplayRun3D";
import Skyline3D from "./Skyline3D";
import Stones from "./Stones";
import Snap from "./Snap";
import { Reactor, ShieldThrow, Thunder } from "./Powers2D";
import { PowerFx, PowerTag, POWERS } from "./Powers";
import { EnvironmentResult, excludedTotal, Fetched, get, REASON_TEXT, Results, RunRecord, RunSummary, timeline } from "./api";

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
  const text = "♾ THE INFINITY PROTOCOL ✶ SIMULATED TRAFFIC · NOT REAL USERS ✶ I · A NEW VERSION ARRIVES ✶ II · THE OLD POD IS DOOMED (SIGTERM) ✶ III · AT preStop FLAGSMITH CHOOSES ITS VARIANT ✶ IV · SLEEP 12 s / DRAIN 25 s ✶ V · THE NEW POD TAKES THE TRAFFIC ✶ VI · FAILED AND UNOBSERVED ARE COUNTED APART ✶ THE SNAP: rehearsals_enabled OFF STOPS NEW REHEARSALS ✶ ";
  return (
    <div className="marquee" role="note" aria-label="Simulated traffic: generated requests against a sample service, not real users.">
      <div className="marquee-track" aria-hidden>{text.repeat(6)}</div>
    </div>
  );
}

const Err = ({ error }: { error: string }) => <p className="err">⚠ {error}</p>;

const MODE_HUE: Record<string, string> = {
  none: "#ff4d3d", prestop_sleep: "#7fd8ff", sleep_then_drain: "#39ff88", drain_then_exit: "#d4af37",
};
const hue = (mode: string) => MODE_HUE[mode] ?? "var(--fg)";

const TIPS = [
  "LORE: drain_then_exit seals the gate first, then lets the last requests finish.",
  "LORE: at the final moment (preStop) the doomed pod asks Flagsmith how it must fall.",
  "LORE: the snap (rehearsals_enabled OFF) stops new rehearsals once the runner next reads the flag.",
  "LORE: a request that never answered is unobserved: never a survivor, never a confirmed failure.",
];

/** Title-card loading screen shown once per visit. */
function Intro() {
  const [phase, setPhase] = useState<"on" | "out" | "off">(() => (matchMedia("(prefers-reduced-motion: reduce)").matches ? "off" : "on"));
  const [tip] = useState(() => TIPS[Math.floor(Math.random() * TIPS.length)]);
  useEffect(() => {
    if (phase === "off") return;
    const t = setTimeout(() => setPhase(phase === "on" ? "out" : "off"), phase === "on" ? 2600 : 800);
    return () => clearTimeout(t);
  }, [phase]);
  if (phase === "off") return null;
  return (
    <div className={`intro ${phase}`} onClick={() => setPhase("out")} role="presentation">
      <div className="portal" aria-hidden><i /><i /><i /></div>
      <svg className="mask" viewBox="0 0 200 240" aria-hidden>
        <defs><linearGradient id="iron" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor="#c9d3dc" /><stop offset=".5" stopColor="#6c7a86" /><stop offset="1" stopColor="#2b333a" /></linearGradient></defs>
        <path d="M100 8 C150 8 182 44 182 104 C182 168 150 220 100 232 C50 220 18 168 18 104 C18 44 50 8 100 8Z" fill="url(#iron)" stroke="#0d1a12" strokeWidth="4" />
        <path d="M40 92 L88 100 L84 112 L44 106Z M160 92 L112 100 L116 112 L156 106Z" fill="#39ff88" className="mask-eyes" />
        <path d="M100 30 L100 84 M60 150 L140 150 M70 170 L130 170 M80 190 L120 190 M30 128 L58 134 M170 128 L142 134" stroke="#0d1a12" strokeWidth="5" strokeLinecap="round" />
        <circle cx="100" cy="58" r="8" fill="#d4af37" />
      </svg>
      <div className="intro-card">
        <span className="mono small">a kubernetes doom saga</span>
        <b>DR<i>/</i>DOOM</b>
        <span className="intro-sub">THE DRAIN CITADEL</span>
        <span className="mono small intro-why">where every doomed pod must drain its requests before it falls</span>
      </div>
      <div className="intro-bar"><i /></div>
      <p className="mono intro-tip">{tip}</p>
      <span className="mono small intro-skip">click to skip</span>
    </div>
  );
}

/** Neon district sign shown above each section. */
const District = ({ name, why }: { name: string; why: string }) => (
  <div className="district" aria-label={`${name}: ${why}`}>
    <span className="district-portal" aria-hidden />
    <span className="district-welcome mono">welcome to</span>
    <b>{name}</b>
    <span className="district-why mono">{why}</span>
  </div>
);

/** 0–5 stars that light up as requests get lost. */
function Wanted({ lost, total }: { lost: number; total: number }) {
  const stars = total === 0 ? 0 : lost === 0 ? 0 : Math.min(5, Math.ceil((lost / total) * 10));  // confirmed failures only
  return (
    <div className={`wanted ${stars ? "hot" : ""}`} aria-label={`${stars} of 5 heat stars: ${lost} of ${total} scheduled requests confirmed failed`}>
      {[0, 1, 2, 3, 4].map((i) => <span key={i} className={i < stars ? "on" : ""} style={{ animationDelay: `${i * 120}ms` }}>★</span>)}
      <small className="mono">threat level · 1 star per 10% of scheduled requests confirmed failed</small>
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

function Hero({ runs, pods }: { runs: RunSummary[]; pods: { uid: string; gone: boolean }[] }) {
  const scheduled = runs.reduce((n, r) => n + r.requests_total, 0);
  const completed = runs.reduce((n, r) => n + r.requests_completed, 0);
  const failed = runs.reduce((n, r) => n + r.requests_failed, 0);
  const unobserved = runs.reduce((n, r) => n + r.requests_unobserved, 0);
  const synthetic = runs.filter((r) => r.synthetic).length;
  return (
    <header className="hero">
      <DoomHero pods={pods} />
      <div className="poster-eyebrow" aria-hidden>dr doom · rollout lab · flagsmith decides how the old pod falls</div>
      <p className="kicker poster-date">29 · 11 · 26 is rollout day</p>
      <h1>
        <span className="line"><span>Kill the pod.</span></span>
        <span className="line"><span>Spare the <em className="neon">traffic.</em></span></span>
      </h1>
      <p className="lede">
        Every deploy dooms the old pod. If it falls too early, live requests fall with it.
        Dr Doom replays real rollouts on a local cluster, lets Flagsmith assign one of four shutdown strategies,
        counts every request that got lost, and keeps the strategy that loses none.
      </p>
      <Wanted lost={failed} total={scheduled} />
      <div className="stats">
        <Stat label="requests scheduled" value={scheduled} />
        <Stat label="completed · confirmed answers" value={completed} />
        <Stat label="failed · confirmed errors" value={failed} warn={failed > 0} />
        <Stat label="unobserved · outcome unknown" value={unobserved} warn={unobserved > 0} />
        <Stat label="missions fought" value={runs.length} />
      </div>
      {synthetic > 0 && <p className="mono small synth-note"><span className="tag">synthetic</span> {synthetic} of {runs.length} runs are synthetic fixtures, not measured rollouts; the counts above include them.</p>}
      <Snap target=".hero h1" />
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
  <>{[...text].map((c, i) => <span key={i} className="letter" style={{ animationDelay: `${i * 45}ms` }}>{c === " " ? "\u00a0" : c}</span>)}</>
);

function RunCard({ r, active, onPick, i }: { r: RunSummary; active: boolean; onPick: () => void; i: number }) {
  const ok = r.requests_total ? r.requests_completed / r.requests_total : 0;
  return (
    <button className={`card ${active ? "active electric" : ""}`} onClick={onPick} onPointerMove={tilt} onPointerLeave={untilt} style={{ ["--c" as string]: hue(r.assigned_mode), animationDelay: `${i * 90}ms` }}>
      <div className="mission mono">mission</div>
      {r.state === "completed" && <div className={`stamp ${r.requests_failed + r.requests_unobserved === 0 ? "pass" : "fail"}`}>{r.requests_failed > 0 ? "fell" : r.requests_unobserved > 0 ? "unverified" : "survived"}</div>}
      <div className="card-top">
        <span className={`dot state-${r.state}`} />{r.state}
        {r.synthetic && <span className="tag">synthetic</span>}
      </div>
      <h3>{r.run_id}</h3>
      <div className="card-power"><PowerFx mode={r.assigned_mode} size={72} /></div>
      <p className="mono">{r.profile} traffic →</p>
      <PowerTag mode={r.assigned_mode} />
      <div className="bar"><i style={{ width: `${ok * 100}%` }} /></div>
      <p className="mono small">{r.requests_completed} survived · {r.requests_failed} fell · {r.requests_unobserved} vanished (no answer)</p>
      {r.state === "completed" && r.requests_completed > 0 && <div className="respect" title="survivors = requests this rollout kept alive">+{r.requests_completed} survivors</div>}
      <ul className="objectives mono">
        <li className={r.requests_failed + r.requests_unobserved === 0 ? "done" : "fail"}>No request shall fall</li>
        <li className={r.state === "completed" ? "done" : r.state === "error" ? "fail" : ""}>Finish the mission</li>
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
      <District name="TIME HEIST" why="go back into the rollout and watch the doomed pod's final seconds" />
      <div className="panel-head">
        <h2><span className="num">II</span> Time heist <em>rewind what happened</em></h2>
        {run.synthetic && <span className="tag">synthetic fixture · not a measured run</span>}
      </div>
      <p className="mono small">identity {run.assignment.identity} · assigned <b style={{ color: hue(run.assignment.assigned_mode) }}>{run.assignment.assigned_mode}</b> · seed {run.seed}</p>
      {run.errors.map((e) => <Err key={e} error={e} />)}
      {run.exclusions.length > 0 && <p className="mono small">excluded: {run.exclusions.join("; ")}</p>}
      <ReplayRun3D runId={run.run_id} gates={rows.filter((t) => t.offset_ms !== null).map((t) => ({ offset_ms: t.offset_ms as number, label: t.label, kind: t.kind === "pod" ? "pod" : "request" }))} />
      <p className="mono small scene-cap">the camera drives through the rollout · each gate is a real event at its real time</p>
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

const pct = (v: number | null) => (v === null ? "not reported" : `${Math.round(v * 100)}%`);

function Profile({ p }: { p: EnvironmentResult }) {
  const most = Math.max(1, ...p.arms.map((a) => a.valid_runs + excludedTotal(a)));
  const picked = p.decision.selected_mode;
  const tone = picked && picked !== "prestop_sleep" ? "good" : p.decision.reason === "srm_warning" ? "bad" : "meh";
  return (
    <article className="profile electric">
      <Slam text={picked ? `endgame · ${picked} selected · ${p.decision.label}` : `no variant selected · ${REASON_TEXT[p.decision.reason]}`} tone={tone} />
      <div className="verdict" data-d={picked ? "winner" : "inconclusive"}>
        <span className="mono small">{p.environment} · {p.profile}</span>
        <strong aria-label={p.decision.reason}><Letters text={picked ? "selected" : "no pick"} /></strong>
        {picked && <span>→ {picked}</span>}
      </div>
      <p className="reason">{REASON_TEXT[p.decision.reason]} · <span className="tag">{p.decision.label}</span>
        {p.decision.unresolved_between_arms && " · unresolved between arms"}{p.srm_warning && " · SRM warning"}</p>
      {p.arms.length === 0 ? <p className="empty">No scored runs in this environment yet.</p> : <>
        <Skyline3D env={p} />
        <p className="mono small scene-cap">one tower per shutdown strategy · height = valid runs · green = runs with zero dropped requests · hover a tower</p>
        <div className="arms">
          {p.arms.map((a) => (
            <div key={a.mode} className="arm" style={{ ["--c" as string]: hue(a.mode) }}>
              <div className="arm-name glitch" data-t={POWERS[a.mode] ? `${POWERS[a.mode].hero}'s ${POWERS[a.mode].power}` : a.mode}><PowerTag mode={a.mode} /> <span className="mono small">{a.role}</span></div>
              <div className="arm-bar"><i style={{ width: `${(a.valid_runs / most) * 100}%` }} /><s style={{ width: `${(a.conversions / most) * 100}%` }} /></div>
              <div className="mono small">{a.conversions}/{a.valid_runs} valid runs with zero drops · {excludedTotal(a)} excluded · win prob. vs control {pct(a.native.win_probability_vs_control)} · over-60 s {pct(a.guardrail_over_60s_rate)}</div>
            </div>
          ))}
        </div>
      </>}
      <dl className="meta mono small">
        <dt>native statistics</dt><dd>{p.provenance.native}</dd>
        <dt>guardrail</dt><dd>{p.provenance.guardrail}</dd>
        <dt>pairwise</dt><dd>{p.pairwise.computed ? `P(A beats B) ${pct(p.pairwise.p_a_beats_b)}` : "not computed"} · {p.pairwise.label}</dd>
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
  const pods = run?.ok ? [...new Set(run.data.pod_events.map((e) => e.pod_uid))].map((uid) => ({
    uid, gone: run.data.pod_events.some((e) => e.pod_uid === uid && e.kind === "deleted"),
  })) : [];
  useScrollReveal();
  useScrollFx();

  return (
    <>
      <Sparks />
      <Intro />
      <Thunder />
      <Reactor online={!!runs?.ok} />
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
        <Hero runs={list} pods={pods} />

        <section className="panel reveal">
          <District name="THE SIX STONES" why="Dr Doom is built from six parts; each stone is one of them" />
          <div className="panel-head"><h2><span className="num">0</span> The infinity stones</h2><span className="mono small">hover or tap a stone</span></div>
          <Stones stats={{
            runs: list.length, scheduled: list.reduce((n, r) => n + r.requests_total, 0),
            completed: list.reduce((n, r) => n + r.requests_completed, 0),
            failed: list.reduce((n, r) => n + r.requests_failed, 0),
            unobserved: list.reduce((n, r) => n + r.requests_unobserved, 0),
            synthetic: list.filter((r) => r.synthetic).length,
            events: run?.ok ? run.data.pod_events.length + run.data.requests.length : 0, lanes: 4,
            decision: results?.ok ? (results.data.environments.map((e) => `${e.environment}: ${e.decision.selected_mode ?? "no pick"}`).join(" · ") || "decision pending") + (results.data.synthetic ? " (synthetic)" : "") : "decision pending",
          }} />
        </section>

        <section className="panel reveal">
          <ShieldThrow />
          <District name="ASSEMBLE" why="each mission is one rollout; each shutdown variant fights with one Avenger's power" />
          <div className="panel-head"><h2><span className="num">I</span> Missions</h2><span className="mono small">one mission = one rollout under one variant · pick one to start the time heist</span></div>
          {!runs ? <p className="mono">loading…</p> : !runs.ok ? <Err error={runs.error} /> : list.length === 0 ? <p className="mono">No runs yet.</p> : (
            <div className="cards">
              {list.map((r, i) => <RunCard key={r.run_id} i={i} r={r} active={r.run_id === selected} onPick={() => setSelected(r.run_id)} />)}
            </div>
          )}
        </section>

        {selected && (!run ? <p className="mono">loading…</p> : !run.ok ? <Err error={run.error} /> : <Timeline run={run.data} />)}

        <section className="panel reveal">
          <District name="ENDGAME" why="every rollout ran in its own universe with its own variant; the multiverse delivers its verdict" />
          <div className="panel-head">
            <h2><span className="num">III</span> The multiverse verdict</h2>
            {results?.ok && <span className="tag">{results.data.synthetic ? "synthetic fixture · not a result" : results.data.protocol_version} · {new Date(results.data.generated_at).toLocaleString()}</span>}
          </div>
          {!results ? <p className="mono">loading…</p> : !results.ok ? (
            <p className="empty">No results yet <span className="mono small">({results.error})</span>. Nothing is shown until real data exists.</p>
          ) : (
            <>
              {results.data.environments.map((p) => <Profile key={p.environment} p={p} />)}
              <a className="cta" onPointerMove={magnet} onPointerLeave={(e) => (e.currentTarget.style.transform = "")} download="dr-doom-results.json" href={`data:application/json,${encodeURIComponent(JSON.stringify(results.data, null, 2))}`}>Download results bundle ↓</a>
            </>
          )}
        </section>
      </main>
      <footer className="foot mono small">Dr Doom · fan-made tribute, not affiliated with or endorsed by Marvel · observed failure → bounded reproducer → tested settings → CI</footer>
    </>
  );
}

import { useEffect, useRef, useState } from "react";

export interface PodBlip { uid: string; gone: boolean }

/** Hotspots on the image, in % of the image box. Each power maps to a real part of Dr Doom. */
const SPOTS = [
  { key: "mask", x: 56, y: 26, title: "Dr Doom watches every rollout", body: "The iron mask is this dashboard: every rollout, every pod and every lost request lands here." },
  { key: "hand", x: 82, y: 86, title: "His green power = Flagsmith's decision", body: "At preStop the old pod asks Flagsmith how it must fall: prestop_sleep, sleep_then_drain or drain_then_exit." },
  { key: "chain", x: 55, y: 53, title: "The chain = the handover", body: "Old pod and new pod are linked: traffic must pass from one to the other without dropping a request." },
  { key: "police", x: 91, y: 57, title: "The sirens = a rollout in progress", body: "A new version is arriving and the old pod is under siege. One replica, maxSurge 1, maxUnavailable 0." },
  { key: "mist", x: 10, y: 74, title: "The mist = lost requests", body: "Confirmed failures and unobserved requests (no answer seen) are counted separately here. Neither is ever counted as a pass." },
];

/**
 * Hero image with live effects: rain, green mist rising from his hands and cape, police light
 * flicker, lightning flashes, slow zoom and mouse parallax, plus explained hotspots.
 */
export default function DoomHero({ pods }: { pods: PodBlip[] }) {
  const box = useRef<HTMLDivElement>(null);
  const cv = useRef<HTMLCanvasElement>(null);
  const [open, setOpen] = useState<string | null>("hand");
  const oldGone = pods.some((p) => p.gone);

  useEffect(() => {
    const el = box.current!, c = cv.current!, g = c.getContext("2d")!;
    const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const size = () => { c.width = el.clientWidth; c.height = el.clientHeight; };
    size();
    const ro = new ResizeObserver(size); ro.observe(el);
    const drops = Array.from({ length: 260 }, () => ({ x: Math.random(), y: Math.random(), v: 0.012 + Math.random() * 0.01, l: 10 + Math.random() * 14 }));
    type M = { x: number; y: number; vx: number; vy: number; r: number; a: number };
    let mist: M[] = [];
    const emit = (ex: number, ey: number) => mist.push({ x: ex + (Math.random() - 0.5) * 0.04, y: ey, vx: (Math.random() - 0.5) * 0.0015, vy: -0.0015 - Math.random() * 0.002, r: 10 + Math.random() * 22, a: 0.5 });
    let raf = 0, visible = true, flash = 0;
    const io = new IntersectionObserver(([e]) => { visible = e.isIntersecting; if (visible && !raf) raf = requestAnimationFrame(tick); });
    io.observe(el);
    const move = (e: PointerEvent) => {
      const r = el.getBoundingClientRect();
      el.style.setProperty("--px", String((e.clientX - r.left) / r.width - 0.5));
      el.style.setProperty("--py", String((e.clientY - r.top) / r.height - 0.5));
    };
    addEventListener("pointermove", move);

    function tick() {
      raf = 0;
      if (!visible) return;
      const W = c.width, H = c.height;
      g.clearRect(0, 0, W, H);
      // mist from the raised hand and the cape
      if (mist.length < 160) { emit(0.82, 0.9); emit(0.1, 0.8); if (Math.random() < 0.5) emit(0.25, 0.95); }
      g.globalCompositeOperation = "lighter";
      mist = mist.filter((m) => (m.a -= 0.004) > 0);
      for (const m of mist) {
        m.x += m.vx + Math.sin(m.y * 30) * 0.0006; m.y += m.vy; m.r += 0.25;
        const grd = g.createRadialGradient(m.x * W, m.y * H, 0, m.x * W, m.y * H, m.r);
        grd.addColorStop(0, `rgba(60,255,140,${m.a * 0.35})`); grd.addColorStop(1, "rgba(60,255,140,0)");
        g.fillStyle = grd; g.beginPath(); g.arc(m.x * W, m.y * H, m.r, 0, Math.PI * 2); g.fill();
      }
      g.globalCompositeOperation = "source-over";
      // rain
      g.strokeStyle = "rgba(200,225,235,.35)"; g.lineWidth = 1; g.beginPath();
      for (const d of drops) {
        d.y += d.v; if (d.y > 1) { d.y = -0.05; d.x = Math.random(); }
        g.moveTo(d.x * W, d.y * H); g.lineTo(d.x * W - 2, d.y * H + d.l);
      }
      g.stroke();
      // lightning flash
      if (Math.random() < 0.003) flash = 1;
      if (flash > 0.02) { g.fillStyle = `rgba(200,225,255,${flash * 0.35})`; g.fillRect(0, 0, W, H); flash *= 0.82; }
      if (!reduced) raf = requestAnimationFrame(tick);
    }
    raf = requestAnimationFrame(tick);
    return () => { cancelAnimationFrame(raf); io.disconnect(); ro.disconnect(); removeEventListener("pointermove", move); };
  }, []);

  return (
    <div className="doom-hero" ref={box}>
      <img src="/hero/doom.jpg" alt="Dr Doom in the rain, green energy at his hands, police lights behind" />
      <span className="siren left" aria-hidden /><span className="siren right" aria-hidden />
      <canvas ref={cv} className="doom-fx" aria-hidden />
      {SPOTS.map((s) => {
        const title = s.key === "chain" && oldGone ? "Handover complete: the old pod is gone" : s.title;
        return (
          <button key={s.key} className={`spot ${open === s.key ? "on" : ""}`} style={{ left: `${s.x}%`, top: `${s.y}%` }}
            onMouseEnter={() => setOpen(s.key)} onFocus={() => setOpen(s.key)} onClick={() => setOpen(s.key)} aria-expanded={open === s.key}>
            <i aria-hidden />
            <span className="spot-card"><b>{title}</b><span>{s.body}</span></span>
          </button>
        );
      })}
    </div>
  );
}

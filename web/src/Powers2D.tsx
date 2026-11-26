import { useEffect, useRef, useState } from "react";

const reduced = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

/**
 * Thunder: a branching lightning bolt cracks across the screen when a section comes into view,
 * and on fast scrolls. Canvas overlay, idle between strikes.
 */
export function Thunder() {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    if (reduced()) return;
    const cv = ref.current!, g = cv.getContext("2d")!;
    const size = () => { cv.width = innerWidth; cv.height = innerHeight; };
    size(); addEventListener("resize", size);
    let busy = false, last = scrollY, lastStrike = 0;
    const bolt = (x0: number, y0: number, x1: number, y1: number, w: number, depth: number) => {
      const pts: [number, number][] = [[x0, y0]];
      const n = 14;
      for (let i = 1; i < n; i++) {
        const k = i / n;
        pts.push([x0 + (x1 - x0) * k + (Math.random() - 0.5) * 90, y0 + (y1 - y0) * k + (Math.random() - 0.5) * 30]);
      }
      pts.push([x1, y1]);
      g.lineWidth = w; g.beginPath(); pts.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y))); g.stroke();
      if (depth > 0) for (let b = 0; b < 2; b++) {
        const [bx, by] = pts[3 + Math.floor(Math.random() * 8)];
        bolt(bx, by, bx + (Math.random() - 0.5) * 300, by + 120 + Math.random() * 200, w * 0.5, depth - 1);
      }
    };
    const strike = () => {
      const now = performance.now();
      if (busy || now - lastStrike < 900) return;
      busy = true; lastStrike = now;
      const x = innerWidth * (0.2 + Math.random() * 0.6);
      let f = 0;
      const draw = () => {
        g.clearRect(0, 0, cv.width, cv.height);
        if (f < 9 && f % 3 !== 2) {
          g.strokeStyle = "rgba(190,225,255,.95)"; g.shadowColor = "#7fb8ff"; g.shadowBlur = 24;
          bolt(x, -10, x + (Math.random() - 0.5) * 260, innerHeight * (0.55 + Math.random() * 0.35), 3, 2);
          g.fillStyle = `rgba(160,200,255,${0.08 - f * 0.008})`; g.fillRect(0, 0, cv.width, cv.height);
        }
        f++;
        if (f < 12) requestAnimationFrame(draw); else { g.clearRect(0, 0, cv.width, cv.height); busy = false; }
      };
      requestAnimationFrame(draw);
    };
    const io = new IntersectionObserver((es) => es.forEach((e) => e.isIntersecting && strike()), { threshold: 0.35 });
    document.querySelectorAll(".panel").forEach((p) => io.observe(p));
    const onScroll = () => { const v = Math.abs(scrollY - last); last = scrollY; if (v > 140) strike(); };
    addEventListener("scroll", onScroll, { passive: true });
    return () => { io.disconnect(); removeEventListener("scroll", onScroll); removeEventListener("resize", size); };
  }, []);
  return <canvas ref={ref} className="thunder" aria-hidden />;
}

/**
 * Shield throw: when the Missions section comes into view, a round shield (our own emblem: a pod
 * hexagon) spins in from the side, ricochets and settles. It stands for prestop_sleep, the control
 * that "holds the line".
 */
export function ShieldThrow() {
  const [go, setGo] = useState(false);
  const me = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = me.current?.parentElement; // the section this shield guards
    if (!el || reduced()) return;
    const io = new IntersectionObserver(([e]) => { if (e.isIntersecting) { setGo(true); io.disconnect(); } }, { threshold: 0.2 });
    io.observe(el);
    return () => io.disconnect();
  }, []);
  return (
    <div ref={me} className={`shield-throw ${go ? "go" : ""}`} aria-hidden title="prestop_sleep · the control: holds the line for 12 s">
      <svg viewBox="0 0 100 100">
        <circle cx="50" cy="50" r="48" fill="#8a1f2b" stroke="#e6ecf5" strokeWidth="2" />
        <circle cx="50" cy="50" r="38" fill="#c9ced6" />
        <circle cx="50" cy="50" r="28" fill="#8a1f2b" />
        <circle cx="50" cy="50" r="18" fill="#1e3f8a" />
        <path d="M50 37 L61 43.5 L61 56.5 L50 63 L39 56.5 L39 43.5Z" fill="#e6ecf5" />
      </svg>
      <span className="mono small">prestop_sleep · holds the line</span>
    </div>
  );
}

/**
 * Arc reactor: a chest-core style ring in the corner that fills with scroll progress and glows
 * when the API is connected (the power source of the dashboard).
 */
export function Reactor({ online }: { online: boolean }) {
  const [p, setP] = useState(0);
  useEffect(() => {
    let raf = 0;
    const on = () => { if (raf) return; raf = requestAnimationFrame(() => { raf = 0; setP(scrollY / Math.max(1, document.documentElement.scrollHeight - innerHeight)); }); };
    addEventListener("scroll", on, { passive: true }); on();
    return () => removeEventListener("scroll", on);
  }, []);
  const C = 2 * Math.PI * 40;
  return (
    <div className={`reactor ${online ? "on" : "off"}`} title={`scroll ${Math.round(p * 100)}% · api ${online ? "connected" : "offline"}`} aria-label={`page progress ${Math.round(p * 100)} percent; API ${online ? "connected" : "offline"}`}>
      <svg viewBox="0 0 100 100">
        <circle cx="50" cy="50" r="46" className="r-case" />
        <circle cx="50" cy="50" r="40" className="r-track" />
        <circle cx="50" cy="50" r="40" className="r-fill" strokeDasharray={C} strokeDashoffset={C * (1 - p)} />
        {Array.from({ length: 10 }, (_, i) => <rect key={i} x="47" y="16" width="6" height="12" rx="1" className="r-coil" transform={`rotate(${i * 36} 50 50)`} />)}
        <circle cx="50" cy="50" r="14" className="r-core" />
      </svg>
      <span className="mono">{Math.round(p * 100)}%</span>
    </div>
  );
}

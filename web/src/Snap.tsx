import { useRef, useState } from "react";

/**
 * The snap = the kill switch. Explains what rehearsals_enabled OFF does, with a dust effect
 * on the target element. It does not call Flagsmith; it shows what the switch means.
 */
export default function Snap({ target }: { target: string }) {
  const [snapped, setSnapped] = useState(false);
  const canvas = useRef<HTMLCanvasElement>(null);

  const snap = () => {
    if (snapped) return;
    setSnapped(true);
    const el = document.querySelector<HTMLElement>(target);
    const cv = canvas.current;
    const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (el && cv && !reduced) {
      const r = el.getBoundingClientRect();
      cv.width = innerWidth; cv.height = innerHeight;
      const g = cv.getContext("2d")!;
      const ps = Array.from({ length: 900 }, () => ({
        x: r.left + Math.random() * r.width, y: r.top + Math.random() * r.height,
        vx: 0.5 + Math.random() * 2.5, vy: -0.6 - Math.random() * 1.4, a: 1, d: Math.random() * 30,
        c: Math.random() < 0.5 ? "212,175,55" : "233,242,236",
      }));
      let f = 0;
      const step = () => {
        g.clearRect(0, 0, cv.width, cv.height);
        f++;
        for (const p of ps) {
          if (f < p.d) { g.fillStyle = `rgba(${p.c},.9)`; g.fillRect(p.x, p.y, 2, 2); continue; }
          p.x += p.vx; p.y += p.vy; p.vx *= 1.01; p.a -= 0.012;
          if (p.a > 0) { g.fillStyle = `rgba(${p.c},${p.a})`; g.fillRect(p.x, p.y, 2, 2); }
        }
        if (f < 120) requestAnimationFrame(step); else g.clearRect(0, 0, cv.width, cv.height);
      };
      el.classList.add("dusting");
      requestAnimationFrame(step);
    }
    setTimeout(() => { el?.classList.remove("dusting"); setSnapped(false); }, 5200);
  };

  return (
    <>
      <canvas ref={canvas} className="snap-dust" aria-hidden />
      <button className={`snap ${snapped ? "fired" : ""}`} onClick={snap} aria-describedby="snap-why">
        <span className="snap-gems" aria-hidden>{["#3fa9ff", "#ffd23f", "#ff3b4e", "#b04cff", "#2bff88", "#ff9a2e"].map((c) => <i key={c} style={{ background: c }} />)}</span>
        {snapped ? "preview · what rehearsals_enabled = OFF does" : "the snap · kill switch (preview)"}
      </button>
      <p id="snap-why" className="mono small snap-why">
        {snapped
          ? "Preview only: this button changed nothing in Flagsmith. With the real flag OFF, the runner refuses to start new rehearsals once it next reads the flag; pods already shutting down still finish their shutdown."
          : "In Flagsmith, turning rehearsals_enabled OFF stops new rehearsals at the runner's next flag check, with no deploy. This button only plays an animation."}
      </p>
    </>
  );
}

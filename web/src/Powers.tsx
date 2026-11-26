/**
 * One Avenger power per shutdown variant. Original SVG/CSS effects (fan tribute).
 */
export const POWERS: Record<string, { hero: string; power: string; why: string; color: string }> = {
  none: { hero: "Hulk", power: "smash", why: "stops instantly: requests in flight are crushed", color: "#7dff3a" },
  prestop_sleep: { hero: "Captain", power: "shield", why: "holds the line for 12 s, then lets go (the control)", color: "#3fa9ff" },
  sleep_then_drain: { hero: "Strange", power: "time spell", why: "waits 12 s, then finishes every request in time", color: "#2bff88" },
  drain_then_exit: { hero: "Thor", power: "lightning gate", why: "seals the gate at once, then finishes the rest", color: "#ffd23f" },
};

export function PowerFx({ mode, size = 64 }: { mode: string; size?: number }) {
  const p = POWERS[mode];
  if (!p) return null;
  return (
    <svg className={`power power-${mode}`} width={size} height={size} viewBox="0 0 100 100" style={{ ["--p" as string]: p.color }} aria-label={`${p.hero}: ${p.power}`}>
      {mode === "prestop_sleep" && (<>
        <circle className="ring r1" cx="50" cy="50" r="40" /><circle className="ring r2" cx="50" cy="50" r="30" /><circle className="ring r3" cx="50" cy="50" r="18" />
        <path className="hex" d="M50 6 L88 28 L88 72 L50 94 L12 72 L12 28Z" />
      </>)}
      {mode === "sleep_then_drain" && (<>
        <circle className="rune" cx="50" cy="50" r="42" /><circle className="rune inner" cx="50" cy="50" r="28" />
        <path className="rune-star" d="M50 10 L61 41 L92 41 L67 60 L76 90 L50 72 L24 90 L33 60 L8 41 L39 41Z" />
      </>)}
      {mode === "drain_then_exit" && (<>
        <rect className="gate" x="18" y="10" width="64" height="80" rx="4" />
        <path className="bolt" d="M56 12 L34 52 L50 52 L40 90 L68 44 L52 44 L64 12Z" />
      </>)}
      {mode === "none" && (<>
        <circle className="wave w1" cx="50" cy="50" r="10" /><circle className="wave w2" cx="50" cy="50" r="10" />
        <path className="crack" d="M50 20 L44 40 L56 48 L42 66 L52 80" />
      </>)}
    </svg>
  );
}

export function PowerTag({ mode }: { mode: string }) {
  const p = POWERS[mode];
  if (!p) return <span className="mono">{mode}</span>;
  return (
    <span className="power-tag" style={{ ["--p" as string]: p.color }} title={p.why}>
      <PowerFx mode={mode} size={22} /> <b>{p.hero}'s {p.power}</b> <span className="mono small">({mode})</span>
    </span>
  );
}

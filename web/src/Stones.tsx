import { useState } from "react";

/**
 * The six stones of Dr Doom: each is one real part of the project, with a live value.
 * Fan-made tribute visuals (original CSS gems); no official artwork.
 */
export interface StoneStats { runs: number; scheduled: number; completed: number; failed: number; unobserved: number; synthetic: number; events: number; lanes: number; decision: string }

const syn = (s: StoneStats) => (s.synthetic ? ` · ${s.synthetic} synthetic run${s.synthetic > 1 ? "s" : ""}` : "");

interface Stone { key: string; name: string; color: string; part: string; does: string; value: (s: StoneStats) => string }

export const STONES: Stone[] = [
  { key: "space", name: "Space", color: "#3fa9ff", part: "the Kubernetes cluster",
    does: "Where every test happens: a local kind cluster with up to 4 isolated lanes (namespaces), one replica per scored rollout.",
    value: (s) => `${s.lanes} lanes` },
  { key: "mind", name: "Mind", color: "#ffd23f", part: "Flagsmith",
    does: "Decides at preStop how the doomed pod shuts down: shutdown_mode variants, sleep 12 s, drain 25 s, and the kill switch.",
    value: (s) => s.decision },
  { key: "reality", name: "Reality", color: "#ff3b4e", part: "the evidence ledger",
    does: "What really happened: client and server notebooks matched by request ID, so every request is completed, failed or vanished.",
    value: (s) => `${s.completed} completed · ${s.failed} failed · ${s.unobserved} unobserved${syn(s)}` },
  { key: "power", name: "Power", color: "#b04cff", part: "the traffic generator",
    does: "Sends the force of simulated requests through every rollout, with frozen client settings so every variant is tested fairly.",
    value: (s) => `${s.scheduled} requests scheduled${syn(s)}` },
  { key: "time", name: "Time", color: "#2bff88", part: "the replay timeline",
    does: "Rewinds a rollout millisecond by millisecond, and replays a saved failure on a fresh namespace: PASS, FAIL or INCONCLUSIVE.",
    value: (s) => `${s.events} events in view` },
  { key: "soul", name: "Soul", color: "#ff9a2e", part: "the reducer",
    does: "Finds the essence of a failure: shrinks a failing run to the smallest recipe that still fails, then proves the fix turns it green.",
    value: (s) => `${s.failed} confirmed failures · ${s.unobserved} unobserved to study` },
];

export default function Stones({ stats }: { stats: StoneStats }) {
  const [open, setOpen] = useState<string>("mind");
  const cur = STONES.find((s) => s.key === open)!;
  return (
    <div className="stones">
      <div className="gauntlet" role="tablist" aria-label="The six stones">
        <div className="gauntlet-ring" aria-hidden />
        {STONES.map((s, i) => (
          <button key={s.key} role="tab" aria-selected={s.key === open} className={`stone ${s.key === open ? "on" : ""}`}
            style={{ ["--g" as string]: s.color, ["--i" as string]: i }} onClick={() => setOpen(s.key)} onMouseEnter={() => setOpen(s.key)}>
            <span className="gem" aria-hidden />
            <span className="stone-name">{s.name}</span>
          </button>
        ))}
      </div>
      <div className="stone-panel" key={cur.key} style={{ ["--g" as string]: cur.color }} role="tabpanel">
        <span className="mono small">the {cur.name.toLowerCase()} stone is</span>
        <h3>{cur.part}</h3>
        <p>{cur.does}</p>
        <b className="mono">{cur.value(stats)}</b>
      </div>
    </div>
  );
}

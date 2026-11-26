import { useState } from "react";

/**
 * Crew cards. Photos go in web/public/crew/<file>; each is painted in code with an
 * SVG filter (posterize + ink outline + sunset duotone) into a poster-style character.
 * A missing photo falls back to a neon silhouette.
 */
export interface Member { name: string; role: string; job: string; photo: string; color: string }

export const CREW: Member[] = [
  { name: "Praneeth", role: "A", job: "the mechanic · builds the pods, Kubernetes and the reducer", photo: "/crew/a.jpg", color: "#2de2e6" },
  { name: "Karthik", role: "B", job: "the getaway driver · runs the traffic, evidence and replays · crew boss", photo: "/crew/b.jpg", color: "#ffe14d" },
  { name: "Deepak", role: "C", job: "the fixer · wires Flagsmith, experiments and the CI export", photo: "/crew/c.jpg", color: "#b14cff" },
  { name: "Jayaram", role: "D", job: "the face · API, this UI, the demo and the story", photo: "/crew/d.jpg", color: "#ff2e88" },
];

export const PosterFilter = () => (
  <svg width="0" height="0" style={{ position: "absolute" }} aria-hidden>
    <filter id="poster" colorInterpolationFilters="sRGB">
      <feColorMatrix type="saturate" values="1.4" result="sat" />
      <feComponentTransfer in="sat" result="post">
        <feFuncR type="discrete" tableValues="0 .35 .7 1" />
        <feFuncG type="discrete" tableValues="0 .3 .65 1" />
        <feFuncB type="discrete" tableValues="0 .4 .75 1" />
      </feComponentTransfer>
      <feColorMatrix in="SourceGraphic" type="saturate" values="0" result="grey" />
      <feConvolveMatrix in="grey" order="3" kernelMatrix="-1 -1 -1 -1 8 -1 -1 -1 -1" result="edges" />
      <feColorMatrix in="edges" type="matrix" values="0 0 0 0 0  0 0 0 0 0  0 0 0 0 0  -2 -2 -2 0 1" result="ink" />
      <feComposite in="post" in2="ink" operator="in" />
    </filter>
  </svg>
);

function Card({ m, i }: { m: Member; i: number }) {
  const [ok, setOk] = useState(true);
  return (
    <figure className="crew-card" style={{ ["--c" as string]: m.color, animationDelay: `${i * 120}ms` }}>
      <div className="crew-art">
        {ok ? <img src={m.photo} alt={`${m.name}, painted portrait`} onError={() => setOk(false)} /> : <div className="crew-silhouette" aria-label="photo coming soon" />}
        <span className="crew-role">{m.role}</span>
      </div>
      <figcaption>
        <b>{m.name}</b>
        <span className="mono small">{m.job}</span>
      </figcaption>
    </figure>
  );
}

export default function Crew() {
  return (
    <div className="crew">
      <PosterFilter />
      {CREW.map((m, i) => <Card key={m.role} m={m} i={i} />)}
    </div>
  );
}

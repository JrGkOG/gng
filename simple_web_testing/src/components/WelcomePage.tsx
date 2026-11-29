import { useEffect, useMemo, useRef, useState } from "react";
import {
  MODE_GUIDE,
  conversionRate,
  formatModeShortName,
  formatPct,
  type DevHealth,
  type Fetched,
  type HealthStatus,
  type Results,
  type ShutdownModeName,
} from "../api";
import type { CombinedRunItem } from "./RunsListPanel";
import type { TabId } from "./Sidebar";

interface WelcomePageProps {
  runs: CombinedRunItem[];
  results: Fetched<Results> | null;
  health: Fetched<HealthStatus> | null;
  devHealth: Fetched<DevHealth> | null;
  onEnterEngine: (targetTab?: TabId, preselectMode?: ShutdownModeName) => void;
}

interface Particle {
  x: number;
  y: number;
  vx: number;
  vy: number;
  radius: number;
  isFailed: boolean;
  shattered: boolean;
  alpha: number;
  fragments: { x: number; y: number; vx: number; vy: number; alpha: number }[];
}

const STRATEGIES: {
  mode: "prestop_sleep" | "sleep_then_drain" | "drain_then_exit";
  tag: string;
  subtitle: string;
  chips: { label: string; tone?: "ok" | "sky" | "fail" }[];
  note: string;
  featured?: boolean;
}[] = [
  {
    mode: "prestop_sleep",
    tag: "CONTROL BASELINE",
    subtitle: "sleep + exit (naive wait)",
    chips: [{ label: "preStop (12s)" }, { label: "SIGTERM" }, { label: "exit(0)", tone: "fail" }],
    note: "Waits for EndpointSlice removal during preStop, then exits immediately on SIGTERM without draining slow in-flight requests.",
  },
  {
    mode: "sleep_then_drain",
    tag: "COORDINATED DRAIN",
    subtitle: "sleep + Connection: close + drain",
    chips: [
      { label: "preStop (12s)", tone: "ok" },
      { label: "SIGTERM", tone: "ok" },
      { label: "Drain (25s)", tone: "sky" },
    ],
    note: "Waits for endpoint propagation, signals HTTP/1.1 Connection: close to shed keep-alive sockets, and drains active work within 50 s.",
    featured: true,
  },
  {
    mode: "drain_then_exit",
    tag: "IMMEDIATE DRAIN",
    subtitle: "fail readiness + drain in-flight",
    chips: [{ label: "No preStop" }, { label: "SIGTERM" }, { label: "Drain (25s)", tone: "sky" }],
    note: "Stops accepting new requests right away and finishes in-flight work, risking late-arrival resets while kube-proxy updates routes.",
  },
];

export default function WelcomePage({
  runs,
  results,
  health,
  devHealth,
  onEnterEngine,
}: WelcomePageProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [countdown, setCountdown] = useState(50.0);
  const [copiedCode, setCopiedCode] = useState<string | null>(null);

  // Respect prefers-reduced-motion for live timer and particle canvas.
  useEffect(() => {
    const reduced =
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reduced) return;

    const timer = window.setInterval(() => {
      setCountdown((prev) => {
        const next = prev - 0.05;
        return next <= 0 ? 50.0 : next;
      });
    }, 50);
    return () => window.clearInterval(timer);
  }, []);

  // Interactive HTTP request particle flow toward central pod emblem.
  useEffect(() => {
    const reduced =
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reduced) return;
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    let width = 0;
    let height = 0;
    let rafId = 0;

    const resize = () => {
      const rect = canvas.getBoundingClientRect();
      width = canvas.width = Math.max(320, Math.floor(rect.width));
      height = canvas.height = Math.max(320, Math.floor(rect.height));
    };
    resize();
    window.addEventListener("resize", resize);

    const resetParticle = (p: Particle, randomX = false) => {
      p.x = randomX ? Math.random() * width * 0.45 : Math.random() * (width * 0.25);
      p.y = height * 0.34 + Math.random() * (height * 0.32);
      p.vx = 1.1 + Math.random() * 1.9;
      p.vy = (Math.random() - 0.5) * 0.35;
      p.radius = 1.8 + Math.random() * 1.8;
      p.isFailed = Math.random() < 0.16;
      p.shattered = false;
      p.alpha = 0.22 + Math.random() * 0.52;
      p.fragments = [];
    };

    const particles: Particle[] = Array.from({ length: 42 }, () => {
      const p: Particle = {
        x: 0,
        y: 0,
        vx: 1,
        vy: 0,
        radius: 2,
        isFailed: false,
        shattered: false,
        alpha: 0.5,
        fragments: [],
      };
      resetParticle(p, true);
      return p;
    });

    const animate = () => {
      ctx.clearRect(0, 0, width, height);
      const cx = width * 0.5;
      const cy = height * 0.44;

      for (const p of particles) {
        p.x += p.vx;
        p.y += p.vy;
        const dist = Math.hypot(p.x - cx, p.y - cy);
        if (dist < 72 && !p.shattered) {
          if (p.isFailed) {
            p.shattered = true;
            p.fragments = Array.from({ length: 6 }, () => ({
              x: p.x,
              y: p.y,
              vx: (Math.random() - 0.5) * 3.6,
              vy: (Math.random() - 0.5) * 3.6,
              alpha: 0.95,
            }));
          } else {
            p.vy += 0.65;
          }
        }

        if (!p.shattered) {
          ctx.beginPath();
          ctx.arc(p.x, p.y, p.radius, 0, Math.PI * 2);
          ctx.fillStyle = p.isFailed
            ? `rgba(244, 63, 94, ${p.alpha})`
            : `rgba(78, 222, 163, ${p.alpha})`;
          ctx.fill();

          ctx.beginPath();
          ctx.moveTo(p.x, p.y);
          ctx.lineTo(p.x - p.vx * 6, p.y - p.vy * 6);
          ctx.strokeStyle = p.isFailed
            ? `rgba(244, 63, 94, ${p.alpha * 0.3})`
            : `rgba(78, 222, 163, ${p.alpha * 0.3})`;
          ctx.stroke();
        } else {
          for (const frag of p.fragments) {
            frag.x += frag.vx;
            frag.y += frag.vy;
            frag.alpha -= 0.038;
            if (frag.alpha > 0) {
              ctx.beginPath();
              ctx.arc(frag.x, frag.y, 1.5, 0, Math.PI * 2);
              ctx.fillStyle = `rgba(244, 63, 94, ${frag.alpha})`;
              ctx.fill();
            }
          }
        }

        if (p.x > width + 20 || (p.shattered && p.fragments.every((f) => f.alpha <= 0))) {
          resetParticle(p, false);
        }
      }

      rafId = window.requestAnimationFrame(animate);
    };

    rafId = window.requestAnimationFrame(animate);
    return () => {
      window.removeEventListener("resize", resize);
      window.cancelAnimationFrame(rafId);
    };
  }, []);

  // Enter key shortcut to launch the rehearsal engine cleanly (ignored on interactive focus).
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key !== "Enter" || e.metaKey || e.ctrlKey || e.altKey || e.shiftKey) return;
      const tag = (document.activeElement?.tagName ?? "").toUpperCase();
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || tag === "A" || tag === "BUTTON") {
        return;
      }
      e.preventDefault();
      onEnterEngine("runs");
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onEnterEngine]);

  const apiOnline = health?.ok === true;
  const sandboxOnline = devHealth?.ok === true;

  // Lookup live/fixture arm stats from /api/v1/results truthfully (never fabricated).
  const resultsArmMap = useMemo(() => {
    const out: Record<
      string,
      { rate: number | null; valid: number; conversions: number; over60: number | null; synthetic: boolean }
    > = {};
    if (!results?.ok) return out;
    const primaryEnv =
      results.data.environments.find((e) => e.arms.length > 0) ?? results.data.environments[0];
    if (!primaryEnv) return out;
    for (const arm of primaryEnv.arms) {
      out[arm.mode] = {
        rate: conversionRate(arm),
        valid: arm.valid_runs,
        conversions: arm.conversions,
        over60: arm.guardrail_over_60s_rate,
        synthetic: results.data.synthetic,
      };
    }
    return out;
  }, [results]);

  const tickerItems = useMemo(() => {
    if (runs.length === 0) {
      return [
        {
          id: "status-1",
          runId: "ready",
          mode: sandboxOnline ? "sandbox :8001 online" : "preview mode",
          outcome: apiOnline ? `api :8000 (${health.latencyMs}ms)` : "api :8000 offline",
          tone: sandboxOnline || apiOnline ? ("ok" as const) : ("warn" as const),
          tag: "SIMULATED",
        },
        {
          id: "status-2",
          runId: "policy",
          mode: "Pre-Stop Sleep · Sleep & Drain · Immediate Drain",
          outcome: "press Enter to launch rehearsal suite",
          tone: "sky" as const,
          tag: "READY",
        },
      ];
    }
    return runs.slice(0, 8).map((r) => ({
      id: r.run_id,
      runId: r.run_id,
      mode: formatModeShortName(r.assigned_mode),
      outcome:
        r.requests_failed === 0 && r.requests_unobserved === 0
          ? `0 dropped · ${r.requests_completed}/${r.requests_total} ok`
          : `${r.requests_failed} dropped · ${r.requests_completed}/${r.requests_total} ok`,
      tone:
        r.requests_failed > 0
          ? ("fail" as const)
          : r.requests_unobserved > 0
            ? ("warn" as const)
            : ("ok" as const),
      tag: r.origin === "dev_sandbox" ? "SANDBOX" : r.synthetic ? "SYNTHETIC" : "MEASURED",
    }));
  }, [runs, sandboxOnline, apiOnline, health]);

  const copyText = async (key: string, value: string) => {
    try {
      await navigator.clipboard.writeText(value);
      setCopiedCode(key);
      window.setTimeout(() => setCopiedCode(null), 1800);
    } catch {
      setCopiedCode(null);
    }
  };

  return (
    <div className="ot-welcome">
      <a href="#welcome-hero" className="skip-link visually-hidden">
        Skip to content
      </a>

      {/* Fixed Top Navigation Bar */}
      <header className="ot-w-header">
        <div className="ot-w-header-left">
          <a href="#welcome-hero" className="ot-w-brand">
            <svg width="24" height="24" viewBox="0 0 28 28" fill="none" aria-hidden="true">
              <polygon
                points="14,2 25,8 25,20 14,26 3,20 3,8"
                stroke="#262a34"
                strokeWidth="1.5"
                fill="#12141a"
              />
              <path
                d="M14 2 L13 11 L16 16 L14 26"
                stroke="#10b981"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
              <circle cx="14" cy="14" r="1.6" fill="#4edea3" />
            </svg>
            <span className="ot-w-brand-title">DR DOOM</span>
            <span className="ot-w-brand-sub">Kubernetes Replay Engine</span>
          </a>

          <span className="ot-divider-v ot-w-hide-sm" aria-hidden="true" />

          <span className="ot-w-cluster-chip ot-w-hide-md">
            <span className="ot-w-dim">TARGET</span>
            <span className="ot-code-inline">
              {sandboxOnline ? "sandbox :8001" : "preview"} · :8000 {apiOnline ? "ok" : "off"}
            </span>
          </span>
        </div>

        <nav className="ot-w-nav" aria-label="Welcome page sections">
          <a href="#the-problem">01 The Defect</a>
          <a href="#how-it-works">02 Rehearsal Engine</a>
          <a href="#strategies">03 Strategies</a>
          <a href="#flagsmith">04 Flagsmith</a>
        </nav>

        <div className="ot-w-header-right">
          <span className="ot-badge ot-badge-warn ot-w-hide-sm">
            <span className="ot-status-pip is-warn" aria-hidden="true" />
            SIMULATED TRAFFIC · DEV UI
          </span>
          <button
            type="button"
            className="ot-btn ot-btn-primary ot-btn-sm"
            onClick={() => onEnterEngine("runs")}
          >
            Enter Engine &rarr;
          </button>
        </div>
      </header>

      {/* SECTION 1: FULL-VIEWPORT HERO */}
      <section id="welcome-hero" tabIndex={-1} className="ot-w-hero">
        <canvas ref={canvasRef} className="ot-w-particles" aria-hidden="true" />
        <div className="ot-w-radial-green" aria-hidden="true" />
        <div className="ot-w-radial-rose" aria-hidden="true" />

        <div className="ot-w-hero-spacer" aria-hidden="true" />

        <div className="ot-w-hero-center">
          {/* Doomsday Countdown Chip */}
          <div className="ot-w-countdown" role="note">
            <span className="ot-status-pip is-fail" aria-hidden="true" />
            <span className="mono" style={{ color: "var(--rose)", fontWeight: 600 }}>
              T&minus;{countdown.toFixed(2)}s · SIGTERM INBOUND
            </span>
            <span style={{ color: "var(--text-muted)" }}>|</span>
            <span className="mono" style={{ color: "var(--text-secondary)" }}>
              K8S POD DRAIN IMMINENT
            </span>
          </div>

          {/* Center Emblem: Hexagonal Pod Split by Fault Crack + Concentric Clock Rings */}
          <div className="ot-w-emblem" aria-hidden="true">
            <svg className="ot-w-clock-svg" viewBox="0 0 260 260" fill="none">
              <defs>
                <linearGradient id="otRadarGrad" x1="0" y1="1" x2="0" y2="0">
                  <stop offset="0%" stopColor="#10b981" stopOpacity="0" />
                  <stop offset="100%" stopColor="#4edea3" stopOpacity="0.85" />
                </linearGradient>
                <linearGradient id="otEcgGrad" x1="0%" y1="0%" x2="100%" y2="0%">
                  <stop offset="0%" stopColor="#10b981" />
                  <stop offset="42%" stopColor="#10b981" />
                  <stop offset="55%" stopColor="#f43f5e" />
                  <stop offset="72%" stopColor="#10b981" />
                  <stop offset="100%" stopColor="#4edea3" />
                </linearGradient>
              </defs>

              <circle
                cx="130"
                cy="130"
                r="124"
                stroke="#262a34"
                strokeWidth="1"
                strokeDasharray="2 4"
                opacity="0.7"
              />
              <circle cx="130" cy="130" r="104" stroke="#1d212a" strokeWidth="1" />
              <circle
                cx="130"
                cy="130"
                r="86"
                stroke="#181c24"
                strokeWidth="1"
                strokeDasharray="1 3"
              />

              <g className="ot-w-radar">
                <line x1="130" y1="130" x2="130" y2="6" stroke="url(#otRadarGrad)" strokeWidth="1.5" />
              </g>

              {/* Clock Phase Markers: 0s, 12s preStop, 37s drain, 50s grace */}
              <line x1="130" y1="6" x2="130" y2="16" stroke="#4edea3" strokeWidth="2" />
              <text
                x="130"
                y="26"
                textAnchor="middle"
                fontFamily="JetBrains Mono, monospace"
                fontSize="8"
                fill="#4edea3"
                fontWeight="600"
              >
                0s
              </text>

              <line x1="224" y1="140" x2="215" y2="139" stroke="#f59e0b" strokeWidth="2" />
              <text
                x="210"
                y="151"
                textAnchor="end"
                fontFamily="JetBrains Mono, monospace"
                fontSize="7.5"
                fill="#fbbf24"
              >
                12s preStop
              </text>

              <line x1="36" y1="140" x2="45" y2="139" stroke="#38bdf8" strokeWidth="2" />
              <text
                x="50"
                y="151"
                textAnchor="start"
                fontFamily="JetBrains Mono, monospace"
                fontSize="7.5"
                fill="#7bd0ff"
              >
                37s drain
              </text>

              <line x1="62" y1="60" x2="69" y2="67" stroke="#f43f5e" strokeWidth="2" />
              <text
                x="62"
                y="52"
                textAnchor="middle"
                fontFamily="JetBrains Mono, monospace"
                fontSize="7.5"
                fill="#fb7185"
              >
                50s grace
              </text>
            </svg>

            <svg className="ot-w-pod-svg" viewBox="0 0 120 120" fill="none">
              <polygon
                points="60,6 108,33 108,87 60,114 12,87 12,33"
                fill="#12141a"
                stroke="#262a34"
                strokeWidth="2"
              />
              <path d="M60 6 L12 33 L12 87 L60 114 Z" fill="#161922" opacity="0.65" />
              <path
                d="M60 6 L55 35 L68 50 L52 75 L63 92 L60 114"
                stroke="#f43f5e"
                strokeWidth="2.4"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
              <path
                d="M55 35 L66 42 L60 62 L74 80 L63 92"
                stroke="#10b981"
                strokeWidth="1.5"
                strokeLinecap="round"
                strokeLinejoin="round"
                opacity="0.85"
              />
              <path
                className="ot-w-ecg"
                d="M16 60 L38 60 L42 46 L46 74 L50 60 L62 60 L66 84 L72 32 L78 68 L84 60 L104 60"
                stroke="url(#otEcgGrad)"
                strokeWidth="2.4"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
              <circle cx="60" cy="60" r="3" fill="#4edea3" />
            </svg>
          </div>

          <h1 className="ot-w-wordmark">DR DOOM</h1>

          <p className="ot-w-tagline">
            every deploy kills a pod.{" "}
            <span className="ot-w-tagline-accent">we decide how it dies.</span>
          </p>

          <div className="ot-w-cta-stack">
            <button
              type="button"
              className="ot-w-enter-btn"
              onClick={() => onEnterEngine("runs")}
            >
              <span>ENTER THE ENGINE</span>
              <span className="mono" aria-hidden="true">
                &rarr;
              </span>
            </button>
            <span className="ot-w-shortcut-hint">
              press <kbd className="ot-w-kbd">↵ Enter</kbd> or click to launch the rehearsal suite
            </span>
          </div>
        </div>

        {/* Bottom Live Telemetry Ticker (Strictly Real Loaded Data) */}
        <div className="ot-w-hero-bottom">
          <div className="ot-w-ticker" aria-label="Live loaded telemetry runs">
            <div className="ot-w-ticker-label">
              <span className="ot-status-pip" aria-hidden="true" />
              <span>LIVE TELEMETRY</span>
            </div>
            <div className="ot-w-ticker-viewport">
              <div className="ot-w-ticker-track">
                {[...tickerItems, ...tickerItems].map((item, i) => (
                  <span key={`${item.id}-${i}`} className="ot-w-ticker-item">
                    <span style={{ color: "var(--text-strong)", fontWeight: 600 }}>
                      {item.runId}
                    </span>
                    <span className="ot-w-dim">·</span>
                    <span style={{ color: "var(--sky)" }}>{item.mode}</span>
                    <span className="ot-w-dim">·</span>
                    <span
                      style={{
                        color:
                          item.tone === "ok"
                            ? "var(--emerald)"
                            : item.tone === "fail"
                              ? "var(--rose)"
                              : item.tone === "warn"
                                ? "var(--amber)"
                                : "var(--sky)",
                        fontWeight: 600,
                      }}
                    >
                      {item.outcome}
                    </span>
                    <span className="ot-badge" style={{ blockSize: "18px", fontSize: "9.5px" }}>
                      {item.tag}
                    </span>
                    <span className="ot-w-dim">|</span>
                  </span>
                ))}
              </div>
            </div>
          </div>

          <a href="#the-problem" className="ot-w-scroll-cue">
            <span>FORENSIC DEFECT ARCHITECTURE</span>
            <span aria-hidden="true">&darr;</span>
          </a>
        </div>
      </section>

      {/* SECTION 2: THE PROBLEM */}
      <section id="the-problem" className="ot-w-section">
        <div className="ot-w-problem-grid">
          <div className="ot-w-copy-col">
            <span className="ot-badge ot-badge-fail" style={{ justifySelf: "start" }}>
              <span className="ot-status-pip is-fail" aria-hidden="true" />
              THE KUBERNETES ASYNC RACE CONDITION
            </span>
            <h2 className="ot-w-h2">502s on every rollout.</h2>
            <p className="ot-w-lead">
              When a pod terminates while serving live traffic, Kubernetes delivers{" "}
              <code className="ot-code-inline">SIGTERM</code> and updates{" "}
              <code className="ot-code-inline">EndpointSlice</code> asynchronously.
            </p>
            <p className="ot-w-body">
              Clients and kube-proxy keep routing requests to the terminating pod while its socket
              shuts down. Hardcoding <code className="ot-code-inline">preStop: sleep</code> without
              draining still kills slow requests and leaves keep-alive connections broken.
            </p>

            <div className="ot-w-stat-pair">
              <div>
                <div className="mono ot-w-stat-big" style={{ color: "var(--rose)" }}>
                  50 s
                </div>
                <div className="ot-w-stat-label">BOUNDED POD GRACE BUDGET (12s + 25s + 13s)</div>
              </div>
              <div>
                <div className="mono ot-w-stat-big" style={{ color: "var(--amber)" }}>
                  HTTP/1.1
                </div>
                <div className="ot-w-stat-label">CONNECTION: CLOSE DRAIN VERIFICATION</div>
              </div>
            </div>
          </div>

          {/* Illustrative Terminal Timeline Card */}
          <div className="ot-card" style={{ padding: "18px" }}>
            <div className="ot-w-term-head">
              <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                <span className="ot-w-dot" />
                <span className="ot-w-dot" />
                <span className="ot-w-dot" />
                <span className="mono" style={{ fontSize: "12px", color: "var(--text-secondary)" }}>
                  k8s-pod-demise-timeline.trace
                </span>
              </div>
              <span className="ot-badge ot-badge-warn">ILLUSTRATIVE DIAGRAM</span>
            </div>

            <div className="ot-w-diagram-scale">
              <span>T+0.0s (Deploy)</span>
              <span>T+5.0s</span>
              <span style={{ color: "var(--rose)", fontWeight: 600 }}>SIGTERM</span>
              <span style={{ color: "var(--amber)" }}>Endpoints synced</span>
              <span>T+20.0s</span>
            </div>

            <div className="ot-w-lane">
              <div className="ot-w-lane-head">
                <span>LANE 1: Old Pod (sample-service)</span>
                <span style={{ color: "var(--rose)" }}>Abrupt exit without drain</span>
              </div>
              <div className="ot-w-lane-bar">
                <div className="ot-w-seg-ok" style={{ inlineSize: "48%" }}>
                  Serving /work
                </div>
                <div className="ot-w-seg-fail" style={{ inlineSize: "14%" }}>
                  SIGTERM
                </div>
                <div className="ot-w-seg-dead" style={{ inlineSize: "38%" }}>
                  CLOSED SOCKET
                </div>
              </div>
            </div>

            <div className="ot-w-lane" style={{ borderColor: "var(--rose-border)" }}>
              <div className="ot-w-lane-head">
                <span>LANE 2: kube-proxy / ClusterIP Service</span>
                <span style={{ color: "var(--rose)" }}>ENDPOINT PROPAGATION GAP</span>
              </div>
              <div className="ot-w-lane-bar">
                <div className="ot-w-seg-sky" style={{ inlineSize: "48%" }}>
                  Route Active
                </div>
                <div className="ot-w-seg-fail" style={{ inlineSize: "20%" }}>
                  STALE ROUTE
                </div>
                <div className="ot-w-seg-ok" style={{ inlineSize: "32%" }}>
                  New Pod Only
                </div>
              </div>
            </div>

            <pre className="ot-terminal" style={{ fontSize: "11px" }}>
              {`[REQ-0001] GET /work?duration_ms=300  -> 200 OK (old pod)
[REQ-0003] GET /work?duration_ms=18000 -> connection_reset (aborted at SIGTERM)
[REQ-0005] GET /work?duration_ms=3500 -> connection_refused (stale endpoint)
[REQ-0008] GET /work?duration_ms=2800 -> 200 OK (routed to replacement pod)`}
            </pre>
          </div>
        </div>
      </section>

      {/* SECTION 3: 4-STAGE REHEARSAL PIPELINE */}
      <section id="how-it-works" className="ot-w-section">
        <div className="ot-w-section-center">
          <span className="ot-badge ot-badge-sky">02 DETERMINISTIC REHEARSAL PIPELINE</span>
          <h2 className="ot-w-h2">How Dr Doom Solves Kubernetes Rollout Trauma</h2>
          <p className="ot-w-lead" style={{ maxInlineSize: "620px" }}>
            A closed-loop testing engine that rehearses pod shutdowns, measures real dropped
            requests, and preserves minimal failing cases as CI regressions.
          </p>
        </div>

        <div className="ot-kpi-grid-4">
          {[
            {
              num: "01",
              title: "Rehearse",
              desc: "Replace a real pod on local kind or in the dev sandbox under deterministic HTTP/1.1 traffic.",
              meta: "doom rehearse · HTTP/1.1",
            },
            {
              num: "02",
              title: "Experiment",
              desc: "Flagsmith assigns a shutdown strategy at preStop and scores Zero Dropped Requests + 60 s handoff.",
              meta: "doom compare · 3 arms",
            },
            {
              num: "03",
              title: "Roll Out",
              desc: "Promote the winning shutdown policy via Flagsmith with zero image rebuild and an instant kill switch.",
              meta: "Rehearsals kill switch",
            },
            {
              num: "04",
              title: "Keep the Test",
              desc: "Bounded delta reduction shrinks a failing rollout into a 6-request deterministic CI regression check.",
              meta: "doom replay · 0 cloud keys",
            },
          ].map((step) => (
            <article key={step.num} className="ot-card" style={{ gap: "12px" }}>
              <span className="ot-badge" style={{ justifySelf: "start" }}>
                {step.num}
              </span>
              <h3 className="ot-card-title">{step.title}</h3>
              <p className="ot-hint">{step.desc}</p>
              <span
                className="mono"
                style={{
                  fontSize: "11px",
                  color: "var(--emerald)",
                  paddingBlockStart: "8px",
                  borderBlockStart: "1px solid var(--border-subtle)",
                }}
              >
                {step.meta}
              </span>
            </article>
          ))}
        </div>
      </section>

      {/* SECTION 4: THE THREE TERMINATION STRATEGIES */}
      <section id="strategies" className="ot-w-section">
        <div className="ot-page-header" style={{ marginBlockEnd: "20px" }}>
          <div className="ot-page-header-left">
            <span className="ot-badge" style={{ justifySelf: "start" }}>
              03 SHUTDOWN ARCHETYPES
            </span>
            <h2 className="ot-w-h2">The Three Termination Strategies</h2>
          </div>
          <p className="ot-w-body" style={{ maxInlineSize: "380px", margin: 0 }}>
            Evaluated across <strong>Short API Calls</strong> and{" "}
            <strong>Long-Running Requests</strong> workloads. Click any strategy to test it
            interactively inside the engine.
          </p>
        </div>

        <div className="ot-strategy-matrix">
          {STRATEGIES.map((s) => {
            const live = resultsArmMap[s.mode];
            const guide = MODE_GUIDE[s.mode];
            return (
              <article
                key={s.mode}
                className={`ot-strategy-col ${s.featured ? "is-winner" : ""}`}
              >
                <div className="ot-card-head">
                  <div>
                    <span className="ot-label-upper">{s.tag}</span>
                    <h3
                      style={{ margin: "4px 0 2px", fontSize: "16px", color: "var(--text-strong)" }}
                    >
                      {guide.label}
                    </h3>
                    <span className="mono" style={{ fontSize: "11.5px", color: "var(--text-muted)" }}>
                      {s.subtitle}
                    </span>
                  </div>
                  {live && (
                    <span className={`ot-badge ${live.synthetic ? "ot-badge-warn" : "ot-badge-ok"}`}>
                      {live.synthetic ? "FIXTURE" : "MEASURED"}
                    </span>
                  )}
                </div>

                {live && (
                  <div className="ot-strategy-kpis">
                    <div className="ot-col-metric">
                      <span className="ot-col-metric-label">Zero-Drop Rate</span>
                      <span
                        className={`ot-kpi-figure ${s.featured ? "tone-ok" : ""}`}
                        style={{ fontSize: "20px" }}
                      >
                        {formatPct(live.rate)}
                      </span>
                      <span className="mono" style={{ fontSize: "10.5px", color: "var(--text-muted)" }}>
                        {live.conversions}/{live.valid} valid
                      </span>
                    </div>
                    <div className="ot-col-metric">
                      <span className="ot-col-metric-label">Over 60s</span>
                      <span className="ot-kpi-figure" style={{ fontSize: "20px" }}>
                        {formatPct(live.over60)}
                      </span>
                      <span className="mono" style={{ fontSize: "10.5px", color: "var(--text-muted)" }}>
                        guardrail
                      </span>
                    </div>
                  </div>
                )}

                <div style={{ display: "grid", gap: "6px" }}>
                  <span className="ot-label-upper">Execution Lifecycle</span>
                  <div className="ot-lifecycle-strip">
                    {s.chips.map((c, idx) => (
                      <span key={c.label} style={{ display: "inline-flex", alignItems: "center", gap: "6px" }}>
                        {idx > 0 && <span className="ot-phase-arrow">&rarr;</span>}
                        <span
                          className={`ot-phase-chip ${
                            c.tone === "ok"
                              ? "is-active"
                              : c.tone === "sky"
                                ? "is-sky"
                                : c.tone === "fail"
                                  ? "is-fail"
                                  : ""
                          }`}
                        >
                          {c.label}
                        </span>
                      </span>
                    ))}
                  </div>
                </div>

                <p className="ot-hint">{s.note}</p>

                <button
                  type="button"
                  className={`ot-btn ${s.featured ? "ot-btn-primary" : ""}`}
                  onClick={() => onEnterEngine("switches", s.mode)}
                >
                  Test {formatModeShortName(s.mode)} in Engine &rarr;
                </button>
              </article>
            );
          })}
        </div>
      </section>

      {/* SECTION 5: FLAGSMITH INTEGRATION */}
      <section id="flagsmith" className="ot-w-section">
        <div className="ot-card" style={{ padding: "28px" }}>
          <div className="ot-page-header">
            <div className="ot-page-header-left">
              <span className="ot-badge ot-badge-ok" style={{ justifySelf: "start" }}>
                FEATURE FLAGGING &amp; MULTIVARIATE REHEARSALS
              </span>
              <h2 className="ot-w-h2">Powered by Flagsmith Experimentation Engine</h2>
              <p className="ot-w-body" style={{ margin: 0 }}>
                Zero-redeploy shutdown policy arbitration evaluated locally in-process at{" "}
                <code className="ot-code-inline">preStop</code> — never at pod startup.
              </p>
            </div>
            <span className="ot-badge">Flagsmith Track 01</span>
          </div>

          <div className="ot-kpi-grid-4">
            {[
              {
                eyebrow: "01 MULTIVARIATE",
                title: "Shutdown Strategy Flag",
                desc: "Splits rehearsal identities across Pre-Stop Sleep Only, Coordinated Sleep & Drain, and Immediate Graceful Drain.",
                foot: "Equal thirds · local SDK eval",
                color: "var(--emerald)",
              },
              {
                eyebrow: "02 METRICS",
                title: "Dual Conversion Scoring",
                desc: "Publishes Zero Dropped Requests and 60-Second Handoff outcomes via a durable outbox.",
                foot: "Reconciled client + pod logs",
                color: "var(--sky)",
              },
              {
                eyebrow: "03 WORKLOADS",
                title: "Short API & Long Requests",
                desc: "Evaluates fast API bursts and 20 s long-running jobs independently under frozen client settings.",
                foot: "Isolated lab environments",
                color: "var(--amber)",
              },
              {
                eyebrow: "04 CIRCUIT BREAKER",
                title: "Rehearsals Kill Switch",
                desc: "Global stop gate checked before every rollout; fails closed and refuses new starts immediately.",
                foot: "Instant kill switch",
                color: "var(--rose)",
              },
            ].map((item) => (
              <div
                key={item.eyebrow}
                className="ot-kpi-card"
                style={{ background: "var(--bg-canvas)" }}
              >
                <span className="mono" style={{ fontSize: "10.5px", color: item.color }}>
                  {item.eyebrow}
                </span>
                <strong style={{ fontSize: "13.5px", color: "var(--text-strong)" }}>
                  {item.title}
                </strong>
                <p className="ot-hint" style={{ fontSize: "12px" }}>
                  {item.desc}
                </p>
                <span className="mono" style={{ fontSize: "10.5px", color: item.color }}>
                  {item.foot}
                </span>
              </div>
            ))}
          </div>

          <div className="ot-cli-bar">
            <span>
              <span style={{ color: "var(--text-muted)" }}>&gt;</span>{" "}
              <span style={{ color: "var(--sky)" }}>decision</span> ={" "}
              <span style={{ color: "var(--text-strong)" }}>
                adapter.evaluate(identity, traits)
              </span>{" "}
              <span style={{ color: "var(--text-muted)" }}># evaluated inside preStop hook</span>
            </span>
            <button
              type="button"
              className="ot-btn ot-btn-sm"
              onClick={() =>
                void copyText("py", "decision = adapter.evaluate(identity, traits)")
              }
            >
              {copiedCode === "py" ? "Copied" : "Copy"}
            </button>
          </div>
        </div>
      </section>

      {/* SECTION 6: FINAL CTA */}
      <section className="ot-w-final-cta">
        <div className="ot-w-final-inner">
          <div className="ot-brand-icon" style={{ inlineSize: "38px", blockSize: "38px" }} aria-hidden="true">
            <span className="ot-status-pip" style={{ inlineSize: "10px", blockSize: "10px" }} />
          </div>
          <h2 className="ot-w-h2" style={{ fontSize: "clamp(1.8rem, 3.6vw, 2.6rem)" }}>
            Rehearse the doom before it ships.
          </h2>
          <p className="ot-w-lead" style={{ maxInlineSize: "520px" }}>
            Enter the mission-control dashboard to flip manual feature switches, scale synthetic
            users, and trace every pod cutover request.
          </p>
          <button
            type="button"
            className="ot-w-enter-btn"
            onClick={() => onEnterEngine("runs")}
          >
            <span>ENTER THE ENGINE</span>
            <span className="mono" aria-hidden="true">
              &rarr;
            </span>
          </button>
          <button
            type="button"
            className="ot-btn ot-btn-sm mono"
            onClick={() => void copyText("cli", "make demo-offline")}
          >
            $ make demo-offline · {copiedCode === "cli" ? "Copied" : "Copy"}
          </button>
        </div>
      </section>

      {/* FOOTER */}
      <footer className="ot-w-footer">
        <div className="ot-w-footer-inner">
          <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: "10px" }}>
            <strong style={{ color: "var(--text-primary)" }}>DR DOOM TELEMETRY ENGINE</strong>
            <span>·</span>
            <span>Simple Web Testing UI (Dev Sandbox)</span>
            <span>·</span>
            <span>Built with Flagsmith</span>
          </div>
          <div style={{ textAlign: "right" }}>
            Results come from simulated traffic on a local <code className="ot-code-inline">kind</code>{" "}
            cluster or dev sandbox; not a production zero-downtime guarantee.
          </div>
        </div>
      </footer>
    </div>
  );
}

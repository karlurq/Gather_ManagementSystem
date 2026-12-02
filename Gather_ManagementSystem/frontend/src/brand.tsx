import { useEffect, useRef, type CSSProperties, type ElementType, type ReactNode } from "react";

/** The Tide palette used by the bubbles, the celebration burst and the loader: amber, coral, mint, sky and sand. */
export const PALETTE = ["#ffb42e", "#ff5d73", "#2ee6c5", "#5ec8ff", "#fff4d6"];

/** A custom property such as --i or --w, which React's CSSProperties type does not know about. */
export const vars = (v: Record<string, string | number>) => v as CSSProperties;

const reducedMotion = () => typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/** Small seeded random numbers, so decorative layouts stay the same on every render. */
function seeded(seed: number) {
  let a = seed;
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/* ---------------- logo ---------------- */

/** The Gather mark: a swallow-tail flag on a pole. */
export function Mark({ size = 30 }: { size?: number }) {
  return (
    <svg className="mark" width={size} height={size} viewBox="0 0 32 32" aria-hidden="true" focusable="false">
      <rect width="32" height="32" rx="9" fill="#ffb42e" />
      <path d="M10 7.5v17.5" stroke="#0c2033" strokeWidth="2.6" strokeLinecap="round" />
      <path className="mark-flag" d="M12 8.5h12.5l-3.6 4.4 3.6 4.4H12z" fill="#0c2033" />
    </svg>
  );
}

export function Logo({ tone = "on-light", size }: { tone?: "on-light" | "on-dark"; size?: number }) {
  return (
    <span className={`logo ${tone}`}>
      <Mark size={size} />
      <span className="logo-word">gather<i>.</i></span>
    </span>
  );
}

/* ---------------- aurora and bubbles ---------------- */

/** Soft light that drifts behind dark hero areas: three blurred glows, a faint grid and a rising wave. Decorative. */
export function Aurora() {
  return (
    <div className="aurora" aria-hidden="true">
      <i className="ab a1" /><i className="ab a2" /><i className="ab a3" />
      <span className="agrid" />
    </div>
  );
}

/** Glowing bubbles that rise slowly through dark areas. Decorative, hidden when motion is reduced. */
export function Bubbles({ count = 18, seed = 7 }: { count?: number; seed?: number }) {
  const rnd = seeded(seed);
  const bubbles = Array.from({ length: count }, (_, i) => {
    const size = 6 + rnd() * 16;
    return { left: rnd() * 100, delay: -rnd() * 18, dur: 12 + rnd() * 10, size, color: PALETTE[i % PALETTE.length], drift: (rnd() - 0.5) * 90, ring: i % 3 === 0 };
  });
  return (
    <div className="bubbles" aria-hidden="true">
      {bubbles.map((p, i) => (
        <i key={i} className={p.ring ? "ring" : ""}
          style={vars({ left: `${p.left}%`, width: p.size, height: p.size, "--c": p.color, animationDelay: `${p.delay}s`, animationDuration: `${p.dur}s`, "--drift": `${p.drift}px` })} />
      ))}
    </div>
  );
}

/** A burst of sparks from a point on the screen, for celebrations. Skipped when motion is reduced. */
export function burst(x: number, y: number) {
  if (reducedMotion() || typeof document === "undefined") return;
  const root = document.createElement("div");
  root.className = "burst";
  root.setAttribute("aria-hidden", "true");
  root.style.left = `${x}px`;
  root.style.top = `${y}px`;
  for (let i = 0; i < 36; i++) {
    const p = document.createElement("i");
    const angle = Math.random() * Math.PI * 2;
    const dist = 80 + Math.random() * 210;
    p.style.background = PALETTE[i % PALETTE.length];
    p.style.width = `${6 + Math.random() * 6}px`;
    p.style.height = `${8 + Math.random() * 10}px`;
    if (i % 3 === 0) p.style.borderRadius = "50%";
    root.appendChild(p);
    p.animate(
      [
        { transform: "translate(0,0) rotate(0deg)", opacity: 1 },
        { transform: `translate(${Math.cos(angle) * dist}px, ${Math.sin(angle) * dist + 130}px) rotate(${Math.random() * 720 - 360}deg)`, opacity: 0 },
      ],
      { duration: 900 + Math.random() * 800, easing: "cubic-bezier(.15,.7,.3,1)", fill: "forwards" },
    );
  }
  document.body.appendChild(root);
  window.setTimeout(() => root.remove(), 1900);
}

/* ---------------- numbers ---------------- */

/** A figure that counts up from zero when it appears (pure CSS, see .cu in landing.css). Anything that is not a whole number is shown as it is. */
export function CountUp({ value }: { value: string | number }) {
  if (typeof value === "number" && Number.isInteger(value) && value >= 0 && value < 1e7) return <b className="cu" style={vars({ "--n": value })} aria-label={String(value)} />;
  return <b>{value}</b>;
}

/* ---------------- reveal on scroll ---------------- */

/** Adds the class "in" once the element scrolls into view. CSS decides what that starts. */
export function Reveal({ as = "div", className = "", delay = 0, children }: { as?: "div" | "section" | "li" | "article"; className?: string; delay?: number; children?: ReactNode }) {
  const ref = useRef<HTMLElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (!("IntersectionObserver" in window)) { el.classList.add("in"); return; }
    const io = new IntersectionObserver((entries) => {
      if (entries.some((e) => e.isIntersecting)) { el.classList.add("in"); io.disconnect(); }
    }, { threshold: 0.18, rootMargin: "0px 0px -6% 0px" });
    io.observe(el);
    return () => io.disconnect();
  }, []);
  const Tag = as as ElementType;
  return <Tag ref={ref} className={`reveal ${className}`} style={vars({ "--rd": `${delay}ms` })}>{children}</Tag>;
}

/* ---------------- ticket art ---------------- */

/** A decorative QR-like pattern. It is not a real code and does not scan. */
export function FakeQr({ seed = 3 }: { seed?: number }) {
  const N = 15;
  const rnd = seeded(seed);
  const cells: [number, number][] = [];
  const inFinder = (x: number, y: number) => (x < 8 && y < 8) || (x > N - 9 && y < 8) || (x < 8 && y > N - 9);
  for (let y = 0; y < N; y++) for (let x = 0; x < N; x++) if (!inFinder(x, y) && rnd() > 0.52) cells.push([x, y]);
  const finder = (x: number, y: number) => (
    <g key={`${x}-${y}`}>
      <rect x={x} y={y} width="7" height="7" />
      <rect x={x + 1} y={y + 1} width="5" height="5" fill="var(--qr-bg, #fff)" />
      <rect x={x + 2} y={y + 2} width="3" height="3" />
    </g>
  );
  return (
    <svg className="fake-qr" viewBox={`0 0 ${N} ${N}`} shapeRendering="crispEdges" aria-hidden="true" focusable="false" fill="currentColor">
      {finder(0, 0)}{finder(N - 7, 0)}{finder(0, N - 7)}
      {cells.map(([x, y]) => <rect key={`${x}-${y}`} x={x} y={y} width="1" height="1" />)}
    </svg>
  );
}

/** A ticket with a notched edge that gets scanned and stamped on a loop. */
export function TicketCard({ name = "Ana Reyes", event = "Harbour Lights Summit", code = "HL7K-9KQ2" }: { name?: string; event?: string; code?: string }) {
  return (
    <div className="ticket-art" aria-hidden="true">
      <div className="t-body">
        <div className="t-main">
          <small>Your ticket</small>
          <b>{name}</b>
          <span>{event}</span>
          <span className="t-code">{code}</span>
        </div>
        <div className="t-stub">
          <FakeQr />
          <span className="t-scan" />
        </div>
        <span className="t-stamp">Checked in</span>
      </div>
    </div>
  );
}

/* ---------------- loading and empty states ---------------- */

/** Three bouncing dots. */
export function Loader({ label = "Loading" }: { label?: string }) {
  return <span className="loader" role="status"><i /><i /><i /><span className="sr">{label}</span></span>;
}

/** Full-screen splash while we find out who is signed in. */
export function Splash({ children }: { children?: ReactNode }) {
  return (
    <main className="splash">
      <Logo tone="on-dark" size={38} />
      {children ?? <Loader label="Loading Gather" />}
    </main>
  );
}

/** A small ticket with two stars, for empty lists. */
export function EmptyArt() {
  return (
    <svg className="empty-art" width="96" height="72" viewBox="0 0 96 72" aria-hidden="true" focusable="false">
      <g className="ea-ticket">
        <path d="M14 18h68a4 4 0 0 1 4 4v8a6 6 0 0 0 0 12v8a4 4 0 0 1-4 4H14a4 4 0 0 1-4-4v-8a6 6 0 0 0 0-12v-8a4 4 0 0 1 4-4z" fill="var(--brand-wash)" stroke="var(--brand)" strokeWidth="2" />
        <path d="M62 22v28" stroke="#0a6cc4" strokeWidth="2" strokeDasharray="3 4" />
        <path d="M24 30h26M24 38h16" stroke="#5ec8ff" strokeWidth="3" strokeLinecap="round" />
      </g>
      <path className="ea-star a" d="M82 8l2.2 4.8L89 15l-4.8 2.2L82 22l-2.2-4.8L75 15l4.8-2.2z" fill="#ffb42e" />
      <path className="ea-star b" d="M12 6l1.6 3.4L17 11l-3.4 1.6L12 16l-1.6-3.4L7 11l3.4-1.6z" fill="#ff5d73" />
    </svg>
  );
}

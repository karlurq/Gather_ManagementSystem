import { useEffect, useState, type MouseEvent } from "react";
import { Activity, CalendarRange, ChartNoAxesColumn, Check, Flag, QrCode, Sparkles, Ticket, TriangleAlert, Users } from "lucide-react";
import { Aurora, Bubbles, burst, FakeQr, Logo, PALETTE, Reveal, TicketCard, vars } from "./brand";
import { ThemeToggle } from "./ThemeToggle";

const celebrate = (e: MouseEvent) => burst(e.clientX, e.clientY);

/* ------------------------------------------------------------------ nav */

function Nav() {
  const [solid, setSolid] = useState(false);
  useEffect(() => {
    const on = () => setSolid(window.scrollY > 24);
    on();
    window.addEventListener("scroll", on, { passive: true });
    return () => window.removeEventListener("scroll", on);
  }, []);
  return (
    <div className={`lp-nav ${solid ? "solid" : ""}`}>
      <div className="lp-wrap lp-nav-in">
        <a href="#/" className="lp-logo" aria-label="Gather home"><Logo tone="on-dark" /></a>
        <nav className="lp-links" aria-label="Page sections">
          <a href="#features">Features</a>
          <a href="#how">How it works</a>
          <a href="#alerts">Alerts</a>
          <a href="#audiences">Who it’s for</a>
        </nav>
        <div className="lp-nav-end">
          <ThemeToggle />
          <a className="lp-btn line small" href="#/signin">Sign in</a>
          <a className="lp-btn sun small" href="#/signup/organizer" onClick={celebrate}>Get started</a>
        </div>
      </div>
    </div>
  );
}

/* ----------------------------------------------------------------- hero */

const HEADLINE = ["Know", "what’s", "wrong", "before", "your", "attendees", "do."];

function HeroStage() {
  return (
    <div className="stage" aria-hidden="true">
      <div className="s-card s-live"><i className="live-dot" />Live<b className="cu" style={vars({ "--n": 64 })} /><span>checked in</span></div>

      <div className="s-card s-event">
        <div className="s-top">
          <span className="stub"><small>Sat</small><b>13</b><small>Mar</small></span>
          <span className="s-head"><b>Harbour Lights Summit</b><span>Main Hall, 9:00 am</span></span>
          <span className="tag open">Open</span>
        </div>
        <div className="s-meter"><i /></div>
        <div className="s-meta"><span><b className="cu" style={vars({ "--n": 140 })} /> of 180 spots filled</span><span>40 left</span></div>
      </div>

      <div className="s-ticket"><TicketCard /></div>

      <div className="s-card s-alert">
        <div className="al-swap">
          <div className="al-a"><TriangleAlert size={20} /><span><b>Main Hall is double-booked</b><small>Two events, Saturday 2:00 pm</small></span></div>
          <div className="al-b"><Check size={20} /><span><b>Moved to Room B</b><small>No clashes left</small></span></div>
        </div>
      </div>
    </div>
  );
}

function Hero() {
  return (
    <header className="lp-hero">
      <div className="lp-beam b1" aria-hidden="true" />
      <div className="lp-beam b2" aria-hidden="true" />
      <Aurora />
      <Bubbles count={20} />
      <div className="lp-wrap lp-hero-grid">
        <div className="lp-hero-copy">
          <h1>
            {HEADLINE.map((w, i) => <span key={i}><span className="w" style={vars({ "--w": i })}>{w}</span>{" "}</span>)}
          </h1>
          <p className="lp-lede">Gather runs sign-ups, check-in, teams, venues and budgets for every event you organize, and flags problems while there is still time to fix them.</p>
          <div className="lp-cta">
            <a className="lp-btn sun" href="#/signup/organizer" onClick={celebrate}>Start organizing</a>
            <a className="lp-btn line" href="#/signup/attendee">Find events to join</a>
          </div>
          <ul className="lp-proof">
            <li><QrCode size={18} /> QR ticket check-in</li>
            <li><Users size={18} /> Waitlists that fill themselves</li>
            <li><Activity size={18} /> Live attendance</li>
          </ul>
        </div>
        <HeroStage />
      </div>
      <svg className="lp-wave" viewBox="0 0 1440 60" preserveAspectRatio="none" aria-hidden="true" focusable="false"><path className="w1" d="M0 30C180 8 360 8 540 28S900 52 1080 30 1320 6 1440 24V60H0Z" /><path className="w2" d="M0 40C200 18 420 20 620 38S1000 58 1200 38 1380 24 1440 34V60H0Z" /></svg>
    </header>
  );
}

/* -------------------------------------------------------------- marquee */

const TICKER = ["Registration", "Waitlists", "QR check-in", "Live attendance", "Agendas", "Team roles", "Venues", "Budgets", "Reports", "AI assistant"];

function Marquee() {
  const row = (hidden: boolean) => (
    <ul className="marquee-row" aria-hidden={hidden || undefined}>
      {TICKER.map((t, i) => (
        <li key={t}>
          <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><rect x="2" y="2" width="10" height="10" rx="3" transform="rotate(45 7 7)" fill={PALETTE[i % PALETTE.length]} /></svg>
          {t}
        </li>
      ))}
    </ul>
  );
  return <div className="lp-marquee"><div className="marquee-track">{row(false)}{row(true)}</div></div>;
}

/* ------------------------------------------------------------- features */

function SchedGraphic() {
  return (
    <div className="g g-sched" aria-hidden="true">
      <div className="lane"><span>Main Hall</span><div className="track"><i className="blk a">Keynote</i><i className="blk b">Panel</i></div></div>
      <div className="lane"><span>Room B</span><div className="track"><i className="blk c">Workshop</i></div></div>
    </div>
  );
}

function SeatsGraphic() {
  return (
    <div className="g g-seats" aria-hidden="true">
      <div className="seats">
        {Array.from({ length: 10 }, (_, i) => <i key={i} className={`seat ${i === 5 ? "x" : ""}`} />)}
        <span className="wl">Waitlist: Mia</span>
      </div>
    </div>
  );
}

function QrGraphic() {
  return (
    <div className="g g-qr" aria-hidden="true">
      <div className="qrbox"><FakeQr seed={5} /><span className="t-scan" /></div>
      <span className="ok-chip"><Check size={14} /> Checked in</span>
    </div>
  );
}

function TeamGraphic() {
  const rows = [["Check-in lead", "AR"], ["Stage manager", "JM"], ["Registration desk", "LC"]];
  return (
    <div className="g g-team" aria-hidden="true">
      {rows.map(([role, ini], i) => (
        <div className="mem" key={role}>
          <i className={`av a${i}`}>{ini}</i>
          <span>{role}</span>
          <em className="st" style={vars({ "--k": i })}><b className="s-wait">Awaiting reply</b><b className="s-ok">Confirmed</b></em>
        </div>
      ))}
    </div>
  );
}

function BudgetGraphic() {
  return (
    <div className="g g-budget" aria-hidden="true">
      <div className="ring-wrap">
        <svg className="ring" viewBox="0 0 100 100">
          <circle className="ring-bg" cx="50" cy="50" r="38" />
          <circle className="ring-fg" cx="50" cy="50" r="38" pathLength={100} />
        </svg>
        <div className="ring-n"><b className="cu pct" style={vars({ "--n": 86 })} /><small>used</small></div>
      </div>
      <span className="warn-chip"><TriangleAlert size={14} /> Almost used</span>
    </div>
  );
}

function ReportGraphic() {
  return (
    <div className="g g-report" aria-hidden="true">
      <svg viewBox="0 0 520 150" className="rchart">
        <defs>
          <linearGradient id="rg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#5ec8ff" stopOpacity=".55" /><stop offset="1" stopColor="#5ec8ff" stopOpacity="0" /></linearGradient>
        </defs>
        <path className="r-area" d="M0 124C60 120 90 104 140 98S230 64 280 62 380 74 430 42 500 30 520 22V150H0Z" fill="url(#rg)" />
        <path className="r-line" pathLength={100} d="M0 124C60 120 90 104 140 98S230 64 280 62 380 74 430 42 500 30 520 22" />
        {[[140, 98], [280, 62], [430, 42]].map(([x, y], i) => <circle key={i} className="r-dot" style={vars({ "--k": i })} cx={x} cy={y} r="5" />)}
      </svg>
      <div className="r-stats">
        <span><b className="cu pct" style={vars({ "--n": 92 })} />Fill rate</span>
        <span><b className="cu pct" style={vars({ "--n": 81 })} />Show-up rate</span>
        <span><b className="cu" style={vars({ "--n": 7 })} />Late arrivals</span>
      </div>
      <small className="sample">Sample numbers</small>
    </div>
  );
}

const FEATURES = [
  { span: "s3", tint: "ocean", g: <SchedGraphic />, title: "Schedule without clashes", text: "Build agendas with sessions, speakers and rooms. Saved venues block double bookings and rooms that are too small." },
  { span: "s3", tint: "sun", g: <SeatsGraphic />, title: "Registration and waitlists", text: "Attendees sign up and get a ticket code. When someone cancels, the next person on the waitlist gets the spot." },
  { span: "s2", tint: "mint", g: <QrGraphic />, title: "Check-in by QR code", text: "Scan tickets with a phone camera or a USB scanner. Each ticket works once." },
  { span: "s2", tint: "sky", g: <TeamGraphic />, title: "Teams with clear roles", text: "Assign people to roles, set shifts and tasks, and see who has confirmed." },
  { span: "s2", tint: "coral", g: <BudgetGraphic />, title: "Budgets that warn you", text: "Track planned and actual costs, and get an alert before you go over." },
] as const;

function Features() {
  return (
    <section className="lp-sec" id="features" aria-labelledby="f-h">
      <div className="lp-wrap">
        <Reveal className="lp-head">
          <h2 id="f-h">One place for the whole event</h2>
          <p>From the first sign-up to the final report, every part of an event lives in the same app.</p>
        </Reveal>
        <div className="bento">
          {FEATURES.map((f, i) => (
            <Reveal as="article" key={f.title} className={`fc ${f.span} t-${f.tint}`} delay={i * 80}>
              {f.g}
              <h3>{f.title}</h3>
              <p>{f.text}</p>
            </Reveal>
          ))}
          <Reveal as="article" className="fc s6 wide t-ocean" delay={100}>
            <div className="wide-copy">
              <h3>Reports after the event</h3>
              <p>See fill rate, show-up rate, when people arrived and which sessions drew a crowd. Export to CSV or print the page.</p>
              <ul className="mini-list">
                <li><ChartNoAxesColumn size={16} /> Compare with the previous period</li>
                <li><CalendarRange size={16} /> Results by category and venue</li>
              </ul>
            </div>
            <ReportGraphic />
          </Reveal>
        </div>
      </div>
    </section>
  );
}

/* ---------------------------------------------------------------- steps */

const STEPS = [
  { icon: <Flag size={22} />, title: "Create", text: "Add the event, pick a venue and set how many people can come." },
  { icon: <Ticket size={22} />, title: "Open sign-ups", text: "Publish it. Attendees see it straight away and can register." },
  { icon: <QrCode size={22} />, title: "Run the day", text: "Check people in, watch who has arrived and keep your team on task." },
  { icon: <ChartNoAxesColumn size={22} />, title: "Review", text: "See turnout and spending, then export what you need." },
];

function Steps() {
  return (
    <section className="lp-sec tint" id="how" aria-labelledby="h-h">
      <div className="lp-wrap">
        <Reveal className="lp-head">
          <h2 id="h-h">How a Gather event runs</h2>
          <p>Four steps, and Gather keeps an eye on each one.</p>
        </Reveal>
        <Reveal as="div" className="steps-wrap">
          <ol className="steps">
            {STEPS.map((s, i) => (
              <li key={s.title} style={vars({ "--s": i })}>
                <span className="pin">{s.icon}</span>
                <h3><span className="sr">Step {i + 1}: </span>{s.title}</h3>
                <p>{s.text}</p>
              </li>
            ))}
          </ol>
        </Reveal>
      </div>
    </section>
  );
}

/* --------------------------------------------------------------- alerts */

const ALERTS = [
  { tone: "high", title: "Harbour Hall is booked twice on Saturday", text: "Harbour Lights Summit and Founders’ Night overlap from 2:00 to 3:30 pm.", act: "Open event" },
  { tone: "medium", title: "Design Workshop is 12 days away and 18% full", text: "Share the link, or lower the capacity to fit the room.", act: "Ask assistant" },
  { tone: "medium", title: "Check-in has no one assigned", text: "Harbour Lights Summit still needs 3 people in this role.", act: "View team plan" },
  { tone: "info", title: "Founders’ Night is live", text: "64 of 90 people have checked in so far.", act: "Monitor attendance" },
] as const;

function Alerts() {
  return (
    <section className="lp-dark" id="alerts" aria-labelledby="a-h">
      <Bubbles count={10} seed={21} />
      <div className="lp-wrap alerts-grid">
        <Reveal className="alerts-copy">
          <h2 id="a-h">Gather checks again after every change</h2>
          <p>Double-booked venues, events that are not filling, roles nobody covers and spending over budget all appear on your Today page, while there is still time to act.</p>
        </Reveal>
        <Reveal as="div" className="alert-stack">
          <ul>
            {ALERTS.map((a, i) => (
              <li key={a.title} className={`al ${a.tone}`} style={vars({ "--a": i })}>
                <span className="al-bar" />
                <span className="al-text"><b>{a.title}</b><span>{a.text}</span></span>
                <span className="al-act">{a.act}</span>
              </li>
            ))}
          </ul>
        </Reveal>
      </div>
    </section>
  );
}

/* ------------------------------------------------------------ audiences */

const ORG = [
  "Create, publish and cancel events, with a warning when a venue is double-booked",
  "Agendas with sessions, speakers and rooms",
  "Roles and tasks for your team, with confirmations",
  "Planned and actual spending against a budget",
  "Reports on fill rate, show-up rate and sign-ups",
  "Event descriptions drafted by the AI assistant",
];
const ATT = [
  "Browse upcoming events and register",
  "A QR ticket for quick check-in",
  "A waitlist that moves you up when a spot opens",
  "Events picked for you, with the reason",
  "Add any event to your calendar",
  "Cancel any time before it starts",
];

function Ticks({ items }: { items: string[] }) {
  return (
    <ul className="ticks">
      {items.map((t, i) => <li key={t} style={vars({ "--t": i })}><span className="tk"><Check size={14} strokeWidth={3} /></span>{t}</li>)}
    </ul>
  );
}

function Audiences() {
  return (
    <section className="lp-sec" id="audiences" aria-labelledby="u-h">
      <div className="lp-wrap">
        <Reveal className="lp-head">
          <h2 id="u-h">Pick how you use Gather</h2>
          <p>An organization account for those who run events, a personal one for those who join.</p>
        </Reveal>
        <div className="aud-grid">
          <Reveal as="article" className="aud org">
            <h3>Organizations run events</h3>
            <Ticks items={ORG} />
            <a className="lp-btn sun" href="#/signup/organizer" onClick={celebrate}>Register your organization</a>
            <a className="text-btn" href="#/signin">Sign in</a>
          </Reveal>
          <Reveal as="article" className="aud att" delay={120}>
            <h3>Attendees join them</h3>
            <Ticks items={ATT} />
            <a className="lp-btn ink" href="#/signup/attendee">Create an attendee account</a>
          </Reveal>
        </div>
      </div>
    </section>
  );
}

/* ----------------------------------------------------------- closing cta */

function Closing() {
  return (
    <section className="lp-close" aria-labelledby="c-h">
      <Bubbles count={22} seed={11} />
      <div className="lp-wrap">
        <Reveal className="close-in">
          <Sparkles className="close-spark" size={28} aria-hidden="true" />
          <h2 id="c-h">Run your next event with Gather</h2>
          <p>Create an account in a minute, then add your first event.</p>
          <div className="lp-cta center">
            <a className="lp-btn sun" href="#/signup/organizer" onClick={celebrate}>Start organizing</a>
            <a className="lp-btn line" href="#/signin">Sign in</a>
          </div>
        </Reveal>
      </div>
    </section>
  );
}

function Foot() {
  return (
    <footer className="lp-foot">
      <div className="lp-wrap foot-in">
        <Logo tone="on-dark" />
        <p>Event management that tells you what’s wrong before your attendees do.</p>
        <nav aria-label="Account"><a href="#/signin">Sign in</a><a href="#/team">Team sign-in</a><a href="#/signup">Create an account</a></nav>
        <small>© {new Date().getFullYear()} Gather</small>
      </div>
    </footer>
  );
}

/* ------------------------------------------------------------------ page */

export function Landing() {
  useEffect(() => { document.title = "Gather · Event management that tells you what’s wrong first"; }, []);
  return (
    <div className="lp">
      <a className="skip" href="#features">Skip to content</a>
      <Nav />
      <Hero />
      <main id="main">
        <Marquee />
        <Features />
        <Steps />
        <Alerts />
        <Audiences />
        <Closing />
      </main>
      <Foot />
    </div>
  );
}


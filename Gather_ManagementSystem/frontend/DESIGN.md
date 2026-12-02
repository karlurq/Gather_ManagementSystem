# Gather front-end design notes

**Concept: Tide.** Deep-sea navy surfaces, ocean-blue interaction colour, an amber spark and coral/mint accents.
Light that drifts (aurora glows, rising bubbles, flowing gradient lines) instead of the old purple festival bunting and confetti.

## Palette (tokens live in `src/styles.css` `:root`)
| Token | Hex | Used for |
| --- | --- | --- |
| `--night-950` / `--night-900` / `--night-800` / `--night-700` | #04121c / #0a1f33 / #10304d / #17436a | dark surfaces: sidebar, hero, top bars |
| `--ink` | #0c2033 | text |
| `--brand` / `--brand-deep` / `--brand-wash` | #0a6cc4 / #084e92 / #e3f0fc | links, primary buttons, focus rings, selected states |
| `--sun` | #ffb42e | the spark: CTAs on dark, active nav marker |
| `--coral` / `--sky` / `--mint` | #ff5d73 / #5ec8ff / #2ee6c5 | gradients, charts, glows |
| `--go` | #0b7a52 | meaning only: open, live, checked in |
| `--warn` / `--bad` | #9a5200 / #be2a4c | warnings and errors |

Text pairs were checked for WCAG AA contrast. White text on primary buttons sits on `--brand-deep` to `--brand` only (5.3:1 or better).
Accounts can pick another accent (Account settings). "Tide" is the default and is stored as an empty string; the retired `plum` value is treated as the default.

## Files
- `src/styles.css` component styles and the colour tokens.
- `src/theme.css` app chrome: dark sidebar, ticket-stub dates, button sweeps, growing bars, spring modals.
- `src/landing.css` landing page and sign-in layout, aurora, bubbles, wave divider.
- `src/motion.css` **the lively layer, loaded last**: ambient background, staggered lists, card hover lifts, gradient headings, animated sign-in border, shimmering meters, toasts with a countdown bar. Delete this one file to get the calmer look back.
- `src/brand.tsx` Logo, Aurora, Bubbles, CountUp, Reveal (scroll), burst() (celebration), TicketCard, Loader, EmptyArt.
- `src/Landing.tsx` the public page. Signed-out routes: `#/` landing, `#/signin`, `#/team` (team code sign-in), `#/signup`, `#/signup/organizer`.
- `src/TeamPortal.tsx` the page for people who sign in with a team code.

## Light and dark
- `src/themeMode.ts` holds the choice (saved per browser; follows the device until one is picked), `src/ThemeToggle.tsx` is the switch,
  and a short script in `index.html` applies it before the first paint.
- `src/dark.css` is loaded after `motion.css` and holds every dark value. It uses `screen`, so printing stays light.
- In new styles use the tokens: `--paper` for surfaces (not `#fff`) and `--brand-text` / `--brand-text-deep` for brand-coloured text.
- Ticket artwork and QR codes stay light on purpose.

## Motion
All animation is plain CSS (no dependency). Lists stagger with `:nth-child` delays, numbers count up through a registered `@property --n`,
and the sign-in card border spins through a registered `@property --ang`.
`prefers-reduced-motion` turns all movement off (styles.css) and every element still shows in its resting state.
motion.css uses CSS nesting (Chrome 120+, Safari 17.2+, Firefox 117+); Vite's build lowers it for older browsers.

<!-- BEGIN:nextjs-agent-rules -->
# This is NOT the Next.js you know

Next 16.2 with React 19.2 — APIs, conventions, and file structure may all differ from
your training data. Read the relevant guide in `node_modules/next/dist/docs/` (`01-app/`
for the App Router) before writing any code. Heed deprecation notices.
<!-- END:nextjs-agent-rules -->

<!-- BEGIN:design-context -->
# Design Context

Full spec — type scale, spacing, component states — is `docs/design.md`. Token values are
`app/globals.css`. Both are the source of truth; the notes below are only what is easy to
get wrong.

## Product Register
Design SERVES the tool. The interface should disappear into the analysis task.
Analytical, precise, calm. Every element clarifies signal from noise.

- **Clarity over Density** — whitespace and hierarchy guide the eye
- **Asset-Grounded Data** — high-res skin images anchor every analysis
- **Precision Tools** — every component behaves exactly once, predictably
- **Rich but Not Loud** — color only where it signals data or state

## Theming
- **There are two themes.** `:root` holds light, `[data-theme="dark"]` holds dark.
  `app/layout.tsx` sets `data-theme="dark"` on `<html>` and an inline script overrides it
  from `localStorage.theme`. Fresh sessions default to **dark** (the brand's primary;
  `ThemeProvider` no longer falls back to the system preference). **A new token must be
  defined in both blocks** or it silently falls back to the light value in dark mode.
- **One accent blue, no derivation.** `--accent` is a literal oklch value per theme
  (hue 250 in light, 250 in dark). It owns interaction *and* the forecast band; nothing
  else may use it. There is no `--brand` indirection anymore.
- Data colors flip lightness by theme (`--up`/`--down` are `oklch(42% …)` light,
  `oklch(65% …)` dark). Green/red are for price deltas only — never for emphasis.
  Never write a data color literal.

## Typography
- Inter (`--font-sans`) for UI, JetBrains Mono (`--font-mono`) for data. No display fonts.
- Body is 15px; the rest of the scale is the table in `docs/design.md`.
- Numeric content uses the `.font-data` class — it sets the mono family and `tabular-nums`
  together. Don't reach for `font-variant-numeric` directly.

## Styling
- Use the CSS custom properties from `app/globals.css` — never inline hex or raw `oklch()`.
- Widgets use the existing `.widget-block` class (bg-secondary + border + `--radius-sm`,
  hover → `--border-accent` / `--surface`), not a re-derived set of utilities.
- Radii are only `--radius-xs` 2px / `--radius-sm` 4px / `--radius-md` 6px.
- Primary button: `bg-accent text-background-primary`. No border + shadow on one element.
- No neon, no tactical gaming cliches, no decorative motion on product pages.
<!-- END:design-context -->

<!-- BEGIN:api-server -->
# API Server

FastAPI on port 8000. Start from `backend/`: `venv/bin/uvicorn main:app --port 8000`.

The route list changes often — read `backend/api/routes/` rather than trusting a list
here. The one thing that is easy to get wrong: per-item detail lives **under**
`/items/{item_id}/`, not at the top level.

`lib/api.ts` is the only place the frontend talks to the API; it reads
`NEXT_PUBLIC_API_URL` (default `http://localhost:8000`). Adding a backend route means
adding it here in the same change.

When adding migrations or columns, ensure the SQLAlchemy models match the production schema.
<!-- END:api-server -->

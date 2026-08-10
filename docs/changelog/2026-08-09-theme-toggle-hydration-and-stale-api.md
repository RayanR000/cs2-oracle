# Theme toggle SSR hydration fixed; stale API server was serving pre-accuracy routes

**Date:** 2026-08-09
**Type:** bug fix — frontend + ops

## Why

Every page logged a React hydration error on load: the theme toggle in `Header.tsx`
renders theme-dependent markup (`aria-label` + icon path), and SSR always rendered
`dark` while a fresh client initialized from `prefers-color-scheme` (e.g. `light`) —
so first hydration mismatched on every visit. Separately, the dev API on port 8000
turned out to be a stale uvicorn from Friday, running code that predated the
`/accuracy/headline` route: the accuracy page fetched it and got 404s (3 per load).

## Fixes

- `frontend/components/Header.tsx`: gate theme-dependent markup on a
  `useSyncExternalStore` mounted check (server snapshot `false`, client `true`), so
  SSR and first client render both emit the `dark` variant, then swap post-hydration.
  Chosen over a `useEffect`/`useState` flag because the react-hooks v6 lint rule flags
  synchronous setState in effects; `useSyncExternalStore` is the canonical
  hydration-safe pattern (same one next-themes uses).
- Ops: restarted the API with current code. Note: `backend/venv/bin/uvicorn` is broken
  — its shebang points at a renamed project path (`cs2-market-analyzer/...`) — so the
  server now runs as `venv/bin/python -m uvicorn main:app --port 8000`.

## Verification

- Headless Chromium across `/`, `/market`, `/items/[id]`, `/accuracy`, `/portfolio`:
  zero console errors, zero 404s.
- Theme toggle: dark↔light flips the `data-theme` attribute and persists via
  `localStorage` across reloads; hydration-clean in both directions.
- `npm run lint` 0 errors, `npx tsc --noEmit` clean, `npm run build` clean.

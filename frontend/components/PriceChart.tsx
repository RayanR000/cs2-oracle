'use client';

import { useEffect, useMemo, useRef } from 'react';
import { useReducedMotion } from 'framer-motion';

export interface ChartSeries {
  key: string;
  label: string;
  points: { t: number; price: number }[];
  primary?: boolean;
  dashed?: boolean;
}

export interface ForecastCorridor {
  t0: number;
  t1: number;
  q10: number;
  q50: number;
  q90: number;
}

interface PriceChartProps {
  series: ChartSeries[];
  corridor?: ForecastCorridor | null;
  height?: number;
  compact?: boolean;
  animate?: boolean;
}

interface Palette {
  paper: string;
  tertiary: string;
  muted: string;
  grid: string;
  accent: string;
  border: string;
}

interface GeoSeries {
  key: string;
  label: string;
  primary: boolean;
  dashed: boolean;
  pts: { x: number; y: number }[];
}

interface Geometry {
  series: GeoSeries[];
  corridor: { x0: number; x1: number; y10: number; y90: number; y50: number } | null;
}

interface MorphState {
  from: Geometry;
  to: Geometry;
  start: number;
}

const MONO_FAMILY = 'var(--font-jetbrains-mono), monospace';
const MORPH_MS = 340;

function readPalette(): Palette {
  const s = getComputedStyle(document.documentElement);
  const get = (name: string) => s.getPropertyValue(name).trim() || 'oklch(60% 0 0)';
  return {
    paper: get('--paper'),
    tertiary: get('--paper-tertiary'),
    muted: get('--paper-muted'),
    grid: get('--grid'),
    accent: get('--accent'),
    border: get('--border'),
  };
}

function easeOutCubic(t: number): number {
  return 1 - Math.pow(1 - t, 3);
}

function lerpGeometry(from: Geometry, to: Geometry, k: number): Geometry {
  const series = to.series.map((s) => {
    const f = from.series.find((fs) => fs.key === s.key);
    if (!f || f.pts.length === 0) return s;
    const pts = s.pts.map((p, i) => {
      const fIdx = Math.min(i, f.pts.length - 1);
      return { x: p.x, y: f.pts[fIdx].y + (p.y - f.pts[fIdx].y) * k };
    });
    return { key: s.key, label: s.label, primary: s.primary, dashed: s.dashed, pts };
  });
  let corridor: Geometry['corridor'] = null;
  if (to.corridor) {
    const f = from.corridor;
    corridor = {
      x0: f ? f.x0 + (to.corridor.x0 - f.x0) * k : to.corridor.x0,
      x1: f ? f.x1 + (to.corridor.x1 - f.x1) * k : to.corridor.x1,
      y10: f ? f.y10 + (to.corridor.y10 - f.y10) * k : to.corridor.y10,
      y90: f ? f.y90 + (to.corridor.y90 - f.y90) * k : to.corridor.y90,
      y50: f ? f.y50 + (to.corridor.y50 - f.y50) * k : to.corridor.y50,
    };
  }
  return { series, corridor };
}

export default function PriceChart({
  series,
  corridor,
  height = 364,
  compact = false,
  animate = true,
}: PriceChartProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const readoutRef = useRef<HTMLDivElement>(null);
  const hoverRef = useRef<{ x: number; y: number } | null>(null);
  const reducedMotion = useReducedMotion();

  const data = useMemo(
    () => ({
      series: series
        .map((s) => ({
          key: s.key,
          label: s.label,
          primary: s.primary ?? false,
          dashed: s.dashed ?? false,
          pts: s.points
            .filter((p) => Number.isFinite(p.price))
            .map((p) => ({ t: p.t, price: p.price }))
            .sort((a, b) => a.t - b.t),
        }))
        .filter((s) => s.pts.length > 0),
      corridor: corridor ?? null,
    }),
    [series, corridor]
  );

  const stateRef = useRef<{
    current: Geometry | null;
    morph: MorphState | null;
    morphWasUserDriven: boolean;
    raf: number;
  }>({ current: null, morph: null, morphWasUserDriven: false, raf: 0 });
  const layoutRef = useRef({ width: 0, height: 0, gutters: { l: 0, r: 0, t: 0, b: 0 } });

  useEffect(() => {
    const container = containerRef.current;
    const canvas = canvasRef.current;
    const readout = readoutRef.current;
    if (!container || !canvas || !readout) return;
    const state = stateRef.current;

    const draw = () => {
      const state = stateRef.current;
      const { width, height: h, gutters } = layoutRef.current;
      if (!width) return;
      const ctx = canvas.getContext('2d');
      if (!ctx) return;

      const { l, r, t, b } = gutters;
      const plotW = width - l - r;
      const plotH = h - t - b;
      if (plotW <= 0 || plotH <= 0) return;

      const palette = readPalette();
      const geo = state.current;

      ctx.clearRect(0, 0, width, h);

      if (!geo) {
        readout.style.display = 'none';
        return;
      }

      let tMin = Infinity;
      let tMax = -Infinity;
      let yMin = Infinity;
      let yMax = -Infinity;
      for (const s of geo.series) {
        for (const p of s.pts) {
          if (p.x < tMin) tMin = p.x;
          if (p.x > tMax) tMax = p.x;
          if (p.y < yMin) yMin = p.y;
          if (p.y > yMax) yMax = p.y;
        }
      }
      if (geo.corridor) {
        tMin = Math.min(tMin, geo.corridor.x0);
        tMax = Math.max(tMax, geo.corridor.x1);
        yMin = Math.min(yMin, geo.corridor.y10, geo.corridor.y90);
        yMax = Math.max(yMax, geo.corridor.y10, geo.corridor.y90);
      }
      if (!Number.isFinite(tMin) || !Number.isFinite(yMin)) {
        readout.style.display = 'none';
        return;
      }
      if (tMax === tMin) tMax = tMin + 1;
      if (yMax === yMin) {
        yMax += 1;
        yMin -= 1;
      }
      const padY = (yMax - yMin) * 0.07;
      yMin -= padY;
      yMax += padY;

      const X = (v: number) => l + ((v - tMin) / (tMax - tMin)) * plotW;
      const Y = (v: number) => t + (1 - (v - yMin) / (yMax - yMin)) * plotH;

      /* Horizontal hairlines with $ labels — the instrument's y-axis. */
      const hairlines = compact ? 3 : 5;
      ctx.font = `${compact ? 9 : 10}px ${MONO_FAMILY}`;
      ctx.textAlign = 'right';
      for (let i = 0; i < hairlines; i++) {
        const frac = i / (hairlines - 1);
        const y = t + frac * plotH;
        const price = yMax - frac * (yMax - yMin);
        ctx.strokeStyle = palette.grid;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(l, y);
        ctx.lineTo(l + plotW, y);
        ctx.stroke();
        ctx.fillStyle = palette.muted;
        const label = price >= 100 ? price.toFixed(0) : price.toFixed(2);
        ctx.fillText(`$${label}`, l - 8, y + 3);
      }

      /* The forecast band: translucent accent stratum, hairlines on the
         edges, the q50 inked through it. The only accent on the chart. */
      if (geo.corridor && geo.corridor.x1 > geo.corridor.x0) {
        const bx0 = X(geo.corridor.x0);
        const bx1 = X(geo.corridor.x1);
        const byTop = Y(geo.corridor.y90);
        const byBottom = Y(geo.corridor.y10);
        ctx.globalAlpha = 0.14;
        ctx.fillStyle = palette.accent;
        ctx.fillRect(bx0, byTop, bx1 - bx0, byBottom - byTop);
        ctx.globalAlpha = 0.45;
        ctx.strokeStyle = palette.accent;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(bx0, byTop);
        ctx.lineTo(bx1, byTop);
        ctx.moveTo(bx0, byBottom);
        ctx.lineTo(bx1, byBottom);
        ctx.stroke();
        ctx.globalAlpha = 1;
      }

      for (const s of geo.series) {
        ctx.beginPath();
        let penDown = false;
        for (let i = 0; i < s.pts.length; i++) {
          const p = s.pts[i];
          if (!Number.isFinite(p.y)) {
            penDown = false;
            continue;
          }
          if (!penDown) {
            ctx.moveTo(p.x, p.y);
            penDown = true;
          } else {
            ctx.lineTo(p.x, p.y);
          }
        }
        ctx.strokeStyle = s.primary ? palette.paper : palette.tertiary;
        ctx.lineWidth = s.primary ? 1.5 : 1.25;
        if (s.dashed) ctx.setLineDash([4, 3]);
        ctx.stroke();
        ctx.setLineDash([]);
      }

      if (geo.corridor) {
        ctx.strokeStyle = palette.accent;
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.moveTo(geo.corridor.x0, geo.corridor.y50);
        ctx.lineTo(geo.corridor.x1, geo.corridor.y50);
        ctx.stroke();
        ctx.fillStyle = palette.accent;
        ctx.beginPath();
        ctx.arc(geo.corridor.x1, geo.corridor.y50, 2.5, 0, Math.PI * 2);
        ctx.fill();
      }

      if (!compact) {
        ctx.textAlign = 'center';
        ctx.fillStyle = palette.muted;
        const labelCount = 5;
        const span = (tMax - tMin) / 86400000;
        for (let i = 0; i < labelCount; i++) {
          const frac = i / (labelCount - 1);
          const x = l + frac * plotW;
          const ts = tMin + frac * (tMax - tMin);
          const d = new Date(ts);
          let label: string;
          if (span > 730) label = d.toLocaleDateString([], { year: '2-digit' });
          else if (span > 180) label = d.toLocaleDateString([], { month: 'short' });
          else label = d.toLocaleDateString([], { month: 'short', day: 'numeric' });
          ctx.fillText(label, x, h - 6);
        }
      }

      const hover = hoverRef.current;
      if (hover && hover.x >= l && hover.x <= l + plotW && hover.y >= t && hover.y <= t + plotH) {
        ctx.strokeStyle = palette.grid;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(hover.x, t);
        ctx.lineTo(hover.x, t + plotH);
        ctx.stroke();

        const span = tMax - tMin;
        const ts = tMin + ((hover.x - l) / plotW) * span;
        const date = new Date(ts);
        const dateLabel =
          span / 86400000 > 366
            ? date.toLocaleDateString([], { month: 'short', day: 'numeric', year: 'numeric' })
            : date.toLocaleDateString([], { month: 'short', day: 'numeric' });

        let html = `<div class="text-[10px] font-semibold uppercase tracking-[0.08em] text-paper-tertiary">${dateLabel}</div>`;
        for (const s of geo.series) {
          let value: number | null = null;
          for (let i = 1; i < s.pts.length; i++) {
            const a = s.pts[i - 1];
            const b = s.pts[i];
            if (ts >= a.x && ts <= b.x) {
              value = a.y + ((ts - a.x) / (b.x - a.x)) * (b.y - a.y);
              break;
            }
          }
          if (value == null) continue;
          html += `<div class="flex items-center justify-between gap-6"><span class="font-data text-[11px]" style="color:${s.primary ? palette.paper : palette.tertiary}"><span class="inline-block w-2 h-[2px] rounded-full mr-2 align-middle" style="background-color:${s.primary ? palette.paper : palette.tertiary}"></span>${s.label}</span><span class="font-data text-xs text-paper">$${value.toFixed(2)}</span></div>`;
        }
        if (geo.corridor && ts >= geo.corridor.x0 && ts <= geo.corridor.x1) {
          html += `<div class="flex items-center justify-between gap-6"><span class="font-data text-[11px]" style="color:${palette.accent}"><span class="inline-block w-2 h-[2px] rounded-full mr-2 align-middle" style="background-color:${palette.accent}"></span>q50 forecast</span><span class="font-data text-xs text-paper">$${geo.corridor.y50.toFixed(2)}</span></div>`;
          html += `<div class="font-data text-[10px] text-paper-muted text-right">q10\u2013q90 &middot; $${geo.corridor.y10.toFixed(2)} \u2013 $${geo.corridor.y90.toFixed(2)}</div>`;
        }
        readout.innerHTML = html;
        readout.style.display = 'block';
        const rw = readout.offsetWidth;
        const rh = readout.offsetHeight;
        let rx = hover.x + 14;
        let ry = hover.y + 14;
        if (rx + rw > width - 6) rx = hover.x - rw - 14;
        if (ry + rh > h - 6) ry = h - rh - 6;
        readout.style.transform = `translate(${rx}px, ${ry}px)`;
      } else {
        readout.style.display = 'none';
      }
    };

    const buildGeometry = () => {
      const state = stateRef.current;
      const { width, gutters } = layoutRef.current;
      const plotW = width - gutters.l - gutters.r;
      if (plotW <= 0) return;

      let tMin = Infinity;
      let tMax = -Infinity;
      let yMin = Infinity;
      let yMax = -Infinity;
      const seriesWithPrices = data.series.filter((s) => s.pts.length > 0);
      for (const s of seriesWithPrices) {
        for (const p of s.pts) {
          if (p.t < tMin) tMin = p.t;
          if (p.t > tMax) tMax = p.t;
          if (p.price < yMin) yMin = p.price;
          if (p.price > yMax) yMax = p.price;
        }
      }
      if (data.corridor) {
        tMin = Math.min(tMin, data.corridor.t0);
        tMax = Math.max(tMax, data.corridor.t1);
        yMin = Math.min(yMin, data.corridor.q10, data.corridor.q90);
        yMax = Math.max(yMax, data.corridor.q10, data.corridor.q90);
      }
      if (!Number.isFinite(tMin) || !Number.isFinite(yMin)) return;
      if (tMax === tMin) tMax = tMin + 1;
      if (yMax === yMin) {
        yMax += 1;
        yMin -= 1;
      }
      const padY = (yMax - yMin) * 0.07;
      yMin -= padY;
      yMax += padY;

      const plotH = height - gutters.t - gutters.b;
      const X = (v: number) => gutters.l + ((v - tMin) / (tMax - tMin)) * plotW;
      const Y = (v: number) => gutters.t + (1 - (v - yMin) / (yMax - yMin)) * plotH;

      const to: Geometry = {
        series: seriesWithPrices.map((s) => ({
          key: s.key,
          label: s.label,
          primary: s.primary,
          dashed: s.dashed,
          pts: s.pts.map((p) => ({ x: X(p.t), y: Y(p.price) })),
        })),
        corridor: data.corridor
          ? {
              x0: X(data.corridor.t0),
              x1: X(data.corridor.t1),
              y10: Y(data.corridor.q10),
              y90: Y(data.corridor.q90),
              y50: Y(data.corridor.q50),
            }
          : null,
      };

      const from = state.current;
      const sameSeries =
        from != null &&
        from.series.length === to.series.length &&
        from.series.every((fs, i) => fs.key === to.series[i].key);
      state.morph =
        animate &&
        !reducedMotion &&
        state.morphWasUserDriven &&
        sameSeries &&
        from != null
          ? { from, to, start: performance.now() }
          : null;
      state.current = to;
      schedule();
    };

    const schedule = () => {
      const state = stateRef.current;
      if (state.raf) cancelAnimationFrame(state.raf);
      const paint = () => {
        state.raf = 0;
        if (state.morph) {
          const kRaw = (performance.now() - state.morph.start) / MORPH_MS;
          const k = Math.min(1, easeOutCubic(Math.max(0, kRaw)));
          state.current = lerpGeometry(state.morph.from, state.morph.to, k);
          if (k < 1) {
            draw();
            state.raf = requestAnimationFrame(paint);
            return;
          }
          state.current = state.morph.to;
          state.morph = null;
        }
        draw();
      };
      state.raf = requestAnimationFrame(paint);
    };

    const pointerMove = (e: PointerEvent) => {
      const rect = canvas.getBoundingClientRect();
      hoverRef.current = { x: e.clientX - rect.left, y: e.clientY - rect.top };
      schedule();
    };
    const pointerLeave = () => {
      hoverRef.current = null;
      schedule();
    };

    canvas.addEventListener('pointermove', pointerMove);
    canvas.addEventListener('pointerleave', pointerLeave);

    const ro = new ResizeObserver(() => {
      const rect = container.getBoundingClientRect();
      const w = Math.max(1, Math.floor(rect.width));
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.floor(w * dpr);
      canvas.height = Math.floor(height * dpr);
      canvas.style.width = `${w}px`;
      canvas.style.height = `${height}px`;
      const ctx = canvas.getContext('2d');
      if (ctx) ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      layoutRef.current = {
        width: w,
        height,
        gutters: compact ? { l: 34, r: 6, t: 8, b: 10 } : { l: 56, r: 10, t: 10, b: 24 },
      };
      stateRef.current.morphWasUserDriven = false;
      buildGeometry();
    });
    ro.observe(container);

    stateRef.current.morphWasUserDriven = true;
    buildGeometry();

    return () => {
      if (state.raf) cancelAnimationFrame(state.raf);
      ro.disconnect();
      canvas.removeEventListener('pointermove', pointerMove);
      canvas.removeEventListener('pointerleave', pointerLeave);
    };
  }, [data, height, compact, animate, reducedMotion]);

  return (
    <div ref={containerRef} className="relative" style={{ height }}>
      <canvas
        ref={canvasRef}
        aria-hidden
        className="block w-full h-full"
        style={{ touchAction: 'none' }}
      />
      <div
        ref={readoutRef}
        aria-hidden
        className="absolute top-0 left-0 z-10 bg-stock border border-border rounded-[var(--radius-sm)] px-3 py-2.5 min-w-[190px] pointer-events-none"
        style={{ display: 'none' }}
      />
    </div>
  );
}

'use client';

import { useMemo } from 'react';
import PriceChart from '@/components/PriceChart';
import type { PricePoint } from '@/lib/api';

interface MiniPriceChartProps {
  history: PricePoint[];
  forecast: { low: number; mid: number; high: number } | null;
  loading?: boolean;
  height?: number;
}

const FORECAST_HORIZON_DAYS = 7;

export default function MiniPriceChart({
  history,
  forecast,
  loading = false,
  height = 68,
}: MiniPriceChartProps) {
  const series = useMemo(() => {
    const points = history
      .filter((p) => typeof p.price === 'number' && Number.isFinite(p.price))
      .sort((a, b) => new Date(a.timestamp).getTime() - new Date(b.timestamp).getTime());
    return [
      {
        key: 'history',
        label: 'Close',
        primary: true,
        points: points.map((p) => ({
          t: new Date(p.timestamp).getTime(),
          price: p.price as number,
        })),
      },
    ];
  }, [history]);

  const corridor = useMemo(() => {
    if (!forecast || series[0].points.length === 0) return null;
    const t0 = series[0].points[series[0].points.length - 1].t;
    return {
      t0,
      t1: t0 + FORECAST_HORIZON_DAYS * 24 * 60 * 60 * 1000,
      q10: forecast.low,
      q50: forecast.mid,
      q90: forecast.high,
    };
  }, [forecast, series]);

  const spanDays = useMemo(() => {
    const pts = series[0].points;
    if (pts.length < 2) return null;
    return Math.max(1, Math.round((pts[pts.length - 1].t - pts[0].t) / 86_400_000));
  }, [series]);

  if (loading) {
    return (
      <div className="px-4 pt-3 pb-3.5 border-t border-divider">
        <div className="rounded-[var(--radius-xs)] bg-recess animate-pulse" style={{ height }} />
      </div>
    );
  }

  return (
    <div className="px-4 pt-2.5 pb-3 border-t border-divider">
      <div className="flex items-center justify-between mb-1">
        <span className="text-[10px] text-paper-muted">
          {spanDays != null ? `Price history \u00b7 ${spanDays}d` : 'Price history'}
        </span>
        {forecast && (
          <span className="text-[10px] font-semibold uppercase tracking-[0.08em] text-accent">
            {FORECAST_HORIZON_DAYS}d forecast
          </span>
        )}
      </div>
      {series[0].points.length > 1 ? (
        <PriceChart
          series={series}
          corridor={corridor}
          height={height}
          compact
        />
      ) : (
        <div className="flex items-center" style={{ height }}>
          <span className="text-xs text-paper-muted">no price history on record</span>
        </div>
      )}
    </div>
  );
}

'use client';

import { useCallback, useEffect, useState, type RefObject } from 'react';

/**
 * Windowed rendering for long dive-log tables: only the rows inside the
 * viewport (plus overscan) exist in the DOM, so the ledger scrolls at 60fps
 * no matter how many rows the archive returns.
 */
export function useVirtualList(
  count: number,
  rowHeight: number,
  containerRef: RefObject<HTMLDivElement | null>,
  overscan = 6
) {
  const [viewport, setViewport] = useState(0);
  const [scrollTop, setScrollTop] = useState(0);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const measure = () => setViewport(el.clientHeight);
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [containerRef]);

  const onScroll = useCallback(() => {
    const el = containerRef.current;
    if (el) setScrollTop(el.scrollTop);
  }, [containerRef]);

  const start = Math.max(0, Math.floor(scrollTop / rowHeight) - overscan);
  const end = Math.min(count, Math.ceil((scrollTop + viewport) / rowHeight) + overscan);

  return {
    onScroll,
    start,
    end,
    offsetY: start * rowHeight,
    totalHeight: count * rowHeight,
  };
}

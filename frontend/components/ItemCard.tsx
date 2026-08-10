'use client';

import Link from 'next/link';
import type { ReactNode } from 'react';

interface ItemCardProps {
  itemId: string;
  name: string;
  type: string;
  imageUrl?: string;
  currentPrice?: number;
  priceChange7d?: number;
  annotation?: string;
  footer?: ReactNode;
}

export default function ItemCard({
  itemId,
  name,
  type,
  imageUrl,
  currentPrice,
  priceChange7d,
  annotation,
  footer,
}: ItemCardProps) {
  return (
    <Link
      href={`/items/${encodeURIComponent(itemId)}`}
      className="relative block bg-stock border border-border rounded-[var(--radius-sm)] overflow-hidden transition-colors duration-200 hover:border-border-accent hover:bg-surface group"
    >
      <div className="px-4 pt-3.5 pb-3">
        <div className="flex items-baseline justify-between gap-2 mb-1">
          <span className="text-[10px] font-semibold uppercase tracking-[0.08em] text-paper-tertiary">
            {type}
          </span>
          {annotation && (
            <span className="text-[10px] text-paper-muted">{annotation}</span>
          )}
        </div>
        <h3 className="text-[13px] font-semibold text-paper tracking-tight line-clamp-1">
          {name}
        </h3>
      </div>

      <div className="mx-4 mb-3.5 aspect-square bg-recess rounded-[var(--radius-xs)] flex items-center justify-center p-6 overflow-hidden">
        {imageUrl ? (
          <img
            src={imageUrl}
            alt={name}
            loading="lazy"
            className="max-w-full max-h-full object-contain transition-transform duration-500 ease-out group-hover:scale-[1.03]"
          />
        ) : (
          <span className="text-xs text-paper-muted">No image</span>
        )}
      </div>

      <div className="px-4 pb-4 flex items-end justify-between gap-3">
        <p className="text-data-lg text-paper">
          {currentPrice !== undefined ? `$${currentPrice.toFixed(2)}` : '\u2014'}
        </p>
        {priceChange7d !== undefined && (
          <span
            className="inline-block px-1.5 py-0.5 rounded-[var(--radius-xs)] font-data text-[11px] font-semibold"
            style={{
              backgroundColor: priceChange7d >= 0 ? 'var(--up-subtle)' : 'var(--down-subtle)',
              color: priceChange7d >= 0 ? 'var(--up)' : 'var(--down)',
            }}
          >
            {priceChange7d >= 0 ? '+' : ''}{priceChange7d.toFixed(1)}%
          </span>
        )}
      </div>

      {footer}
    </Link>
  );
}

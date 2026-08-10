'use client';

import { useRef, useState, useEffect } from 'react';
import Link from 'next/link';
import { Header, StatCard } from '@/components';
import { useVirtualList } from '@/lib/useVirtualList';
import { useUser } from '@/lib/UserContext';
import { getInventory, getLoginUrl } from '@/lib/api';

interface InventoryItem {
  id: string;
  name: string;
  market_hash_name: string;
  quantity: number;
  current_price: number | null;
  image_url: string | null;
  type: string;
}

const ROW_HEIGHT = 56;
const LEDGER_COLS = 'grid-cols-[30%_12%_8%_17%_17%_16%]';

function formatCurrency(value: number) {
  return `$${value.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export default function PortfolioPage() {
  const { user, loading: userLoading } = useUser();
  const [items, setItems] = useState<InventoryItem[]>([]);
  const [totalValue, setTotalValue] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    async function fetchPortfolio() {
      if (userLoading) return;
      if (!user) { setLoading(false); return; }

      setLoading(true);
      try {
        const data = await getInventory();
        if (data.error) {
          if (data.error === 'unauthorized') {
            setError('Please sign in to view your portfolio');
          } else {
            setError('Make sure your Steam profile and inventory are set to public.');
          }
        } else {
          setItems(data.items || []);
          setTotalValue(data.total_value || 0);
        }
      } catch {
        setError('An unexpected error occurred');
      } finally {
        setLoading(false);
      }
    }

    fetchPortfolio();
  }, [user, userLoading]);

  const ledgerRef = useRef<HTMLDivElement>(null);
  const virtual = useVirtualList(items.length, ROW_HEIGHT, ledgerRef);

  if (userLoading || loading) {
    return (
      <div className="min-h-screen bg-ground">
        <Header />
        <div className="flex flex-col items-center justify-center h-[60vh] gap-4">
          <div className="h-0.5 w-48 bg-recess rounded-full overflow-hidden">
            <div className="h-full w-1/3 bg-border animate-pulse" />
          </div>
          <p className="text-sm text-paper-secondary">Loading your inventory...</p>
        </div>
      </div>
    );
  }

  if (!user) {
    return (
      <div className="min-h-screen bg-ground">
        <Header />
        <div className="max-w-4xl mx-auto px-6 py-20 text-center">
          <span className="col-head text-paper-tertiary mb-4 block">Your Inventory</span>
          <h1 className="text-headline text-paper mb-4">Portfolio</h1>
          <p className="text-base text-paper-secondary max-w-2xl mx-auto leading-relaxed mb-10">
            Sign in with your Steam account to see your inventory &mdash; every item
            priced against the same ledger as the market.
          </p>
          <a href={getLoginUrl()} className="btn-primary inline-flex items-center gap-2">
            <svg className="w-4 h-4" viewBox="0 0 24 24" fill="currentColor">
              <path d="M11.979 0C5.678 0 .511 4.86.022 11.037l6.432 2.654c.545-.371 1.203-.59 1.912-.59.063 0 .125.004.188.006l2.83-4.146V8.92c0-2.607 2.113-4.72 4.72-4.72 2.607 0 4.72 2.113 4.72 4.72 0 2.607-2.113 4.72-4.72 4.72-.173 0-.341-.013-.506-.035l-4.14 2.831c.002.063.006.125.006.188 0 2.114-1.714 3.828-3.828 3.828-1.55 0-2.891-.918-3.504-2.236L0 15.352c.866 4.887 5.152 8.648 10.285 8.648 5.756 0 10.422-4.666 10.422-10.422C20.707 7.822 16.784 3.322 11.979 0zm2.741 12.01c-1.706 0-3.091-1.385-3.091-3.09 0-1.706 1.385-3.091 3.091-3.091 1.706 0 3.091 1.385 3.091 3.091 0 1.705-1.385 3.09-3.091 3.09zm-3.091-3.09c0 .416.084.81.233 1.168l-2.73 3.999c-.198-.016-.399-.026-.603-.026-1.127 0-2.146.486-2.854 1.261l-5.32-2.193c.312-4.143 3.49-7.447 7.554-8.156.002.016.006.033.006.05v.001zM10.285 17.548c0 1.312-1.063 2.375-2.375 2.375-1.312 0-2.375-1.063-2.375-2.375s1.063-2.375 2.375-2.375c.063 0 .125.004.188.006l2.193-3.193v.001c.416.486 1.035.789 1.724.789h.001c-.149-.358-.233-.752-.233-1.168s.084-.81.233-1.168h-.001c-.689 0-1.308.303-1.724.789l-2.193-3.193c-.063.002-.125.006-.188.006z" />
            </svg>
            Sign in with Steam
          </a>
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="min-h-screen bg-ground">
        <Header />
        <div className="max-w-4xl mx-auto px-6 py-20 text-center">
          <h1 className="text-title text-paper mb-4">Something went wrong</h1>
          <p className="mb-8 text-paper-secondary">{error}</p>
          <button
            onClick={() => window.location.reload()}
            className="btn-primary"
          >
            Try Again
          </button>
        </div>
      </div>
    );
  }

  const totalQuantity = items.reduce((sum, item) => sum + item.quantity, 0);

  return (
    <div className="min-h-screen bg-ground">
      <Header />

      <div className="max-w-6xl mx-auto px-6 py-10">
        <div className="mb-8 flex flex-col md:flex-row md:items-end md:justify-between gap-4">
          <div>
            <span className="col-head text-paper-tertiary mb-3 block">Your Inventory</span>
            <h1 className="text-headline text-paper mb-2">Portfolio</h1>
            <div className="flex items-center gap-3 text-sm text-paper-secondary">
              <span className="px-2 py-0.5 rounded-[var(--radius-xs)] bg-recess font-data text-xs">
                Steam: {user.steam_id}
              </span>
              <span className="text-xs">{items.length} unique items</span>
            </div>
          </div>
          <button
            onClick={() => window.location.reload()}
            className="btn-ghost"
          >
            Refresh Inventory
          </button>
        </div>

        {/* Stats */}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 mb-10">
          <StatCard
            label="Estimated Value"
            value={formatCurrency(totalValue)}
            annotation="TOTAL"
          />
          <StatCard
            label="Total Items"
            value={totalQuantity.toLocaleString()}
            annotation="QTY"
          />
          <StatCard
            label="Unique Items"
            value={items.length.toLocaleString()}
            annotation="SKUS"
          />
        </div>

        {/* Inventory ledger */}
        <div className="relative rounded-[var(--radius-sm)] border border-border bg-stock">
          <div ref={ledgerRef} onScroll={virtual.onScroll} className="overflow-auto max-h-[70vh] rounded-[var(--radius-sm)]">
            <div className="min-w-[760px]">
              <div className={`sticky top-0 z-10 grid ${LEDGER_COLS} bg-recess border-b border-border`}>
                <div className="px-5 py-4 text-left col-head text-paper-secondary">Item</div>
                <div className="px-5 py-4 text-left col-head text-paper-secondary">Type</div>
                <div className="px-5 py-4 text-right col-head text-paper-secondary">Qty</div>
                <div className="px-5 py-4 text-right col-head text-paper-secondary">Current Price</div>
                <div className="px-5 py-4 text-right col-head text-paper-secondary">Total Value</div>
                <div className="px-5 py-4 text-center col-head text-paper-secondary">Market</div>
              </div>

              {items.length > 0 ? (
                <div className="relative" style={{ height: virtual.totalHeight }}>
                  {items.slice(virtual.start, virtual.end).map((item, i) => {
                    const totalItemValue = item.current_price ? (item.current_price * item.quantity) : 0;
                    return (
                      <div
                        key={item.id}
                        className={`absolute left-0 right-0 grid ${LEDGER_COLS} items-center border-b border-divider transition-colors duration-200 hover:bg-surface`}
                        style={{ top: (virtual.start + i) * ROW_HEIGHT, height: ROW_HEIGHT }}
                      >
                        <div className="px-5 flex items-center gap-3 min-w-0">
                          {item.image_url ? (
                            <img src={item.image_url} alt={item.name} className="w-10 h-8 object-contain rounded-[var(--radius-xs)]" loading="lazy" />
                          ) : (
                            <div className="w-10 h-8 rounded-[var(--radius-xs)] bg-recess" />
                          )}
                          <span className="font-medium text-paper truncate">{item.name}</span>
                        </div>
                        <div className="px-5 text-left col-head text-paper-tertiary">
                          {item.type}
                        </div>
                        <div className="px-5 text-right font-data text-paper-secondary">
                          {item.quantity}
                        </div>
                        <div className="px-5 text-right font-data text-paper">
                          {item.current_price ? formatCurrency(item.current_price) : 'N/A'}
                        </div>
                        <div className="px-5 text-right font-data font-medium text-paper">
                          {totalItemValue > 0 ? formatCurrency(totalItemValue) : 'N/A'}
                        </div>
                        <div className="px-5 text-center">
                          <Link
                            href={`/market?q=${encodeURIComponent(item.market_hash_name)}`}
                            className="col-head text-accent hover:text-paper transition-colors duration-200"
                          >
                            Analyze &rarr;
                          </Link>
                        </div>
                      </div>
                    );
                  })}
                </div>
              ) : (
                <div className="text-center py-16">
                  <div className="w-14 h-14 rounded-[var(--radius-xs)] border border-border bg-stock mx-auto mb-6 flex items-center justify-center">
                    <svg className="w-6 h-6 text-paper-muted" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.5" d="M20 7l-8-4-8 4m16 0l-8 4m8-4v10l-8 4m0-10L4 7m8 4v10M4 7v10l8 4" />
                    </svg>
                  </div>
                  <p className="mb-4 text-base text-paper-secondary">No items found in your public CS2 inventory</p>
                  <p className="text-sm mb-6 max-w-md mx-auto text-paper-tertiary">
                    Make sure your Steam profile and inventory are set to &ldquo;Public&rdquo; in your privacy settings.
                  </p>
                  <Link href="/market" className="btn-secondary inline-block">
                    Browse Market &rarr;
                  </Link>
                </div>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

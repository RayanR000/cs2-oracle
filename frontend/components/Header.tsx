'use client';

import { AnimatePresence, motion } from 'framer-motion';
import { useSyncExternalStore } from 'react';
import { usePathname } from 'next/navigation';
import Link from 'next/link';
import { useUser } from '@/lib/UserContext';
import { useTheme } from '@/lib/ThemeContext';
import { getLoginUrl } from '@/lib/api';

const NAV_LINKS = [
  { href: '/market', label: 'Market' },
  { href: '/portfolio', label: 'Portfolio' },
  { href: '/accuracy', label: 'Accuracy' },
];

const spring = { type: 'spring' as const, stiffness: 420, damping: 34 };

export default function Header() {
  const { user, loading, logout } = useUser();
  const { theme, toggleTheme } = useTheme();
  const pathname = usePathname();
  const mounted = useSyncExternalStore(
    () => () => {},
    () => true,
    () => false
  );

  const resolvedTheme = mounted ? theme : 'dark';

  return (
    <header className="sticky top-0 z-[var(--z-sticky)] bg-ground/95 backdrop-blur-md border-b border-divider">
      <div className="max-w-6xl mx-auto px-6">
        <div className="flex justify-between items-center h-16">
          <Link href="/" className="flex items-center gap-3 group">
            <div className="w-8 h-8 rounded-[var(--radius-sm)] border border-border bg-stock flex items-center justify-center transition-colors duration-200 group-hover:border-border-accent">
              <svg className="w-4 h-4 text-accent" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" aria-hidden>
                <path d="M2.5 13.5v-6M7 13.5V2.5M11.5 13.5v-4M15 13.5H1" />
              </svg>
            </div>
            <span className="text-[15px] font-semibold text-paper tracking-tight">
              CS2 Oracle
            </span>
          </Link>

          <nav className="hidden md:flex items-center gap-1">
            {NAV_LINKS.map((link) => {
              const active = pathname === link.href || pathname.startsWith(`${link.href}/`);
              return (
                <Link
                  key={link.href}
                  href={link.href}
                  className={`relative px-3 py-2 rounded-[var(--radius-sm)] text-[13px] font-medium transition-colors duration-200 ${
                    active ? 'text-paper' : 'text-paper-tertiary hover:text-paper hover:bg-surface'
                  }`}
                >
                  {link.label}
                  {active && (
                    <motion.span
                      aria-hidden
                      layoutId="nav-rule"
                      transition={spring}
                      className="absolute inset-x-3 -bottom-0.5 h-[2px] rounded-full bg-accent"
                    />
                  )}
                </Link>
              );
            })}
          </nav>

          <div className="flex items-center gap-4">
            <button
              onClick={toggleTheme}
              className="w-8 h-8 rounded-[var(--radius-sm)] border border-border bg-stock flex items-center justify-center transition-colors duration-200 text-paper-tertiary hover:text-paper hover:border-border-accent"
              aria-label={`Switch to ${resolvedTheme === 'light' ? 'dark' : 'light'} mode`}
            >
              <AnimatePresence mode="wait" initial={false}>
                <motion.span
                  key={resolvedTheme}
                  initial={{ rotateY: 90, opacity: 0 }}
                  animate={{ rotateY: 0, opacity: 1 }}
                  exit={{ rotateY: -90, opacity: 0 }}
                  transition={{ duration: 0.22, ease: 'easeOut' }}
                  className="flex items-center justify-center"
                >
                  {resolvedTheme === 'light' ? (
                    <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M20.354 15.354A9 9 0 018.646 3.646 9.003 9.003 0 0012 21a9.003 9.003 0 008.354-5.646z" />
                    </svg>
                  ) : (
                    <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M12 3v1m0 16v1m9-9h-1M4 12H3m15.364 6.364l-.707-.707M6.343 6.343l-.707-.707m12.728 0l-.707.707M6.343 17.657l-.707.707M16 12a4 4 0 11-8 0 4 4 0 018 0z" />
                    </svg>
                  )}
                </motion.span>
              </AnimatePresence>
            </button>

            {loading ? (
              <div className="w-8 h-8 rounded-[var(--radius-sm)] bg-surface animate-pulse" />
            ) : user ? (
              <div className="flex items-center gap-4">
                <div className="flex flex-col items-end hidden sm:flex">
                  <span className="text-[11px] font-semibold text-paper tracking-tight">
                    {user.username ?? user.steam_id}
                  </span>
                  <button
                    onClick={() => logout()}
                    className="text-[11px] text-paper-muted hover:text-paper transition-colors duration-200"
                  >
                    Logout
                  </button>
                </div>
                {user.avatar_url && (
                  <img
                    src={user.avatar_url}
                    alt={user.username ?? user.steam_id}
                    className="w-8 h-8 rounded-[var(--radius-sm)] border border-border bg-stock"
                  />
                )}
              </div>
            ) : (
              <a href={getLoginUrl()} className="btn btn-primary">
                Sign in
              </a>
            )}
          </div>
        </div>
      </div>
    </header>
  );
}

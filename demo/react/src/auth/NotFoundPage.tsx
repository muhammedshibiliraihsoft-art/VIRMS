import React from 'react';
import { Link } from 'react-router-dom';

export const NotFoundPage: React.FC = () => (
  <main className="min-h-screen flex items-center justify-center bg-[var(--theme-bg-app)] p-4">
    <section
      className="w-full max-w-sm rounded-2xl border border-gray-200 bg-white p-6 text-center shadow-xl dark:border-zinc-700 dark:bg-zinc-900"
      aria-label="Page not found"
    >
      <img src="/logo-glass.png" alt="Mullas Garage" className="mx-auto h-10 w-10 rounded-full shadow-sm" />
      <p className="mt-2 text-xs font-semibold uppercase tracking-wider text-[var(--theme-primary)]">
        Mullas Garage
      </p>
      <h1 className="mt-2 text-xl font-bold text-gray-950 dark:text-white">
        404 — Page Not Found
      </h1>
      <p className="mt-2 text-sm text-gray-600 dark:text-gray-300">
        The page you requested does not exist or has moved.
      </p>
      <Link
        to="/"
        className="mt-5 inline-flex min-h-11 w-full items-center justify-center rounded-xl bg-[var(--theme-primary)] px-4 py-2 text-sm font-bold text-white transition hover:bg-[var(--theme-primary-hover)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--theme-primary)] focus-visible:ring-offset-2"
      >
        Go to Dashboard
      </Link>
    </section>
  </main>
);

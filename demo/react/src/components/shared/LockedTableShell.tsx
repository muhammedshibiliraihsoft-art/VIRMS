import React from 'react';

interface LockedTableShellProps {
  children: React.ReactNode;
  header?: React.ReactNode;
  footer?: React.ReactNode;
  heightClassName?: string;
  className?: string;
}

/**
 * Shared locked-height table/list frame used across VIRMS operational pages.
 * Keeps border radius compact (`rounded-lg`), prevents the page from stretching
 * as rows increase, and scrolls records inside a fixed-viewport container.
 */
export const LockedTableShell: React.FC<LockedTableShellProps> = ({
  children,
  header,
  footer,
  heightClassName = 'h-[clamp(280px,calc(100dvh-285px),600px)]',
  className = '',
}) => (
  <div
    className={`flex flex-col overflow-hidden rounded-lg border border-[#e5ddd4] bg-white dark:border-zinc-800 dark:bg-zinc-900 ${className}`}
  >
    {header && (
      <div className="shrink-0 border-b border-[#efe7df] bg-[#faf8f6] px-3.5 py-2 dark:border-zinc-800 dark:bg-zinc-900/90">
        {header}
      </div>
    )}
    <div className={`min-h-0 flex-1 overflow-auto ${heightClassName}`}>
      {children}
    </div>
    {footer && (
      <div className="shrink-0 border-t border-[#efe7df] bg-[#faf8f6] px-3.5 py-2 dark:border-zinc-800 dark:bg-zinc-900/90">
        {footer}
      </div>
    )}
  </div>
);

export const LOCKED_TABLE_THEAD_CLASS =
  'sticky top-0 z-10 border-b border-[#efe7df] bg-[#faf8f6] text-[10px] font-extrabold uppercase tracking-wider text-gray-500 dark:border-zinc-800 dark:bg-zinc-900 dark:text-gray-400';

export const LOCKED_TABLE_TBODY_CLASS =
  'divide-y divide-[#f2ebe5] dark:divide-zinc-800';

export const ENTITY_CARD_GRID_CLASS =
  'grid grid-cols-2 items-stretch gap-2.5 sm:grid-cols-[repeat(auto-fill,minmax(200px,220px))]';

export default LockedTableShell;

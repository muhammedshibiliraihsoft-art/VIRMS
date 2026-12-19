import React from 'react';

export interface PageKpiItem {
  label: string;
  value: string;
}

interface PageKpiRowProps {
  items: PageKpiItem[];
  status: 'loading' | 'unavailable' | 'ready';
}

export const PageKpiRow: React.FC<PageKpiRowProps> = ({ items, status }) => {
  if (items.length !== 3 && items.length !== 4 && items.length !== 6) {
    throw new Error('A page KPI row requires three, four, or six items.');
  }

  const mobileColumns = items.length === 3 ? 'grid-cols-3' : 'grid-cols-4';
  const gridColumns = items.length === 3 || items.length === 6 ? 'lg:grid-cols-3' : 'lg:grid-cols-4';
  const valueFor = (value: string) => status === 'loading'
    ? 'Loading…'
    : status === 'unavailable'
      ? 'Unavailable'
      : value;

  return (
    <section aria-label="Page key metrics" className={`grid ${mobileColumns} gap-1.5 sm:gap-2 ${gridColumns}`}>
      {items.map((item, index) => (
        <article
          key={item.label}
          className={index === 0
            ? 'dashboard-card-orange flex min-h-[50px] min-w-0 flex-col justify-between rounded-2xl px-2 py-1.5 text-white sm:min-h-[54px] sm:px-3.5 sm:py-2.5'
            : 'dashboard-card-solid flex min-h-[50px] min-w-0 flex-col justify-between rounded-2xl px-2 py-1.5 sm:min-h-[54px] sm:px-3.5 sm:py-2.5'}
          aria-label={`${item.label}: ${valueFor(item.value)}`}
        >
          <span className={index === 0
            ? 'truncate text-[9px] font-bold uppercase tracking-wide text-white/90 sm:text-[10px]'
            : 'truncate text-[9px] font-bold uppercase tracking-wide text-gray-500 dark:text-gray-400 sm:text-[10px]'}>
            {item.label}
          </span>
          <span className={index === 0
            ? 'mt-0.5 truncate text-sm font-extrabold tabular-nums text-white sm:text-xl'
            : 'mt-0.5 truncate text-sm font-extrabold tabular-nums text-gray-950 dark:text-white sm:text-xl'}
            role={status === 'loading' ? 'status' : undefined}
          >
            {valueFor(item.value)}
          </span>
        </article>
      ))}
    </section>
  );
};

export default PageKpiRow;

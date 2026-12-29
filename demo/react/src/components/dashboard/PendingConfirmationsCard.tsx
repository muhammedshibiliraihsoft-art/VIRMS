import React, { useMemo, useState } from 'react';
import { AlertTriangle, ArrowRight, CheckCircle2, X } from 'lucide-react';
import {
  PendingConfirmationCategoryCode,
  PendingConfirmationItem,
  PendingConfirmationPriority,
} from '../../api/accountingApi';
import { usePendingConfirmations } from '../../api/accountingQueries';

interface PendingConfirmationsCardProps {
  branchId?: string;
  onSelectItem: (item: PendingConfirmationItem) => void;
  compact?: boolean;
  className?: string;
}

const PRIORITY_DOT: Record<PendingConfirmationPriority, string> = {
  CRITICAL: 'bg-red-600 ring-2 ring-red-200 dark:ring-red-900',
  HIGH: 'bg-red-500',
  MEDIUM: 'bg-amber-500',
  LOW: 'bg-rose-400',
};

const PRIORITY_BADGE: Record<PendingConfirmationPriority, string> = {
  CRITICAL: 'bg-red-600 text-white',
  HIGH: 'bg-red-100 text-red-800 dark:bg-red-900/60 dark:text-red-200',
  MEDIUM: 'bg-amber-100 text-amber-800 dark:bg-amber-900/50 dark:text-amber-200',
  LOW: 'bg-white text-red-700 border border-red-200 dark:bg-zinc-900 dark:text-red-300 dark:border-red-800/60',
};

function formatInr(amount: string | null): string | null {
  if (amount === null || amount === '') return null;
  const num = Number(amount);
  if (!Number.isFinite(num)) return null;
  return new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    maximumFractionDigits: 2,
  }).format(num);
}

export const PendingConfirmationsCard: React.FC<PendingConfirmationsCardProps> = ({
  branchId,
  onSelectItem,
  compact = false,
  className = '',
}) => {
  const query = usePendingConfirmations({ branchId });
  const [selectedCategory, setSelectedCategory] = useState<'ALL' | PendingConfirmationCategoryCode>('ALL');
  const [modalOpen, setModalOpen] = useState(false);

  const data = query.data;
  const totalCount = data?.total_count ?? 0;
  const hasPending = totalCount > 0;

  const activeCategories = useMemo(
    () => (data?.categories ?? []).filter((cat) => cat.count > 0),
    [data?.categories],
  );

  const filteredItems = useMemo(() => {
    const items = data?.items ?? [];
    if (selectedCategory === 'ALL') return items;
    return items.filter((item) => item.category === selectedCategory);
  }, [data?.items, selectedCategory]);

  const handleRowClick = (item: PendingConfirmationItem) => {
    setModalOpen(false);
    onSelectItem(item);
  };

  const renderRow = (item: PendingConfirmationItem) => {
    const formattedAmount = formatInr(item.amount);
    return (
      <button
        key={item.id}
        type="button"
        onClick={() => handleRowClick(item)}
        className="w-full flex items-center justify-between gap-3 rounded-xl px-2.5 py-2 text-left transition hover:bg-red-100/80 dark:hover:bg-red-900/35 cursor-pointer"
      >
        <div className="min-w-0 flex items-center gap-2.5">
          <span
            className={`h-2 w-2 shrink-0 rounded-full ${PRIORITY_DOT[item.priority]}`}
            aria-hidden="true"
          />
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="truncate text-xs font-extrabold text-gray-950 dark:text-white">
                {item.title}
              </span>
              <span
                className={`inline-flex shrink-0 items-center rounded-full px-2 py-0.5 text-[9px] font-bold uppercase tracking-wide ${PRIORITY_BADGE[item.priority]}`}
              >
                {item.category_label}
              </span>
            </div>
            <p className="mt-0.5 truncate text-[11px] text-gray-700 dark:text-gray-300">
              {item.subtitle}
              {item.branch_name ? ` · ${item.branch_name}` : ''}
            </p>
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          {formattedAmount && (
            <span className="text-xs font-extrabold tabular-nums text-red-700 dark:text-red-300">
              {formattedAmount}
            </span>
          )}
          <span className="inline-flex h-6 w-6 items-center justify-center rounded-full bg-red-600/10 text-red-700 dark:bg-red-500/20 dark:text-red-200">
            <ArrowRight className="h-3.5 w-3.5" />
          </span>
        </div>
      </button>
    );
  };

  return (
    <>
      <section
        aria-label="Pending Confirmations"
        className={
          `${
            hasPending
              ? 'rounded-[18px] border-2 border-red-400/90 bg-red-50/85 shadow-sm transition-colors dark:border-red-700/80 dark:bg-red-950/35'
              : 'virms-glass-card rounded-[18px] transition-colors'
          } ${compact ? 'px-3.5 py-2.5 flex flex-col' : 'px-3.5 py-2.5'} ${className}`
        }
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <div
              className={
                hasPending
                  ? 'flex h-7 w-7 items-center justify-center rounded-full bg-red-600 text-white shadow-xs shrink-0'
                  : query.isError
                    ? 'flex h-7 w-7 items-center justify-center rounded-full bg-amber-100 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300 shrink-0'
                    : 'flex h-7 w-7 items-center justify-center rounded-full bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300 shrink-0'
              }
            >
              {hasPending || query.isError ? (
                <AlertTriangle className="h-3.5 w-3.5" />
              ) : (
                <CheckCircle2 className="h-3.5 w-3.5" />
              )}
            </div>
            <div>
              <div className="flex items-center gap-1.5">
                <h3
                  className={
                    hasPending
                      ? 'text-xs sm:text-sm font-extrabold text-red-950 dark:text-red-100 leading-tight'
                      : 'text-xs sm:text-sm font-bold text-gray-950 dark:text-white leading-tight'
                  }
                >
                  Pending Confirmations
                </h3>
                {query.isSuccess && (
                  <span
                    className={
                      hasPending
                        ? 'inline-flex items-center rounded-full bg-red-600 px-2 py-0.5 text-[10px] font-extrabold tabular-nums text-white'
                        : 'inline-flex items-center rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-800 dark:bg-emerald-900/50 dark:text-emerald-200'
                    }
                  >
                    {hasPending ? `${totalCount} pending` : 'All confirmed'}
                  </span>
                )}
              </div>
              <p
                className={
                  hasPending
                    ? 'text-[10px] font-medium text-red-800/80 dark:text-red-200/80'
                    : 'text-[10px] text-gray-500 dark:text-gray-400'
                }
              >
                {hasPending
                  ? 'Click any item to open the exact screen and confirm.'
                  : query.isError
                    ? 'Pending confirmations unavailable right now.'
                    : 'No confirmations, recoveries, or reviews waiting right now.'}
              </p>
            </div>
          </div>

          {hasPending && (
            <button
              type="button"
              onClick={() => setModalOpen(true)}
              className="inline-flex items-center gap-1 rounded-full bg-red-600 px-3 py-1 text-[11px] font-bold text-white shadow-xs transition hover:bg-red-700 cursor-pointer"
            >
              <span>View all ({totalCount})</span>
              <ArrowRight className="h-3 w-3" />
            </button>
          )}
        </div>

        {query.isLoading && (
          <p className="mt-1.5 text-[11px] text-gray-500" role="status">
            Checking pending confirmations…
          </p>
        )}

        {hasPending && (
          <>
            <div className="mt-2 flex flex-wrap gap-1" role="tablist" aria-label="Filter pending confirmations">
              <button
                type="button"
                role="tab"
                aria-selected={selectedCategory === 'ALL'}
                onClick={() => setSelectedCategory('ALL')}
                className={`rounded-full px-2.5 py-1 text-[10px] font-bold transition cursor-pointer ${
                  selectedCategory === 'ALL'
                    ? 'bg-red-600 text-white'
                    : 'bg-white/90 text-red-800 border border-red-200 hover:bg-red-100 dark:bg-zinc-900 dark:text-red-200 dark:border-red-800/70'
                }`}
              >
                All ({totalCount})
              </button>
              {activeCategories.map((cat) => (
                <button
                  key={cat.code}
                  type="button"
                  role="tab"
                  aria-selected={selectedCategory === cat.code}
                  onClick={() => setSelectedCategory(cat.code)}
                  className={`rounded-full px-2.5 py-1 text-[10px] font-bold transition cursor-pointer ${
                    selectedCategory === cat.code
                      ? 'bg-red-600 text-white'
                      : 'bg-white/90 text-red-800 border border-red-200 hover:bg-red-100 dark:bg-zinc-900 dark:text-red-200 dark:border-red-800/70'
                  }`}
                >
                  {cat.label} ({cat.count})
                </button>
              ))}
            </div>

            <div
              className={`mt-1.5 divide-y divide-red-200/70 dark:divide-red-900/50 ${
                compact ? 'max-h-[150px] overflow-y-auto pr-0.5' : ''
              }`}
            >
              {filteredItems.slice(0, 4).map(renderRow)}
            </div>
          </>
        )}
      </section>

      {modalOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-3 sm:p-6 backdrop-blur-[2px]"
          role="presentation"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) setModalOpen(false);
          }}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-label="All Pending Confirmations"
            className="flex max-h-[85vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border-2 border-red-400/80 bg-white shadow-2xl dark:border-red-700/80 dark:bg-zinc-900"
          >
            <div className="flex items-center justify-between gap-2 border-b border-red-200 bg-red-50 px-5 py-3.5 dark:border-red-900/60 dark:bg-red-950/40">
              <div className="flex items-center gap-2">
                <AlertTriangle className="h-4 w-4 text-red-600 dark:text-red-400" />
                <h2 className="text-sm font-extrabold text-red-950 dark:text-red-100">
                  All Pending Confirmations ({totalCount})
                </h2>
              </div>
              <button
                type="button"
                aria-label="Close pending confirmations"
                onClick={() => setModalOpen(false)}
                className="rounded-lg p-1.5 text-red-700 hover:bg-red-100 dark:text-red-200 dark:hover:bg-red-900/40 cursor-pointer"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="flex flex-wrap gap-1.5 border-b border-red-100 px-5 py-2.5 dark:border-zinc-800">
              <button
                type="button"
                onClick={() => setSelectedCategory('ALL')}
                className={`rounded-full px-2.5 py-1 text-[10px] font-bold transition cursor-pointer ${
                  selectedCategory === 'ALL'
                    ? 'bg-red-600 text-white'
                    : 'bg-gray-100 text-gray-700 dark:bg-zinc-800 dark:text-gray-200'
                }`}
              >
                All ({totalCount})
              </button>
              {activeCategories.map((cat) => (
                <button
                  key={cat.code}
                  type="button"
                  onClick={() => setSelectedCategory(cat.code)}
                  className={`rounded-full px-2.5 py-1 text-[10px] font-bold transition cursor-pointer ${
                    selectedCategory === cat.code
                      ? 'bg-red-600 text-white'
                      : 'bg-gray-100 text-gray-700 dark:bg-zinc-800 dark:text-gray-200'
                  }`}
                >
                  {cat.label} ({cat.count})
                </button>
              ))}
            </div>
            <div className="flex-1 overflow-y-auto p-3 divide-y divide-red-100 dark:divide-zinc-800">
              {filteredItems.map(renderRow)}
            </div>
          </div>
        </div>
      )}
    </>
  );
};

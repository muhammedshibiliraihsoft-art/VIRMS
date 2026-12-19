import React, { useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { useQuery } from '@tanstack/react-query';
import { CheckCircle2, ChevronDown, ChevronRight, X } from 'lucide-react';
import {
  type BalanceBreakdownItem,
  type BalanceBreakdownMetric,
  accountingBalanceBreakdown,
} from '../../api/accountingApi';

interface BalanceBreakdownModalProps {
  companyId: string;
  metric: BalanceBreakdownMetric;
  branchId?: string;
  fallbackTitle?: string;
  onClose: () => void;
}

function fmtINR(raw: string): string {
  const num = Number(raw);
  if (!Number.isFinite(num)) return raw;
  const sign = num < 0 ? '−' : '';
  return `${sign}₹${Math.abs(num).toLocaleString('en-IN', { maximumFractionDigits: 2 })}`;
}

function statusClass(status: BalanceBreakdownItem['status']): string {
  switch (status) {
    case 'AVAILABLE':
      return 'bg-emerald-500/12 text-emerald-700 dark:bg-emerald-500/20 dark:text-emerald-300';
    case 'PARTIAL':
      return 'bg-amber-500/12 text-amber-800 dark:bg-amber-500/20 dark:text-amber-300';
    case 'DEFICIT':
      return 'bg-rose-500/15 text-rose-700 dark:bg-rose-500/20 dark:text-rose-300';
    default:
      return 'bg-gray-200/80 text-gray-600 dark:bg-zinc-800 dark:text-gray-400';
  }
}

export const BalanceBreakdownModal: React.FC<BalanceBreakdownModalProps> = ({
  companyId,
  metric,
  branchId,
  fallbackTitle,
  onClose,
}) => {
  const [activeGroupKey, setActiveGroupKey] = useState<string>('');
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [showDepleted, setShowDepleted] = useState(false);

  const query = useQuery({
    queryKey: ['accounting', 'balance-breakdown', companyId, metric, branchId ?? 'all'],
    queryFn: ({ signal }) => accountingBalanceBreakdown(companyId, metric, branchId, signal),
    enabled: Boolean(companyId),
    staleTime: 30_000,
    retry: false,
  });

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [onClose]);

  const groups = query.data?.groups ?? [];
  const activeGroup = groups.find((g) => g.key === activeGroupKey) ?? groups[0];
  const activeItems = activeGroup?.items.filter((i) => i.status !== 'DEPLETED') ?? [];
  const depletedItems = activeGroup?.items.filter((i) => i.status === 'DEPLETED') ?? [];

  const modalContent = (
    <div
      className="fixed inset-0 z-[100] flex items-center justify-center bg-slate-900/40 p-4 backdrop-blur-md"
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={query.data?.label ?? fallbackTitle ?? 'Balance breakdown'}
        className="flex max-h-[86dvh] w-full max-w-md flex-col rounded-3xl border-[1.5px] border-white/90 bg-white/90 shadow-[inset_0_1.5px_2px_rgba(255,255,255,0.95),0_24px_60px_rgba(15,23,42,0.22)] backdrop-blur-2xl dark:border-white/15 dark:bg-zinc-900/92 sm:max-w-2xl"
        onClick={(event) => event.stopPropagation()}
      >
        {/* Header */}
        <header className="flex items-start justify-between gap-3 border-b border-[#e5ddd4]/60 px-5 py-4 dark:border-white/10">
          <div className="min-w-0">
            <p className="text-[10px] font-bold uppercase tracking-wider text-gray-500 dark:text-gray-400">
              {query.data?.label ?? fallbackTitle ?? 'Balance Breakdown'}
            </p>
            <div className="mt-0.5 flex flex-wrap items-baseline gap-2">
              <h3 className="text-2xl font-black tracking-tight tabular-nums text-gray-950 dark:text-white">
                {query.isPending ? 'Loading…' : query.isError ? 'Unavailable' : fmtINR(query.data?.total_amount ?? '0.00')}
              </h3>
              {query.data && (
                <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/12 px-2 py-0.5 text-[10px] font-bold text-emerald-700 dark:bg-emerald-500/20 dark:text-emerald-300">
                  <CheckCircle2 className="h-3 w-3" />
                  {query.data.reconciled ? 'Reconciled' : `Diff ${fmtINR(String(Number(query.data.total_amount) - Number(query.data.items_sum)))}`}
                </span>
              )}
            </div>
            {query.data?.method === 'FIFO_READ_ONLY' && (
              <p className="mt-0.5 text-[10px] font-medium text-gray-500 dark:text-gray-400">
                First-in, first-spent view (read-only) · Exact sum matches total
              </p>
            )}
          </div>
          <button
            type="button"
            aria-label="Close breakdown"
            onClick={onClose}
            className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full border border-white/85 bg-white/75 text-gray-700 shadow-[inset_0_1px_1px_rgba(255,255,255,0.9),0_2px_8px_rgba(15,23,42,0.08)] backdrop-blur-xl transition active:scale-95 dark:border-white/15 dark:bg-zinc-800/80 dark:text-gray-200 cursor-pointer"
          >
            <X className="h-4 w-4" />
          </button>
        </header>

        {/* Group switcher tabs (when 2+ groups) */}
        {groups.length > 1 && (
          <div className="flex gap-1.5 border-b border-[#e5ddd4]/50 px-5 py-2.5 dark:border-white/10">
            {groups.map((g) => {
              const active = g.key === activeGroup?.key;
              return (
                <button
                  key={g.key}
                  type="button"
                  onClick={() => { setActiveGroupKey(g.key); setExpandedId(null); }}
                  className={`rounded-full px-3 py-1.5 text-[11px] font-bold transition cursor-pointer ${
                    active
                      ? 'bg-[#18181b] text-white dark:bg-white dark:text-zinc-950'
                      : 'bg-gray-100/80 text-gray-600 hover:bg-gray-200/70 dark:bg-zinc-800 dark:text-gray-300'
                  }`}
                >
                  {g.title}
                </button>
              );
            })}
          </div>
        )}

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-4 sm:p-5">
          {query.isPending && (
            <p role="status" className="py-8 text-center text-xs text-gray-500">
              Calculating exact breakdown…
            </p>
          )}
          {query.isError && (
            <div role="alert" className="py-8 text-center text-xs text-rose-600">
              Could not load breakdown.{' '}
              <button type="button" onClick={() => void query.refetch()} className="font-bold underline cursor-pointer">
                Retry
              </button>
            </div>
          )}
          {query.isSuccess && activeGroup && (
            <>
              {activeItems.length === 0 && depletedItems.length === 0 ? (
                <p className="py-8 text-center text-xs text-gray-500">No entries found for this metric.</p>
              ) : (
                <>
                  {/* DESKTOP: Detailed table */}
                  <div className="hidden overflow-hidden rounded-2xl border border-[#e5ddd4]/70 dark:border-white/10 sm:block">
                    <table className="w-full border-collapse text-left text-xs">
                      <thead className="bg-gray-50/80 text-[10px] font-bold uppercase tracking-wider text-gray-500 dark:bg-zinc-800/60 dark:text-gray-400">
                        <tr>
                          <th className="px-3.5 py-2.5">Source / Entry</th>
                          <th className="px-3 py-2.5">Date</th>
                          <th className="px-3 py-2.5 text-right">Original</th>
                          <th className="px-3 py-2.5 text-right">Used</th>
                          <th className="px-3.5 py-2.5 text-right">Remaining</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[#f0eae4] dark:divide-white/10">
                        {activeItems.map((item) => (
                          <tr key={item.id} className="hover:bg-gray-50/60 dark:hover:bg-zinc-800/40">
                            <td className="px-3.5 py-2.5">
                              <p className="font-bold text-gray-900 dark:text-white">{item.title}</p>
                              <div className="mt-0.5 flex flex-wrap items-center gap-1.5">
                                <span className="text-[10px] text-gray-500 dark:text-gray-400">{item.subtitle}</span>
                                <span className={`rounded-full px-1.5 py-0.5 text-[9px] font-bold uppercase ${statusClass(item.status)}`}>
                                  {item.status}
                                </span>
                              </div>
                            </td>
                            <td className="whitespace-nowrap px-3 py-2.5 text-[11px] text-gray-500 dark:text-gray-400">
                              {item.date ?? '—'}
                            </td>
                            <td className="whitespace-nowrap px-3 py-2.5 text-right font-mono text-[11px] text-gray-600 dark:text-gray-300">
                              {fmtINR(item.original_amount)}
                            </td>
                            <td className="whitespace-nowrap px-3 py-2.5 text-right font-mono text-[11px] text-rose-600 dark:text-rose-400">
                              {Number(item.used_amount) > 0 ? `−${fmtINR(item.used_amount)}` : '—'}
                            </td>
                            <td className={`whitespace-nowrap px-3.5 py-2.5 text-right font-mono font-extrabold ${item.status === 'DEFICIT' ? 'text-rose-600 dark:text-rose-400' : 'text-gray-950 dark:text-white'}`}>
                              {fmtINR(item.remaining_amount)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>

                  {/* MOBILE: Minimal tap-to-expand rows */}
                  <div className="space-y-2 sm:hidden">
                    {activeItems.map((item) => {
                      const isOpen = expandedId === item.id;
                      return (
                        <button
                          key={item.id}
                          type="button"
                          onClick={() => setExpandedId(isOpen ? null : item.id)}
                          className="w-full rounded-2xl border border-white/85 bg-white/75 p-3 text-left shadow-[inset_0_1px_1px_rgba(255,255,255,0.9),0_2px_10px_rgba(15,23,42,0.05)] transition active:scale-[0.99] dark:border-white/10 dark:bg-zinc-800/75 cursor-pointer"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="min-w-0 truncate text-xs font-extrabold text-gray-950 dark:text-white">
                              {item.title}
                            </span>
                            <span className={`shrink-0 font-mono text-sm font-black tabular-nums ${item.status === 'DEFICIT' ? 'text-rose-600 dark:text-rose-400' : 'text-gray-950 dark:text-white'}`}>
                              {fmtINR(item.remaining_amount)}
                            </span>
                          </div>
                          {isOpen && (
                            <div className="mt-2 grid grid-cols-3 gap-2 border-t border-[#efe7df]/80 pt-2 text-[10px] dark:border-white/10">
                              <div>
                                <span className="block text-gray-400">Original</span>
                                <span className="font-mono font-bold text-gray-700 dark:text-gray-200">{fmtINR(item.original_amount)}</span>
                              </div>
                              <div>
                                <span className="block text-gray-400">Used</span>
                                <span className="font-mono font-bold text-rose-600 dark:text-rose-400">
                                  {Number(item.used_amount) > 0 ? `−${fmtINR(item.used_amount)}` : '₹0'}
                                </span>
                              </div>
                              <div>
                                <span className="block text-gray-400">Date</span>
                                <span className="font-bold text-gray-700 dark:text-gray-200">{item.date ?? '—'}</span>
                              </div>
                            </div>
                          )}
                        </button>
                      );
                    })}
                  </div>

                  {/* Collapsible Fully Used / Depleted entries */}
                  {depletedItems.length > 0 && (
                    <div className="mt-3">
                      <button
                        type="button"
                        onClick={() => setShowDepleted((v) => !v)}
                        className="inline-flex items-center gap-1 rounded-full bg-gray-100/90 px-3 py-1.5 text-[11px] font-bold text-gray-600 dark:bg-zinc-800 dark:text-gray-300 cursor-pointer"
                      >
                        {showDepleted ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
                        <span>Fully used ({depletedItems.length})</span>
                      </button>
                      {showDepleted && (
                        <div className="mt-2 space-y-1.5">
                          {depletedItems.map((item) => (
                            <div
                              key={item.id}
                              className="flex items-center justify-between gap-2 rounded-xl border border-gray-200/60 bg-gray-50/70 px-3 py-2 text-[11px] text-gray-500 dark:border-zinc-800 dark:bg-zinc-900/50 dark:text-gray-400"
                            >
                              <span className="min-w-0 truncate">{item.title} {item.date ? `· ${item.date}` : ''}</span>
                              <span className="shrink-0 font-mono line-through">{fmtINR(item.original_amount)}</span>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  )}
                </>
              )}
            </>
          )}
        </div>

        {/* Reconciled Subtotal Footer */}
        {query.data && activeGroup && (
          <footer className="flex items-center justify-between gap-3 border-t border-[#e5ddd4]/60 px-5 py-3 text-xs font-extrabold dark:border-white/10">
            <span className="text-gray-500 dark:text-gray-400">Listed Total</span>
            <span className="font-mono text-sm text-gray-950 dark:text-white">{fmtINR(activeGroup.subtotal)}</span>
          </footer>
        )}
      </div>
    </div>
  );

  return typeof document !== 'undefined' ? createPortal(modalContent, document.body) : modalContent;
};

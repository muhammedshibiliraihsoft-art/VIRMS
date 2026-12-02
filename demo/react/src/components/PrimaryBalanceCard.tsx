import React, { useEffect, useState } from 'react';
import { ArrowLeftRight, ArrowUpRight, Plus, X } from 'lucide-react';
import type { AccountingAccount } from '../api/accountingApi';
import { useCanPresentBusinessWriteActions } from '../auth/RolePresentationContext';
import { useLanguage } from '../i18n/LanguageContext';

interface PrimaryBalanceCardProps {
  accounts?: AccountingAccount[];
  isLoading: boolean;
  hasError: boolean;
  onRecordReceipt: () => void;
  onNewSale: () => void;
  onOpenAccounts?: () => void;
}

export const PrimaryBalanceCard: React.FC<PrimaryBalanceCardProps> = ({
  accounts,
  isLoading,
  hasError,
  onRecordReceipt,
  onNewSale,
  onOpenAccounts,
}) => {
  const canPresentWriteActions = useCanPresentBusinessWriteActions();
  const { t } = useLanguage();
  const [selectedAccount, setSelectedAccount] = useState<AccountingAccount | null>(null);

  useEffect(() => {
    if (!selectedAccount) return undefined;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setSelectedAccount(null);
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [selectedAccount]);
  const formatCurrency = (val: number) =>
    '₹' + val.toLocaleString('en-IN', { maximumFractionDigits: 0 });
  const cashBankAccounts = hasError ? [] : accounts?.filter((account) => account.account_type === 'CASH' || account.account_type === 'BANK') ?? [];
  const balanceUnavailable = !hasError && !isLoading && cashBankAccounts.some((account) => account.current_balance === undefined);
  const totalBalance = cashBankAccounts.reduce((total, account) => total + Number(account.current_balance ?? 0), 0);
  const formatValue = (value?: string) => value === undefined ? 'Unavailable' : formatCurrency(Number(value));

  return (
    <div className="dashboard-card-solid rounded-[22px] p-4 sm:p-5 flex flex-col justify-between h-full">
      {/* Top Section: Title & Currency */}
      <div>
        <div className="flex items-center justify-between">
          <span className="text-[11px] font-bold text-gray-500 dark:text-gray-400">
            {t('dash.totalBalance')}
          </span>
          <div className="flex items-center gap-1 px-2 py-0.5 rounded-full bg-white dark:bg-zinc-800 border border-[#f0eae4] dark:border-zinc-700 text-[10px] font-bold text-gray-700 dark:text-gray-200 shadow-2xs">
            <span>🇮🇳</span>
            <span>INR ₹</span>
          </div>
        </div>

      {/* Current persisted fund availability */}
        <div className="mt-2">
          <div className="text-2xl sm:text-3xl font-extrabold text-gray-950 dark:text-white tracking-tight">
            {isLoading ? 'Loading…' : hasError || balanceUnavailable ? 'Unavailable' : formatCurrency(totalBalance)}
          </div>
          <p className="text-[11px] text-gray-400 dark:text-gray-500 font-medium mt-1.5">Authorized scope · INR</p>
        </div>

        {/* Action Buttons */}
        {canPresentWriteActions && (
          <div className="mt-4 flex flex-wrap gap-2">
            <button
              onClick={onRecordReceipt}
              className="flex min-w-fit flex-1 items-center justify-center gap-1.5 whitespace-nowrap rounded-full bg-[#18181b] px-3 py-2 text-[11px] font-bold text-white shadow-xs transition hover:bg-black active:scale-[0.98] cursor-pointer"
            >
              <ArrowLeftRight className="h-3 w-3 shrink-0" />
              <span>Record Receipt</span>
            </button>
            <button
              onClick={onNewSale}
              className="flex min-w-fit flex-1 items-center justify-center gap-1.5 whitespace-nowrap rounded-full border border-gray-200/90 bg-white px-3 py-2 text-[11px] font-bold text-gray-800 shadow-2xs transition hover:bg-gray-50 active:scale-[0.98] dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-200 dark:hover:bg-zinc-700 cursor-pointer"
            >
              <Plus className="h-3 w-3 shrink-0 text-gray-600 dark:text-gray-400" />
              <span>New Sale</span>
            </button>
          </div>
        )}
      </div>

        {/* Preserve the original three nested slots with actual Cash/Bank accounts. */}
      <div className="mt-4 pt-3 border-t border-[#f0eae4] dark:border-zinc-750">
        <div className="flex items-center justify-between mb-2">
          <div className="text-[11px] font-bold text-gray-900 dark:text-white">
            Cash / Bank Accounts{' '}
            <span className="font-normal text-gray-400 dark:text-gray-500 text-[10px]">
              | Total {hasError ? 'Unavailable' : isLoading ? '…' : cashBankAccounts.length}
            </span>
          </div>
        </div>

        <div className="grid grid-cols-3 gap-1.5">
          {cashBankAccounts.slice(0, 3).map((account, index) => (
            <button
              key={account.id}
              type="button"
              onClick={() => setSelectedAccount(account)}
              className="dashboard-nested-card rounded-xl p-2 text-left transition hover:border-gray-300 dark:hover:border-zinc-600 focus:outline-none focus:ring-2 focus:ring-[var(--theme-primary)]/40 cursor-pointer"
            >
              <div className="flex items-center gap-1 min-w-0 mb-1">
                <div className={`w-3 h-3 rounded-full flex items-center justify-center text-[7px] font-bold text-white shrink-0 ${index === 0 ? 'bg-[var(--theme-primary)]' : index === 1 ? 'bg-blue-600' : 'bg-emerald-600'}`}>
                  {account.account_type === 'BANK' ? 'B' : 'C'}
                </div>
                <span className="text-[9px] font-bold text-gray-800 dark:text-gray-200 truncate">{account.label}</span>
              </div>
              <div className="text-[10px] sm:text-[11px] font-extrabold text-gray-950 dark:text-white mt-0.5 truncate">
                {isLoading ? 'Loading…' : hasError || balanceUnavailable ? 'Unavailable' : formatValue(account.current_balance)}
              </div>
              <div className="text-[8px] text-gray-400 dark:text-gray-500 truncate">{account.account_type === 'BANK' ? 'Bank' : 'Cash'}</div>
            </button>
          ))}
          {cashBankAccounts.length === 0 && (
            <p className="col-span-3 py-3 text-center text-[9px] text-gray-400 dark:text-gray-500">
              {isLoading ? 'Loading accounts…' : hasError ? 'Accounts unavailable' : 'No Cash/Bank accounts'}
            </p>
          )}
        </div>
      </div>

      {selectedAccount && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/45 p-4 backdrop-blur-[1px]"
          onClick={() => setSelectedAccount(null)}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="account-detail-dialog-title"
            className="w-full max-w-sm rounded-2xl border border-[#ece6df] bg-white p-5 shadow-xl dark:border-zinc-800 dark:bg-zinc-900"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <span className="inline-flex items-center rounded-full bg-gray-100 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide text-gray-600 dark:bg-zinc-800 dark:text-gray-300">
                  {selectedAccount.account_type === 'BANK' ? 'Bank Account' : 'Cash Account'}
                </span>
                <h4
                  id="account-detail-dialog-title"
                  className="mt-2 break-words text-base font-extrabold text-gray-950 dark:text-white"
                >
                  {selectedAccount.label}
                </h4>
              </div>
              <button
                type="button"
                aria-label="Close account details"
                onClick={() => setSelectedAccount(null)}
                className="rounded-lg p-1.5 text-gray-400 transition hover:bg-gray-100 hover:text-gray-700 dark:hover:bg-zinc-800 dark:hover:text-gray-200 cursor-pointer"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="mt-4 rounded-xl border border-[#f0eae4] bg-[#faf8f6] p-3.5 dark:border-zinc-800 dark:bg-zinc-950/60">
              <div className="text-[11px] font-medium text-gray-500 dark:text-gray-400">Current Balance</div>
              <div className="mt-1 text-2xl font-extrabold tracking-tight text-gray-950 dark:text-white">
                {isLoading ? 'Loading…' : hasError || balanceUnavailable ? 'Unavailable' : formatValue(selectedAccount.current_balance)}
              </div>
              <div className="mt-1 text-[11px] text-gray-500 dark:text-gray-400">
                Status: <span className="font-semibold text-gray-700 dark:text-gray-200">{selectedAccount.is_active ? 'Active' : 'Inactive'}</span>
              </div>
            </div>

            <div className="mt-4 flex flex-wrap items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => setSelectedAccount(null)}
                className="rounded-full border border-gray-200 px-3.5 py-2 text-xs font-semibold text-gray-700 transition hover:bg-gray-50 dark:border-zinc-700 dark:text-gray-300 dark:hover:bg-zinc-800 cursor-pointer"
              >
                Close
              </button>
              {onOpenAccounts && (
                <button
                  type="button"
                  onClick={() => {
                    setSelectedAccount(null);
                    onOpenAccounts();
                  }}
                  className="inline-flex items-center gap-1.5 rounded-full bg-[#18181b] px-4 py-2 text-xs font-bold text-white shadow-xs transition hover:bg-black dark:bg-white dark:text-zinc-950 dark:hover:bg-gray-200 cursor-pointer"
                >
                  <span>Go to Cash / Bank Accounts</span>
                  <ArrowUpRight className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

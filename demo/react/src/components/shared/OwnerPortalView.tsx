import React, { useMemo, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  Building2,
  CarFront,
  ChevronDown,
  Clock3,
  Landmark,
  LayoutDashboard,
  Package,
  Printer,
  RefreshCw,
  ShieldCheck,
  TrendingUp,
  Users,
  Wallet,
  Wrench,
} from 'lucide-react';
import {
  AccountingAccount,
  accountingEvents,
  accountingMonthlyTrend,
  accountingResult,
  companyPeriodConfirmations,
  CompanyPeriodConfirmation,
} from '../../api/accountingApi';
import { useAccountingAccounts } from '../../api/accountingQueries';
import { garageApi, GarageJob } from '../../api/garageApi';
import { inventoryApi } from '../../api/inventoryApi';
import { phase5Api, VehicleRegisterRow } from '../../api/phase5Api';
import { downloadTenantReportXlsx } from '../../api/reportsApi';
import type { FormalDocumentSpec } from '../../utils/formalPrint';
import { FormalPrintModal } from './FormalPrintModal';
import { useAuth } from '../../auth/AuthContext';

export const OWNER_PORTAL_TABS = [
  { key: 'Dashboard', shortLabel: 'Overview', icon: LayoutDashboard },
  { key: 'Investor Fund', shortLabel: 'Investors', icon: Wallet },
  { key: 'Stock / Investor', shortLabel: 'Vehicles', icon: CarFront },
  { key: 'Garage Jobs', shortLabel: 'Garage', icon: Wrench },
  { key: 'Company Result', shortLabel: 'Accounts', icon: Landmark },
] as const;

export type OwnerPortalTabKey = (typeof OWNER_PORTAL_TABS)[number]['key'];

const OWNER_PORTAL_TAB_KEYS = new Set<string>(OWNER_PORTAL_TABS.map((t) => t.key));

export function normalizeOwnerPortalTab(routeKey: string): OwnerPortalTabKey {
  if (OWNER_PORTAL_TAB_KEYS.has(routeKey)) return routeKey as OwnerPortalTabKey;
  if (routeKey === 'Sold Vehicles' || routeKey === 'Customer Vehicles' || routeKey === 'All Vehicles' || routeKey === 'Vehicle Sales') {
    return 'Stock / Investor';
  }
  if (routeKey === 'Labour' || routeKey === 'Inventory' || routeKey === 'Garage Revenue') {
    return 'Garage Jobs';
  }
  if (
    routeKey === 'Investor Profit & Interim' ||
    routeKey === 'Reconciliation & Settlement' ||
    routeKey === 'Collections'
  ) {
    return 'Investor Fund';
  }
  if (
    routeKey === 'Owner Distribution' ||
    routeKey === 'Company Income' ||
    routeKey === 'Company Expenses' ||
    routeKey === 'Running Capital' ||
    routeKey === 'Transactions' ||
    routeKey === 'Audit & Corrections'
  ) {
    return 'Company Result';
  }
  return 'Dashboard';
}

type Props = {
  routeKey: string;
  selectedGarage?: string;
  onNavigateRoute?: (routeKey: string) => void;
};

function money(value: string | null | undefined): string {
  if (!value) return '—';
  const match = value.trim().match(/^(-?)(\d+)(?:\.(\d{1,2}))?$/);
  if (!match) return '—';
  const [, sign, whole, frac = '00'] = match;
  const grouped = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 0 }).format(BigInt(whole));
  return `${sign}₹${grouped}.${frac.padEnd(2, '0')}`;
}

function moneyPaise(value: string | null | undefined): bigint {
  if (!value) return 0n;
  const match = value.trim().match(/^(-?)(\d+)(?:\.(\d{1,2}))?$/);
  if (!match) return 0n;
  const [, sign, whole, frac = ''] = match;
  const paise = BigInt(whole) * 100n + BigInt(frac.padEnd(2, '0'));
  return sign === '-' ? -paise : paise;
}

function paiseToMoneyString(paise: bigint): string {
  const negative = paise < 0n;
  const abs = negative ? -paise : paise;
  return `${negative ? '-' : ''}${abs / 100n}.${String(abs % 100n).padStart(2, '0')}`;
}

function formatDate(value: string | null | undefined): string {
  if (!value) return '—';
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime())
    ? '—'
    : new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium' }).format(parsed);
}

type Tone = 'blue' | 'emerald' | 'amber' | 'rose' | 'indigo' | 'zinc';

const TONE_MAP: Record<Tone, { ring: string; badge: string; value: string }> = {
  blue: {
    ring: 'ring-1 ring-blue-500/15 dark:ring-blue-400/20',
    badge: 'bg-blue-500/12 text-blue-600 dark:bg-blue-500/20 dark:text-blue-300',
    value: 'text-blue-700 dark:text-blue-300',
  },
  emerald: {
    ring: 'ring-1 ring-emerald-500/15 dark:ring-emerald-400/20',
    badge: 'bg-emerald-500/12 text-emerald-600 dark:bg-emerald-500/20 dark:text-emerald-300',
    value: 'text-emerald-700 dark:text-emerald-300',
  },
  amber: {
    ring: 'ring-1 ring-amber-500/20 dark:ring-amber-400/20',
    badge: 'bg-amber-500/12 text-amber-700 dark:bg-amber-500/20 dark:text-amber-300',
    value: 'text-amber-700 dark:text-amber-300',
  },
  rose: {
    ring: 'ring-1 ring-rose-500/20 dark:ring-rose-400/20',
    badge: 'bg-rose-500/12 text-rose-700 dark:bg-rose-500/20 dark:text-rose-300',
    value: 'text-rose-700 dark:text-rose-300',
  },
  indigo: {
    ring: 'ring-1 ring-indigo-500/15 dark:ring-indigo-400/20',
    badge: 'bg-indigo-500/12 text-indigo-600 dark:bg-indigo-500/20 dark:text-indigo-300',
    value: 'text-indigo-700 dark:text-indigo-300',
  },
  zinc: {
    ring: 'ring-1 ring-black/5 dark:ring-white/10',
    badge: 'bg-black/5 text-gray-600 dark:bg-white/10 dark:text-gray-300',
    value: 'text-gray-900 dark:text-white',
  },
};

const KpiTile: React.FC<{
  label: string;
  value: string;
  subtext?: string;
  tone?: Tone;
  icon?: React.ReactNode;
}> = ({ label, value, subtext, tone = 'zinc', icon }) => {
  const styles = TONE_MAP[tone];
  return (
    <div className={`virms-glass-card min-w-0 rounded-2xl p-3 sm:p-3.5 flex flex-col justify-between gap-1.5 ${styles.ring}`}>
      <div className="flex items-center justify-between gap-2 min-w-0">
        <span className="truncate text-[10px] font-bold uppercase tracking-wider text-gray-500 dark:text-gray-400">
          {label}
        </span>
        {icon && <span className={`shrink-0 rounded-lg p-1.5 ${styles.badge}`}>{icon}</span>}
      </div>
      <p className={`truncate text-base sm:text-lg font-extrabold tracking-tight tabular-nums ${styles.value}`}>
        {value}
      </p>
      {subtext && (
        <p className="truncate text-[10px] font-medium text-gray-500 dark:text-gray-400">
          {subtext}
        </p>
      )}
    </div>
  );
};

/**
 * Reusable shrunk-by-default glassmorphic card.
 * Keeps mobile screens clean & scannable while letting the Owner expand details on tap.
 */
const CollapsibleCard: React.FC<{
  title: string;
  summaryText?: string;
  count?: number | string;
  icon: React.ReactNode;
  defaultOpen?: boolean;
  children: React.ReactNode;
}> = ({ title, summaryText, count, icon, defaultOpen = false, children }) => {
  const [open, setOpen] = useState(defaultOpen);

  return (
    <section className="virms-glass-card rounded-2xl p-3.5 sm:p-4 overflow-hidden">
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        aria-expanded={open}
        className="flex w-full items-center justify-between gap-2.5 text-left cursor-pointer min-w-0"
      >
        <div className="flex items-center gap-2.5 min-w-0 flex-1">
          <span className="shrink-0">{icon}</span>
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2 min-w-0">
              <span className="truncate text-sm font-extrabold text-gray-950 dark:text-white">
                {title}
              </span>
              {count !== undefined && (
                <span className="shrink-0 rounded-full bg-black/5 px-2 py-0.5 text-[10px] font-bold text-gray-700 dark:bg-white/10 dark:text-gray-200 tabular-nums">
                  {count}
                </span>
              )}
            </div>
            {summaryText && (
              <p className="truncate text-[11px] font-medium text-gray-500 dark:text-gray-400 mt-0.5">
                {summaryText}
              </p>
            )}
          </div>
        </div>
        <span className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-black/5 text-gray-600 dark:bg-white/10 dark:text-gray-300">
          <ChevronDown
            className={`h-4 w-4 transition-transform duration-200 ${open ? 'rotate-180' : ''}`}
          />
        </span>
      </button>

      {open && <div className="mt-3 pt-3 border-t border-black/5 dark:border-white/10">{children}</div>}
    </section>
  );
};

export const OwnerPortalView: React.FC<Props> = ({
  routeKey,
  selectedGarage = 'all',
  onNavigateRoute,
}) => {
  const { status, user, currentCompany } = useAuth();
  const queryClient = useQueryClient();
  const activeTab = normalizeOwnerPortalTab(routeKey);
  const branchId = selectedGarage && selectedGarage !== 'all' ? selectedGarage : undefined;
  const companyId = currentCompany?.id ?? '';

  const [navDirection, setNavDirection] = useState<'right' | 'left'>('right');
  const [swipeOffset, setSwipeOffset] = useState(0);
  const [vehicleFilter, setVehicleFilter] = useState<'all' | 'unsold' | 'sold'>('all');
  const [vehicleSearch, setVehicleSearch] = useState('');
  const [expandedVehicleId, setExpandedVehicleId] = useState<string | null>(null);
  const [expandedPeriodId, setExpandedPeriodId] = useState<string | null>(null);
  const [printOpen, setPrintOpen] = useState(false);
  const swipeRef = useRef<{
    startX: number;
    startY: number;
    startTime: number;
    locked: 'none' | 'horizontal' | 'vertical';
  } | null>(null);

  const pageAnimClass = navDirection === 'left' ? 'virms-page-enter-left' : 'virms-page-enter-right';
  const enabled = status === 'authenticated' && Boolean(companyId);

  // Core overview queries (lightweight summaries)
  const currentYear = new Date().getFullYear();
  const resultQuery = useQuery({
    queryKey: ['owner-portal', 'accounting-result', companyId, branchId ?? 'all', currentYear],
    queryFn: ({ signal }) =>
      accountingResult(companyId, { period: 'annual', year: currentYear, branchId }, signal),
    enabled,
  });

  const accountsQuery = useAccountingAccounts();

  const fundSummaryQuery = useQuery({
    queryKey: ['owner-portal', 'fund-summary', companyId, branchId ?? 'all'],
    queryFn: ({ signal }) => phase5Api.fundSummary(companyId, { branchId }, signal),
    enabled,
  });

  const vehicleOpSummaryQuery = useQuery({
    queryKey: ['owner-portal', 'vehicle-op-summary', companyId, branchId ?? 'all'],
    queryFn: ({ signal }) => phase5Api.operationalSummary(companyId, { branchId }, signal),
    enabled,
  });

  const garageJobSummaryQuery = useQuery({
    queryKey: ['owner-portal', 'garage-job-summary', companyId, branchId ?? 'all'],
    queryFn: ({ signal }) => garageApi.jobSummary(companyId, branchId, signal),
    enabled,
  });

  const garageRevenueSummaryQuery = useQuery({
    queryKey: ['owner-portal', 'garage-rev-summary', companyId, branchId ?? 'all'],
    queryFn: ({ signal }) => garageApi.revenueSummary(companyId, branchId, signal),
    enabled,
  });

  const periodConfirmationsQuery = useQuery({
    queryKey: ['owner-portal', 'period-confirmations', companyId],
    queryFn: ({ signal }) => companyPeriodConfirmations(companyId, signal),
    enabled,
  });

  // Tab-scoped queries (fetched on demand so initial mobile load stays fast)
  const monthlyTrendQuery = useQuery({
    queryKey: ['owner-portal', 'monthly-trend', companyId, branchId ?? 'all'],
    queryFn: ({ signal }) => accountingMonthlyTrend(companyId, branchId, signal),
    enabled: enabled && (activeTab === 'Dashboard' || activeTab === 'Company Result'),
  });

  const investorsQuery = useQuery({
    queryKey: ['owner-portal', 'investors', companyId],
    queryFn: ({ signal }) => phase5Api.investors(companyId, 1, signal),
    enabled: enabled && activeTab === 'Investor Fund',
  });

  const interimOverviewQuery = useQuery({
    queryKey: ['owner-portal', 'interim-overview', companyId, branchId ?? 'all'],
    queryFn: ({ signal }) => phase5Api.interimOverview(companyId, { branchId }, signal),
    enabled: enabled && activeTab === 'Investor Fund',
  });

  const exitRequestsQuery = useQuery({
    queryKey: ['owner-portal', 'exit-requests', companyId],
    queryFn: ({ signal }) => phase5Api.companyExitRequests(companyId, { page: 1 }, signal),
    enabled: enabled && (activeTab === 'Investor Fund' || activeTab === 'Dashboard'),
  });

  const vehicleRegisterQuery = useQuery({
    queryKey: ['owner-portal', 'vehicle-register', companyId, branchId ?? 'all', vehicleFilter, vehicleSearch],
    queryFn: ({ signal }) =>
      phase5Api.vehicleRegister(
        companyId,
        {
          page: 1,
          branchId,
          status: vehicleFilter,
          search: vehicleSearch.trim() || undefined,
        },
        signal,
      ),
    enabled: enabled && activeTab === 'Stock / Investor',
  });

  const garageJobsQuery = useQuery({
    queryKey: ['owner-portal', 'garage-jobs', companyId, branchId ?? 'all'],
    queryFn: ({ signal }) => garageApi.jobs(companyId, 1, signal, { branchId }),
    enabled: enabled && activeTab === 'Garage Jobs',
  });

  const inventoryQuery = useQuery({
    queryKey: ['owner-portal', 'inventory-products', companyId, branchId ?? 'all'],
    queryFn: ({ signal }) => inventoryApi.listProducts({ companyId, branchId, page: 1 }, signal),
    enabled: enabled && (activeTab === 'Garage Jobs' || activeTab === 'Dashboard'),
  });

  const labourQuery = useQuery({
    queryKey: ['owner-portal', 'labour-people', companyId],
    queryFn: ({ signal }) => garageApi.people(companyId, 1, signal),
    enabled: enabled && activeTab === 'Garage Jobs',
  });

  const eventsQuery = useQuery({
    queryKey: ['owner-portal', 'accounting-events', companyId, branchId ?? 'all'],
    queryFn: ({ signal }) => accountingEvents(companyId, { branchId, page: 1 }, signal),
    enabled: enabled && activeTab === 'Company Result',
  });

  const activeAccounts = useMemo<AccountingAccount[]>(
    () => (accountsQuery.data ?? []).filter((acc) => acc.is_active),
    [accountsQuery.data],
  );

  const totalCashBankBalance = useMemo(() => {
    const sum = activeAccounts.reduce((acc, row) => acc + moneyPaise(row.current_balance), 0n);
    return paiseToMoneyString(sum);
  }, [activeAccounts]);

  const periodConfirmations = periodConfirmationsQuery.data?.confirmations ?? [];

  const ownerDistributionSummary = useMemo(() => {
    let totalDistributable = 0n;
    let totalPaid = 0n;
    let totalOutstanding = 0n;
    for (const period of periodConfirmations) {
      totalDistributable += moneyPaise(period.distributable_amount);
      for (const alloc of period.owner_allocation_snapshot ?? []) {
        totalPaid += moneyPaise(alloc.paid_amount);
        totalOutstanding += moneyPaise(alloc.outstanding_amount);
      }
    }
    return {
      count: periodConfirmations.length,
      distributable: paiseToMoneyString(totalDistributable),
      paid: paiseToMoneyString(totalPaid),
      outstanding: paiseToMoneyString(totalOutstanding),
    };
  }, [periodConfirmations]);

  const goTo = (targetKey: OwnerPortalTabKey) => {
    const fromIdx = OWNER_PORTAL_TABS.findIndex((i) => i.key === activeTab);
    const toIdx = OWNER_PORTAL_TABS.findIndex((i) => i.key === targetKey);
    if (fromIdx !== -1 && toIdx !== -1 && toIdx !== fromIdx) {
      setNavDirection(toIdx < fromIdx ? 'left' : 'right');
    }
    onNavigateRoute?.(targetKey);
  };

  const handleTouchStart = (e: React.TouchEvent<HTMLElement>) => {
    if (!onNavigateRoute || e.touches.length !== 1) return;
    const target = e.target as HTMLElement | null;
    if (target?.closest('input, textarea, select, [data-no-swipe="true"]')) return;
    const scroller = target?.closest('.overflow-x-auto') as HTMLElement | null;
    if (scroller && scroller.scrollWidth > scroller.clientWidth + 4) return;
    const touch = e.touches[0];
    swipeRef.current = {
      startX: touch.clientX,
      startY: touch.clientY,
      startTime: Date.now(),
      locked: 'none',
    };
  };

  const handleTouchMove = (e: React.TouchEvent<HTMLElement>) => {
    const state = swipeRef.current;
    if (!state || e.touches.length !== 1) return;
    const touch = e.touches[0];
    const dx = touch.clientX - state.startX;
    const dy = touch.clientY - state.startY;
    if (state.locked === 'none') {
      if (Math.abs(dx) < 10 && Math.abs(dy) < 10) return;
      if (Math.abs(dx) > Math.abs(dy) * 1.2) {
        state.locked = 'horizontal';
      } else {
        state.locked = 'vertical';
        return;
      }
    }
    if (state.locked !== 'horizontal') return;
    const currentIdx = OWNER_PORTAL_TABS.findIndex((i) => i.key === activeTab);
    const atStart = currentIdx <= 0 && dx > 0;
    const atEnd = currentIdx >= OWNER_PORTAL_TABS.length - 1 && dx < 0;
    const damped = atStart || atEnd ? dx * 0.22 : dx * 0.55;
    setSwipeOffset(Math.max(-96, Math.min(96, damped)));
  };

  const handleTouchEnd = (e: React.TouchEvent<HTMLElement>) => {
    const state = swipeRef.current;
    swipeRef.current = null;
    if (!state || state.locked !== 'horizontal') {
      setSwipeOffset(0);
      return;
    }
    const touch = e.changedTouches[0];
    const dx = touch ? touch.clientX - state.startX : 0;
    const elapsed = Math.max(1, Date.now() - state.startTime);
    const velocity = Math.abs(dx) / elapsed;
    const currentIdx = OWNER_PORTAL_TABS.findIndex((i) => i.key === activeTab);
    setSwipeOffset(0);
    if (currentIdx === -1) return;
    if (Math.abs(dx) > 52 || (Math.abs(dx) > 24 && velocity > 0.32)) {
      if (dx < 0 && currentIdx < OWNER_PORTAL_TABS.length - 1) {
        goTo(OWNER_PORTAL_TABS[currentIdx + 1].key);
      } else if (dx > 0 && currentIdx > 0) {
        goTo(OWNER_PORTAL_TABS[currentIdx - 1].key);
      }
    }
  };

  const refreshAll = async () => {
    await queryClient.invalidateQueries({ queryKey: ['owner-portal'] });
    await accountsQuery.refetch();
  };

  const isInitialLoading =
    resultQuery.isLoading &&
    fundSummaryQuery.isLoading &&
    vehicleOpSummaryQuery.isLoading &&
    garageJobSummaryQuery.isLoading;

  if (!enabled) {
    return (
      <section className="mx-auto max-w-2xl rounded-2xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-950 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-100" role="status">
        Owner portal is waiting for an active Company context.
      </section>
    );
  }

  if (isInitialLoading) {
    return (
      <div className="mx-auto w-full max-w-6xl space-y-3 py-2" role="status" aria-label="Loading Owner Portal">
        <div className="virms-glass-card rounded-2xl p-4 sm:p-5 animate-pulse space-y-3">
          <div className="h-4 w-36 rounded-full bg-slate-200 dark:bg-zinc-800" />
          <div className="h-7 w-52 rounded-lg bg-slate-200 dark:bg-zinc-800" />
          <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
            <div className="h-20 rounded-xl bg-slate-100 dark:bg-zinc-800/70" />
            <div className="h-20 rounded-xl bg-slate-100 dark:bg-zinc-800/70" />
            <div className="h-20 rounded-xl bg-slate-100 dark:bg-zinc-800/70" />
            <div className="h-20 rounded-xl bg-slate-100 dark:bg-zinc-800/70" />
          </div>
        </div>
        <div className="virms-glass-card rounded-2xl p-4 animate-pulse space-y-2">
          <div className="h-4 w-44 rounded bg-slate-200 dark:bg-zinc-800" />
          <div className="h-12 rounded-xl bg-slate-100 dark:bg-zinc-800/70" />
        </div>
      </div>
    );
  }

  const activeTabMeta = OWNER_PORTAL_TABS.find((t) => t.key === activeTab) ?? OWNER_PORTAL_TABS[0];

  return (
    <main
      className="relative mx-auto flex flex-1 min-h-[calc(100dvh-70px)] w-full max-w-[1440px] flex-col gap-2.5 sm:gap-3 overflow-x-hidden pb-24"
      aria-label="Owner portal"
      onTouchStart={handleTouchStart}
      onTouchMove={handleTouchMove}
      onTouchEnd={handleTouchEnd}
      onTouchCancel={() => {
        swipeRef.current = null;
        setSwipeOffset(0);
      }}
      style={{ touchAction: 'pan-y' }}
    >
      {/* Ambient Backdrop Glow */}
      <div className="pointer-events-none fixed inset-0 -z-10 overflow-hidden opacity-80 dark:opacity-55" aria-hidden="true">
        <div className="absolute -left-24 -top-24 h-[400px] w-[400px] rounded-full bg-blue-400/14 blur-3xl dark:bg-blue-500/16" />
        <div className="absolute left-1/3 top-1/4 h-[440px] w-[440px] rounded-full bg-emerald-300/12 blur-3xl dark:bg-indigo-500/14" />
        <div className="absolute -bottom-24 -right-20 h-[400px] w-[400px] rounded-full bg-amber-300/12 blur-3xl dark:bg-emerald-500/12" />
      </div>

      {/* Compact Mobile-First Header */}
      <header className="px-1 pt-0.5 flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-[10px] font-bold uppercase tracking-widest text-blue-600 dark:text-blue-400">
              Owner Portal · {activeTabMeta.shortLabel}
            </span>
            <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/12 px-2 py-0.5 text-[9px] font-bold uppercase tracking-wide text-emerald-700 dark:bg-emerald-500/20 dark:text-emerald-300">
              <ShieldCheck className="h-3 w-3" /> Read-Only
            </span>
          </div>
          <h1 className="truncate text-base sm:text-xl font-extrabold tracking-tight text-gray-950 dark:text-white leading-tight mt-0.5">
            {currentCompany?.name || 'Company Overview'}
          </h1>
        </div>

        <div className="flex items-center gap-1.5 shrink-0">
          <button
            type="button"
            onClick={() => setPrintOpen(true)}
            aria-label="Export Owner Summary"
            className="virms-glass-pill inline-flex h-8 shrink-0 items-center gap-1.5 rounded-full px-3 text-[11px] font-bold text-gray-700 dark:text-gray-200 cursor-pointer hover:opacity-90 active:scale-95 transition"
          >
            <Printer className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">Print / Export</span>
          </button>
          <button
            type="button"
            onClick={() => void refreshAll()}
            aria-label="Refresh owner portal"
            className="virms-glass-pill inline-flex h-8 shrink-0 items-center gap-1.5 rounded-full px-3 text-[11px] font-bold text-gray-700 dark:text-gray-200 cursor-pointer hover:opacity-90 active:scale-95 transition"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">Refresh</span>
          </button>
        </div>
      </header>

      {/* Desktop/Tablet Segmented Tab Strip (No overlap, responsive) */}
      {onNavigateRoute && (
        <div className="hidden md:flex items-center gap-1.5 virms-glass-card rounded-full p-1 w-fit max-w-full overflow-x-auto scrollbar-none">
          {OWNER_PORTAL_TABS.map((tab) => {
            const Icon = tab.icon;
            const active = activeTab === tab.key;
            return (
              <button
                key={tab.key}
                type="button"
                onClick={() => goTo(tab.key)}
                className={`inline-flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-xs font-bold whitespace-nowrap transition cursor-pointer ${
                  active
                    ? 'bg-emerald-600 text-white shadow-xs'
                    : 'text-gray-600 hover:text-gray-950 dark:text-gray-300 dark:hover:text-white hover:bg-black/5 dark:hover:bg-white/10'
                }`}
              >
                <Icon className="h-3.5 w-3.5 shrink-0" />
                <span>{tab.shortLabel}</span>
              </button>
            );
          })}
        </div>
      )}

      {/* Swipeable Page Body */}
      <div
        className="flex-1 w-full min-w-0"
        style={{
          transform: swipeOffset !== 0 ? `translate3d(${swipeOffset}px, 0, 0)` : undefined,
          opacity: swipeOffset !== 0 ? Math.max(0.72, 1 - Math.abs(swipeOffset) / 340) : undefined,
          transition: swipeOffset === 0 ? 'transform 240ms cubic-bezier(0.22, 1, 0.36, 1), opacity 240ms ease' : 'none',
          willChange: 'transform, opacity',
        }}
      >
        {/* 1. OVERVIEW TAB */}
        {activeTab === 'Dashboard' && (
          <div key="owner-overview" className={`${pageAnimClass} flex flex-col gap-2.5 sm:gap-3`}>
            {/* Hero Company Pulse Card */}
            <section className="virms-glass-card rounded-2xl p-4 sm:p-5 grid grid-cols-1 gap-3 lg:grid-cols-12 items-center">
              <div className="lg:col-span-5 min-w-0 space-y-1">
                <p className="text-[10px] font-bold uppercase tracking-widest text-gray-500 dark:text-gray-400">
                  Cash & Bank Balance ({activeAccounts.length} active)
                </p>
                <p className="truncate text-2xl sm:text-3xl font-black tracking-tight tabular-nums text-gray-950 dark:text-white">
                  {money(totalCashBankBalance)}
                </p>
                <p className="text-[11px] text-gray-500 dark:text-gray-400 truncate">
                  Signed in as {user?.login_id || 'Owner'}
                </p>
              </div>

              <div className="lg:col-span-7 grid grid-cols-2 sm:grid-cols-3 gap-2 min-w-0">
                <div className="virms-glass-subcard rounded-xl p-2.5 min-w-0">
                  <p className="truncate text-[10px] font-bold uppercase text-gray-500 dark:text-gray-400">Net Result</p>
                  <p className="truncate text-sm sm:text-base font-extrabold tabular-nums text-emerald-700 dark:text-emerald-300 mt-0.5">
                    {money(resultQuery.data?.accounting_result_amount)}
                  </p>
                </div>
                <div className="virms-glass-subcard rounded-xl p-2.5 min-w-0">
                  <p className="truncate text-[10px] font-bold uppercase text-gray-500 dark:text-gray-400">Pool Available</p>
                  <p className="truncate text-sm sm:text-base font-extrabold tabular-nums text-blue-700 dark:text-blue-300 mt-0.5">
                    {money(fundSummaryQuery.data?.available_amount)}
                  </p>
                </div>
                <div className="virms-glass-subcard rounded-xl p-2.5 min-w-0 col-span-2 sm:col-span-1">
                  <p className="truncate text-[10px] font-bold uppercase text-gray-500 dark:text-gray-400">Owner Due</p>
                  <p className="truncate text-sm sm:text-base font-extrabold tabular-nums text-amber-700 dark:text-amber-300 mt-0.5">
                    {money(ownerDistributionSummary.outstanding)}
                  </p>
                </div>
              </div>
            </section>

            {/* Glanceable 4-Tile KPI Grid */}
            <section className="grid grid-cols-2 gap-2.5 lg:grid-cols-4" aria-label="Company overview metrics">
              <KpiTile
                label="Vehicles Stock / Sold"
                value={`${vehicleOpSummaryQuery.data?.unsold_vehicle_count ?? 0} / ${vehicleOpSummaryQuery.data?.sold_vehicle_count ?? 0}`}
                subtext={`Buyer due: ${money(vehicleOpSummaryQuery.data?.buyer_receivable)}`}
                tone="blue"
                icon={<CarFront className="h-3.5 w-3.5" />}
              />
              <KpiTile
                label="Open Garage Jobs"
                value={String(garageJobSummaryQuery.data?.open_jobs ?? 0)}
                subtext={`Completed: ${garageJobSummaryQuery.data?.completed_jobs ?? 0}`}
                tone="indigo"
                icon={<Wrench className="h-3.5 w-3.5" />}
              />
              <KpiTile
                label="Garage Outstanding"
                value={money(garageRevenueSummaryQuery.data?.outstanding_total)}
                subtext={`Received: ${money(garageRevenueSummaryQuery.data?.actual_receipts_total)}`}
                tone="emerald"
                icon={<TrendingUp className="h-3.5 w-3.5" />}
              />
              <KpiTile
                label="Low Stock Alerts"
                value={String(inventoryQuery.data?.summary?.low_stock_count ?? 0)}
                subtext={`Pending exits: ${exitRequestsQuery.data?.count ?? 0}`}
                tone={(inventoryQuery.data?.summary?.low_stock_count ?? 0) > 0 ? 'amber' : 'zinc'}
                icon={<Package className="h-3.5 w-3.5" />}
              />
            </section>

            {/* Shrunk by Default: Cash & Bank Accounts Breakdown */}
            <CollapsibleCard
              title="Cash & Bank Accounts"
              summaryText={`Total ${money(totalCashBankBalance)} across ${activeAccounts.length} accounts`}
              count={activeAccounts.length}
              icon={<Landmark className="h-4 w-4 text-blue-600 dark:text-blue-400" />}
            >
              {activeAccounts.length === 0 ? (
                <p className="text-xs text-gray-500 dark:text-gray-400">No active cash or bank accounts found.</p>
              ) : (
                <ul className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
                  {activeAccounts.map((acc) => (
                    <li key={acc.id} className="virms-glass-subcard rounded-xl px-3 py-2.5 flex items-center justify-between gap-2 min-w-0">
                      <div className="min-w-0">
                        <p className="truncate text-xs font-bold text-gray-900 dark:text-white">{acc.label}</p>
                        <p className="text-[10px] uppercase tracking-wide text-gray-500 dark:text-gray-400">{acc.account_type}</p>
                      </div>
                      <strong className="shrink-0 text-xs font-extrabold tabular-nums text-gray-950 dark:text-white">
                        {money(acc.current_balance)}
                      </strong>
                    </li>
                  ))}
                </ul>
              )}
            </CollapsibleCard>

            {/* Shrunk by Default: Monthly Trend Schedule */}
            <CollapsibleCard
              title="Monthly Income vs Expense"
              summaryText="Tap to inspect recent monthly company performance"
              count={monthlyTrendQuery.data?.monthly_trend.length ?? 0}
              icon={<TrendingUp className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />}
            >
              {!monthlyTrendQuery.data?.monthly_trend.length ? (
                <p className="text-xs text-gray-500 dark:text-gray-400">No monthly trend points available yet.</p>
              ) : (
                <ul className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
                  {monthlyTrendQuery.data.monthly_trend.slice(-6).map((pt) => (
                    <li key={pt.period} className="virms-glass-subcard rounded-xl p-3 space-y-1.5">
                      <p className="text-xs font-extrabold text-gray-900 dark:text-white">{pt.label}</p>
                      <div className="flex items-center justify-between text-[11px]">
                        <span className="text-gray-500 dark:text-gray-400">Income</span>
                        <span className="font-bold tabular-nums text-emerald-700 dark:text-emerald-300">{money(pt.income_amount)}</span>
                      </div>
                      <div className="flex items-center justify-between text-[11px]">
                        <span className="text-gray-500 dark:text-gray-400">Expense</span>
                        <span className="font-bold tabular-nums text-rose-700 dark:text-rose-300">{money(pt.expense_amount)}</span>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </CollapsibleCard>
          </div>
        )}

        {/* 2. INVESTORS & POOL TAB */}
        {activeTab === 'Investor Fund' && (
          <div key="owner-investors" className={`${pageAnimClass} flex flex-col gap-2.5 sm:gap-3`}>
            <section className="grid grid-cols-2 gap-2.5 lg:grid-cols-4" aria-label="Investor pool summary">
              <KpiTile
                label="Pool Credited"
                value={money(fundSummaryQuery.data?.credit_total)}
                tone="blue"
                icon={<Wallet className="h-3.5 w-3.5" />}
              />
              <KpiTile
                label="Pool Used"
                value={money(fundSummaryQuery.data?.used_total)}
                subtext={`Reserved: ${money(fundSummaryQuery.data?.reserved_amount)}`}
                tone="indigo"
                icon={<CarFront className="h-3.5 w-3.5" />}
              />
              <KpiTile
                label="Pool Available"
                value={money(fundSummaryQuery.data?.available_amount)}
                tone="emerald"
                icon={<TrendingUp className="h-3.5 w-3.5" />}
              />
              <KpiTile
                label="Interim Due"
                value={money(interimOverviewQuery.data?.due_total)}
                subtext={`${interimOverviewQuery.data?.due_count ?? 0} due · ${exitRequestsQuery.data?.count ?? 0} exits`}
                tone="amber"
                icon={<Clock3 className="h-3.5 w-3.5" />}
              />
            </section>

            <CollapsibleCard
              title="Investors Directory"
              summaryText="Tap to view all active Company investors"
              count={investorsQuery.data?.count ?? 0}
              icon={<Users className="h-4 w-4 text-blue-600 dark:text-blue-400" />}
            >
              {investorsQuery.isLoading ? (
                <p className="text-xs text-gray-500">Loading investors…</p>
              ) : !(investorsQuery.data?.results.length) ? (
                <p className="text-xs text-gray-500">No investors recorded.</p>
              ) : (
                <ul className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
                  {investorsQuery.data.results.map((inv) => (
                    <li key={inv.id} className="virms-glass-subcard rounded-xl px-3.5 py-2.5 flex items-center justify-between gap-2">
                      <span className="truncate text-xs font-bold text-gray-900 dark:text-white">{inv.name}</span>
                      <span
                        className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-bold uppercase ${
                          inv.is_active
                            ? 'bg-emerald-500/12 text-emerald-700 dark:bg-emerald-500/20 dark:text-emerald-300'
                            : 'bg-gray-200 text-gray-600 dark:bg-zinc-800 dark:text-gray-400'
                        }`}
                      >
                        {inv.is_active ? 'Active' : 'Inactive'}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </CollapsibleCard>

            <CollapsibleCard
              title="Interim Payout Schedule"
              summaryText={`Current cycle: ${interimOverviewQuery.data?.current_month ?? '—'}`}
              count={interimOverviewQuery.data?.due_items.length ?? 0}
              icon={<Clock3 className="h-4 w-4 text-amber-600 dark:text-amber-400" />}
            >
              {!(interimOverviewQuery.data?.due_items.length) ? (
                <p className="text-xs text-gray-500 dark:text-gray-400">No interim payouts currently due.</p>
              ) : (
                <ul className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  {interimOverviewQuery.data.due_items.map((item) => (
                    <li key={`${item.investor_id}:${item.period_month}`} className="virms-glass-subcard rounded-xl p-3 flex items-center justify-between gap-2">
                      <div className="min-w-0">
                        <p className="truncate text-xs font-bold text-gray-950 dark:text-white">{item.investor_name}</p>
                        <p className="text-[10px] text-gray-500 dark:text-gray-400">{item.period_label}</p>
                      </div>
                      <strong className="shrink-0 text-xs font-extrabold tabular-nums text-amber-700 dark:text-amber-300">
                        {money(item.configured_amount)}
                      </strong>
                    </li>
                  ))}
                </ul>
              )}
            </CollapsibleCard>

            <CollapsibleCard
              title="Investor Exit Requests"
              summaryText="Notice deadlines, extensions & settlement status"
              count={exitRequestsQuery.data?.count ?? 0}
              icon={<ShieldCheck className="h-4 w-4 text-rose-600 dark:text-rose-400" />}
            >
              {!(exitRequestsQuery.data?.results.length) ? (
                <p className="text-xs text-gray-500 dark:text-gray-400">No investor exit requests.</p>
              ) : (
                <ul className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  {exitRequestsQuery.data.results.map((req) => (
                    <li key={req.id} className="virms-glass-subcard rounded-xl p-3 space-y-1">
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate text-xs font-bold text-gray-950 dark:text-white">
                          {req.investor_name || 'Investor'}
                        </span>
                        <span className="shrink-0 rounded-full bg-rose-500/12 px-2 py-0.5 text-[10px] font-bold uppercase text-rose-700 dark:bg-rose-500/20 dark:text-rose-300">
                          {req.status.replaceAll('_', ' ')}
                        </span>
                      </div>
                      <p className="text-[11px] text-gray-500 dark:text-gray-400">
                        Requested: {formatDate(req.requested_at)} · Deadline: {formatDate(req.notice_deadline)}
                      </p>
                    </li>
                  ))}
                </ul>
              )}
            </CollapsibleCard>
          </div>
        )}

        {/* 3. VEHICLES & SALES TAB */}
        {activeTab === 'Stock / Investor' && (
          <div key="owner-vehicles" className={`${pageAnimClass} flex flex-col gap-2.5 sm:gap-3`}>
            <section className="grid grid-cols-2 gap-2.5 lg:grid-cols-4" aria-label="Vehicle summary">
              <KpiTile
                label="Total Vehicles"
                value={String(vehicleOpSummaryQuery.data?.vehicle_count ?? 0)}
                tone="zinc"
                icon={<CarFront className="h-3.5 w-3.5" />}
              />
              <KpiTile
                label="In Stock"
                value={String(vehicleOpSummaryQuery.data?.unsold_vehicle_count ?? 0)}
                tone="blue"
                icon={<Building2 className="h-3.5 w-3.5" />}
              />
              <KpiTile
                label="Sold Vehicles"
                value={String(vehicleOpSummaryQuery.data?.sold_vehicle_count ?? 0)}
                subtext={`Sales: ${money(vehicleOpSummaryQuery.data?.current_sale_price_total)}`}
                tone="emerald"
                icon={<TrendingUp className="h-3.5 w-3.5" />}
              />
              <KpiTile
                label="Buyer Receivable"
                value={money(vehicleOpSummaryQuery.data?.buyer_receivable)}
                subtext={`Net receipts: ${money(vehicleOpSummaryQuery.data?.buyer_net_receipts)}`}
                tone="amber"
                icon={<Wallet className="h-3.5 w-3.5" />}
              />
            </section>

            {/* Compact Filter Bar */}
            <div className="virms-glass-card rounded-2xl p-3 flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex items-center gap-1.5 overflow-x-auto scrollbar-none">
                {(['all', 'unsold', 'sold'] as const).map((statusOption) => (
                  <button
                    key={statusOption}
                    type="button"
                    onClick={() => setVehicleFilter(statusOption)}
                    className={`rounded-full px-3 py-1 text-xs font-bold whitespace-nowrap cursor-pointer transition ${
                      vehicleFilter === statusOption
                        ? 'bg-blue-600 text-white'
                        : 'bg-black/5 text-gray-700 dark:bg-white/10 dark:text-gray-200'
                    }`}
                  >
                    {statusOption === 'all' ? 'All' : statusOption === 'unsold' ? 'In Stock' : 'Sold'}
                  </button>
                ))}
              </div>
              <input
                type="search"
                value={vehicleSearch}
                onChange={(e) => setVehicleSearch(e.target.value)}
                placeholder="Search reg / model..."
                aria-label="Search vehicles"
                className="w-full sm:w-56 rounded-full border border-black/10 bg-white/70 px-3 py-1.5 text-xs text-gray-900 placeholder:text-gray-400 focus:outline-none focus:ring-2 focus:ring-blue-500/40 dark:border-white/10 dark:bg-zinc-900/70 dark:text-white"
              />
            </div>

            <CollapsibleCard
              title="Vehicle Register"
              summaryText="Tap any vehicle inside to expand internal cost & charge details"
              count={vehicleRegisterQuery.data?.count ?? 0}
              defaultOpen
              icon={<CarFront className="h-4 w-4 text-blue-600 dark:text-blue-400" />}
            >
              {vehicleRegisterQuery.isLoading ? (
                <p className="text-xs text-gray-500">Loading vehicles…</p>
              ) : !(vehicleRegisterQuery.data?.results.length) ? (
                <p className="text-xs text-gray-500">No vehicles match the selected filter.</p>
              ) : (
                <ul className="space-y-2">
                  {vehicleRegisterQuery.data.results.map((v: VehicleRegisterRow) => {
                    const isOpen = expandedVehicleId === v.id;
                    return (
                      <li key={v.id} className="virms-glass-subcard rounded-xl p-3">
                        <button
                          type="button"
                          onClick={() => setExpandedVehicleId(isOpen ? null : v.id)}
                          aria-expanded={isOpen}
                          className="flex w-full items-center justify-between gap-2 text-left cursor-pointer min-w-0"
                        >
                          <div className="min-w-0 flex-1">
                            <div className="flex items-center gap-2 min-w-0">
                              <span className="truncate text-xs font-extrabold text-gray-950 dark:text-white">
                                {v.registration}
                              </span>
                              <span className="shrink-0 rounded-full bg-blue-500/10 px-2 py-0.5 text-[10px] font-bold text-blue-700 dark:bg-blue-500/20 dark:text-blue-300">
                                {v.status.replaceAll('_', ' ')}
                              </span>
                            </div>
                            <p className="truncate text-[11px] text-gray-500 dark:text-gray-400 mt-0.5">
                              {v.model} · {v.person_label}: {v.person || '—'}
                            </p>
                          </div>
                          <div className="flex items-center gap-2 shrink-0">
                            <span className="text-xs font-extrabold tabular-nums text-gray-950 dark:text-white">
                              {money(v.total_cost ?? v.customer_charge_total)}
                            </span>
                            <ChevronDown className={`h-4 w-4 text-gray-500 transition-transform ${isOpen ? 'rotate-180' : ''}`} />
                          </div>
                        </button>

                        {isOpen && (
                          <div className="mt-2.5 pt-2.5 border-t border-black/5 dark:border-white/10 grid grid-cols-2 sm:grid-cols-4 gap-2 text-[11px]">
                            <div>
                              <p className="text-gray-500 dark:text-gray-400">Type</p>
                              <p className="font-bold text-gray-900 dark:text-white">{v.type}</p>
                            </div>
                            <div>
                              <p className="text-gray-500 dark:text-gray-400">Purchase Cost</p>
                              <p className="font-bold tabular-nums text-gray-900 dark:text-white">{money(v.purchase_cost)}</p>
                            </div>
                            <div>
                              <p className="text-gray-500 dark:text-gray-400">Total Cost</p>
                              <p className="font-bold tabular-nums text-gray-900 dark:text-white">{money(v.total_cost)}</p>
                            </div>
                            <div>
                              <p className="text-gray-500 dark:text-gray-400">Customer Charge</p>
                              <p className="font-bold tabular-nums text-emerald-700 dark:text-emerald-300">{money(v.customer_charge_total)}</p>
                            </div>
                          </div>
                        )}
                      </li>
                    );
                  })}
                </ul>
              )}
            </CollapsibleCard>
          </div>
        )}

        {/* 4. GARAGE, INVENTORY & LABOUR TAB */}
        {activeTab === 'Garage Jobs' && (
          <div key="owner-garage" className={`${pageAnimClass} flex flex-col gap-2.5 sm:gap-3`}>
            <section className="grid grid-cols-2 gap-2.5 lg:grid-cols-4" aria-label="Garage summary">
              <KpiTile
                label="Open Jobs"
                value={String(garageJobSummaryQuery.data?.open_jobs ?? 0)}
                subtext={`Customer jobs: ${garageJobSummaryQuery.data?.external_customer_jobs ?? 0}`}
                tone="indigo"
                icon={<Wrench className="h-3.5 w-3.5" />}
              />
              <KpiTile
                label="Completed Jobs"
                value={String(garageJobSummaryQuery.data?.completed_jobs ?? 0)}
                tone="emerald"
                icon={<ShieldCheck className="h-3.5 w-3.5" />}
              />
              <KpiTile
                label="Billed Charges"
                value={money(garageRevenueSummaryQuery.data?.billed_charges_total)}
                subtext={`Received: ${money(garageRevenueSummaryQuery.data?.actual_receipts_total)}`}
                tone="blue"
                icon={<TrendingUp className="h-3.5 w-3.5" />}
              />
              <KpiTile
                label="Customer Due"
                value={money(garageRevenueSummaryQuery.data?.outstanding_total)}
                tone="amber"
                icon={<AlertTriangle className="h-3.5 w-3.5" />}
              />
            </section>

            <CollapsibleCard
              title="Garage Jobs"
              summaryText="Tap to inspect recent open & completed workshop jobs"
              count={garageJobsQuery.data?.count ?? 0}
              icon={<Wrench className="h-4 w-4 text-indigo-600 dark:text-indigo-400" />}
            >
              {garageJobsQuery.isLoading ? (
                <p className="text-xs text-gray-500">Loading jobs…</p>
              ) : !(garageJobsQuery.data?.results.length) ? (
                <p className="text-xs text-gray-500">No garage jobs recorded.</p>
              ) : (
                <ul className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  {garageJobsQuery.data.results.map((job: GarageJob) => (
                    <li key={job.id} className="virms-glass-subcard rounded-xl p-3 space-y-1">
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate text-xs font-extrabold text-gray-950 dark:text-white">
                          {job.vehicle_registration} · {job.vehicle_model}
                        </span>
                        <span
                          className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-bold uppercase ${
                            job.status === 'COMPLETED'
                              ? 'bg-emerald-500/12 text-emerald-700 dark:bg-emerald-500/20 dark:text-emerald-300'
                              : 'bg-amber-500/12 text-amber-700 dark:bg-amber-500/20 dark:text-amber-300'
                          }`}
                        >
                          {job.status}
                        </span>
                      </div>
                      <p className="truncate text-[11px] text-gray-500 dark:text-gray-400">
                        {job.context === 'EXTERNAL_CUSTOMER' ? `Customer: ${job.contact_name || '—'}` : 'Stock Vehicle'} · {job.branch_name}
                      </p>
                      <div className="flex items-center justify-between text-[11px] pt-1">
                        <span className="text-gray-500 dark:text-gray-400">Charge: {money(job.customer_charge)}</span>
                        <span className="font-bold tabular-nums text-amber-700 dark:text-amber-300">
                          Due: {money(job.outstanding)}
                        </span>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </CollapsibleCard>

            <CollapsibleCard
              title="Inventory Stock"
              summaryText={`Value: ${money(inventoryQuery.data?.summary?.total_stock_value)} · Low stock: ${inventoryQuery.data?.summary?.low_stock_count ?? 0}`}
              count={inventoryQuery.data?.count ?? 0}
              icon={<Package className="h-4 w-4 text-blue-600 dark:text-blue-400" />}
            >
              {inventoryQuery.isLoading ? (
                <p className="text-xs text-gray-500">Loading inventory…</p>
              ) : !(inventoryQuery.data?.results.length) ? (
                <p className="text-xs text-gray-500">No inventory products recorded.</p>
              ) : (
                <ul className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
                  {inventoryQuery.data.results.map((prod) => (
                    <li key={prod.id} className="virms-glass-subcard rounded-xl p-3 flex items-center justify-between gap-2">
                      <div className="min-w-0">
                        <p className="truncate text-xs font-bold text-gray-950 dark:text-white">{prod.name}</p>
                        <p className="truncate text-[10px] text-gray-500 dark:text-gray-400">
                          Purchase: {money(prod.purchase_price)} · Retail: {money(prod.retail_price)}
                        </p>
                      </div>
                      <span className="shrink-0 rounded-full bg-black/5 px-2.5 py-0.5 text-xs font-extrabold tabular-nums text-gray-900 dark:bg-white/10 dark:text-white">
                        {prod.stock_qty} {prod.unit}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </CollapsibleCard>

            <CollapsibleCard
              title="Labour Roster"
              summaryText="Workshop technicians & staff"
              count={labourQuery.data?.count ?? 0}
              icon={<Users className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />}
            >
              {labourQuery.isLoading ? (
                <p className="text-xs text-gray-500">Loading staff…</p>
              ) : !(labourQuery.data?.results.length) ? (
                <p className="text-xs text-gray-500">No labour staff recorded.</p>
              ) : (
                <ul className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
                  {labourQuery.data.results.map((person) => (
                    <li key={person.id} className="virms-glass-subcard rounded-xl px-3 py-2.5 flex items-center justify-between gap-2">
                      <div className="min-w-0">
                        <p className="truncate text-xs font-bold text-gray-950 dark:text-white">{person.name}</p>
                        <p className="truncate text-[10px] text-gray-500 dark:text-gray-400">{person.branch_name}</p>
                      </div>
                      <span className="shrink-0 text-[10px] font-bold uppercase text-emerald-700 dark:text-emerald-300">
                        {person.is_active ? 'Active' : 'Inactive'}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </CollapsibleCard>
          </div>
        )}

        {/* 5. ACCOUNTS & OWNER DISTRIBUTION TAB */}
        {activeTab === 'Company Result' && (
          <div key="owner-accounts" className={`${pageAnimClass} flex flex-col gap-2.5 sm:gap-3`}>
            <section className="grid grid-cols-2 gap-2.5 lg:grid-cols-4" aria-label="Company accounting summary">
              <KpiTile
                label="Company Income"
                value={money(resultQuery.data?.income_amount)}
                subtext={`${resultQuery.data?.income_event_count ?? 0} events`}
                tone="emerald"
                icon={<TrendingUp className="h-3.5 w-3.5" />}
              />
              <KpiTile
                label="Company Expenses"
                value={money(resultQuery.data?.expense_amount)}
                subtext={`${resultQuery.data?.expense_event_count ?? 0} events`}
                tone="rose"
                icon={<Wallet className="h-3.5 w-3.5" />}
              />
              <KpiTile
                label="Accounting Result"
                value={money(resultQuery.data?.accounting_result_amount)}
                tone="blue"
                icon={<Landmark className="h-3.5 w-3.5" />}
              />
              <KpiTile
                label="Owner Payout Paid"
                value={money(ownerDistributionSummary.paid)}
                subtext={`Due: ${money(ownerDistributionSummary.outstanding)}`}
                tone="amber"
                icon={<ShieldCheck className="h-3.5 w-3.5" />}
              />
            </section>

            <CollapsibleCard
              title="Owner Distribution Schedule"
              summaryText={`Confirmed periods: ${ownerDistributionSummary.count} · Distributable: ${money(ownerDistributionSummary.distributable)}`}
              count={ownerDistributionSummary.count}
              defaultOpen
              icon={<Landmark className="h-4 w-4 text-blue-600 dark:text-blue-400" />}
            >
              {periodConfirmations.length === 0 ? (
                <p className="text-xs text-gray-500 dark:text-gray-400">No confirmed company distribution periods yet.</p>
              ) : (
                <ul className="space-y-2">
                  {periodConfirmations.map((period: CompanyPeriodConfirmation) => {
                    const isOpen = expandedPeriodId === period.id;
                    return (
                      <li key={period.id} className="virms-glass-subcard rounded-xl p-3">
                        <button
                          type="button"
                          onClick={() => setExpandedPeriodId(isOpen ? null : period.id)}
                          aria-expanded={isOpen}
                          className="flex w-full items-center justify-between gap-2 text-left cursor-pointer min-w-0"
                        >
                          <div className="min-w-0">
                            <p className="truncate text-xs font-extrabold text-gray-950 dark:text-white">
                              {period.period_type.toUpperCase()} · {formatDate(period.period_start)} – {formatDate(period.period_end)}
                            </p>
                            <p className="text-[11px] text-gray-500 dark:text-gray-400 mt-0.5">
                              Result: {money(period.accounting_result)} · Confirmed {formatDate(period.confirmed_at)}
                            </p>
                          </div>
                          <div className="flex items-center gap-2 shrink-0">
                            <strong className="text-xs font-extrabold tabular-nums text-emerald-700 dark:text-emerald-300">
                              {money(period.distributable_amount)}
                            </strong>
                            <ChevronDown className={`h-4 w-4 text-gray-500 transition-transform ${isOpen ? 'rotate-180' : ''}`} />
                          </div>
                        </button>

                        {isOpen && (
                          <div className="mt-2.5 pt-2.5 border-t border-black/5 dark:border-white/10 space-y-2">
                            {period.owner_allocation_snapshot.length === 0 ? (
                              <p className="text-[11px] text-gray-500">No owner split allocations recorded.</p>
                            ) : (
                              <ul className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                                {period.owner_allocation_snapshot.map((alloc) => (
                                  <li key={alloc.recipient_id} className="rounded-lg bg-black/[0.03] dark:bg-white/[0.04] px-2.5 py-2 text-[11px]">
                                    <div className="flex items-center justify-between gap-2">
                                      <span className="font-bold text-gray-900 dark:text-white truncate">{alloc.recipient_label}</span>
                                      <span className="font-bold text-blue-600 dark:text-blue-300">{alloc.percentage}%</span>
                                    </div>
                                    <div className="flex items-center justify-between text-gray-500 dark:text-gray-400 mt-1">
                                      <span>Share: {money(alloc.amount)}</span>
                                      <span>Paid: {money(alloc.paid_amount ?? '0.00')}</span>
                                    </div>
                                  </li>
                                ))}
                              </ul>
                            )}
                          </div>
                        )}
                      </li>
                    );
                  })}
                </ul>
              )}
            </CollapsibleCard>

            <CollapsibleCard
              title="Recent Accounting Transactions"
              summaryText="Tap to inspect recent ledger inflows & outflows"
              count={eventsQuery.data?.count ?? 0}
              icon={<Clock3 className="h-4 w-4 text-indigo-600 dark:text-indigo-400" />}
            >
              {eventsQuery.isLoading ? (
                <p className="text-xs text-gray-500">Loading transactions…</p>
              ) : !(eventsQuery.data?.results.length) ? (
                <p className="text-xs text-gray-500">No accounting transactions recorded.</p>
              ) : (
                <ul className="space-y-2">
                  {eventsQuery.data.results.slice(0, 15).map((ev) => (
                    <li key={ev.id} className="virms-glass-subcard rounded-xl px-3 py-2.5 flex items-center justify-between gap-2">
                      <div className="min-w-0">
                        <p className="truncate text-xs font-bold text-gray-950 dark:text-white">
                          {ev.description || ev.event_type.replaceAll('_', ' ')}
                        </p>
                        <p className="truncate text-[10px] text-gray-500 dark:text-gray-400">
                          {formatDate(ev.effective_at)} · {ev.branch_name || 'Company'} · {ev.event_type.replaceAll('_', ' ')}
                        </p>
                      </div>
                      <strong
                        className={`shrink-0 text-xs font-extrabold tabular-nums ${
                          ev.effect_sign < 0
                            ? 'text-rose-700 dark:text-rose-300'
                            : 'text-emerald-700 dark:text-emerald-300'
                        }`}
                      >
                        {ev.effect_sign < 0 ? '-' : ''}
                        {money(ev.amount)}
                      </strong>
                    </li>
                  ))}
                </ul>
              )}
            </CollapsibleCard>
          </div>
        )}
      </div>

      {/* UNIVERSAL FLOATING BOTTOM FROSTED-GLASS NAV BAR (Phone, Tablet & Desktop) */}
      {onNavigateRoute && (
        <nav
          aria-label="Owner portal navigation"
          className="fixed inset-x-3 bottom-[max(0.75rem,env(safe-area-inset-bottom))] z-40 mx-auto flex max-w-sm sm:max-w-md md:max-w-2xl items-center justify-center"
        >
          <div className="flex h-14 md:h-16 w-full items-center justify-between rounded-full border border-white/35 bg-zinc-900/40 px-1.5 md:px-2.5 text-white shadow-[0_8px_28px_rgba(0,0,0,0.22),inset_0_1px_1px_rgba(255,255,255,0.35),inset_0_-1px_4px_rgba(255,255,255,0.1)] backdrop-blur-2xl">
            {OWNER_PORTAL_TABS.map((item) => {
              const Icon = item.icon;
              const active = activeTab === item.key;
              return (
                <button
                  key={item.key}
                  type="button"
                  aria-label={item.shortLabel}
                  title={item.shortLabel}
                  onClick={() => goTo(item.key)}
                  className={`inline-flex h-11 md:h-12 items-center justify-center rounded-full transition-all duration-200 ease-out active:scale-95 cursor-pointer ${
                    active
                      ? 'gap-2 border border-white/35 bg-emerald-600/80 px-3.5 md:px-5 text-[12px] md:text-sm font-semibold text-white shadow-[0_0_8px_rgba(16,185,129,0.22),inset_0_1px_1px_rgba(255,255,255,0.35)]'
                      : 'w-11 md:w-auto md:gap-2 md:px-4 text-white/85 md:text-xs md:font-semibold hover:bg-white/20 hover:text-white hover:scale-105'
                  }`}
                >
                  <Icon className="h-5 w-5 shrink-0" />
                  <span className={active ? 'whitespace-nowrap' : 'hidden md:inline whitespace-nowrap'}>
                    {item.shortLabel}
                  </span>
                </button>
              );
            })}
          </div>
        </nav>
      )}
      {printOpen && (() => {
        const spec: FormalDocumentSpec = {
          companyName: currentCompany?.name ?? 'VIRMS',
          title: `Owner Executive Statement — ${currentCompany?.name ?? 'Company'}`,
          subtitle: `Consolidated Overview (${branchId ? 'Branch Filtered' : 'All Authorized Branches'})`,
          documentCode: `OWN-${companyId.slice(0, 8).toUpperCase()}`,
          orientation: 'landscape',
          metadata: [
            { label: 'Accounting Result', value: money(resultQuery.data?.accounting_result_amount ?? '0.00') },
            { label: 'Investor Pool Available', value: money(fundSummaryQuery.data?.available_amount ?? '0.00') },
            { label: 'Vehicle Sales Total', value: money(vehicleOpSummaryQuery.data?.current_sale_price_total ?? '0.00') },
            { label: 'Buyer Receivable', value: money(vehicleOpSummaryQuery.data?.buyer_receivable ?? '0.00') },
          ],
          sections: [
            {
              title: 'Cash & Bank Accounts',
              columns: [
                { key: 'label', label: 'Account', align: 'left', format: 'text' },
                { key: 'type', label: 'Type', align: 'left', format: 'text' },
                { key: 'branch', label: 'Scope', align: 'left', format: 'text' },
                { key: 'balance', label: 'Balance', align: 'right', format: 'currency' },
              ],
              rows: (accountsQuery.data ?? []).map((acc: AccountingAccount) => ({
                label: acc.label,
                type: acc.account_type,
                branch: branchId ? 'Selected Branch' : 'Company Wide',
                balance: acc.current_balance ?? '0.00',
              })),
            },
            {
              title: 'Owner Profit Distribution Periods',
              columns: [
                { key: 'period', label: 'Period', align: 'left', format: 'text' },
                { key: 'result', label: 'Accounting Result', align: 'right', format: 'currency' },
                { key: 'distributable', label: 'Distributable Amount', align: 'right', format: 'currency' },
                { key: 'confirmed', label: 'Confirmed', align: 'left', format: 'text' },
              ],
              rows: (periodConfirmations ?? []).map((p: CompanyPeriodConfirmation) => ({
                period: `${p.period_type.toUpperCase()} · ${formatDate(p.period_start)} – ${formatDate(p.period_end)}`,
                result: p.accounting_result,
                distributable: p.distributable_amount,
                confirmed: formatDate(p.confirmed_at),
              })),
            },
          ],
          signatures: ['Owner / Director', 'Authorized Signatory'],
        };
        return (
          <FormalPrintModal
            spec={spec}
            csvFilename={`owner-statement-${new Date().toISOString().slice(0, 10)}`}
            onDownloadExcel={companyId ? () => downloadTenantReportXlsx({
              companyId,
              reportKey: 'Company Consolidated',
              branchId: selectedGarage || 'all',
              exportAll: true,
            }) : undefined}
            onClose={() => setPrintOpen(false)}
          />
        );
      })()}
    </main>
  );
};

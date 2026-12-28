import React, { useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  ArrowDownLeft,
  ArrowUpRight,
  CarFront,
  ChevronDown,
  Clock3,
  Eye,
  EyeOff,
  LayoutDashboard,
  PieChart,
  Printer,
  RefreshCw,
  Search,
  ShieldCheck,
  TrendingUp,
  Wallet,
  X,
} from 'lucide-react';
import { InvestorFundActivity, InvestorPortalSnapshot, phase5Api } from '../../api/phase5Api';
import { queryKeys } from '../../api/queryKeys';
import { useAuth } from '../../auth/AuthContext';
import { useLanguage } from '../../i18n/LanguageContext';
import type { FormalDocumentSpec } from '../../utils/formalPrint';
import { formatCompact } from '../../utils/formatters';
import { FormalPrintModal } from './FormalPrintModal';
import { VehicleImageSlot } from './VehicleImageSlot';

type Props = {
  routeKey: string;
  onNavigateRoute?: (routeKey: string) => void;
};

const NAV_ITEMS = [
  { key: 'Dashboard', shortLabel: 'Overview', icon: LayoutDashboard },
  { key: 'Stock / Investor', shortLabel: 'Vehicles', icon: CarFront },
  { key: 'Investor Fund', shortLabel: 'Fund', icon: Wallet },
  { key: 'Investor Profit & Interim', shortLabel: 'Profit', icon: TrendingUp },
  { key: 'Reconciliation & Settlement', shortLabel: 'Exit', icon: ShieldCheck },
] as const;

function money(value: string | null | undefined, hidden = false) {
  if (hidden) return '••••••';
  if (!value) return '—';
  if (!/^-?\d+\.\d{2}$/.test(value)) return '—';
  const negative = value.startsWith('-');
  const unsigned = negative ? value.slice(1) : value;
  const [whole, fraction] = unsigned.split('.');
  const grouped = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 0 }).format(BigInt(whole));
  return `${negative ? '-' : ''}₹${grouped}.${fraction}`;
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

function clampNonNegBigInt(value: bigint): bigint {
  return value > 0n ? value : 0n;
}

function signedMoneyClass(value: string | null | undefined, neutral = 'text-gray-950 dark:text-white') {
  const p = moneyPaise(value);
  if (p > 0n) return 'text-emerald-700 dark:text-emerald-400';
  if (p < 0n) return 'text-red-600 dark:text-red-400';
  return neutral;
}

function resolveVehicleDisplayStatus(vehicle: InvestorPortalSnapshot['vehicles'][number]): 'IN_STOCK' | 'ADVANCED' | 'SOLD' {
  if (vehicle.display_status === 'SOLD' || vehicle.display_status === 'ADVANCED' || vehicle.display_status === 'IN_STOCK') {
    return vehicle.display_status;
  }
  return vehicle.sale_status !== 'NOT_SOLD' ? 'SOLD' : 'IN_STOCK';
}

function percentOfTotal(numerator: bigint, denominator: bigint): number {
  if (numerator <= 0n || denominator <= 0n) return 0;
  return Math.min(100, Number((numerator * 100n + denominator / 2n) / denominator));
}

function formatDate(value: string | null | undefined) {
  if (!value) return '—';
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? '—' : new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium' }).format(parsed);
}

export const InvestorPortalView: React.FC<Props> = ({ routeKey, onNavigateRoute }) => {
  const { status, user, currentCompany } = useAuth();
  const { t, trNav } = useLanguage();
  const queryClient = useQueryClient();
  const [termsAccepted, setTermsAccepted] = useState(false);
  const [cancellationReason, setCancellationReason] = useState('');
  const [selectedVehicle, setSelectedVehicle] = useState<InvestorPortalSnapshot['vehicles'][number] | null>(null);
  const [photoVehicle, setPhotoVehicle] = useState<InvestorPortalSnapshot['vehicles'][number] | null>(null);
  useEffect(() => {
    if (!photoVehicle) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setPhotoVehicle(null);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [photoVehicle]);

  const [vehicleModalTab, setVehicleModalTab] = useState<'overview' | 'expenses'>('overview');
  const [recentModalOpen, setRecentModalOpen] = useState(false);
  const [printOpen, setPrintOpen] = useState(false);
  const [fundHistoryExpanded, setFundHistoryExpanded] = useState(false);
  const [amountsHidden, setAmountsHidden] = useState(false);
  const [vehicleFilter, setVehicleFilter] = useState<'ALL' | 'NOT_SOLD' | 'ADVANCED' | 'SOLD'>('ALL');
  const [profitFilter, setProfitFilter] = useState<'NET' | 'GROSS'>('NET');
  const [returnsPeriod, setReturnsPeriod] = useState<'3M' | '6M' | '1Y' | '2Y' | '3Y'>('1Y');
  const [vehicleSearch, setVehicleSearch] = useState('');
  const [navDirection, setNavDirection] = useState<'right' | 'left'>('right');
  const [swipeOffset, setSwipeOffset] = useState(0);
  const swipeRef = useRef<{
    startX: number;
    startY: number;
    startTime: number;
    locked: 'none' | 'horizontal' | 'vertical';
  } | null>(null);
  const pageAnimClass = navDirection === 'left' ? 'virms-page-enter-left' : 'virms-page-enter-right';

  useEffect(() => {
    window.scrollTo({ top: 0, left: 0, behavior: 'auto' });
    setFundHistoryExpanded(false);
  }, [routeKey]);

  useEffect(() => {
    if (!selectedVehicle && !recentModalOpen && !printOpen) return;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setSelectedVehicle(null);
        setRecentModalOpen(false);
        setPrintOpen(false);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => {
      document.body.style.overflow = prevOverflow;
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [selectedVehicle, recentModalOpen, printOpen]);

  const queryKey = currentCompany && user
    ? queryKeys.phase5.investorPortal(user.id, currentCompany.id)
    : ['investor-portal', 'unavailable'];

  const profileQuery = useQuery({
    queryKey,
    queryFn: ({ signal }) => currentCompany
      ? phase5Api.investorPortalSelf(currentCompany.id, signal)
      : Promise.reject(new Error('A verified Company is required.')),
    enabled: status === 'authenticated' && Boolean(user && currentCompany),
    retry: false,
  });

  const showOverview = routeKey === 'Dashboard';
  const showFund = routeKey === 'Investor Fund' || showOverview;
  const showProfit = routeKey === 'Investor Profit & Interim' || showOverview;
  const showVehicles = routeKey === 'Stock / Investor';
  const showExit = routeKey === 'Reconciliation & Settlement';

  const fundHistoryQuery = useInfiniteQuery({
    queryKey: currentCompany && user
      ? queryKeys.phase5.investorFundHistory(user.id, currentCompany.id)
      : ['investor-fund-history', 'unavailable'],
    queryFn: ({ pageParam, signal }) => currentCompany
      ? phase5Api.investorPortalFundHistory(currentCompany.id, pageParam, signal)
      : Promise.reject(new Error('A verified Company is required.')),
    initialPageParam: 1,
    getNextPageParam: (lastPage, pages) => lastPage.next ? pages.length + 1 : undefined,
    enabled: status === 'authenticated' && Boolean(user && currentCompany) && showFund,
    retry: false,
  });

  const interimHistoryQuery = useInfiniteQuery({
    queryKey: currentCompany && user
      ? queryKeys.phase5.investorInterimPaymentHistory(user.id, currentCompany.id)
      : ['investor-interim-history', 'unavailable'],
    queryFn: ({ pageParam, signal }) => currentCompany
      ? phase5Api.investorPortalInterimPaymentHistory(currentCompany.id, pageParam, signal)
      : Promise.reject(new Error('A verified Company is required.')),
    initialPageParam: 1,
    getNextPageParam: (lastPage, pages) => lastPage.next ? pages.length + 1 : undefined,
    enabled: status === 'authenticated' && Boolean(user && currentCompany) && showProfit,
    retry: false,
  });

  const fundHistory = fundHistoryQuery.data?.pages.flatMap((page) => page.results) ?? [];
  const interimHistory = interimHistoryQuery.data?.pages.flatMap((page) => page.results) ?? [];

  const refresh = async () => {
    await profileQuery.refetch();
    if (showFund) await fundHistoryQuery.refetch();
    if (showProfit) await interimHistoryQuery.refetch();
  };

  const refreshAfterMutation = async () => {
    await queryClient.invalidateQueries({ queryKey });
    await profileQuery.refetch();
    setTermsAccepted(false);
    setCancellationReason('');
  };

  const exitMutation = useMutation({
    mutationFn: () => currentCompany && user
      ? phase5Api.requestInvestorExit(currentCompany.id, user.id)
      : Promise.reject(new Error('A verified Investor session is required.')),
    onSuccess: refreshAfterMutation,
  });

  const activeRequest = profileQuery.data?.exit_requests.find(
    (request) => request.status === 'REQUESTED' || request.status === 'CANCELLATION_PENDING'
  );
  const hasSettledExit = Boolean(
    profileQuery.data?.exit_requests.some((request) => request.status === 'SETTLED')
    || profileQuery.data?.fund_position.status === 'EXIT_SETTLED'
    || profileQuery.data?.exit_settlement?.status === 'SETTLED'
  );

  const cancellationMutation = useMutation({
    mutationFn: () => currentCompany && user && activeRequest
      ? phase5Api.requestInvestorExitCancellation(currentCompany.id, user.id, activeRequest.id, cancellationReason.trim())
      : Promise.reject(new Error('An active Exit request is required.')),
    onSuccess: refreshAfterMutation,
  });

  const pageTitles: Record<string, string> = {
    Dashboard: t('inv.overviewTitle'),
    'Stock / Investor': t('inv.vehiclesTitle'),
    'Investor Fund': t('inv.fundTitle'),
    'Investor Profit & Interim': t('inv.profitTitle'),
    'Reconciliation & Settlement': t('inv.exitTitle'),
  };
  const pageTitle = pageTitles[routeKey] ?? t('inv.overviewTitle');

  const aggregates = useMemo(() => {
    const profile = profileQuery.data;
    if (!profile) {
      return {
        grossProfitText: '0.00',
        totalProfitText: '0.00' as string | null,
        investorProfitText: '0.00' as string | null,
        companyProfitText: '0.00' as string | null,
        profitDealsCount: 0,
        investorShareRatioPct: 0,
        dealProfitPaidText: '0.00',
        interimPaidText: '0.00',
        lossSharePaise: 0n,
        utilizationPct: 0,
        monthlyBars: [] as Array<{ key: string; label: string; totalPaise: bigint; soldCount: number; netProfitStr: string }>,
      };
    }
    const grossProfitPaise = profile.profit_periods.reduce((acc, p) => acc + moneyPaise(p.gross_investor_profit), 0n);
    const dealProfitPaidPaise = profile.profit_periods.reduce((acc, p) => acc + moneyPaise(p.deal_profit_paid), 0n);
    const interimPaidPaise = profile.profit_periods.reduce((acc, p) => acc + moneyPaise(p.interim_paid), 0n);
    const lossSharePaise = profile.profit_periods.reduce((acc, p) => acc + moneyPaise(p.investor_loss_share), 0n);

    const summaryIsManualReview = profile.profit_summary === null;
    const activeBreakdown =
      profitFilter === 'GROSS'
        ? (profile.profit_summary?.gross ?? profile.profit_summary)
        : (profile.profit_summary?.net ?? profile.profit_summary);

    const investorProfitPaise = summaryIsManualReview
      ? 0n
      : activeBreakdown
        ? moneyPaise(activeBreakdown.investor_profit)
        : grossProfitPaise;
    const companyProfitPaise = summaryIsManualReview
      ? 0n
      : activeBreakdown
        ? moneyPaise(activeBreakdown.company_profit)
        : 0n;
    const totalProfitPaise = summaryIsManualReview
      ? 0n
      : activeBreakdown
        ? moneyPaise(activeBreakdown.total_profit)
        : investorProfitPaise + companyProfitPaise;
    const profitDealsCount = summaryIsManualReview
      ? 0
      : profile.profit_summary
        ? profile.profit_summary.confirmed_profit_vehicle_count
        : profile.vehicle_results.filter((r) => r.status === 'CURRENT' && r.result_kind === 'PROFIT').length;
    const investorShareRatioPct = percentOfTotal(clampNonNegBigInt(investorProfitPaise), clampNonNegBigInt(totalProfitPaise));

    const creditTotalPaise = moneyPaise(profile.fund_position.credit_total);
    const committedTotalPaise = moneyPaise(profile.fund_position.committed_vehicle_total);
    const utilizationPct = percentOfTotal(clampNonNegBigInt(committedTotalPaise), clampNonNegBigInt(creditTotalPaise));

    // Trailing 12-month sales & net profit tracker (prefers backend monthly_performance_12m)
    const monthlyBars: Array<{ key: string; label: string; totalPaise: bigint; soldCount: number; netProfitStr: string }> = (() => {
      if (profile.monthly_performance_12m && profile.monthly_performance_12m.length > 0) {
        return profile.monthly_performance_12m.map((m) => ({
          key: m.key,
          label: m.label,
          totalPaise: moneyPaise(m.total_net_profit || m.net_profit),
          soldCount: m.sold_count,
          netProfitStr: m.total_net_profit || m.net_profit,
        }));
      }
      const istParts = new Intl.DateTimeFormat('en-CA', {
        timeZone: 'Asia/Kolkata',
        year: 'numeric',
        month: '2-digit',
      }).formatToParts(new Date());
      const istYear = Number(istParts.find((p) => p.type === 'year')?.value ?? new Date().getFullYear());
      const istMonthIndex =
        Number(istParts.find((p) => p.type === 'month')?.value ?? new Date().getMonth() + 1) - 1;
      const months: Array<{ key: string; label: string; totalPaise: bigint; soldCount: number; netProfitStr: string }> = [];
      for (let i = 11; i >= 0; i -= 1) {
        const d = new Date(Date.UTC(istYear, istMonthIndex - i, 1));
        const key = `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, '0')}`;
        const label = d.toLocaleDateString('en-US', { month: 'short', timeZone: 'UTC' }).toUpperCase();
        months.push({ key, label, totalPaise: 0n, soldCount: 0, netProfitStr: '0.00' });
      }
      for (const r of profile.vehicle_results) {
        const monthKey = (r.effective_sale_date || r.confirmed_at || '').slice(0, 7);
        const target = months.find((m) => m.key === monthKey);
        if (target) {
          target.totalPaise += moneyPaise(r.investor_share_amount) - moneyPaise(r.loss_offset_applied);
          target.soldCount += 1;
          target.netProfitStr = paiseToMoneyString(target.totalPaise);
        }
      }
      return months;
    })();

    return {
      grossProfitText: paiseToMoneyString(grossProfitPaise),
      totalProfitText: summaryIsManualReview ? null : paiseToMoneyString(totalProfitPaise),
      investorProfitText: summaryIsManualReview ? null : paiseToMoneyString(investorProfitPaise),
      companyProfitText: summaryIsManualReview ? null : paiseToMoneyString(companyProfitPaise),
      profitDealsCount,
      investorShareRatioPct,
      dealProfitPaidText: paiseToMoneyString(dealProfitPaidPaise),
      interimPaidText: paiseToMoneyString(interimPaidPaise),
      lossSharePaise,
      utilizationPct,
      monthlyBars,
    };
  }, [profileQuery.data, profitFilter]);

  if (profileQuery.isLoading) {
    return (
      <div className="space-y-4" role="status" aria-label="Loading your private Investor portfolio…">
        <div className="virms-glass-card rounded-2xl p-5 animate-pulse space-y-3">
          <div className="h-4 w-44 rounded bg-slate-200 dark:bg-zinc-800" />
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            <div className="h-16 rounded-xl bg-slate-100 dark:bg-zinc-800/70" />
            <div className="h-16 rounded-xl bg-slate-100 dark:bg-zinc-800/70" />
            <div className="h-16 rounded-xl bg-slate-100 dark:bg-zinc-800/70" />
            <div className="h-16 rounded-xl bg-slate-100 dark:bg-zinc-800/70" />
          </div>
        </div>
        <div className="virms-glass-card rounded-2xl p-5 animate-pulse space-y-2.5">
          <div className="h-4 w-36 rounded bg-slate-200 dark:bg-zinc-800" />
          <div className="h-24 rounded-xl bg-slate-100 dark:bg-zinc-800/70" />
        </div>
      </div>
    );
  }

  if (profileQuery.isError || !profileQuery.data) {
    return (
      <section className="mx-auto max-w-3xl rounded-2xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-950 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-100" role="alert">
        <div className="flex items-start gap-2">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <div className="min-w-0">
            <h1 className="font-bold">Investor information is unavailable</h1>
            <p className="mt-1 text-xs">The server could not verify an active Investor account for this Company. Private financial details remain hidden.</p>
            <button type="button" onClick={() => void refresh()} className="mt-3 inline-flex h-9 items-center gap-1.5 rounded-lg border border-amber-300 px-3 text-xs font-bold dark:border-amber-800 cursor-pointer">
              <RefreshCw className="h-3.5 w-3.5" />{t('common.retry')}
            </button>
          </div>
        </div>
      </section>
    );
  }

  const profile = profileQuery.data;
  const fund = profile.fund_position;
  const fmtMoney = (value: string | null | undefined) => money(value, amountsHidden);
  const isRefreshing = profileQuery.isFetching || fundHistoryQuery.isFetching || interimHistoryQuery.isFetching;
  const goTo = (targetRoute: string) => {
    const fromIdx = NAV_ITEMS.findIndex((i) => i.key === routeKey);
    const toIdx = NAV_ITEMS.findIndex((i) => i.key === targetRoute);
    if (fromIdx !== -1 && toIdx !== -1 && toIdx !== fromIdx) {
      setNavDirection(toIdx < fromIdx ? 'left' : 'right');
    }
    if (onNavigateRoute) onNavigateRoute(targetRoute);
  };

  const handleTouchStart = (e: React.TouchEvent<HTMLElement>) => {
    if (!onNavigateRoute || e.touches.length !== 1) return;
    if (selectedVehicle || recentModalOpen || printOpen) return;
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
    const currentIdx = NAV_ITEMS.findIndex((i) => i.key === routeKey);
    const atStart = currentIdx <= 0 && dx > 0;
    const atEnd = currentIdx >= NAV_ITEMS.length - 1 && dx < 0;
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
    const currentIdx = NAV_ITEMS.findIndex((i) => i.key === routeKey);
    setSwipeOffset(0);
    if (currentIdx === -1) return;
    if (Math.abs(dx) > 52 || (Math.abs(dx) > 24 && velocity > 0.32)) {
      if (dx < 0 && currentIdx < NAV_ITEMS.length - 1) {
        goTo(NAV_ITEMS[currentIdx + 1].key);
      } else if (dx > 0 && currentIdx > 0) {
        goTo(NAV_ITEMS[currentIdx - 1].key);
      }
    }
  };

  const soldCount = profile.vehicles.filter((v) => resolveVehicleDisplayStatus(v) === 'SOLD').length;
  const advancedCount = profile.vehicles.filter((v) => resolveVehicleDisplayStatus(v) === 'ADVANCED').length;
  const inStockCount = profile.vehicles.filter((v) => resolveVehicleDisplayStatus(v) === 'IN_STOCK').length;
  const creditTotalPaise = clampNonNegBigInt(moneyPaise(fund.credit_total));
  const committedNonNegPaise = clampNonNegBigInt(moneyPaise(fund.committed_vehicle_total));
  const returnedNonNegPaise = clampNonNegBigInt(moneyPaise(fund.principal_return_total));
  const committedPct = percentOfTotal(committedNonNegPaise, creditTotalPaise);
  const returnedPct = percentOfTotal(returnedNonNegPaise, creditTotalPaise);

  return (
    <main
      className="relative mx-auto flex flex-1 min-h-[calc(100dvh-70px)] w-full max-w-[1440px] flex-col gap-2 sm:gap-2.5 overflow-x-hidden pb-24"
      aria-label="Investor portal"
      onTouchStart={handleTouchStart}
      onTouchMove={handleTouchMove}
      onTouchEnd={handleTouchEnd}
      onTouchCancel={() => {
        swipeRef.current = null;
        setSwipeOffset(0);
      }}
      style={{ touchAction: 'pan-y' }}
    >
      {/* Full-Viewport Ambient Backdrop Glow — seamless across laptop, tablet & mobile (no cutoff) */}
      <div className="pointer-events-none fixed inset-0 -z-10 overflow-hidden opacity-80 dark:opacity-55" aria-hidden="true">
        <div className="absolute -left-24 -top-24 h-[420px] w-[420px] rounded-full bg-blue-400/14 blur-3xl dark:bg-blue-500/16" />
        <div className="absolute left-1/3 top-1/4 h-[460px] w-[460px] rounded-full bg-orange-300/12 blur-3xl dark:bg-indigo-500/14" />
        <div className="absolute -bottom-24 -right-20 h-[420px] w-[420px] rounded-full bg-emerald-400/12 blur-3xl dark:bg-emerald-500/14" />
      </div>

      {/* Formal Header with Privacy & Refresh Quick Controls */}
      <header className="px-1 pt-0.5 pb-1 flex flex-col gap-1">
        <div className="flex items-center justify-between gap-2">
          <div className="min-w-0">
            <p className="text-[10px] font-bold uppercase tracking-widest text-blue-600 dark:text-blue-400 truncate">
              {pageTitle}
            </p>
            <h1 className="truncate text-base font-extrabold tracking-tight text-gray-950 dark:text-white sm:text-xl leading-tight">
              Hi, {profile.name}
            </h1>
          </div>
          <div className="flex items-center gap-1.5 shrink-0">
            <button
              type="button"
              onClick={() => setAmountsHidden((prev) => !prev)}
              aria-pressed={amountsHidden}
              aria-label={amountsHidden ? t('inv.showBalance') : t('inv.hideBalance')}
              title={amountsHidden ? t('inv.showBalance') : t('inv.hideBalance')}
              className="virms-glass-pill inline-flex h-9 items-center gap-1.5 rounded-full px-3 text-[11px] font-bold text-gray-700 transition hover:bg-white active:scale-95 dark:text-gray-200 cursor-pointer"
            >
              {amountsHidden ? <Eye className="h-3.5 w-3.5" /> : <EyeOff className="h-3.5 w-3.5" />}
              <span className="hidden sm:inline">{amountsHidden ? t('inv.showBalance') : t('inv.hideBalance')}</span>
            </button>
            <button
              type="button"
              onClick={() => setPrintOpen(true)}
              aria-label="Print / PDF"
              title="Print / PDF"
              className="virms-glass-pill inline-flex h-9 w-9 sm:w-auto sm:px-3 items-center justify-center gap-1.5 rounded-full text-[11px] font-bold text-gray-700 transition hover:bg-white active:scale-95 dark:text-gray-200 cursor-pointer"
            >
              <Printer className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">Print</span>
            </button>
            <button
              type="button"
              onClick={() => void refresh()}
              disabled={isRefreshing}
              aria-label={t('inv.refreshData')}
              title={t('inv.refreshData')}
              className="virms-glass-pill inline-flex h-9 w-9 sm:w-auto sm:px-3 items-center justify-center gap-1.5 rounded-full text-[11px] font-bold text-gray-700 transition hover:bg-white active:scale-95 disabled:opacity-60 dark:text-gray-200 cursor-pointer"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${isRefreshing ? 'animate-spin' : ''}`} />
              <span className="hidden sm:inline">{t('inv.refreshData')}</span>
            </button>
          </div>
        </div>
      </header>

      {/* SWIPEABLE PAGE CONTENT (WhatsApp-style horizontal swipe between sections) */}
      <div
        className="flex-1 w-full"
        style={{
          transform: swipeOffset !== 0 ? `translate3d(${swipeOffset}px, 0, 0)` : undefined,
          opacity: swipeOffset !== 0 ? Math.max(0.72, 1 - Math.abs(swipeOffset) / 340) : undefined,
          transition: swipeOffset === 0 ? 'transform 240ms cubic-bezier(0.22, 1, 0.36, 1), opacity 240ms ease' : 'none',
          willChange: 'transform, opacity',
        }}
      >
      {/* OVERVIEW BENTO DASHBOARD (NO EXIT & SETTLEMENT HERE) */}
      {showOverview && (
        <div key="overview" className={`${pageAnimClass} flex flex-col gap-2 sm:gap-2.5`}>
          {/* MAIN TOP CARD: Current Profit Breakdown (Total Profit = Investor + Company) */}
          <section
            aria-label={t('inv.currentProfitTitle')}
            className="virms-glass-card relative overflow-hidden rounded-2xl p-3.5 sm:p-4.5"
          >
            <div className="pointer-events-none absolute -right-12 -top-12 h-40 w-40 rounded-full bg-emerald-500/12 blur-3xl dark:bg-emerald-500/18" aria-hidden="true" />
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2.5 min-w-0">
                <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-emerald-500/12 text-emerald-700 ring-1 ring-emerald-500/25 dark:bg-emerald-500/20 dark:text-emerald-300">
                  <TrendingUp className="h-4 w-4" />
                </span>
                <div className="min-w-0">
                  <h2 className="truncate text-xs sm:text-sm font-extrabold tracking-tight text-gray-950 dark:text-white">
                    {t('inv.currentProfitTitle')}
                  </h2>
                  <p className="truncate text-[10px] sm:text-[11px] font-medium text-gray-500 dark:text-gray-400">
                    {t('inv.currentProfitSubtitle')}
                  </p>
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-1.5 shrink-0">
                <div role="group" aria-label="Profit type filter" className="virms-glass-pill inline-flex items-center rounded-full p-0.5 text-[10px] font-bold">
                  {(['NET', 'GROSS'] as const).map((mode) => {
                    const active = profitFilter === mode;
                    return (
                      <button
                        key={mode}
                        type="button"
                        aria-pressed={active}
                        onClick={() => setProfitFilter(mode)}
                        className={`rounded-full px-2.5 py-0.5 transition cursor-pointer ${
                          active
                            ? 'bg-[#18181b] text-white dark:bg-white dark:text-black'
                            : 'text-gray-600 hover:text-gray-900 dark:text-gray-300 dark:hover:text-white'
                        }`}
                      >
                        {mode === 'NET' ? 'Net Profit' : 'Gross Profit'}
                      </button>
                    );
                  })}
                </div>
                <span className="virms-glass-pill rounded-full px-2.5 py-0.5 text-[10px] font-bold text-gray-700 dark:text-gray-200">
                  {aggregates.profitDealsCount} {aggregates.profitDealsCount === 1 ? 'Profit Deal' : 'Profit Deals'}
                </span>
                <button
                  type="button"
                  onClick={() => goTo('Investor Profit & Interim')}
                  aria-label={t('inv.profitTitle')}
                  className="inline-flex items-center gap-1 rounded-full bg-[#18181b] px-2.5 py-1 text-[10px] font-bold text-white shadow-xs transition hover:bg-black dark:bg-white dark:text-black cursor-pointer"
                >
                  <span>{t('inv.profitTitle')}</span>
                  <ArrowUpRight className="h-3 w-3" />
                </button>
              </div>
            </div>
            <p className="mt-1 text-[10px] font-medium text-gray-500 dark:text-gray-400">
              {profitFilter === 'NET' ? 'Showing Net Profit (after expenses & loss offsets)' : 'Showing Gross Profit (before expenses)'} · Excludes Monthly Interim · Company Profit shows Company Share from your funded vehicles.
            </p>

            <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-3 sm:gap-2.5">
              <div className="col-span-2 sm:col-span-1 rounded-xl border border-emerald-500/20 bg-gradient-to-br from-emerald-500/10 via-white/75 to-white/55 px-3.5 py-2.5 backdrop-blur-md shadow-[0_2px_10px_-4px_rgba(15,23,42,0.06),inset_0_1px_0_rgba(255,255,255,0.92)] dark:border-emerald-400/20 dark:from-emerald-500/18 dark:via-zinc-900/60 dark:to-zinc-900/45 dark:shadow-[0_4px_14px_-6px_rgba(0,0,0,0.45),inset_0_1px_0_rgba(255,255,255,0.12)]">
                <p className="text-[10px] font-bold uppercase tracking-wider text-emerald-800/80 dark:text-emerald-300/90">
                  {t('inv.totalProfit')}
                </p>
                <p className="mt-1 truncate text-2xl font-extrabold tracking-tight tabular-nums text-gray-950 dark:text-white">
                  {fmtMoney(aggregates.totalProfitText)}
                </p>
              </div>

              <div className="virms-glass-subcard rounded-xl px-3 sm:px-3.5 py-2.5">
                <p className="flex items-center gap-1.5 text-[10px] font-bold uppercase tracking-wider text-gray-500 dark:text-gray-400">
                  <span className="h-2 w-2 shrink-0 rounded-full bg-emerald-500" />
                  <span className="truncate">{t('inv.investorProfit')}</span>
                </p>
                <p className="mt-1 truncate text-base sm:text-xl font-extrabold tracking-tight tabular-nums text-emerald-700 dark:text-emerald-300">
                  {fmtMoney(aggregates.investorProfitText)}
                </p>
              </div>

              <div className="virms-glass-subcard rounded-xl px-3 sm:px-3.5 py-2.5">
                <p className="flex items-center gap-1.5 text-[10px] font-bold uppercase tracking-wider text-gray-500 dark:text-gray-400">
                  <span className="h-2 w-2 shrink-0 rounded-full bg-slate-400 dark:bg-slate-500" />
                  <span className="truncate">{t('inv.companyProfit')}</span>
                </p>
                <p className="mt-1 truncate text-base sm:text-xl font-extrabold tracking-tight tabular-nums text-slate-800 dark:text-slate-100">
                  {fmtMoney(aggregates.companyProfitText)}
                </p>
                <p className="mt-0.5 truncate text-[9px] font-semibold text-gray-500 dark:text-gray-400">
                  Company share from your funded vehicles
                </p>
              </div>
            </div>

            {profile.profit_summary && (profile.profit_summary.provisional_advanced_count ?? 0) > 0 && (
              <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-black/5 bg-white/60 px-3 py-2 text-[11px] dark:border-white/10 dark:bg-white/[0.04]">
                <span className="font-bold text-gray-700 dark:text-gray-200">
                  Pending Collections on Advanced Sales ({profile.profit_summary.provisional_advanced_count} Advanced)
                </span>
                <div className="flex flex-wrap items-center gap-3 tabular-nums font-extrabold">
                  <span className="inline-flex items-center gap-1.5 text-emerald-700 dark:text-emerald-400">
                    <span className="h-2 w-2 rounded-full bg-emerald-500" />
                    {t('inv.receivedAmount')}: {fmtMoney(profile.profit_summary.provisional_collected_total ?? '0.00')}
                  </span>
                  <span className={`inline-flex items-center gap-1.5 ${moneyPaise(profile.profit_summary.provisional_pending_total) > 0n ? 'text-red-600 dark:text-red-400' : 'text-emerald-700 dark:text-emerald-400'}`}>
                    <span className={`h-2 w-2 rounded-full ${moneyPaise(profile.profit_summary.provisional_pending_total) > 0n ? 'bg-red-500' : 'bg-emerald-500'}`} />
                    {t('inv.pendingAmount')}: {fmtMoney(profile.profit_summary.provisional_pending_total ?? '0.00')}
                  </span>
                </div>
              </div>
            )}

            {aggregates.totalProfitText && moneyPaise(aggregates.totalProfitText) > 0n ? (
              <div className="mt-2.5 h-1.5 w-full overflow-hidden rounded-full bg-slate-200/80 dark:bg-white/10" aria-hidden="true">
                <div
                  className="h-full rounded-full bg-gradient-to-r from-emerald-500 to-emerald-400 transition-all duration-500"
                  style={{ width: `${aggregates.investorShareRatioPct}%` }}
                />
              </div>
            ) : (
              <p className="mt-2 text-[10px] font-medium text-gray-500 dark:text-gray-400">
                {t('inv.noProfitDealsYet')}
              </p>
            )}
          </section>

          {/* Row 1: 3-Ring Gauge (4 cols) + Hero Ledger (4 cols) + 2x2 KPIs (4 cols on lg, 4x1 on sm/md) */}
          <div className="grid grid-cols-1 gap-2 sm:gap-2.5 sm:grid-cols-2 lg:grid-cols-12">
            {/* Compact Lightweight Glass Concentric 3-Ring Gauge Card */}
            {(() => {
              const totalCreditPaise = moneyPaise(fund.credit_total);
              const ringPct = (raw: string | null) => {
                const p = moneyPaise(raw);
                if (p <= 0n) return 0;
                return Math.min(100, Math.max(4, percentOfTotal(p, totalCreditPaise)));
              };
              const committedPct = ringPct(fund.committed_vehicle_total);
              const availablePct = ringPct(fund.ledger_available_amount);
              const returnedPct = ringPct(fund.principal_return_total);
              const isAvailableNegative = moneyPaise(fund.ledger_available_amount) < 0n;
              const rings = [
                { r: 58, pct: committedPct, color: '#15803d', label: 'Committed', value: fmtMoney(fund.committed_vehicle_total), negative: false },
                { r: 45, pct: availablePct, color: isAvailableNegative ? '#e11d48' : '#ea580c', label: 'Available', value: fmtMoney(fund.ledger_available_amount), negative: isAvailableNegative },
                { r: 32, pct: returnedPct, color: '#f59e0b', label: 'Returned', value: fmtMoney(fund.principal_return_total), negative: false },
              ];
              return (
                <section className="virms-glass-card rounded-2xl p-3 sm:p-3.5 lg:col-span-4 flex flex-col justify-between ring-1 ring-black/5 dark:ring-white/10">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <h2 className="text-xs sm:text-sm font-extrabold tracking-tight text-gray-900 dark:text-white truncate">{t('inv.capitalUtilization')}</h2>
                      <p className="text-[10px] font-medium text-gray-500 dark:text-gray-400 truncate">
                        Against {fmtMoney(fund.credit_total)} total fund
                      </p>
                    </div>
                    <span className="virms-glass-pill shrink-0 rounded-full px-2 py-0.5 text-[10px] font-bold text-gray-700 dark:text-gray-200">
                      {aggregates.utilizationPct}%
                    </span>
                  </div>

                  {/* Compact Concentric 3-Ring Radial Gauge + Right Legend */}
                  <div className="my-2 flex items-center justify-between gap-3">
                    <div className="relative flex h-28 w-28 shrink-0 items-center justify-center">
                      <svg viewBox="0 0 144 144" className="h-full w-full -rotate-90" aria-hidden="true">
                        {rings.map((ring) => {
                          const circ = 2 * Math.PI * ring.r;
                          const offset = circ - (circ * ring.pct) / 100;
                          return (
                            <g key={ring.label}>
                              <circle
                                cx="72"
                                cy="72"
                                r={ring.r}
                                fill="none"
                                stroke="currentColor"
                                strokeWidth="8"
                                className="text-gray-200/80 dark:text-white/10"
                              />
                              <circle
                                cx="72"
                                cy="72"
                                r={ring.r}
                                fill="none"
                                stroke={ring.color}
                                strokeWidth="8"
                                strokeLinecap="round"
                                strokeDasharray={circ}
                                strokeDashoffset={offset}
                                className="transition-all duration-700 ease-out"
                              />
                            </g>
                          );
                        })}
                      </svg>
                      <div className="absolute inset-0 flex flex-col items-center justify-center text-center">
                        <span className="text-sm font-extrabold tabular-nums text-gray-900 dark:text-white">
                          {aggregates.utilizationPct}%
                        </span>
                        <span className="text-[8px] font-semibold uppercase tracking-wider text-gray-500 dark:text-gray-400">
                          utilized
                        </span>
                      </div>
                    </div>

                    <div className="flex flex-1 flex-col gap-1.5 min-w-0">
                      {rings.map((ring) => (
                        <div key={ring.label} className="flex items-center justify-between gap-1.5 text-[11px]">
                          <span className="flex items-center gap-1.5 truncate text-gray-600 dark:text-gray-300">
                            <span className="h-2 w-2 shrink-0 rounded-full" style={{ backgroundColor: ring.color }} />
                            <span className="truncate">{ring.label}</span>
                          </span>
                          <strong className={`shrink-0 tabular-nums font-bold ${ring.negative ? 'text-rose-600 dark:text-rose-400' : 'text-gray-900 dark:text-white'}`}>{ring.value}</strong>
                        </div>
                      ))}
                    </div>
                  </div>

                  <div className="rounded-xl border border-gray-200/70 bg-white/50 dark:border-white/10 dark:bg-white/[0.04] px-2.5 py-1.5 text-[11px] backdrop-blur-md flex items-center justify-between gap-2">
                    <span className="text-gray-600 dark:text-zinc-300 truncate">{t('inv.monthlyInterim')}</span>
                    <div className="flex items-center gap-2 shrink-0">
                      {profile.interim.due_total && moneyPaise(profile.interim.due_total) > 0n && (
                        <span className="text-[10px] font-bold text-emerald-700 dark:text-lime-400">Due {fmtMoney(profile.interim.due_total)}</span>
                      )}
                      <strong className="tabular-nums text-gray-900 dark:text-white">{fmtMoney(profile.interim.monthly_amount)}</strong>
                    </div>
                  </div>
                </section>
              );
            })()}

            {/* C1: Hero Ledger Card */}
            <section className="virms-glass-card relative overflow-hidden rounded-2xl p-3 sm:p-3.5 lg:col-span-4 flex flex-col justify-between">
              <div className="pointer-events-none absolute -right-8 -top-8 h-32 w-32 rounded-full bg-blue-500/10 blur-2xl" aria-hidden="true" />
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className="flex h-7 w-7 items-center justify-center rounded-xl bg-blue-500/12 text-blue-600 ring-1 ring-blue-500/20 dark:bg-blue-500/20 dark:text-blue-400">
                    <Wallet className="h-3.5 w-3.5" />
                  </span>
                  <span className="text-xs font-bold tracking-tight text-gray-800 dark:text-gray-100">{t('inv.ledgerAvailable')}</span>
                </div>
                <div className="flex items-center gap-1.5">
                  <span className="virms-glass-pill rounded-full px-2.5 py-0.5 text-[10px] font-bold text-gray-700 dark:text-gray-200">
                    INR ₹
                  </span>
                  <span className="rounded-full bg-blue-500/10 px-2.5 py-0.5 text-[10px] font-bold text-blue-700 ring-1 ring-blue-500/20 dark:bg-blue-500/20 dark:text-blue-300">
                    {fund.status.replaceAll('_', ' ')}
                  </span>
                </div>
              </div>

              <div className="my-2.5 sm:my-3.5">
                <p className={`text-3xl sm:text-4xl font-extrabold tracking-tight tabular-nums ${moneyPaise(fund.ledger_available_amount) < 0n ? 'text-rose-600 dark:text-rose-400' : 'text-gray-950 dark:text-white'}`}>
                  {fmtMoney(fund.ledger_available_amount)}
                </p>
              </div>

              <p className="text-xs text-gray-600 dark:text-gray-300 mb-3">
                {t('inv.fundCredited')}: <strong className="tabular-nums text-gray-950 dark:text-white">{fmtMoney(fund.credit_total)}</strong>
              </p>
              {moneyPaise(fund.company_running_capital_on_vehicles ?? profile.summary?.company_running_capital_on_vehicles) > 0n && (
                <p className="text-[11px] font-semibold text-amber-800 dark:text-amber-300 mb-2">
                  Company Pool (Running Capital) Used: <strong className="tabular-nums">{fmtMoney(fund.company_running_capital_on_vehicles ?? profile.summary?.company_running_capital_on_vehicles)}</strong>
                </p>
              )}
              {(() => {
                const availPaise = moneyPaise(fund.ledger_available_amount);
                const overdraftVal = fund.company_capital_overdraft ?? (availPaise < 0n ? paiseToMoneyString(-availPaise) : '0.00');
                if (moneyPaise(overdraftVal) <= 0n) return null;
                return (
                  <p className="mb-2 rounded-xl border border-rose-300/60 bg-rose-50/80 px-2.5 py-1.5 text-[11px] font-semibold text-rose-800 dark:border-rose-700/50 dark:bg-rose-950/35 dark:text-rose-200">
                    Company Capital Overdraft: <strong className="tabular-nums">{fmtMoney(overdraftVal)}</strong> — Refilled first from vehicle sales before Profit payout.
                  </p>
                );
              })()}

              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => goTo('Stock / Investor')}
                  className="min-h-[34px] rounded-full bg-blue-600 hover:bg-blue-700 px-3.5 py-1.5 text-[11px] font-bold text-white shadow-sm transition active:scale-95 cursor-pointer"
                >
                  {t('inv.activeVehicles')} ({profile.vehicles.length})
                </button>
                <button
                  type="button"
                  onClick={() => goTo('Investor Profit & Interim')}
                  className="min-h-[34px] rounded-full bg-[#18181b] hover:bg-black px-3.5 py-1.5 text-[11px] font-bold text-white shadow-sm transition active:scale-95 dark:bg-white dark:text-black cursor-pointer"
                >
                  {t('inv.profitTitle')}
                </button>
                <button
                  type="button"
                  onClick={() => goTo('Investor Fund')}
                  className="virms-glass-pill min-h-[34px] rounded-full hover:bg-white px-3.5 py-1.5 text-[11px] font-bold text-gray-800 transition active:scale-95 dark:text-gray-100 cursor-pointer"
                >
                  {t('inv.fundTitle')}
                </button>
              </div>
            </section>

            {/* Uniform Color-Coded 2x2 KPI Grid (4 cols on lg, full-width 4x1 on sm/md, 2x2 on mobile) */}
            <div className="grid min-w-0 grid-cols-2 gap-2 sm:col-span-2 sm:grid-cols-4 lg:col-span-4 lg:grid-cols-2">
              <Metric
                label={t('inv.dealProfitPaid')}
                value={fmtMoney(aggregates.dealProfitPaidText)}
                tone="emerald"
                icon={<TrendingUp className="h-3.5 w-3.5" />}
                subtext={`${profile.profit_periods.length} Periods`}
                onClick={() => goTo('Investor Profit & Interim')}
              />
              <Metric
                label={t('inv.committedVehicles')}
                value={fmtMoney(fund.committed_vehicle_total)}
                tone="rose"
                icon={<CarFront className="h-3.5 w-3.5" />}
                subtext={`${committedPct}% Active`}
              />
              <Metric
                label={t('inv.activeVehicles')}
                value={String(profile.vehicles.length)}
                tone="blue"
                icon={<CarFront className="h-3.5 w-3.5" />}
                subtext={`${soldCount} Sold · ${advancedCount > 0 ? `${advancedCount} Adv · ` : ''}${inStockCount} Stock`}
                onClick={() => goTo('Stock / Investor')}
              />
              <Metric
                label={t('inv.principalReturned')}
                value={fmtMoney(fund.principal_return_total)}
                tone="amber"
                icon={<Wallet className="h-3.5 w-3.5" />}
                subtext={`${returnedPct}% Returned`}
                onClick={() => goTo('Investor Fund')}
              />
            </div>
          </div>

          {/* Row 2: 1-Year (12-Month) Vehicles Sold & Net Profit Chart (7 cols) + Right Column (5 cols) */}
          <div className="grid grid-cols-1 gap-2 sm:gap-2.5 sm:grid-cols-2 lg:grid-cols-12 items-start">
            {/* C5: 1-Year Vehicles Sold & Net Profit Bar Chart */}
            <section className="virms-glass-card rounded-2xl p-3.5 sm:p-4 lg:col-span-7 flex flex-col justify-between">
              <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
                <div>
                  <h2 className="text-xs font-extrabold tracking-tight text-gray-900 dark:text-white">1-Year Vehicles Sold &amp; Net Profit</h2>
                  <p className="text-[10px] font-medium text-gray-500 dark:text-gray-400">
                    1Y Sold: <strong className="tabular-nums text-gray-900 dark:text-white">{aggregates.monthlyBars.reduce((acc, b) => acc + b.soldCount, 0)} Vehicles</strong> · Net Profit: <strong className="tabular-nums text-emerald-700 dark:text-emerald-400">{fmtMoney(paiseToMoneyString(aggregates.monthlyBars.reduce((acc, b) => acc + b.totalPaise, 0n)))}</strong>
                  </p>
                </div>
                <span className="virms-glass-pill rounded-full px-2.5 py-0.5 text-[10px] font-bold text-gray-600 dark:text-gray-300">
                  1Y
                </span>
              </div>
              <div className="flex h-40 lg:h-44 items-end justify-between gap-1 sm:gap-1.5 pt-2 overflow-x-auto">
                {(() => {
                  const maxSold = Math.max(1, ...aggregates.monthlyBars.map((b) => b.soldCount));
                  return aggregates.monthlyBars.map((bar) => {
                    const hasValue = bar.soldCount > 0;
                    const pct = hasValue ? Math.max(22, Math.round((bar.soldCount / maxSold) * 100)) : 14;
                    return (
                      <div key={bar.key} className="flex min-w-[36px] flex-1 flex-col items-center gap-1 h-full justify-end">
                        <span className="text-[9px] font-bold tabular-nums text-gray-500 dark:text-gray-400">
                          {bar.soldCount}
                        </span>
                        <div className="w-full max-w-[34px] flex-1 flex items-end rounded-xl bg-black/[0.03] p-0.5 dark:bg-white/[0.04]">
                          <div
                            title={`${bar.label}: ${bar.soldCount} vehicle(s) sold · Net Profit ${fmtMoney(bar.netProfitStr)}`}
                            className={`w-full rounded-lg transition-all ${
                              hasValue
                                ? 'bg-gradient-to-t from-emerald-500 via-lime-400 to-lime-300 shadow-sm ring-1 ring-lime-400/40'
                                : 'bg-gradient-to-t from-lime-500/45 to-emerald-400/35 ring-1 ring-lime-500/25 dark:from-lime-500/35 dark:to-emerald-400/25'
                            }`}
                            style={{ height: `${pct}%` }}
                          />
                        </div>
                        <span className="text-[9px] font-bold text-gray-600 dark:text-gray-300">{bar.label}</span>
                        <span
                          title={amountsHidden ? undefined : fmtMoney(bar.netProfitStr)}
                          className={`whitespace-nowrap text-[8px] font-bold tabular-nums ${moneyPaise(bar.netProfitStr) !== 0n ? signedMoneyClass(bar.netProfitStr) : 'text-gray-400 dark:text-gray-500'}`}
                        >
                          {amountsHidden ? '••' : (moneyPaise(bar.netProfitStr) !== 0n ? formatCompact(Number(bar.netProfitStr)) : '₹0')}
                        </span>
                      </div>
                    );
                  });
                })()}
              </div>
            </section>

            {/* C6 Banner (Profit Calendar & Interim) + Recent Activity Preview — both fully clickable */}
            <div className="flex flex-col gap-2 lg:col-span-5">
              <button
                type="button"
                onClick={() => goTo('Investor Profit & Interim')}
                aria-label={t('inv.profitTitle')}
                className="virms-glass-card w-full rounded-2xl p-3.5 flex items-center justify-between gap-3 text-left transition duration-200 hover:-translate-y-0.5 hover:shadow-md active:scale-[0.99] cursor-pointer"
              >
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <span className="rounded-full bg-blue-600 px-2.5 py-0.5 text-[10px] font-bold text-white shadow-xs">
                      {profile.profit_calendar.duration_months ? `${profile.profit_calendar.duration_months}M Calendar` : 'Calendar'}
                    </span>
                    <span className="truncate text-[10px] font-semibold text-gray-500 dark:text-gray-400">
                      {profile.unassigned_result_count > 0
                        ? `${profile.unassigned_result_count} awaiting review`
                        : profile.profit_period_status.replaceAll('_', ' ').toLowerCase()}
                    </span>
                  </div>
                  <p className="mt-1.5 text-sm font-extrabold tracking-tight text-gray-950 dark:text-white">{t('inv.profitCalendar')}</p>
                </div>
                <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-[#18181b] text-white dark:bg-white dark:text-black">
                  <ArrowUpRight className="h-3.5 w-3.5" />
                </span>
              </button>

              <button
                type="button"
                onClick={() => setRecentModalOpen(true)}
                aria-label={t('inv.recentActivity')}
                className="virms-glass-card w-full rounded-2xl p-3.5 space-y-2 text-left transition duration-200 hover:-translate-y-0.5 hover:shadow-md active:scale-[0.99] cursor-pointer"
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 min-w-0">
                    <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-xl bg-blue-500/12 text-blue-600 ring-1 ring-blue-500/20 dark:bg-blue-500/20 dark:text-blue-400">
                      <Clock3 className="h-3.5 w-3.5" />
                    </span>
                    <div className="min-w-0">
                      <h2 className="truncate text-xs font-extrabold tracking-tight text-gray-950 dark:text-white">{t('inv.recentActivity')}</h2>
                      <p className="truncate text-[10px] text-gray-500 dark:text-gray-400">
                        {fundHistoryQuery.data?.pages[0]?.count ?? 0} Fund · {interimHistoryQuery.data?.pages[0]?.count ?? 0} Interim
                      </p>
                    </div>
                  </div>
                  <span className="inline-flex shrink-0 items-center gap-1 rounded-full bg-[#18181b] px-3 py-1 text-[10px] font-bold text-white shadow-sm dark:bg-white dark:text-black">
                    <span>{t('dash.viewRecent40')}</span>
                    <ArrowUpRight className="h-3 w-3" />
                  </span>
                </div>
                {fundHistory.slice(0, 4).length > 0 && (
                  <div className="space-y-1.5 pt-1.5 border-t border-black/5 dark:border-white/10">
                    {fundHistory.slice(0, 4).map((entry) => (
                      <div key={`${entry.activity_type}:${entry.id}`} className="flex items-center justify-between gap-2 text-[11px]">
                        <div className="min-w-0">
                          <span className="block truncate font-medium text-gray-700 dark:text-gray-200">
                            {fundActivityTitle(entry)}
                          </span>
                          <span className="block truncate text-[9px] text-gray-400 dark:text-gray-500">{formatDate(entry.effective_at)}</span>
                        </div>
                        <strong className="shrink-0 tabular-nums font-bold text-gray-950 dark:text-white">{fmtMoney(entry.amount)}</strong>
                      </div>
                    ))}
                  </div>
                )}
              </button>
            </div>
          </div>

          {/* Portrait-Only Tablet / Foldable / iPad Executive Bento Row (hidden on desktop & normal mobile) */}
          <div className="virms-portrait-tablet-only space-y-2.5 pt-0.5">
            {profile.vehicles.length > 0 && (
              <section className="virms-glass-card rounded-2xl p-3.5 space-y-2.5">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="flex h-7 w-7 items-center justify-center rounded-xl bg-blue-500/12 text-blue-600 dark:bg-blue-500/20 dark:text-blue-400">
                      <CarFront className="h-3.5 w-3.5" />
                    </span>
                    <h2 className="text-xs font-extrabold tracking-tight text-gray-950 dark:text-white">
                      {t('inv.activeVehicles')} ({profile.vehicles.length})
                    </h2>
                  </div>
                  <button
                    type="button"
                    onClick={() => goTo('Stock / Investor')}
                    className="virms-glass-pill inline-flex items-center gap-1 rounded-full px-3 py-1 text-[10px] font-bold text-gray-800 dark:text-gray-100 cursor-pointer"
                  >
                    <span>View all</span>
                    <ArrowUpRight className="h-3 w-3" />
                  </button>
                </div>
                <div className="grid grid-cols-2 items-stretch gap-2.5 sm:grid-cols-4">
                  {profile.vehicles.slice(0, 4).map((vehicle) => (
                    <VehicleGalleryTile
                      key={vehicle.vehicle_id}
                      vehicle={vehicle}
                      soldLabel={t('inv.soldStatus')}
                      advancedLabel={t('inv.advancedStatus')}
                      notSoldLabel={t('inv.notSoldStatus')}
                      compact
                      fmtMoney={fmtMoney}
                      onClick={() => {
                        setVehicleModalTab('overview');
                        setSelectedVehicle(vehicle);
                      }}
                      onOpenPhoto={setPhotoVehicle}
                    />
                  ))}
                </div>
              </section>
            )}

            <div className="grid grid-cols-2 gap-2.5">
              <button
                type="button"
                onClick={() => goTo('Investor Profit & Interim')}
                className="virms-glass-card rounded-2xl p-3.5 text-left flex flex-col justify-between gap-2 transition hover:-translate-y-0.5 cursor-pointer"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[10px] font-bold uppercase tracking-wider text-gray-500 dark:text-gray-400">Latest Profit Period</span>
                  <span className="rounded-full bg-emerald-500/12 px-2 py-0.5 text-[9px] font-bold text-emerald-700 dark:bg-emerald-500/20 dark:text-emerald-300">
                    {profile.profit_periods.length} Periods
                  </span>
                </div>
                {profile.profit_periods[0] ? (
                  <div className="flex items-baseline justify-between gap-2">
                    <span className="text-sm font-extrabold tabular-nums text-emerald-700 dark:text-emerald-300">
                      {fmtMoney(profile.profit_periods[0].gross_investor_profit)}
                    </span>
                    <span className="truncate text-[10px] text-gray-500 dark:text-gray-400">
                      {formatDate(profile.profit_periods[0].period_start)} – {formatDate(profile.profit_periods[0].period_end)}
                    </span>
                  </div>
                ) : (
                  <span className="text-xs font-semibold text-gray-500 dark:text-gray-400">No active period yet</span>
                )}
              </button>

              <button
                type="button"
                onClick={() => goTo('Investor Profit & Interim')}
                className="virms-glass-card rounded-2xl p-3.5 text-left flex flex-col justify-between gap-2 transition hover:-translate-y-0.5 cursor-pointer"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[10px] font-bold uppercase tracking-wider text-gray-500 dark:text-gray-400">{t('inv.monthlyInterim')}</span>
                  <span className="rounded-full bg-amber-500/12 px-2 py-0.5 text-[9px] font-bold text-amber-700 dark:bg-amber-500/20 dark:text-amber-300">
                    {profile.interim.payout_status.replaceAll('_', ' ')}
                  </span>
                </div>
                <div className="flex items-baseline justify-between gap-2">
                  <span className="text-sm font-extrabold tabular-nums text-gray-950 dark:text-white">
                    {fmtMoney(profile.interim.monthly_amount)}
                  </span>
                  <span className="truncate text-[10px] text-gray-500 dark:text-gray-400">
                    {profile.interim.due_total && moneyPaise(profile.interim.due_total) > 0n
                      ? `Due ${fmtMoney(profile.interim.due_total)}`
                      : profile.interim.status.replaceAll('_', ' ').toLowerCase()}
                  </span>
                </div>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MY STOCK VEHICLES — CRISP FROSTED IMAGE GALLERY + FILTER/SEARCH UX */}
      {showVehicles && (() => {
        const query = vehicleSearch.trim().toLowerCase();
        const filteredVehicles = profile.vehicles.filter((vehicle) => {
          const st = resolveVehicleDisplayStatus(vehicle);
          if (vehicleFilter === 'SOLD' && st !== 'SOLD') return false;
          if (vehicleFilter === 'ADVANCED' && st !== 'ADVANCED') return false;
          if (vehicleFilter === 'NOT_SOLD' && st !== 'IN_STOCK') return false;
          if (query && !vehicle.registration.toLowerCase().includes(query) && !vehicle.model.toLowerCase().includes(query)) return false;
          return true;
        });
        const filterChips: Array<{ key: 'ALL' | 'NOT_SOLD' | 'ADVANCED' | 'SOLD'; label: string; count: number }> = [
          { key: 'ALL', label: t('inv.allVehiclesFilter'), count: profile.vehicles.length },
          { key: 'NOT_SOLD', label: t('inv.notSoldStatus'), count: inStockCount },
          { key: 'ADVANCED', label: t('inv.advancedStatus'), count: advancedCount },
          { key: 'SOLD', label: t('inv.soldStatus'), count: soldCount },
        ];
        return (
          <section key="vehicles" className={`${pageAnimClass} space-y-3`}>
            <div className="virms-glass-card flex flex-col gap-2.5 rounded-2xl p-3 sm:px-4 sm:py-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-xs font-medium text-gray-600 dark:text-gray-300">{t('inv.galleryHint')}</p>
                <span className="virms-glass-pill rounded-full px-3 py-0.5 text-[11px] font-bold text-gray-800 dark:text-gray-100">
                  {filteredVehicles.length} / {profile.vehicles.length} {t('inv.activeVehicles')}
                </span>
              </div>
              {profile.vehicles.length > 0 && (
                <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                  <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Filter vehicles by sale status">
                    {filterChips.map((chip) => {
                      const active = vehicleFilter === chip.key;
                      return (
                        <button
                          key={chip.key}
                          type="button"
                          onClick={() => setVehicleFilter(chip.key)}
                          aria-pressed={active}
                          className={`inline-flex h-8 items-center gap-1.5 rounded-full px-3 text-[11px] font-bold transition cursor-pointer ${
                            active
                              ? 'bg-[#18181b] text-white shadow-xs dark:bg-white dark:text-black'
                              : 'virms-glass-pill text-gray-700 hover:bg-white dark:text-gray-200'
                          }`}
                        >
                          <span>{chip.label}</span>
                          <span className={`tabular-nums text-[10px] ${active ? 'opacity-80' : 'text-gray-500 dark:text-gray-400'}`}>
                            {chip.count}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                  <div className="relative w-full sm:w-56">
                    <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-gray-400" />
                    <input
                      type="search"
                      value={vehicleSearch}
                      onChange={(e) => setVehicleSearch(e.target.value)}
                      placeholder={t('inv.searchVehiclePlaceholder')}
                      aria-label={t('inv.searchVehiclePlaceholder')}
                      className="h-8 w-full rounded-full border border-black/10 bg-white/80 pl-8 pr-3 text-xs font-medium text-gray-900 placeholder:text-gray-400 focus:border-blue-500 focus:outline-none dark:border-white/15 dark:bg-zinc-900/80 dark:text-white"
                    />
                  </div>
                </div>
              )}
            </div>

            {profile.vehicles.length === 0 ? (
              <div className="virms-glass-card rounded-2xl p-8 text-center text-xs text-gray-500 dark:text-gray-400">
                No Investor-funded Vehicles are linked to your profile.
              </div>
            ) : filteredVehicles.length === 0 ? (
              <div className="virms-glass-card flex flex-col items-center justify-center gap-2.5 rounded-2xl p-8 text-center">
                <p className="text-xs font-medium text-gray-500 dark:text-gray-400">{t('inv.noMatchingVehicles')}</p>
                <button
                  type="button"
                  onClick={() => {
                    setVehicleFilter('ALL');
                    setVehicleSearch('');
                  }}
                  className="virms-glass-pill inline-flex h-8 items-center rounded-full px-3.5 text-[11px] font-bold text-gray-800 dark:text-gray-100 cursor-pointer"
                >
                  {t('inv.showAllVehicles')}
                </button>
              </div>
            ) : (
              <div className="grid grid-cols-1 items-stretch gap-2.5 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4">
                {filteredVehicles.map((vehicle) => (
                  <VehicleGalleryTile
                    key={vehicle.vehicle_id}
                    vehicle={vehicle}
                    soldLabel={t('inv.soldStatus')}
                    advancedLabel={t('inv.advancedStatus')}
                    notSoldLabel={t('inv.notSoldStatus')}
                    fmtMoney={fmtMoney}
                    t={t}
                    onClick={() => {
                      setVehicleModalTab('overview');
                      setSelectedVehicle(vehicle);
                    }}
                    onOpenPhoto={setPhotoVehicle}
                  />
                ))}
              </div>
            )}
          </section>
        );
      })()}

      {/* INVESTOR FUND PAGE */}
      {routeKey === 'Investor Fund' && (
        <div key="fund" className={`${pageAnimClass} space-y-3 sm:space-y-4`}>
          <section className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-5" aria-label="Fund summary">
            <Metric label="Fund credited" value={fmtMoney(fund.credit_total)} tone="blue" icon={<ArrowDownLeft className="h-3.5 w-3.5" />} />
            <Metric label="Principal returned" value={fmtMoney(fund.principal_return_total)} tone="amber" icon={<Wallet className="h-3.5 w-3.5" />} />
            <Metric label="Committed to vehicles" value={fmtMoney(fund.committed_vehicle_total)} tone="rose" icon={<CarFront className="h-3.5 w-3.5" />} />
            <Metric label="Usage adjustments" value={fmtMoney(fund.use_adjustment_total)} tone="indigo" icon={<PieChart className="h-3.5 w-3.5" />} />
            <Metric label="Ledger available" value={fmtMoney(fund.ledger_available_amount)} tone={moneyPaise(fund.ledger_available_amount) < 0n ? 'rose' : 'emerald'} highlighted icon={<TrendingUp className="h-3.5 w-3.5" />} className="col-span-2 sm:col-span-1" />
          </section>

          {(() => {
            const availPaise = moneyPaise(fund.ledger_available_amount);
            const overdraftVal = fund.company_capital_overdraft ?? (availPaise < 0n ? paiseToMoneyString(-availPaise) : '0.00');
            if (moneyPaise(overdraftVal) <= 0n) return null;
            return (
              <section
                aria-label="Company Capital Overdraft Notice"
                className="virms-glass-card flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-rose-400/45 bg-rose-50/80 px-4 py-2.5 dark:border-rose-700/50 dark:bg-rose-950/35"
              >
                <div className="flex items-center gap-2 min-w-0">
                  <span className="rounded-full bg-rose-500/15 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide text-rose-800 dark:text-rose-300">
                    Overdraft
                  </span>
                  <span className="text-xs font-bold text-gray-900 dark:text-white">
                    Company Capital Overdraft
                  </span>
                  <span className="text-[11px] text-rose-800 dark:text-rose-200">
                    — Refilled first from vehicle recoveries before Profit payout
                  </span>
                </div>
                <span className="text-sm font-extrabold tabular-nums text-rose-700 dark:text-rose-300">
                  {fmtMoney(overdraftVal)}
                </span>
              </section>
            );
          })()}

          {moneyPaise(fund.company_running_capital_on_vehicles ?? profile.summary?.company_running_capital_on_vehicles) > 0n && (
            <section
              aria-label="Company Pool Running Capital Summary"
              className="virms-glass-card flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-amber-400/40 bg-amber-50/75 px-4 py-2.5 dark:border-amber-700/40 dark:bg-amber-950/30"
            >
              <div className="flex items-center gap-2 min-w-0">
                <span className="rounded-full bg-amber-500/15 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide text-amber-800 dark:text-amber-300">
                  Separate Pool
                </span>
                <span className="text-xs font-bold text-gray-900 dark:text-white">
                  Company Pool (Running Capital) Used
                </span>
                <span className="text-[11px] text-gray-500 dark:text-gray-400 hidden sm:inline">
                  — Company-funded expenses on your vehicles (not deducted from your Investor Fund)
                </span>
              </div>
              <span className="text-sm font-extrabold tabular-nums text-amber-900 dark:text-amber-200">
                {fmtMoney(fund.company_running_capital_on_vehicles ?? profile.summary?.company_running_capital_on_vehicles)}
              </span>
            </section>
          )}

          {fund.status === 'MANUAL_REVIEW_REQUIRED' && (
            <section className="virms-glass-card rounded-2xl border-amber-300/70 bg-amber-50/80 px-4 py-3 text-xs text-amber-950 dark:border-amber-700/50 dark:bg-amber-950/35 dark:text-amber-100">
              <div className="flex items-center gap-2.5">
                <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-xl bg-amber-500/15 text-amber-700 dark:text-amber-300">
                  <AlertTriangle className="h-4 w-4" />
                </span>
                <div>
                  <strong className="font-extrabold">Manual review required.</strong>
                  <p className="mt-0.5 text-[11px] opacity-85">Fund figures are held for Company Accountant verification.</p>
                </div>
              </div>
            </section>
          )}

          {profile.expense_breakdown && profile.expense_breakdown.length > 0 && (
            <section aria-label="Granular Fund Deployment Breakdown" className="virms-glass-card rounded-2xl p-4 sm:p-5 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <SectionTitle icon={<PieChart className="h-4 w-4 text-blue-600 dark:text-blue-400" />} title="Granular Fund Deployment &amp; Expense Breakdown" count={profile.expense_breakdown.length} />
                <span className="text-[10px] font-semibold text-gray-500 dark:text-gray-400">
                  Categorized acquisition &amp; running expenses
                </span>
              </div>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {profile.expense_breakdown.map((item) => {
                  const committedPaise = clampNonNegBigInt(moneyPaise(fund.committed_vehicle_total));
                  const itemPaise = clampNonNegBigInt(moneyPaise(item.amount));
                  const sharePct = committedPaise > 0n ? percentOfTotal(itemPaise, committedPaise) : 0;
                  return (
                    <div key={`${item.source_kind}:${item.category}`} className="virms-glass-subcard rounded-xl p-3 space-y-1.5">
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <p className="truncate text-xs font-extrabold text-gray-950 dark:text-white">{item.category}</p>
                          <p className="text-[10px] text-gray-500 dark:text-gray-400">
                            {item.source_kind === 'PURCHASE' ? 'Acquisition' : 'Vehicle Expense'} · {item.entry_count} {item.entry_count === 1 ? 'entry' : 'entries'}
                          </p>
                        </div>
                        <strong className="shrink-0 text-xs font-extrabold tabular-nums text-gray-950 dark:text-white">
                          {fmtMoney(item.amount)}
                        </strong>
                      </div>
                      <div className="h-1.5 w-full overflow-hidden rounded-full bg-black/[0.06] dark:bg-white/10">
                        <div className="h-full rounded-full bg-blue-600 dark:bg-blue-400" style={{ width: `${Math.max(4, sharePct)}%` }} />
                      </div>
                    </div>
                  );
                })}
              </div>
            </section>
          )}

          {/* Vehicles & Expenses List — Standalone Glass Cards (no outer card wrapper) */}
          {profile.vehicles.length > 0 && (
            <section className="space-y-2.5">
              <div className="px-1">
                <SectionTitle icon={<CarFront className="h-4 w-4 text-rose-600 dark:text-rose-400" />} title="Vehicles & Expenses" count={profile.vehicles.length} />
              </div>

              <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
                {profile.vehicles.map((vehicle) => {
                  const vehicleEntries = vehicle.fund_entries ?? fundHistory.filter((e) => e.vehicle_registration === vehicle.registration);
                  const entryCount = vehicle.fund_entry_count ?? vehicleEntries.length;
                  const rawTotalPaise =
                    vehicle.net_committed_amount != null
                      ? moneyPaise(vehicle.net_committed_amount)
                      : vehicle.investor_fund_used != null
                        ? moneyPaise(vehicle.investor_fund_used)
                        : vehicleEntries.reduce((acc, e) => acc + moneyPaise(e.amount), 0n);
                  const totalPaise = rawTotalPaise < 0n ? -rawTotalPaise : rawTotalPaise;
                  const hasTotal = entryCount > 0 || totalPaise > 0n;
                  return (
                    <button
                      key={vehicle.vehicle_id}
                      type="button"
                      onClick={() => { setVehicleModalTab('expenses'); setSelectedVehicle(vehicle); }}
                      className="virms-glass-card group flex items-center gap-3 rounded-xl p-3 text-left transition duration-200 hover:-translate-y-0.5 hover:shadow-lg active:scale-[0.99] cursor-pointer"
                    >
                      <div className="h-12 w-14 shrink-0 overflow-hidden rounded-xl bg-zinc-100 dark:bg-zinc-800/80 ring-1 ring-black/6 dark:ring-white/10 flex items-center justify-center">
                        {vehicle.image_url ? (
                          <img src={vehicle.image_url} alt={vehicle.registration} loading="lazy" decoding="async" className="h-full w-full object-cover" />
                        ) : (
                          <CarFront className="h-5 w-5 text-[var(--theme-primary)]" />
                        )}
                      </div>
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-xs font-extrabold text-gray-950 dark:text-white">{vehicle.registration}</p>
                        <p className="truncate text-[10px] font-medium text-gray-500 dark:text-gray-400">{vehicle.model} · {vehicle.branch_name}</p>
                        {moneyPaise(vehicle.company_running_capital_used) > 0n && (
                          <span className="mt-1 inline-flex items-center gap-1 rounded-full bg-amber-500/15 px-2 py-0.5 text-[9px] font-bold text-amber-800 dark:text-amber-300">
                            Company Pool (Running Capital) Used: {fmtMoney(vehicle.company_running_capital_used)}
                          </span>
                        )}
                      </div>
                      <div className="shrink-0 text-right">
                        <span className="inline-block rounded-full bg-rose-500/12 px-2 py-0.5 text-[9px] font-bold text-rose-700 dark:bg-rose-500/20 dark:text-rose-300">
                          {entryCount} txns
                        </span>
                        <p className="mt-1 text-xs font-extrabold tabular-nums text-gray-950 dark:text-white">
                          {hasTotal ? fmtMoney(paiseToMoneyString(totalPaise)) : fmtMoney('0.00')}
                        </p>
                      </div>
                    </button>
                  );
                })}
              </div>
            </section>
          )}

          <section className="virms-glass-card rounded-2xl p-3.5 sm:p-5">
            {/* Mobile: Tap-to-expand shrunk header; Desktop: Standard header */}
            <button
              type="button"
              onClick={() => setFundHistoryExpanded((prev) => !prev)}
              aria-expanded={fundHistoryExpanded}
              className="flex w-full items-center justify-between gap-2 text-left md:hidden cursor-pointer"
            >
              <div className="flex items-center gap-2 min-w-0">
                <ArrowDownLeft className="h-4 w-4 shrink-0 text-blue-600 dark:text-blue-400" />
                <span className="truncate text-sm font-extrabold text-gray-950 dark:text-white">Fund activity history</span>
                <span className="rounded-full bg-gray-100 px-2 py-0.5 text-[10px] font-bold text-gray-600 dark:bg-zinc-800 dark:text-gray-300">
                  {fundHistoryQuery.data?.pages[0]?.count ?? 0}
                </span>
              </div>
              <ChevronDown
                className={`h-4 w-4 shrink-0 text-gray-500 transition-transform duration-200 ${
                  fundHistoryExpanded ? 'rotate-180' : ''
                }`}
              />
            </button>
            <div className="hidden md:block">
              <SectionTitle icon={<ArrowDownLeft className="h-4 w-4 text-blue-600 dark:text-blue-400" />} title="Fund activity history" count={fundHistoryQuery.data?.pages[0]?.count ?? 0} />
            </div>

            <div className={fundHistoryExpanded ? 'block' : 'hidden md:block'}>
              {fundHistoryQuery.isLoading ? <p className="py-4 text-xs text-gray-500" role="status">Loading your Fund history…</p> : null}
            {fundHistoryQuery.isError && (
              <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-red-200 bg-red-50/90 px-3.5 py-2.5 text-xs text-red-800 dark:border-red-900 dark:bg-red-950/30 dark:text-red-200" role="alert">
                <span>Fund history could not be loaded. Retry after checking your connection.</span>
                <button type="button" onClick={() => void fundHistoryQuery.refetch()} className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-lg border border-red-300 px-3 font-bold dark:border-red-800 cursor-pointer"><RefreshCw className="h-3.5 w-3.5" />Retry</button>
              </div>
            )}
            {!fundHistoryQuery.isLoading && !fundHistoryQuery.isError && fundHistory.length === 0 && <Empty>No Fund credits, returns, or Vehicle commitments are recorded.</Empty>}
            {fundHistory.length > 0 && (
              <ul className="mt-3 space-y-2">
                {fundHistory.map((entry) => {
                  const isNegative = entry.amount.startsWith('-');
                  return (
                    <li
                      key={`${entry.activity_type}:${entry.id}`}
                      className="virms-glass-subcard flex flex-col gap-1.5 rounded-2xl px-3.5 py-2.5 sm:flex-row sm:items-center sm:justify-between"
                    >
                      <div className="min-w-0">
                        <p className="text-xs font-bold text-gray-950 dark:text-white truncate">
                          {fundActivityTitle(entry)}
                        </p>
                        <p className="mt-0.5 text-[10px] text-gray-500 dark:text-gray-400">
                          {formatDate(entry.effective_at)} · Branch: {entry.branch_name}
                        </p>
                      </div>
                      <strong
                        className={`inline-flex w-fit shrink-0 items-center rounded-full px-2.5 py-0.5 text-xs font-extrabold tabular-nums ${
                          isNegative
                            ? 'bg-rose-500/10 text-rose-700 dark:bg-rose-500/15 dark:text-rose-300'
                            : 'bg-emerald-500/10 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300'
                        }`}
                      >
                        {fmtMoney(entry.amount)}
                      </strong>
                    </li>
                  );
                })}
              </ul>
            )}
            {fundHistoryQuery.hasNextPage && (
              <button type="button" onClick={() => void fundHistoryQuery.fetchNextPage()} disabled={fundHistoryQuery.isFetchingNextPage} className="virms-glass-pill mt-3 inline-flex h-9 items-center gap-1.5 rounded-full px-4 text-xs font-bold text-gray-800 disabled:opacity-50 dark:text-gray-100 cursor-pointer">
                {fundHistoryQuery.isFetchingNextPage ? 'Loading…' : 'Load more'}
              </button>
            )}
            </div>
          </section>
        </div>
      )}

      {/* PROFIT & INTERIM PAGE — Compact KPIs + Returns Performance + Company Share + Scannable Period Cards */}
      {routeKey === 'Investor Profit & Interim' && (
        <div key="profit" className={`${pageAnimClass} space-y-3 sm:space-y-4`}>
          <section className="grid grid-cols-2 gap-2.5 sm:grid-cols-4" aria-label="Profit summary">
            <Metric label={t('inv.grossProfit')} value={fmtMoney(aggregates.grossProfitText)} tone="emerald" highlighted icon={<TrendingUp className="h-3.5 w-3.5" />} />
            <Metric label={t('inv.dealProfitPaid')} value={fmtMoney(aggregates.dealProfitPaidText)} tone="blue" icon={<Wallet className="h-3.5 w-3.5" />} />
            <Metric label={t('inv.interimPaid')} value={fmtMoney(aggregates.interimPaidText)} tone="indigo" icon={<ArrowDownLeft className="h-3.5 w-3.5" />} />
            <Metric label={t('inv.monthlyInterim')} value={fmtMoney(profile.interim.monthly_amount)} tone="amber" icon={<PieChart className="h-3.5 w-3.5" />} subtext={profile.interim.payout_status.replaceAll('_', ' ')} />
          </section>

          {profile.returns_performance && profile.returns_performance.length > 0 && (() => {
            const activeWindow =
              profile.returns_performance.find((r) => r.period === returnsPeriod) ??
              profile.returns_performance[0];
            return (
              <section aria-label="Returns Performance Analytics" className="virms-glass-card rounded-2xl p-4 sm:p-5 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h2 className="text-sm font-extrabold text-gray-950 dark:text-white">Returns Performance</h2>
                    <p className="text-[10px] font-medium text-gray-500 dark:text-gray-400">
                      Actual Return (%) &amp; Absolute Net Profit vs. Committed Capital across consolidation windows
                    </p>
                  </div>
                  <div role="group" aria-label="Consolidation period" className="virms-glass-pill inline-flex items-center rounded-full p-0.5 text-[10px] font-bold">
                    {profile.returns_performance.map((item) => {
                      const active = item.period === activeWindow.period;
                      return (
                        <button
                          key={item.period}
                          type="button"
                          aria-pressed={active}
                          onClick={() => setReturnsPeriod(item.period)}
                          className={`rounded-full px-2.5 py-0.5 transition cursor-pointer ${
                            active
                              ? 'bg-[#18181b] text-white dark:bg-white dark:text-black'
                              : 'text-gray-600 hover:text-gray-900 dark:text-gray-300 dark:hover:text-white'
                          }`}
                        >
                          {item.period}
                        </button>
                      );
                    })}
                  </div>
                </div>
                <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                  <div className="virms-glass-subcard rounded-xl p-3">
                    <p className="text-[9px] font-bold uppercase tracking-wider text-gray-500 dark:text-gray-400">Committed Capital ({activeWindow.period})</p>
                    <p className="mt-1 text-base font-extrabold tabular-nums text-gray-950 dark:text-white">{fmtMoney(activeWindow.committed_capital)}</p>
                    <p className="mt-0.5 text-[10px] text-gray-500">{activeWindow.sold_count} sold {activeWindow.sold_count === 1 ? 'vehicle' : 'vehicles'}</p>
                  </div>
                  <div className="virms-glass-subcard rounded-xl p-3">
                    <p className="text-[9px] font-bold uppercase tracking-wider text-gray-500 dark:text-gray-400">Absolute Net Profit</p>
                    <p className={`mt-1 text-base font-extrabold tabular-nums ${signedMoneyClass(activeWindow.absolute_net_profit)}`}>{fmtMoney(activeWindow.absolute_net_profit)}</p>
                    <p className="mt-0.5 text-[10px] text-gray-500">Confirmed investor net</p>
                  </div>
                  <div className="virms-glass-subcard rounded-xl p-3">
                    <p className="text-[9px] font-bold uppercase tracking-wider text-gray-500 dark:text-gray-400">Actual Return (%)</p>
                    <p className={`mt-1 text-base font-extrabold tabular-nums ${signedMoneyClass(activeWindow.actual_return_pct)}`}>
                      {amountsHidden ? '••%' : `${activeWindow.actual_return_pct}%`}
                    </p>
                    <p className="mt-0.5 text-[10px] text-gray-500">Net Profit / Sold Capital</p>
                  </div>
                  <div className="virms-glass-subcard rounded-xl p-3">
                    <p className="text-[9px] font-bold uppercase tracking-wider text-gray-500 dark:text-gray-400">Interim Paid (Ref)</p>
                    <p className="mt-1 text-base font-extrabold tabular-nums text-indigo-700 dark:text-indigo-300">{fmtMoney(activeWindow.interim_paid_total)}</p>
                    <p className="mt-0.5 text-[10px] text-gray-500">Excluded from profit figures</p>
                  </div>
                </div>
              </section>
            );
          })()}

          {profile.profit_summary && (
            <section aria-label="Company Share From Your Investments" className="virms-glass-card rounded-2xl p-4 sm:p-5 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="text-sm font-extrabold text-gray-950 dark:text-white">{t('inv.companyProfit')} (From Your Funded Vehicles)</h2>
                  <p className="text-[10px] font-medium text-gray-500 dark:text-gray-400">
                    Company share earned specifically from confirmed sales of vehicles funded by your capital
                  </p>
                </div>
                <strong className="rounded-full bg-slate-900/5 px-3 py-1 text-xs font-extrabold tabular-nums text-gray-950 dark:bg-white/10 dark:text-white">
                  {fmtMoney(aggregates.companyProfitText)}
                </strong>
              </div>
              {profile.profit_summary.company_profit_deals && profile.profit_summary.company_profit_deals.length > 0 ? (
                <div className="overflow-x-auto">
                  <table className="w-full border-collapse text-left text-xs">
                    <thead>
                      <tr className="border-b border-black/10 text-[10px] font-bold uppercase text-gray-500 dark:border-white/10 dark:text-gray-400">
                        <th className="py-2 pr-3">Vehicle</th>
                        <th className="py-2 pr-3">Sale Date</th>
                        <th className="py-2 pr-3 text-right">Net Profit</th>
                        <th className="py-2 pr-3 text-right">Your Share</th>
                        <th className="py-2 text-right">Company Share</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-black/5 dark:divide-white/5">
                      {profile.profit_summary.company_profit_deals.map((deal) => (
                        <tr key={deal.vehicle_id}>
                          <td className="py-2 pr-3 font-bold text-gray-950 dark:text-white">{deal.registration} · <span className="font-medium text-gray-600 dark:text-gray-300">{deal.model}</span></td>
                          <td className="py-2 pr-3 text-[11px] text-gray-500">{formatDate(deal.sold_at)}</td>
                          <td className="py-2 pr-3 text-right font-bold tabular-nums">{fmtMoney(deal.net_profit)}</td>
                          <td className="py-2 pr-3 text-right font-bold tabular-nums text-emerald-700 dark:text-emerald-400">{fmtMoney(deal.investor_share_amount)}</td>
                          <td className="py-2 text-right font-extrabold tabular-nums text-gray-900 dark:text-white">{fmtMoney(deal.company_share_amount)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="text-xs text-gray-500 dark:text-gray-400">
                  No confirmed profit deals from your funded vehicles yet. Company share breakdown will populate automatically as deals confirm.
                </p>
              )}
            </section>
          )}

          <section className="virms-glass-card rounded-2xl p-4 sm:p-5 space-y-3.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <SectionTitle icon={<TrendingUp className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />} title="Profit periods" count={profile.profit_periods.length} />
              <span className="virms-glass-pill rounded-full px-2.5 py-0.5 text-[10px] font-bold text-gray-700 dark:text-gray-200">
                {profile.profit_calendar.duration_months ? `${profile.profit_calendar.duration_months}M Calendar` : 'Calendar'} · {profile.profit_period_status.replaceAll('_', ' ').toLowerCase()}
              </span>
            </div>

            {profile.profit_periods.length ? (
              <ul className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
                {profile.profit_periods.map((period) => {
                  const cp = period.confirmed_position;
                  const paidBadgeClass = (
                    period.paid_status === 'PAID'
                      ? 'bg-emerald-500/12 text-emerald-700 dark:bg-emerald-500/20 dark:text-emerald-300'
                      : period.paid_status === 'OVERPAID_RECOVERY_PENDING' || period.paid_status === 'OVERPAID_REVIEW_REQUIRED'
                        ? 'bg-rose-500/15 text-rose-700 dark:bg-rose-500/20 dark:text-rose-300'
                        : period.paid_status === 'PARTIALLY_RECOVERED' || period.paid_status === 'PARTIALLY_PAID'
                          ? 'bg-amber-500/15 text-amber-800 dark:bg-amber-500/20 dark:text-amber-300'
                          : 'bg-gray-200/80 text-gray-700 dark:bg-zinc-800 dark:text-gray-300'
                  );
                  const paidBadgeLabel = (
                    period.paid_status === 'OVERPAID_RECOVERY_PENDING' ? 'overpaid · recovery pending'
                      : period.paid_status === 'PARTIALLY_RECOVERED' ? 'partially recovered'
                        : period.paid_status.replaceAll('_', ' ').toLowerCase()
                  );
                  return (
                  <li key={`${period.period_start}:${period.period_end}`} className="virms-glass-subcard rounded-xl p-3.5 space-y-2.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="text-xs font-extrabold text-gray-950 dark:text-white">
                        {formatDate(period.period_start)} – {formatDate(period.period_end)}
                      </span>
                      <span className={`rounded-full px-2.5 py-0.5 text-[10px] font-bold uppercase ${paidBadgeClass}`}>
                        {paidBadgeLabel}
                      </span>
                    </div>

                    <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                      <div className="rounded-xl bg-black/[0.03] px-2.5 py-1.5 dark:bg-white/[0.04]">
                        <p className="text-[9px] font-bold uppercase text-gray-500 dark:text-gray-400">Gross</p>
                        <p className="text-xs font-extrabold tabular-nums text-emerald-700 dark:text-emerald-300">{fmtMoney(period.gross_investor_profit)}</p>
                      </div>
                      <div className="rounded-xl bg-black/[0.03] px-2.5 py-1.5 dark:bg-white/[0.04]">
                        <p className="text-[9px] font-bold uppercase text-gray-500 dark:text-gray-400">Deal Paid</p>
                        <p className="text-xs font-extrabold tabular-nums text-gray-950 dark:text-white">{fmtMoney(period.deal_profit_paid)}</p>
                      </div>
                      <div className="rounded-xl bg-black/[0.03] px-2.5 py-1.5 dark:bg-white/[0.04]">
                        <p className="text-[9px] font-bold uppercase text-gray-500 dark:text-gray-400">Interim</p>
                        <p className="text-xs font-extrabold tabular-nums text-gray-950 dark:text-white">{fmtMoney(period.interim_paid)}</p>
                      </div>
                      <div className="rounded-xl bg-black/[0.03] px-2.5 py-1.5 dark:bg-white/[0.04]">
                        <p className="text-[9px] font-bold uppercase text-gray-500 dark:text-gray-400">
                          {cp ? `Position (${cp.kind.toLowerCase()})` : period.confirmed_snapshot ? 'Net' : 'Loss'}
                        </p>
                        <p className={`text-xs font-extrabold tabular-nums ${cp?.kind === 'RECOVERABLE' ? 'text-amber-700 dark:text-amber-300' : 'text-blue-700 dark:text-blue-300'}`}>
                          {cp ? fmtMoney(cp.amount) : period.confirmed_snapshot ? fmtMoney(period.confirmed_snapshot.net_position) : fmtMoney(period.investor_loss_share)}
                        </p>
                      </div>
                    </div>

                    {(cp || (period.overdraft_refill_applied && moneyPaise(period.overdraft_refill_applied) > 0n)) && (
                      <p className="text-[10px] font-medium text-gray-600 dark:text-gray-300">
                        {period.overdraft_refill_applied && moneyPaise(period.overdraft_refill_applied) > 0n
                          ? `Overdraft refill: ${fmtMoney(period.overdraft_refill_applied)}`
                          : ''}
                        {cp && cp.kind === 'RECOVERABLE'
                          ? `${period.overdraft_refill_applied && moneyPaise(period.overdraft_refill_applied) > 0n ? ' · ' : ''}Recovered ${fmtMoney(cp.recovery_received)}${cp.exit_overpayment_settled && moneyPaise(cp.exit_overpayment_settled) > 0n ? ` · Exit settled ${fmtMoney(cp.exit_overpayment_settled)}` : ''}`
                          : ''}
                      </p>
                    )}

                    {period.reconciliation_status === 'RESTATEMENT_REQUIRED' && period.confirmed_snapshot?.pending_restatement_adjustment !== null && period.confirmed_snapshot && (
                      <p className="rounded-xl bg-amber-500/12 px-2.5 py-1.5 text-[10px] font-semibold text-amber-800 dark:text-amber-200">
                        Restatement pending: {fmtMoney(period.confirmed_snapshot.pending_restatement_adjustment)}
                      </p>
                    )}
                  </li>
                  );
                })}
              </ul>
            ) : <Empty>No period calculation is available yet.</Empty>}
            {profile.unassigned_result_count > 0 && <p className="text-[11px] font-semibold text-amber-700 dark:text-amber-300">{profile.unassigned_result_count} result(s) awaiting review.</p>}

            <div className="grid gap-3 md:grid-cols-12">
              <div className="virms-glass-subcard rounded-2xl p-3.5 sm:p-4 md:col-span-4 flex flex-col justify-between">
                <div>
                  <p className="text-[10px] font-bold uppercase tracking-wider text-gray-500 dark:text-gray-400">Monthly Interim</p>
                  <p className="mt-1.5 text-xl font-extrabold tabular-nums text-gray-950 dark:text-white">{fmtMoney(profile.interim.monthly_amount)}</p>
                  <p className="mt-1 text-[11px] text-gray-500 dark:text-gray-400">{profile.interim.status === 'CONFIGURED' ? `Effective ${formatDate(profile.interim.effective_date)}` : 'No current configuration'}</p>
                  <p className="mt-1 text-[11px] font-medium text-gray-700 dark:text-gray-300">
                    Payout: {profile.interim.payout_status.toLowerCase().replaceAll('_', ' ')}
                    {profile.interim.due_total && moneyPaise(profile.interim.due_total) > 0n ? ` · Due ${fmtMoney(profile.interim.due_total)}` : ''}
                  </p>
                </div>
                {profile.interim.due_items && profile.interim.due_items.length > 0 && (
                  <ul className="mt-3 space-y-1.5 border-t border-black/5 pt-2.5 text-[11px] dark:border-white/10">
                    {profile.interim.due_items.map((item) => (
                      <li key={item.period_month} className="flex items-center justify-between gap-2 rounded-lg bg-black/[0.03] px-2.5 py-1 tabular-nums dark:bg-white/[0.04]">
                        <span className="font-medium">{item.period_label}</span>
                        <span className="font-bold text-amber-700 dark:text-amber-300">Due {fmtMoney(item.remaining_amount)}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              <div className="virms-glass-subcard rounded-2xl p-3.5 sm:p-4 md:col-span-8">
                <p className="text-[10px] font-bold uppercase tracking-wider text-gray-500 dark:text-gray-400">Confirmed Vehicle results</p>
                {profile.vehicle_results.length ? (
                  <ul className="mt-2.5 space-y-2">
                    {profile.vehicle_results.map((result) => (
                      <li key={result.vehicle_id} className="flex flex-col gap-1 rounded-xl border border-black/5 bg-white/70 px-3 py-2 text-xs sm:flex-row sm:items-center sm:justify-between dark:border-white/10 dark:bg-zinc-900/60">
                        <span className="font-medium text-gray-700 dark:text-gray-300">
                          {formatDate(result.effective_sale_date)} · {result.result_kind.toLowerCase()} · {result.status.toLowerCase().replaceAll('_', ' ')}
                        </span>
                        <strong className="font-bold tabular-nums text-gray-950 dark:text-white">
                          Investor share {fmtMoney(result.investor_share_amount)} · offset {fmtMoney(result.loss_offset_applied)} · paid {fmtMoney(result.deal_profit_paid)}
                        </strong>
                      </li>
                    ))}
                  </ul>
                ) : <Empty>No confirmed Vehicle result is available.</Empty>}
              </div>
            </div>

            <div className="virms-glass-subcard rounded-2xl p-3.5 sm:p-4">
              <SectionTitle icon={<ArrowDownLeft className="h-4 w-4 text-blue-600 dark:text-blue-400" />} title="Interim payment history" count={interimHistoryQuery.data?.pages[0]?.count ?? 0} />
              {interimHistoryQuery.isLoading && <p className="py-3 text-xs text-gray-500" role="status">Loading your Interim payment history…</p>}
              {interimHistoryQuery.isError && (
                <div className="mt-2 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-red-200 bg-red-50/90 px-3.5 py-2.5 text-xs text-red-800 dark:border-red-900 dark:bg-red-950/30 dark:text-red-200" role="alert">
                  <span>Interim payment history could not be loaded. Retry after checking your connection.</span>
                  <button type="button" onClick={() => void interimHistoryQuery.refetch()} className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-lg border border-red-300 px-3 font-bold dark:border-red-800 cursor-pointer"><RefreshCw className="h-3.5 w-3.5" />Retry</button>
                </div>
              )}
              {!interimHistoryQuery.isLoading && !interimHistoryQuery.isError && interimHistory.length === 0 && <Empty>No Monthly Interim payments are recorded.</Empty>}
              {interimHistory.length > 0 && (
                <ul className="mt-2.5 space-y-2">
                  {interimHistory.map((payment) => (
                    <li key={payment.id} className="flex flex-col gap-1 rounded-xl border border-black/5 bg-white/75 px-3 py-2.5 sm:flex-row sm:items-center sm:justify-between dark:border-white/10 dark:bg-zinc-900/60">
                      <div>
                        <p className="flex flex-wrap items-center gap-1.5 text-xs font-bold text-gray-950 dark:text-white">
                          <span>Interim payment · {formatDate(payment.period_month)}</span>
                          {payment.is_reversed && <span className="rounded-full bg-red-100 px-2 py-0.5 text-[10px] font-bold text-red-700 dark:bg-red-950/60 dark:text-red-300">Reversed</span>}
                        </p>
                        <p className="mt-0.5 text-[10px] text-gray-500 dark:text-gray-400">Paid {formatDate(payment.effective_at)}</p>
                      </div>
                      <strong className={`text-xs font-extrabold tabular-nums sm:text-right ${payment.is_reversed ? 'text-gray-400 line-through' : 'text-emerald-700 dark:text-emerald-300'}`}>{fmtMoney(payment.amount)}</strong>
                    </li>
                  ))}
                </ul>
              )}
              {interimHistoryQuery.hasNextPage && (
                <button type="button" onClick={() => void interimHistoryQuery.fetchNextPage()} disabled={interimHistoryQuery.isFetchingNextPage} className="virms-glass-pill mt-3 inline-flex h-9 items-center gap-1.5 rounded-full px-4 text-xs font-bold disabled:opacity-50 cursor-pointer">
                  {interimHistoryQuery.isFetchingNextPage ? 'Loading…' : 'Load more'}
                </button>
              )}
            </div>
          </section>
        </div>
      )}

      {/* EXIT & SETTLEMENT — DEDICATED PAGE ONLY */}
      {showExit && (
        <section key="exit" className={`${pageAnimClass} virms-glass-card rounded-2xl p-4 sm:p-5 space-y-4`}>
          <SectionTitle icon={<ShieldCheck className="h-4 w-4 text-blue-600 dark:text-blue-400" />} title="Exit request and settlement" count={profile.exit_requests.length} />

          <div className="virms-glass-subcard rounded-2xl p-3.5 space-y-1.5 text-[11px] leading-relaxed text-gray-700 dark:text-gray-200">
            <p>The normal Exit notice is three months. An Accountant may extend the deadline. A notice ending does not automatically settle the account or release committed Fund.</p>
            <p>After an Exit request, new Fund credits and new Vehicle purchases using this Fund are blocked. Previously funded work may continue. Cancellation requires Company Accountant approval.</p>
            <p>Submitting a request does not withdraw Fund or pay Profit; Company Accountant review and final settlement are separate.</p>
          </div>

          {profile.exit_settlement && (
            <div className="virms-glass-subcard rounded-2xl p-3.5 sm:p-4 text-xs space-y-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-[10px] font-bold uppercase tracking-wider text-gray-500 dark:text-gray-400">
                  Current settlement summary · {profile.exit_settlement.status.replaceAll('_', ' ')}
                </p>
                {profile.exit_settlement.closure && (
                  <span className="rounded-full bg-emerald-500/12 px-2.5 py-0.5 text-[10px] font-bold text-emerald-700 dark:text-emerald-300">
                    Closed {formatDate(profile.exit_settlement.closure.closed_at)}{profile.exit_settlement.closure.is_early_closure ? ' (early closure)' : ''}
                  </span>
                )}
              </div>
              <p className="tabular-nums font-bold text-gray-950 dark:text-white">
                Available principal {fmtMoney(profile.exit_settlement.principal_available)} · Residual confirmed loss {fmtMoney(profile.exit_settlement.residual_confirmed_loss)}
              </p>
              {profile.exit_settlement.overpayment_dispositions && profile.exit_settlement.overpayment_dispositions.length > 0 && (
                <ul className="space-y-1.5 border-t border-black/5 pt-2.5 text-[11px] dark:border-white/10">
                  {profile.exit_settlement.overpayment_dispositions.map((disp) => (
                    <li key={disp.id} className="rounded-xl bg-black/[0.03] px-3 py-2 dark:bg-white/[0.04]">
                      Restatement overpayment ({disp.disposition.replaceAll('_', ' ').toLowerCase()}): {fmtMoney(disp.original_amount)} · Repaid {fmtMoney(disp.repaid_total)} · Remaining open {fmtMoney(disp.remaining_balance)}
                      {moneyPaise(disp.excess_amount) > 0n ? ` · Excess ${fmtMoney(disp.excess_amount)} (refunded ${fmtMoney(disp.refunded_total)}, due back ${fmtMoney(disp.due_back_remaining)})` : ''}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}

          {profile.exit_requests.length > 0 && (
            <ul className="space-y-2.5">
              {profile.exit_requests.map((request) => (
                <li key={request.id} className="virms-glass-subcard rounded-2xl p-3.5 space-y-2">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <span className="text-xs font-extrabold text-gray-950 dark:text-white">{request.status.replaceAll('_', ' ')} · requested {formatDate(request.requested_at)}</span>
                      {request.notice_deadline && <p className="mt-0.5 text-[11px] text-gray-600 dark:text-gray-300">Notice deadline: {formatDate(request.notice_deadline)}{(request.notice_extensions?.length ?? 0) > 0 ? ' · extended by Company Accountant' : ''}</p>}
                      {request.closure && <p className="mt-0.5 text-[11px] font-bold text-emerald-700 dark:text-emerald-300">Settled on {formatDate(request.closure.closed_at)}{request.closure.is_early_closure ? ' · Early closure approved' : ''}</p>}
                    </div>
                    <span className="virms-glass-pill rounded-full px-2.5 py-0.5 text-[10px] font-semibold text-gray-600 dark:text-gray-300">
                      Terms {request.terms_version} accepted {formatDate(request.terms_accepted_at)}
                    </span>
                  </div>
                  {(request.notice_extensions?.length ?? 0) > 0 && (
                    <ul className="rounded-xl bg-black/[0.03] px-3 py-2 text-[10px] text-gray-600 dark:bg-white/[0.04] dark:text-gray-300 space-y-0.5">
                      {request.notice_extensions!.map((ext) => (
                        <li key={ext.id}>Extension #{ext.version}: {formatDate(ext.previous_deadline)} → {formatDate(ext.deadline)} · {ext.reason}</li>
                      ))}
                    </ul>
                  )}
                  {request.history.length > 0 && (
                    <ul className="space-y-1 border-l-2 border-black/10 pl-3 text-[10px] text-gray-500 dark:border-white/15 dark:text-gray-400">
                      {request.history.map((ev) => (
                        <li key={ev.version}>v{ev.version} · {ev.action.replaceAll('_', ' ').toLowerCase()} ({ev.new_status}) · {formatDate(ev.recorded_at)}{ev.reason ? ` — ${ev.reason}` : ''}</li>
                      ))}
                    </ul>
                  )}
                </li>
              ))}
            </ul>
          )}

          {!activeRequest && !hasSettledExit && (
            <div className="virms-glass-subcard rounded-2xl p-4 space-y-3">
              <label className="flex items-start gap-2.5 text-xs text-gray-800 dark:text-gray-200 cursor-pointer">
                <input type="checkbox" checked={termsAccepted} onChange={(event) => setTermsAccepted(event.target.checked)} className="mt-0.5 h-4 w-4 shrink-0 rounded border-gray-300 accent-blue-600" />
                <span>I have read and accept the Exit request terms. I understand this is a request only and does not itself settle or pay any amount.</span>
              </label>
              <button type="button" disabled={!termsAccepted || exitMutation.isPending} onClick={() => exitMutation.mutate()} className="inline-flex h-10 items-center gap-1.5 rounded-xl bg-[#18181b] hover:bg-black px-4 text-xs font-bold text-white shadow-sm disabled:opacity-50 dark:bg-white dark:text-black cursor-pointer transition">
                <ShieldCheck className="h-4 w-4" />{exitMutation.isPending ? 'Submitting…' : 'Submit Exit request'}
              </button>
            </div>
          )}

          {hasSettledExit && !activeRequest && (
            <p className="rounded-2xl border border-emerald-200 bg-emerald-50/85 px-4 py-3 text-[11px] font-semibold text-emerald-900 dark:border-emerald-800/60 dark:bg-emerald-950/35 dark:text-emerald-100">
              Exit settlement is complete; new Exit requests cannot be submitted.
            </p>
          )}

          {activeRequest?.status === 'REQUESTED' && (
            <div className="virms-glass-subcard flex flex-col gap-2.5 rounded-2xl p-4 sm:flex-row sm:items-end">
              <label className="min-w-0 flex-1 text-[11px] font-bold text-gray-700 dark:text-gray-200">
                Reason for requesting cancellation <span className="font-normal text-gray-500">(optional)</span>
                <input value={cancellationReason} onChange={(event) => setCancellationReason(event.target.value)} maxLength={500} className="mt-1.5 h-10 w-full rounded-xl border border-black/10 bg-white/90 px-3 text-xs dark:border-white/15 dark:bg-zinc-900" />
              </label>
              <button type="button" disabled={cancellationMutation.isPending} onClick={() => cancellationMutation.mutate()} className="virms-glass-pill h-10 shrink-0 rounded-xl px-4 text-xs font-bold text-gray-800 disabled:opacity-50 dark:text-gray-100 cursor-pointer">
                {cancellationMutation.isPending ? 'Sending…' : 'Request cancellation'}
              </button>
            </div>
          )}

          {activeRequest?.status === 'CANCELLATION_PENDING' && (
            <p className="rounded-2xl border border-amber-200 bg-amber-50/85 px-4 py-3 text-[11px] font-semibold text-amber-900 dark:border-amber-800/60 dark:bg-amber-950/35 dark:text-amber-100">
              Cancellation request is pending Company-level Accountant review.
            </p>
          )}

          {(exitMutation.error || cancellationMutation.error) && (
            <p role="alert" className="text-xs font-semibold text-red-700 dark:text-red-300">
              {(exitMutation.error || cancellationMutation.error) instanceof Error
                ? (exitMutation.error || cancellationMutation.error as Error).message
                : 'The request failed. Refresh before retrying.'}
            </p>
          )}
        </section>
      )}

      </div>

      {/* UNIFIED VEHICLE DETAIL & FUND EXPENSES MODAL (TABBED OVERVIEW + FUND ENTRIES) */}
      {photoVehicle && photoVehicle.image_url && typeof document !== 'undefined' && createPortal(
        <div
          role="dialog"
          aria-modal="true"
          aria-label={`${photoVehicle.registration} photo`}
          className="fixed inset-0 z-[120] flex items-center justify-center bg-black/80 p-4"
          onClick={() => setPhotoVehicle(null)}
        >
          <div
            className="flex max-h-[94vh] max-w-[96vw] flex-col items-center gap-2"
            onClick={(event) => event.stopPropagation()}
          >
            <img
              src={photoVehicle.image_url}
              alt={`${photoVehicle.registration}${photoVehicle.model ? ` · ${photoVehicle.model}` : ''}`}
              loading="lazy"
              decoding="async"
              className={`${
                photoVehicle.expected_selling_price && resolveVehicleDisplayStatus(photoVehicle) !== 'SOLD'
                  ? 'max-h-[82vh]'
                  : 'max-h-[90vh]'
              } max-w-full rounded-xl object-contain shadow-2xl`}
            />
            {photoVehicle.expected_selling_price && resolveVehicleDisplayStatus(photoVehicle) !== 'SOLD' && (
              <div className="rounded-full border border-indigo-400/35 bg-zinc-900/90 px-3 py-1 text-[11px] font-semibold tracking-wide text-indigo-200 shadow-lg backdrop-blur-sm">
                Asking Price: <span className="font-extrabold tabular-nums text-white">{fmtMoney(photoVehicle.expected_selling_price)}</span>
              </div>
            )}
          </div>
          <button
            type="button"
            onClick={() => setPhotoVehicle(null)}
            aria-label="Close photo"
            className="absolute right-4 top-4 flex h-9 w-9 items-center justify-center rounded-full bg-white/90 text-lg font-bold text-black"
          >
            ×
          </button>
        </div>,
        document.body,
      )}

      {selectedVehicle && typeof document !== 'undefined' && createPortal((() => {
        const entries =
          selectedVehicle.fund_entries ??
          fundHistory.filter((e) => e.vehicle_registration === selectedVehicle.registration);
        const totalCommitted = selectedVehicle.net_committed_amount ?? selectedVehicle.investor_fund_used;
        return (
          <div
            className="fixed inset-0 z-[60] flex items-center justify-center bg-black/75 p-3 sm:p-6 backdrop-blur-sm"
            role="presentation"
            onMouseDown={(event) => {
              if (event.target === event.currentTarget) setSelectedVehicle(null);
            }}
          >
            <div
              role="dialog"
              aria-modal="true"
              aria-label={vehicleModalTab === 'expenses' ? `${selectedVehicle.registration} Expenses` : `${selectedVehicle.registration} · ${selectedVehicle.model}`}
              className="relative flex max-h-[88dvh] w-full max-w-2xl flex-col overflow-hidden rounded-3xl border border-white/20 bg-zinc-950 text-white shadow-2xl ring-1 ring-white/10"
            >
              <div className="flex shrink-0 items-center justify-between gap-2 border-b border-white/10 bg-zinc-900/95 px-4 py-3">
                <div role="tablist" aria-label="Vehicle detail sections" className="flex items-center gap-1.5">
                  <button
                    type="button"
                    role="tab"
                    aria-selected={vehicleModalTab === 'overview'}
                    onClick={() => setVehicleModalTab('overview')}
                    className={`h-7 rounded-full px-3 text-[11px] font-bold transition cursor-pointer ${
                      vehicleModalTab === 'overview'
                        ? 'bg-white text-black'
                        : 'bg-white/10 text-zinc-200 hover:bg-white/20'
                    }`}
                  >
                    Overview &amp; Capital
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={vehicleModalTab === 'expenses'}
                    onClick={() => setVehicleModalTab('expenses')}
                    className={`h-7 rounded-full px-3 text-[11px] font-bold transition cursor-pointer ${
                      vehicleModalTab === 'expenses'
                        ? 'bg-white text-black'
                        : 'bg-white/10 text-zinc-200 hover:bg-white/20'
                    }`}
                  >
                    Fund Entries ({entries.length})
                  </button>
                </div>
                <button
                  type="button"
                  aria-label={t('common.close')}
                  onClick={() => setSelectedVehicle(null)}
                  className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-white/20 bg-black/50 text-white hover:bg-black/80 cursor-pointer"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>

              {vehicleModalTab === 'overview' ? (
                <div className="flex-1 overflow-y-auto overscroll-contain p-4 sm:p-5 space-y-3.5">
                  {/* Compact Hero Header + Optional Thumbnail */}
                  <div className="flex items-start justify-between gap-3 rounded-2xl border border-white/10 bg-white/[0.04] p-3.5">
                    <div className="min-w-0 flex-1 space-y-1.5">
                      <div className="flex flex-wrap items-center gap-2">
                        <h2 className="truncate text-base font-extrabold tracking-tight sm:text-lg text-white">
                          {selectedVehicle.registration} · {selectedVehicle.model}
                        </h2>
                        <span className="shrink-0 rounded-full border border-white/15 bg-white/10 px-2.5 py-0.5 text-[10px] font-bold uppercase text-zinc-200">
                          {selectedVehicle.confirmed_result_status.replaceAll('_', ' ').toLowerCase()}
                        </span>
                      </div>
                      <p className="text-xs text-zinc-300 leading-relaxed">
                        Branch: <strong className="text-white">{selectedVehicle.branch_name}</strong> ·{' '}
                        {selectedVehicle.sale_status.replaceAll('_', ' ').toLowerCase()}
                        {selectedVehicle.sale_status !== 'NOT_SOLD'
                          ? (selectedVehicle.is_handed_over === false ? ' · Not Handed Over' : ' · Handed Over')
                          : ''}
                      </p>
                      {selectedVehicle.expected_selling_price && resolveVehicleDisplayStatus(selectedVehicle) !== 'SOLD' && (
                        <div className="pt-0.5">
                          <span className="inline-flex items-center gap-1 rounded-full border border-indigo-400/30 bg-indigo-500/15 px-2.5 py-0.5 text-[10px] font-semibold text-indigo-200">
                            Asking Price · <span className="font-extrabold tabular-nums text-white">{fmtMoney(selectedVehicle.expected_selling_price)}</span>
                          </span>
                        </div>
                      )}
                    </div>

                    {selectedVehicle.image_url && (
                      <button
                        type="button"
                        onClick={() => setPhotoVehicle(selectedVehicle)}
                        aria-label={`View photo of ${selectedVehicle.registration}`}
                        className="shrink-0 overflow-hidden rounded-xl border border-white/15 cursor-zoom-in"
                      >
                        <img
                          src={selectedVehicle.image_url}
                          alt={`${selectedVehicle.registration} · ${selectedVehicle.model}`}
                          loading="lazy"
                          decoding="async"
                          className="aspect-[4/3] w-24 sm:w-28 object-cover"
                        />
                      </button>
                    )}
                  </div>

                  {/* Spacious Responsive Metrics Grid */}
                  {(selectedVehicle.acquisition_cost !== undefined || selectedVehicle.expenses_total !== undefined) && (
                    <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-2.5 text-xs">
                      <div className="rounded-xl border border-white/10 bg-white/[0.04] p-2.5">
                        <div className="text-[10px] font-medium text-zinc-400">{t('inv.acquisitionCost')}</div>
                        <div className="mt-1 font-extrabold tabular-nums text-white">{fmtMoney(selectedVehicle.acquisition_cost)}</div>
                      </div>
                      <div className="rounded-xl border border-white/10 bg-white/[0.04] p-2.5">
                        <div className="text-[10px] font-medium text-zinc-400">{t('inv.expensesIncurred')}</div>
                        <div className="mt-1 font-extrabold tabular-nums text-white">{fmtMoney(selectedVehicle.expenses_total)}</div>
                      </div>
                      {resolveVehicleDisplayStatus(selectedVehicle) === 'SOLD' && (
                        <>
                          <div className="rounded-xl border border-white/10 bg-white/[0.04] p-2.5">
                            <div className="text-[10px] font-medium text-zinc-400">{t('inv.grossProfitShort')}</div>
                            <div className={`mt-1 font-extrabold tabular-nums ${moneyPaise(selectedVehicle.gross_profit) < 0n ? 'text-rose-300' : moneyPaise(selectedVehicle.gross_profit) > 0n ? 'text-emerald-300' : 'text-zinc-200'}`}>
                              {fmtMoney(selectedVehicle.gross_profit)}
                            </div>
                          </div>
                          <div className="rounded-xl border border-white/10 bg-white/[0.04] p-2.5">
                            <div className="text-[10px] font-medium text-zinc-400">{t('inv.netProfitShort')}</div>
                            <div className={`mt-1 font-extrabold tabular-nums ${moneyPaise(selectedVehicle.net_profit) < 0n ? 'text-rose-300' : moneyPaise(selectedVehicle.net_profit) > 0n ? 'text-emerald-300' : 'text-zinc-200'}`}>
                              {fmtMoney(selectedVehicle.net_profit)}
                            </div>
                          </div>
                          <div className="rounded-xl border border-white/10 bg-white/[0.04] p-2.5">
                            <div className="text-[10px] font-medium text-zinc-400">{t('inv.daysToHandover')}</div>
                            <div className="mt-1 font-extrabold tabular-nums text-white">
                              {selectedVehicle.days_to_handover !== null && selectedVehicle.days_to_handover !== undefined
                                ? `${selectedVehicle.days_to_handover} days`
                                : (selectedVehicle.is_handed_over === false ? t('inv.notHandedOver') : '—')}
                            </div>
                          </div>
                        </>
                      )}
                      {selectedVehicle.sale_status !== 'NOT_SOLD' && (
                        <>
                          <div className="rounded-xl border border-emerald-400/20 bg-emerald-500/10 p-2.5">
                            <div className="text-[10px] font-medium text-emerald-300">{t('inv.receivedAmount')}</div>
                            <div className="mt-1 font-extrabold tabular-nums text-emerald-300">{fmtMoney(selectedVehicle.collected_amount)}</div>
                          </div>
                          <div className="rounded-xl border border-rose-400/20 bg-rose-500/10 p-2.5">
                            <div className="text-[10px] font-medium text-rose-300">{t('inv.pendingAmount')}</div>
                            <div className="mt-1 font-extrabold tabular-nums text-rose-300">{fmtMoney(selectedVehicle.pending_receivable)}</div>
                          </div>
                          {moneyPaise(selectedVehicle.buyer_refund_payable) > 0n && (
                            <div className="rounded-xl border border-amber-400/25 bg-amber-500/10 p-2.5">
                              <div className="text-[10px] font-medium text-amber-300">Buyer refund due</div>
                              <div className="mt-1 font-extrabold tabular-nums text-amber-300">{fmtMoney(selectedVehicle.buyer_refund_payable)}</div>
                            </div>
                          )}
                        </>
                      )}
                    </div>
                  )}

                  {moneyPaise(selectedVehicle.company_running_capital_used) > 0n && (
                    <div className="grid grid-cols-2 gap-2.5 rounded-2xl border border-amber-400/30 bg-amber-500/12 p-3 text-xs">
                      <div>
                        <div className="text-[10px] text-zinc-300">Investor Fund Used</div>
                        <div className="mt-0.5 font-extrabold tabular-nums text-white">{fmtMoney(selectedVehicle.investor_fund_used)}</div>
                      </div>
                      <div>
                        <div className="text-[10px] text-amber-200">Company Pool (Running Capital) Used</div>
                        <div className="mt-0.5 font-extrabold tabular-nums text-amber-300">{fmtMoney(selectedVehicle.company_running_capital_used)}</div>
                      </div>
                    </div>
                  )}

                  {selectedVehicle.confirmed_result && (
                    <div className="grid grid-cols-3 gap-2.5 rounded-2xl border border-white/15 bg-white/[0.05] p-3 text-xs">
                      <div>
                        <div className="text-[10px] text-zinc-400">{t('inv.investorShare')}</div>
                        <div className="mt-0.5 font-extrabold tabular-nums text-white">{fmtMoney(selectedVehicle.confirmed_result.investor_share_amount)}</div>
                      </div>
                      <div>
                        <div className="text-[10px] text-zinc-400">{t('inv.dealProfitPaid')}</div>
                        <div className="mt-0.5 font-extrabold tabular-nums text-white">{fmtMoney(selectedVehicle.confirmed_result.deal_profit_paid)}</div>
                      </div>
                      <div>
                        <div className="text-[10px] text-zinc-400">{t('inv.lossOffset')}</div>
                        <div className="mt-0.5 font-extrabold tabular-nums text-white">{fmtMoney(selectedVehicle.confirmed_result.loss_offset_applied)}</div>
                      </div>
                    </div>
                  )}
                </div>
              ) : (
                <div className="flex-1 overflow-y-auto overscroll-contain p-4 sm:p-5 space-y-2.5">
                  <div className="flex items-center justify-between rounded-xl bg-white/5 px-3 py-2 text-xs">
                    <div>
                      <span className="font-extrabold text-white">{selectedVehicle.registration}</span>
                      <span className="ml-2 text-zinc-400">{selectedVehicle.model} · {selectedVehicle.branch_name}</span>
                    </div>
                    <strong className="font-extrabold tabular-nums text-white">{fmtMoney(totalCommitted)}</strong>
                  </div>
                  {entries.length === 0 ? (
                    <p className="py-6 text-center text-xs text-zinc-400">No fund expenses or commitments recorded for this vehicle yet.</p>
                  ) : (
                    entries.map((entry) => {
                      const isNeg = entry.amount.startsWith('-');
                      return (
                        <div key={`${entry.activity_type}:${entry.id}`} className="flex items-center justify-between gap-2.5 rounded-xl border border-white/10 bg-white/5 px-3.5 py-2.5">
                          <div className="min-w-0 flex-1">
                            <p className="truncate text-xs font-bold text-white">
                              {fundActivityTitle({
                                activity_type: entry.activity_type,
                                category_label: entry.category_label,
                                vehicle_registration: selectedVehicle.registration,
                              })}
                            </p>
                            <p className="truncate text-[10px] text-zinc-400">{formatDate(entry.effective_at)} · {entry.branch_name}</p>
                          </div>
                          <strong className={`shrink-0 rounded-full px-2.5 py-0.5 text-xs font-extrabold tabular-nums ${isNeg ? 'bg-rose-500/20 text-rose-300' : 'bg-emerald-500/20 text-emerald-300'}`}>
                            {fmtMoney(entry.amount)}
                          </strong>
                        </div>
                      );
                    })
                  )}
                </div>
              )}
            </div>
          </div>
        );
      })(), document.body)}

      {/* PRINT / PDF / EXCEL FORMAL STATEMENT MODAL */}
      {printOpen && (() => {
        const spec: FormalDocumentSpec = {
          companyName: currentCompany?.name ?? 'VIRMS',
          title: `Investor Portfolio Statement — ${profile.name}`,
          subtitle: `Summary, Vehicles, Expenses & Returns`,
          documentCode: `INV-${profile.investor_id.slice(0, 8).toUpperCase()}`,
          orientation: 'landscape',
          metadata: [
            { label: 'Investor', value: profile.name },
            { label: 'Total Fund Credit', value: fmtMoney(fund.credit_total) },
            { label: 'Deployed in Stock', value: fmtMoney(fund.committed_vehicle_total) },
            { label: 'Available Balance', value: fmtMoney(fund.ledger_available_amount) },
            { label: 'Investor Net Profit', value: fmtMoney(aggregates.investorProfitText) },
            { label: 'Company Share (Funded Deals)', value: fmtMoney(aggregates.companyProfitText) },
          ],
          sections: [
            {
              title: 'Vehicle Commitments, Costs & Outcomes',
              columns: [
                { key: 'reg', label: 'Registration', align: 'left', format: 'text' },
                { key: 'model', label: 'Model', align: 'left', format: 'text' },
                { key: 'status', label: 'Status', align: 'left', format: 'text' },
                { key: 'acq', label: 'Acquisition Cost', align: 'right', format: 'currency' },
                { key: 'exp', label: 'Expenses', align: 'right', format: 'currency' },
                { key: 'gross', label: 'Gross Profit', align: 'right', format: 'currency' },
                { key: 'net', label: 'Net Profit', align: 'right', format: 'currency' },
                { key: 'received', label: 'Received', align: 'right', format: 'currency' },
                { key: 'pending', label: 'Pending', align: 'right', format: 'currency' },
                { key: 'handover_days', label: 'Handover Days', align: 'right', format: 'number' },
              ],
              rows: profile.vehicles.map((v) => ({
                reg: v.registration,
                model: v.model,
                status: `${resolveVehicleDisplayStatus(v)}${v.sale_status !== 'NOT_SOLD' ? (v.is_handed_over === false ? ' (Not Handed Over)' : ' (Handed Over)') : ''}`,
                acq: amountsHidden ? '••••••' : (v.acquisition_cost ?? v.investor_fund_used ?? '0.00'),
                exp: amountsHidden ? '••••••' : (v.expenses_total ?? '0.00'),
                gross: amountsHidden ? '••••••' : (v.gross_profit ?? ''),
                net: amountsHidden ? '••••••' : (v.net_profit ?? ''),
                received: amountsHidden ? '••••••' : (v.collected_amount ?? ''),
                pending: amountsHidden ? '••••••' : (v.pending_receivable ?? ''),
                handover_days: v.days_to_handover ?? '',
              })),
            },
            ...(profile.expense_breakdown && profile.expense_breakdown.length > 0 ? [{
              title: 'Granular Fund Deployment Breakdown',
              columns: [
                { key: 'category', label: 'Category', align: 'left' as const, format: 'text' as const },
                { key: 'source', label: 'Type', align: 'left' as const, format: 'text' as const },
                { key: 'entries', label: 'Entries', align: 'right' as const, format: 'number' as const },
                { key: 'amount', label: 'Amount', align: 'right' as const, format: 'currency' as const },
              ],
              rows: profile.expense_breakdown.map((row) => ({
                category: row.category,
                source: row.source_kind === 'PURCHASE' ? 'Acquisition' : 'Vehicle Expense',
                entries: row.entry_count,
                amount: amountsHidden ? '••••••' : row.amount,
              })),
            }] : []),
            ...(profile.returns_performance && profile.returns_performance.length > 0 ? [{
              title: 'Returns Performance Summary',
              columns: [
                { key: 'period', label: 'Period', align: 'left' as const, format: 'text' as const },
                { key: 'committed', label: 'Committed Capital', align: 'right' as const, format: 'currency' as const },
                { key: 'net_profit', label: 'Absolute Net Profit', align: 'right' as const, format: 'currency' as const },
                { key: 'actual_pct', label: 'Actual Return (%)', align: 'right' as const, format: 'text' as const },
                { key: 'interim', label: 'Interim Paid', align: 'right' as const, format: 'currency' as const },
              ],
              rows: profile.returns_performance.map((row) => ({
                period: row.period,
                committed: amountsHidden ? '••••••' : row.committed_capital,
                net_profit: amountsHidden ? '••••••' : row.absolute_net_profit,
                actual_pct: amountsHidden ? '••••%' : `${row.actual_return_pct}%`,
                interim: amountsHidden ? '••••••' : row.interim_paid_total,
              })),
            }] : []),
          ],
          signatures: ['Investor', 'Authorized Signatory'],
        };
        return (
          <FormalPrintModal
            spec={spec}
            csvFilename={`investor-statement-${profile.name.toLowerCase().replace(/\s+/g, '-')}`}
            onDownloadExcel={currentCompany ? () => phase5Api.downloadInvestorPortalXlsx(currentCompany.id) : undefined}
            onClose={() => setPrintOpen(false)}
          />
        );
      })()}

      {/* RECENT ACTIVITY 40-RECORD MODAL */}
      {recentModalOpen && typeof document !== 'undefined' && createPortal(
        <div
          className="fixed inset-0 z-[60] flex items-end sm:items-center justify-center bg-black/55 p-2.5 sm:p-6 pb-[max(0.75rem,env(safe-area-inset-bottom))] backdrop-blur-xs"
          role="presentation"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) setRecentModalOpen(false);
          }}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-label={t('inv.recentActivity')}
            className="virms-glass-card flex max-h-[85dvh] sm:max-h-[85vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl p-4 sm:p-5 shadow-2xl"
          >
            <div className="mb-3 flex items-center justify-between border-b border-black/6 pb-3 dark:border-white/10">
              <h2 className="text-base font-extrabold text-gray-950 dark:text-white">{t('inv.recentActivity')}</h2>
              <button type="button" aria-label={t('common.close')} onClick={() => setRecentModalOpen(false)} className="rounded-full p-1.5 text-gray-500 hover:bg-black/5 dark:hover:bg-white/10 cursor-pointer">
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="overflow-y-auto overscroll-contain space-y-2 pr-1">
              {[
                ...fundHistory.map((entry) => ({
                  key: `fund:${entry.activity_type}:${entry.id}`,
                  title: fundActivityTitle(entry),
                  subtitle: `${formatDate(entry.effective_at)} · ${entry.branch_name}`,
                  amount: entry.amount,
                  effective_at: entry.effective_at,
                })),
                ...interimHistory.map((payment) => ({
                  key: `interim:${payment.id}`,
                  title: `Interim payment · ${formatDate(payment.period_month)}${payment.is_reversed ? ' (Reversed)' : ''}`,
                  subtitle: `Paid ${formatDate(payment.effective_at)}`,
                  amount: payment.amount,
                  effective_at: payment.effective_at,
                })),
              ]
                .sort((a, b) => new Date(b.effective_at).getTime() - new Date(a.effective_at).getTime())
                .slice(0, 40)
                .map((row) => (
                  <div key={row.key} className="virms-glass-subcard flex items-center justify-between gap-2 rounded-xl px-3.5 py-2.5 text-xs">
                    <div className="min-w-0">
                      <p className="font-bold truncate text-gray-950 dark:text-white">{row.title}</p>
                      <p className="text-[10px] text-gray-500 dark:text-gray-400">{row.subtitle}</p>
                    </div>
                    <strong className="tabular-nums shrink-0 text-gray-950 dark:text-white">{fmtMoney(row.amount)}</strong>
                  </div>
                ))}
              {fundHistory.length === 0 && interimHistory.length === 0 && <Empty>No Fund credits, returns, Interim payouts, or Vehicle commitments are recorded.</Empty>}
            </div>
          </div>
        </div>,
        document.body
      )}

      {/* UNIVERSAL FLOATING BOTTOM NAV BAR (Phone, Foldable, Tablet & Desktop) — Dual Pill Frosted Glass Bar */}
      {onNavigateRoute && (() => {
        const primaryItems = NAV_ITEMS.filter((item) => item.key !== 'Reconciliation & Settlement');
        const exitItem = NAV_ITEMS.find((item) => item.key === 'Reconciliation & Settlement');
        const exitActive = exitItem ? routeKey === exitItem.key : false;
        const ExitIcon = exitItem?.icon ?? ShieldCheck;
        return (
          <nav
            aria-label="Floating bottom navigation"
            className="fixed inset-x-3 bottom-[max(0.75rem,env(safe-area-inset-bottom))] z-40 mx-auto flex max-w-sm sm:max-w-md md:max-w-2xl items-center justify-center gap-2.5 md:gap-3.5"
          >
            {/* Main Frosted Glass Pill */}
            <div className="flex h-14 md:h-16 flex-1 items-center justify-between rounded-full border border-white/35 bg-zinc-900/35 px-1.5 md:px-2.5 text-white shadow-[0_8px_28px_rgba(0,0,0,0.22),inset_0_1px_1px_rgba(255,255,255,0.35),inset_0_-1px_4px_rgba(255,255,255,0.1)] backdrop-blur-2xl">
              {primaryItems.map((item) => {
                const Icon = item.icon;
                const active = routeKey === item.key;
                return (
                  <button
                    key={item.key}
                    type="button"
                    aria-label={item.shortLabel}
                    title={item.shortLabel}
                    onClick={() => goTo(item.key)}
                    className={`inline-flex h-11 md:h-12 items-center justify-center rounded-full transition-all duration-200 ease-out active:scale-95 cursor-pointer ${
                      active
                        ? 'gap-2 border border-white/35 bg-emerald-600/75 px-4 md:px-5 text-[13px] md:text-sm font-semibold text-white shadow-[0_0_8px_rgba(16,185,129,0.22),inset_0_1px_1px_rgba(255,255,255,0.35)]'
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

            {/* Separate Circular/Pill Exit Button */}
            {exitItem && (
              <button
                type="button"
                aria-label={exitItem.shortLabel}
                title={exitItem.shortLabel}
                onClick={() => goTo(exitItem.key)}
                className={`flex h-14 w-14 md:h-16 md:w-auto md:px-5 md:gap-2 shrink-0 items-center justify-center rounded-full border backdrop-blur-2xl transition-all duration-200 ease-out active:scale-95 cursor-pointer ${
                  exitActive
                    ? 'border-white/35 bg-rose-600/75 text-white shadow-[0_0_8px_rgba(225,29,72,0.22),inset_0_1px_1px_rgba(255,255,255,0.35)]'
                    : 'border-white/35 bg-zinc-900/35 text-white/90 shadow-[0_8px_28px_rgba(0,0,0,0.22),inset_0_1px_1px_rgba(255,255,255,0.35),inset_0_-1px_4px_rgba(255,255,255,0.1)] hover:bg-rose-600/45 hover:text-white hover:scale-105'
                }`}
              >
                <ExitIcon className="h-5 w-5 shrink-0" />
                <span className="hidden md:inline text-xs font-semibold whitespace-nowrap">{exitItem.shortLabel}</span>
              </button>
            )}
          </nav>
        );
      })()}
    </main>
  );
};

type MetricTone = 'blue' | 'emerald' | 'amber' | 'rose' | 'indigo' | 'zinc';

const METRIC_TONE_STYLES: Record<MetricTone, { ring: string; badge: string; value: string }> = {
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
    ring: 'ring-1 ring-amber-500/15 dark:ring-amber-400/20',
    badge: 'bg-amber-500/12 text-amber-600 dark:bg-amber-500/20 dark:text-amber-300',
    value: 'text-amber-700 dark:text-amber-300',
  },
  rose: {
    ring: 'ring-1 ring-rose-500/15 dark:ring-rose-400/20',
    badge: 'bg-rose-500/12 text-rose-600 dark:bg-rose-500/20 dark:text-rose-300',
    value: 'text-rose-700 dark:text-rose-300',
  },
  indigo: {
    ring: 'ring-1 ring-indigo-500/15 dark:ring-indigo-400/20',
    badge: 'bg-indigo-500/12 text-indigo-600 dark:bg-indigo-500/20 dark:text-indigo-300',
    value: 'text-indigo-700 dark:text-indigo-300',
  },
  zinc: {
    ring: 'ring-1 ring-black/5 dark:ring-white/10',
    badge: 'bg-zinc-500/10 text-zinc-600 dark:bg-white/10 dark:text-zinc-300',
    value: 'text-gray-950 dark:text-white',
  },
};

function Metric({
  label,
  value,
  highlighted = false,
  tone = 'zinc',
  icon,
  subtext,
  onClick,
  className = '',
}: {
  label: string;
  value: string;
  highlighted?: boolean;
  tone?: MetricTone;
  icon?: React.ReactNode;
  subtext?: string;
  onClick?: () => void;
  className?: string;
}) {
  const effectiveTone: MetricTone = highlighted && tone === 'zinc' ? 'blue' : tone;
  const styles = METRIC_TONE_STYLES[effectiveTone];
  const baseClass = `virms-glass-card rounded-xl p-3 sm:p-3.5 text-left flex flex-col justify-between ${styles.ring} ${onClick ? 'cursor-pointer transition hover:-translate-y-0.5 active:scale-[0.98]' : ''} ${className}`;
  const content = (
    <>
      <div className="flex items-center justify-between gap-2">
        <p className="truncate text-[10px] font-bold uppercase tracking-wider text-gray-500 dark:text-gray-400">{label}</p>
        {icon && (
          <span className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-lg ${styles.badge}`}>
            {icon}
          </span>
        )}
      </div>
      <div className="mt-1.5">
        <p className={`truncate text-base sm:text-lg font-extrabold tabular-nums ${highlighted ? styles.value : 'text-gray-950 dark:text-white'}`}>{value}</p>
        {subtext && <p className="mt-0.5 truncate text-[10px] font-semibold text-gray-500 dark:text-gray-400">{subtext}</p>}
      </div>
    </>
  );
  if (onClick) {
    return (
      <button type="button" onClick={onClick} className={baseClass}>
        {content}
      </button>
    );
  }
  return <div className={baseClass}>{content}</div>;
}

function VehicleGalleryTile({
  vehicle,
  soldLabel,
  advancedLabel = 'Advanced',
  notSoldLabel,
  compact: _compact = false,
  fmtMoney,
  onClick,
  onOpenPhoto,
}: {
  vehicle: InvestorPortalSnapshot['vehicles'][number];
  soldLabel: string;
  advancedLabel?: string;
  notSoldLabel: string;
  compact?: boolean;
  fmtMoney?: (value: string | null | undefined) => string;
  t?: (key: any) => string;
  onClick?: () => void;
  onOpenPhoto: (vehicle: InvestorPortalSnapshot['vehicles'][number]) => void;
}) {
  const status = resolveVehicleDisplayStatus(vehicle);
  const moneyFmt = fmtMoney ?? ((v: string | null | undefined) => money(v));
  const model = vehicle.model?.trim() || '—';
  const statusLabel = status === 'SOLD' ? soldLabel : status === 'ADVANCED' ? advancedLabel : notSoldLabel;
  const statusTone =
    status === 'SOLD'
      ? 'bg-emerald-500/12 text-emerald-700 dark:bg-emerald-500/20 dark:text-emerald-300'
      : status === 'ADVANCED'
        ? 'bg-amber-500/12 text-amber-800 dark:bg-amber-500/20 dark:text-amber-300'
        : 'bg-gray-100 text-gray-700 dark:bg-white/10 dark:text-gray-200';
  const hasPhoto = Boolean(vehicle.image_url);
  const acqValue = vehicle.acquisition_cost ?? vehicle.investor_fund_used ?? null;
  const expValue = vehicle.expenses_total ?? '0.00';

  return (
    <div
      data-testid="vehicle-tile"
      role="group"
      aria-label={`${vehicle.registration}${vehicle.model?.trim() ? ' · ' + vehicle.model.trim() : ''}`}
      className="flex h-full min-h-[132px] flex-col justify-between gap-2 overflow-hidden rounded-2xl border border-black/8 bg-white/85 px-3 py-2.5 text-left transition duration-200 hover:shadow-md dark:border-white/12 dark:bg-zinc-900/90"
    >
      <div className="flex min-h-[52px] items-center justify-between gap-2.5">
        <button
          type="button"
          onClick={onClick}
          aria-label={`Inspect ${vehicle.registration}`}
          className="min-w-0 flex-1 space-y-1 text-left cursor-pointer"
        >
          <div className="truncate text-xs font-extrabold tracking-tight text-gray-950 dark:text-white">
            {vehicle.registration}
          </div>
          <div className="truncate text-[11px] font-medium text-gray-600 dark:text-gray-300">
            {model}
          </div>
          <div className="flex items-center gap-1.5 overflow-hidden">
            <span className={`shrink-0 rounded-full px-2 py-0.5 text-[9px] font-bold uppercase tracking-wide ${statusTone}`}>
              {statusLabel}
            </span>
            {(vehicle.sale_status === 'REFUND_PENDING' || moneyPaise(vehicle.buyer_refund_payable) > 0n) && (
              <span className="shrink-0 rounded-full bg-rose-600/90 px-1.5 py-0.5 text-[8px] font-bold text-white">
                Refund Pending
              </span>
            )}
          </div>
        </button>

        {hasPhoto && (
          <button
            type="button"
            onClick={() => onOpenPhoto(vehicle)}
            aria-label={`View photo of ${vehicle.registration}`}
            className="shrink-0 cursor-zoom-in rounded-xl"
          >
            <VehicleImageSlot
              imageUrl={vehicle.image_url}
              alt={`${vehicle.registration} · ${model}`}
              size="thumbnail"
              className="!h-12 !w-16 sm:!w-20 !rounded-xl"
            />
          </button>
        )}
      </div>

      <button
        type="button"
        onClick={onClick}
        className="grid w-full grid-cols-2 gap-2 rounded-xl bg-black/[0.03] px-2.5 py-1.5 text-left text-[10px] dark:bg-white/[0.04] cursor-pointer"
      >
        <div className="min-w-0">
          <div className="text-[8px] font-semibold uppercase tracking-wide text-gray-400">Acquisition</div>
          <div className="truncate font-extrabold tabular-nums text-gray-900 dark:text-white">
            {acqValue !== null ? moneyFmt(acqValue) : '—'}
          </div>
        </div>
        <div className="min-w-0">
          <div className="text-[8px] font-semibold uppercase tracking-wide text-gray-400">Expenses</div>
          <div className="truncate font-extrabold tabular-nums text-gray-900 dark:text-white">
            {moneyFmt(expValue)}
          </div>
        </div>
      </button>
    </div>
  );
}

function SectionTitle({ icon, title, count }: { icon: React.ReactNode; title: string; count: number }) {
  return (
    <div className="flex items-center justify-between gap-2">
      <h2 className="flex items-center gap-1.5 text-sm font-extrabold text-gray-950 dark:text-white">{icon}{title}</h2>
      <span className="rounded-full bg-gray-100 px-2 py-0.5 text-[10px] font-bold text-gray-600 dark:bg-zinc-800 dark:text-gray-300">{count}</span>
    </div>
  );
}

function Empty({ children }: React.PropsWithChildren) {
  return <p className="py-3 text-xs text-gray-500">{children}</p>;
}

function activityLabel(type: InvestorFundActivity['activity_type']) {
  const labels: Record<InvestorFundActivity['activity_type'], string> = {
    FUND_CREDIT: 'Fund credited',
    FUND_CREDIT_REVERSAL: 'Fund credit reversed',
    FUND_CREDIT_AMENDMENT: 'Fund credit adjusted',
    PRINCIPAL_RETURN: 'Principal returned',
    VEHICLE_COMMITMENT: 'Committed to Vehicle',
    COMMITMENT_ADJUSTMENT: 'Vehicle commitment corrected',
    CAPITAL_RECOVERY: 'Capital recovered from sale',
    PRINCIPAL_REFUND_DEBIT: 'Buyer principal refund reversal',
    EXIT_LOSS_ALLOCATION: 'Applied to Exit loss',
    CREDIT_ATTRIBUTION_IN: 'Fund credit transferred in',
    CREDIT_ATTRIBUTION_OUT: 'Fund credit transferred out',
    PROFIT_OVERDRAFT_REFILL: 'Profit applied to overdraft',
    COMPANY_LOSS_RESTORATION: 'Company loss principal restoration',
    CREDIT_RECONCILIATION_IN: 'Credit reconciliation transfer in',
    CREDIT_RECONCILIATION_OUT: 'Credit reconciliation transfer out',
    EXIT_OVERDRAFT_SETTLEMENT: 'Exit overdraft settlement',
  };
  return labels[type];
}

function fundActivityTitle(entry: {
  activity_type: InvestorFundActivity['activity_type'];
  category_label?: string | null;
  vehicle_registration?: string | null;
}) {
  const category = entry.category_label?.trim() || null;
  const regSuffix = entry.vehicle_registration ? ` · ${entry.vehicle_registration}` : '';
  if (entry.activity_type === 'VEHICLE_COMMITMENT' && category) {
    return `${category}${regSuffix}`;
  }
  if (entry.activity_type === 'COMMITMENT_ADJUSTMENT' && category) {
    return `${activityLabel('COMMITMENT_ADJUSTMENT')} · ${category}${regSuffix}`;
  }
  return `${activityLabel(entry.activity_type)}${regSuffix}`;
}

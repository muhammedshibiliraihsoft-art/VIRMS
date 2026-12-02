import React, { useMemo, useState } from 'react';
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  ArrowDownLeft,
  ArrowUpRight,
  CarFront,
  Clock3,
  LayoutDashboard,
  PieChart,
  RefreshCw,
  ShieldCheck,
  TrendingUp,
  Wallet,
  X,
} from 'lucide-react';
import { InvestorFundActivity, InvestorPortalSnapshot, phase5Api } from '../../api/phase5Api';
import { queryKeys } from '../../api/queryKeys';
import { useAuth } from '../../auth/AuthContext';
import { useLanguage } from '../../i18n/LanguageContext';
import { VehicleImageSlot } from './VehicleImageSlot';
import { WebPushToggle } from './WebPushToggle';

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
  const [recentModalOpen, setRecentModalOpen] = useState(false);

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
    enabled: status === 'authenticated' && Boolean(user && currentCompany && profileQuery.data) && showFund,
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
    enabled: status === 'authenticated' && Boolean(user && currentCompany && profileQuery.data) && showProfit,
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
        dealProfitPaidText: '0.00',
        interimPaidText: '0.00',
        lossSharePaise: 0n,
        utilizationPct: 0,
        monthlyBars: [] as Array<{ key: string; label: string; totalPaise: bigint }>,
      };
    }
    const grossProfitPaise = profile.profit_periods.reduce((acc, p) => acc + moneyPaise(p.gross_investor_profit), 0n);
    const dealProfitPaidPaise = profile.profit_periods.reduce((acc, p) => acc + moneyPaise(p.deal_profit_paid), 0n);
    const interimPaidPaise = profile.profit_periods.reduce((acc, p) => acc + moneyPaise(p.interim_paid), 0n);
    const lossSharePaise = profile.profit_periods.reduce((acc, p) => acc + moneyPaise(p.investor_loss_share), 0n);

    const creditTotalPaise = moneyPaise(profile.fund_position.credit_total);
    const committedTotalPaise = moneyPaise(profile.fund_position.committed_vehicle_total);
    const utilizationPct = percentOfTotal(clampNonNegBigInt(committedTotalPaise), clampNonNegBigInt(creditTotalPaise));

    // Group last 6 months from interimHistory + vehicle_results
    const now = new Date();
    const months: Array<{ key: string; label: string; totalPaise: bigint }> = [];
    for (let i = 5; i >= 0; i -= 1) {
      const d = new Date(now.getFullYear(), now.getMonth() - i, 1);
      const key = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
      const label = d.toLocaleDateString('en-US', { month: 'short' }).toUpperCase();
      months.push({ key, label, totalPaise: 0n });
    }
    for (const p of interimHistory) {
      if (p.is_reversed) continue;
      const monthKey = (p.period_month || p.effective_at || '').slice(0, 7);
      const target = months.find((m) => m.key === monthKey);
      if (target) target.totalPaise += moneyPaise(p.amount);
    }
    for (const r of profile.vehicle_results) {
      const monthKey = (r.effective_sale_date || r.confirmed_at || '').slice(0, 7);
      const target = months.find((m) => m.key === monthKey);
      if (target) target.totalPaise += moneyPaise(r.deal_profit_paid);
    }

    return {
      grossProfitText: paiseToMoneyString(grossProfitPaise),
      dealProfitPaidText: paiseToMoneyString(dealProfitPaidPaise),
      interimPaidText: paiseToMoneyString(interimPaidPaise),
      lossSharePaise,
      utilizationPct,
      monthlyBars: months,
    };
  }, [profileQuery.data, interimHistory]);

  if (profileQuery.isLoading) {
    return (
      <div className="virms-glass-card rounded-2xl p-5 text-sm text-gray-500" role="status">
        Loading your private Investor information…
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
  const goTo = (targetRoute: string) => {
    if (onNavigateRoute) onNavigateRoute(targetRoute);
  };

  const maxBarPaise = aggregates.monthlyBars.reduce((mx, b) => (b.totalPaise > mx ? b.totalPaise : mx), 1n);
  const soldCount = profile.vehicles.filter((v) => v.sale_status !== 'NOT_SOLD').length;
  const inStockCount = profile.vehicles.length - soldCount;
  const committedNonNegPaise = clampNonNegBigInt(moneyPaise(fund.committed_vehicle_total));
  const returnedNonNegPaise = clampNonNegBigInt(moneyPaise(fund.principal_return_total));
  const lossShareNonNegPaise = clampNonNegBigInt(aggregates.lossSharePaise);
  const totalCapitalPaise = clampNonNegBigInt(committedNonNegPaise + returnedNonNegPaise + lossShareNonNegPaise);
  const committedPct = percentOfTotal(committedNonNegPaise, totalCapitalPaise);
  const returnedPct = percentOfTotal(returnedNonNegPaise, totalCapitalPaise);

  return (
    <main className="relative mx-auto flex w-full max-w-6xl flex-col gap-3 sm:gap-4 pb-24 lg:pb-8" aria-label="Investor portal">
      {/* Subtle Ambient Backdrop Glow so Frosted Glass Edges Pop on Light & Dark Surfaces */}
      <div className="pointer-events-none absolute inset-x-0 -top-6 h-72 -z-10 overflow-hidden opacity-85 dark:opacity-55" aria-hidden="true">
        <div className="absolute -left-10 top-0 h-56 w-56 rounded-full bg-blue-400/18 blur-3xl dark:bg-blue-500/20" />
        <div className="absolute left-1/3 -top-6 h-60 w-60 rounded-full bg-orange-400/16 blur-3xl dark:bg-orange-500/15" />
        <div className="absolute right-0 top-6 h-52 w-52 rounded-full bg-emerald-400/16 blur-3xl dark:bg-emerald-500/15" />
      </div>

      {/* Formal Header + Desktop/Tablet Frosted Segmented Navigation */}
      <header className="virms-glass-card rounded-[22px] px-3.5 py-2.5 sm:px-5 sm:py-3 flex flex-col gap-2.5">
        <div className="flex items-center justify-between gap-2">
          <div className="min-w-0">
            <p className="text-[10px] font-bold uppercase tracking-widest text-blue-600 dark:text-blue-400 truncate">
              {pageTitle}
            </p>
            <h1 className="truncate text-base font-extrabold tracking-tight text-gray-950 dark:text-white sm:text-xl">
              Hi, {profile.name}
            </h1>
          </div>

          <div className="flex items-center gap-1.5 shrink-0">
            <WebPushToggle
              roleScope="investor"
              companyId={currentCompany?.id}
              authenticated={status === 'authenticated'}
            />
            <button
              type="button"
              onClick={() => void refresh()}
              disabled={profileQuery.isFetching}
              aria-label={t('common.refresh')}
              className="virms-glass-pill inline-flex h-8 sm:h-9 items-center gap-1.5 rounded-full px-3 text-[11px] font-bold text-gray-800 hover:bg-white disabled:opacity-50 dark:text-gray-100 cursor-pointer transition"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${profileQuery.isFetching ? 'animate-spin' : ''}`} />
              <span className="hidden sm:inline">{t('common.refresh')}</span>
            </button>
          </div>
        </div>

        {onNavigateRoute && (
          <nav
            aria-label="Investor portal sections"
            className="hidden md:flex items-center gap-1.5 border-t border-black/5 pt-2 dark:border-white/10 overflow-x-auto hide-scrollbar"
          >
            {NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const active = routeKey === item.key;
              return (
                <button
                  key={item.key}
                  type="button"
                  onClick={() => goTo(item.key)}
                  className={`inline-flex h-8 shrink-0 items-center gap-1.5 rounded-full px-3.5 text-xs font-bold transition cursor-pointer ${
                    active
                      ? 'bg-[#18181b] text-white shadow-sm dark:bg-white dark:text-black'
                      : 'text-gray-600 hover:bg-white/75 hover:text-gray-950 dark:text-gray-300 dark:hover:bg-zinc-800/80 dark:hover:text-white'
                  }`}
                >
                  <Icon className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{trNav(item.key) || item.shortLabel}</span>
                </button>
              );
            })}
          </nav>
        )}
      </header>

      {/* OVERVIEW BENTO DASHBOARD (NO EXIT & SETTLEMENT HERE) */}
      {showOverview && (
        <div className="space-y-3 sm:space-y-3.5">
          {/* Row 1: Hero (6 cols) + Profit Card (3 cols) + Committed/Loss Card (3 cols) */}
          <div className="grid grid-cols-1 gap-3 lg:grid-cols-12">
            {/* C1: Hero Ledger Card */}
            <section className="virms-glass-card relative overflow-hidden rounded-[24px] p-4 sm:p-5 lg:col-span-6 flex flex-col justify-between">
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
                <p className="text-3xl sm:text-4xl font-extrabold tracking-tight tabular-nums text-gray-950 dark:text-white">
                  {money(fund.ledger_available_amount)}
                </p>
              </div>

              <p className="text-xs text-gray-600 dark:text-gray-300 mb-3">
                {t('inv.fundCredited')}: <strong className="tabular-nums text-gray-950 dark:text-white">{money(fund.credit_total)}</strong>
              </p>

              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => goTo('Stock / Investor')}
                  className="rounded-full bg-blue-600 hover:bg-blue-700 px-3.5 py-1.5 text-[11px] font-bold text-white shadow-sm transition cursor-pointer"
                >
                  {t('inv.activeVehicles')} ({profile.vehicles.length})
                </button>
                <button
                  type="button"
                  onClick={() => goTo('Investor Profit & Interim')}
                  className="rounded-full bg-[#18181b] hover:bg-black px-3.5 py-1.5 text-[11px] font-bold text-white shadow-sm dark:bg-white dark:text-black cursor-pointer transition"
                >
                  {t('inv.profitTitle')}
                </button>
                <button
                  type="button"
                  onClick={() => goTo('Investor Fund')}
                  className="virms-glass-pill rounded-full hover:bg-white px-3.5 py-1.5 text-[11px] font-bold text-gray-800 dark:text-gray-100 cursor-pointer transition"
                >
                  {t('inv.fundTitle')}
                </button>
              </div>
            </section>

            {/* Phone/Tablet 2-col pair / Desktop 3+3 cols */}
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:col-span-6">
              {/* C2: Green Profit Card */}
              <section className="virms-glass-card rounded-[24px] p-4 sm:p-5 flex flex-col justify-between">
                <div className="flex items-center justify-between gap-2 min-w-0">
                  <div className="flex items-center gap-2 min-w-0">
                    <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-xl bg-emerald-500 text-white shadow-xs">
                      <TrendingUp className="h-3.5 w-3.5" />
                    </span>
                    <span className="truncate text-xs font-bold text-gray-800 dark:text-gray-100">{t('inv.grossProfit')}</span>
                  </div>
                  <span className="shrink-0 rounded-full bg-emerald-500/12 px-2 py-0.5 text-[10px] font-bold text-emerald-700 ring-1 ring-emerald-500/20 dark:bg-emerald-500/20 dark:text-emerald-300">
                    {profile.profit_periods.length} Periods
                  </span>
                </div>
                <div className="my-2.5 sm:my-3">
                  <p className="text-2xl sm:text-[26px] font-extrabold tracking-tight tabular-nums text-gray-950 dark:text-white">
                    {money(aggregates.grossProfitText)}
                  </p>
                </div>
                <div className="grid grid-cols-2 gap-2 border-t border-black/6 pt-2.5 text-[11px] dark:border-white/10">
                  <div className="min-w-0">
                    <div className="truncate text-[10px] text-gray-500 dark:text-gray-400">{t('inv.dealProfitPaid')}</div>
                    <div className="mt-0.5 font-extrabold tabular-nums text-gray-950 dark:text-white">{money(aggregates.dealProfitPaidText)}</div>
                  </div>
                  <div className="min-w-0">
                    <div className="truncate text-[10px] text-gray-500 dark:text-gray-400">{t('inv.interimPaid')}</div>
                    <div className="mt-0.5 font-extrabold tabular-nums text-gray-950 dark:text-white">{money(aggregates.interimPaidText)}</div>
                  </div>
                </div>
              </section>

              {/* C3: Committed & Loss Card */}
              <section className="virms-glass-card rounded-[24px] p-4 sm:p-5 flex flex-col justify-between">
                <div className="flex items-center justify-between gap-2 min-w-0">
                  <div className="flex items-center gap-2 min-w-0">
                    <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-xl bg-rose-500 text-white shadow-xs">
                      <PieChart className="h-3.5 w-3.5" />
                    </span>
                    <span className="truncate text-xs font-bold text-gray-800 dark:text-gray-100">{t('inv.committedVehicles')}</span>
                  </div>
                  <span className="shrink-0 rounded-full bg-rose-500/10 px-2 py-0.5 text-[10px] font-bold text-rose-700 ring-1 ring-rose-500/20 dark:bg-rose-500/20 dark:text-rose-300">
                    {profile.vehicles.length} Vehicles
                  </span>
                </div>
                <div className="my-2.5 sm:my-3">
                  <p className="text-2xl sm:text-[26px] font-extrabold tracking-tight tabular-nums text-gray-950 dark:text-white">
                    {money(fund.committed_vehicle_total)}
                  </p>
                </div>
                <div>
                  <div className="h-2 w-full overflow-hidden rounded-full bg-black/6 dark:bg-white/10 flex p-0.5">
                    <div className="h-full rounded-l-full bg-blue-600 transition-all" style={{ width: `${committedPct}%` }} />
                    <div className="h-full rounded-r-full bg-lime-400 transition-all" style={{ width: `${returnedPct}%` }} />
                  </div>
                  <div className="mt-2 flex flex-wrap gap-3 text-[10px] font-semibold text-gray-600 dark:text-gray-300">
                    <span className="flex items-center gap-1.5"><span className="h-2 w-2 rounded-full bg-blue-600" />Active</span>
                    <span className="flex items-center gap-1.5"><span className="h-2 w-2 rounded-full bg-lime-500" />Returned</span>
                  </div>
                </div>
              </section>
            </div>
          </div>

          {/* Mobile Compact Quick Row (Vehicles + Returned + Interim) */}
          <div className="grid grid-cols-3 gap-2 lg:hidden">
            <button
              type="button"
              onClick={() => goTo('Stock / Investor')}
              className="virms-glass-card rounded-2xl p-3 text-left cursor-pointer transition active:scale-[0.98]"
            >
              <div className="text-[10px] font-bold text-gray-500 dark:text-gray-400 truncate">{t('inv.activeVehicles')}</div>
              <div className="mt-1 text-base font-extrabold tabular-nums text-gray-950 dark:text-white">{profile.vehicles.length}</div>
            </button>
            <button
              type="button"
              onClick={() => goTo('Investor Fund')}
              className="virms-glass-card rounded-2xl p-3 text-left cursor-pointer transition active:scale-[0.98]"
            >
              <div className="text-[10px] font-bold text-gray-500 dark:text-gray-400 truncate">{t('inv.principalReturned')}</div>
              <div className="mt-1 text-xs sm:text-sm font-extrabold tabular-nums text-gray-950 dark:text-white truncate">{money(fund.principal_return_total)}</div>
            </button>
            <button
              type="button"
              onClick={() => goTo('Investor Profit & Interim')}
              className="virms-glass-card rounded-2xl p-3 text-left cursor-pointer transition active:scale-[0.98]"
            >
              <div className="text-[10px] font-bold text-gray-500 dark:text-gray-400 truncate">{t('inv.monthlyInterim')}</div>
              <div className="mt-1 text-xs sm:text-sm font-extrabold tabular-nums text-gray-950 dark:text-white truncate">{money(profile.interim.monthly_amount)}</div>
            </button>
          </div>

          {/* Row 2: Dark Frosted Gauge (4 cols) + 6-Month Chart (5 cols) + Right Column (3 cols) */}
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-12">
            {/* C4: Dark Frosted Gauge Card */}
            <section className="virms-glass-dark rounded-[24px] p-4 sm:p-5 text-white lg:col-span-4 flex flex-col justify-between">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold tracking-tight text-zinc-200">{t('inv.capitalUtilization')}</span>
                <span className="rounded-full border border-white/15 bg-white/10 px-2.5 py-0.5 text-[10px] font-bold text-zinc-100 backdrop-blur-md">
                  {aggregates.utilizationPct}%
                </span>
              </div>

              {/* Semi-circular SVG Gauge */}
              <div className="my-3.5 flex flex-col items-center">
                <svg viewBox="0 0 180 100" className="w-44 h-24 overflow-visible" aria-hidden="true">
                  <path
                    d="M 15 90 A 75 75 0 0 1 165 90"
                    fill="none"
                    stroke="rgba(255,255,255,0.12)"
                    strokeWidth="12"
                    strokeLinecap="round"
                  />
                  <path
                    d="M 15 90 A 75 75 0 0 1 165 90"
                    fill="none"
                    stroke="#3B82F6"
                    strokeWidth="12"
                    strokeLinecap="round"
                    strokeDasharray="235.6"
                    strokeDashoffset={235.6 - (235.6 * aggregates.utilizationPct) / 100}
                  />
                </svg>
                <div className="-mt-10 text-center">
                  <div className="text-lg font-extrabold tabular-nums">{money(fund.committed_vehicle_total)}</div>
                  <div className="text-[10px] text-zinc-400">/ {money(fund.credit_total)}</div>
                </div>
              </div>

              <div className="rounded-2xl border border-white/10 bg-white/[0.06] p-3 text-xs backdrop-blur-md">
                <div className="flex items-center justify-between">
                  <span className="text-zinc-300">{t('inv.monthlyInterim')}</span>
                  <strong className="tabular-nums text-white">{money(profile.interim.monthly_amount)}</strong>
                </div>
                <div className="mt-1.5 flex items-center justify-between text-[10px] text-zinc-400">
                  <span>{profile.interim.payout_status.replaceAll('_', ' ')}</span>
                  {profile.interim.due_total && moneyPaise(profile.interim.due_total) > 0n && (
                    <span className="font-bold text-lime-400">Due {money(profile.interim.due_total)}</span>
                  )}
                </div>
              </div>
            </section>

            {/* C5: 6-Month Payout Bar Chart */}
            <section className="virms-glass-card rounded-[24px] p-4 sm:p-5 lg:col-span-5 flex flex-col justify-between">
              <div className="flex items-center justify-between gap-2 mb-3">
                <h2 className="text-xs font-extrabold tracking-tight text-gray-900 dark:text-white">{t('inv.payoutOverview')}</h2>
                <span className="virms-glass-pill rounded-full px-2.5 py-0.5 text-[10px] font-bold text-gray-600 dark:text-gray-300">
                  6M
                </span>
              </div>
              <div className="flex h-40 items-end justify-between gap-2 pt-4">
                {aggregates.monthlyBars.map((bar) => {
                  const pct = Math.max(10, percentOfTotal(bar.totalPaise, maxBarPaise));
                  const hasValue = bar.totalPaise > 0n;
                  return (
                    <div key={bar.key} className="flex flex-1 flex-col items-center gap-1.5 h-full justify-end">
                      <div className="w-full max-w-[38px] flex-1 flex items-end">
                        <div
                          title={`${bar.label}: ${money(paiseToMoneyString(bar.totalPaise))}`}
                          className={`w-full rounded-t-xl transition-all ${
                            hasValue
                              ? 'bg-gradient-to-t from-blue-600 to-blue-400 shadow-sm ring-1 ring-blue-400/30'
                              : 'bg-black/6 dark:bg-white/10'
                          }`}
                          style={{ height: `${hasValue ? pct : 18}%` }}
                        />
                      </div>
                      <span className="text-[10px] font-bold text-gray-500 dark:text-gray-400">{bar.label}</span>
                    </div>
                  );
                })}
              </div>
            </section>

            {/* C6 Banner (Profit Calendar & Interim — NO Exit!) + C7 & C8 Mini Cards */}
            <div className="flex flex-col gap-3 md:col-span-2 lg:col-span-3">
              <section className="virms-glass-card rounded-[24px] p-4 flex flex-col justify-between">
                <div className="flex items-center justify-between gap-2">
                  <span className="rounded-full bg-blue-600 px-2.5 py-0.5 text-[10px] font-bold text-white shadow-xs">
                    {profile.profit_calendar.duration_months ? `${profile.profit_calendar.duration_months}M Calendar` : 'Calendar'}
                  </span>
                  <button
                    type="button"
                    onClick={() => goTo('Investor Profit & Interim')}
                    aria-label={t('inv.profitTitle')}
                    className="flex h-7 w-7 items-center justify-center rounded-full bg-[#18181b] text-white hover:scale-105 transition dark:bg-white dark:text-black cursor-pointer"
                  >
                    <ArrowUpRight className="h-3.5 w-3.5" />
                  </button>
                </div>
                <p className="mt-3 text-sm font-extrabold tracking-tight text-gray-950 dark:text-white">{t('inv.profitCalendar')}</p>
                <p className="mt-0.5 text-[11px] text-gray-500 dark:text-gray-400">
                  {profile.unassigned_result_count > 0
                    ? `${profile.unassigned_result_count} result(s) awaiting review`
                    : profile.profit_period_status.replaceAll('_', ' ').toLowerCase()}
                </p>
              </section>

              <div className="grid grid-cols-2 gap-3 flex-1">
                <button
                  type="button"
                  onClick={() => goTo('Stock / Investor')}
                  className="virms-glass-card rounded-[22px] p-3.5 text-left flex flex-col justify-between hover:border-blue-400/50 transition cursor-pointer"
                >
                  <span className="text-[10px] font-bold text-gray-500 dark:text-gray-400">{t('inv.activeVehicles')}</span>
                  <div className="mt-2 flex items-baseline justify-between">
                    <span className="text-2xl font-extrabold text-gray-950 dark:text-white tabular-nums">{profile.vehicles.length}</span>
                    <span className="text-[10px] font-bold text-emerald-600 dark:text-emerald-400">{soldCount} / {inStockCount}</span>
                  </div>
                </button>
                <button
                  type="button"
                  onClick={() => goTo('Investor Fund')}
                  className="virms-glass-card rounded-[22px] p-3.5 text-left flex flex-col justify-between hover:border-blue-400/50 transition cursor-pointer"
                >
                  <span className="text-[10px] font-bold text-gray-500 dark:text-gray-400">{t('inv.principalReturned')}</span>
                  <div className="mt-2 flex items-baseline justify-between gap-1">
                    <span className="truncate text-sm font-extrabold text-gray-950 dark:text-white tabular-nums">{money(fund.principal_return_total)}</span>
                    <ArrowUpRight className="h-3.5 w-3.5 shrink-0 text-gray-400" />
                  </div>
                </button>
              </div>
            </div>
          </div>

          {/* Row 3: Compact Recent Activity Trigger */}
          <section className="virms-glass-card rounded-[22px] p-4 flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-3">
              <span className="flex h-9 w-9 items-center justify-center rounded-2xl bg-blue-500/12 text-blue-600 ring-1 ring-blue-500/20 dark:bg-blue-500/20 dark:text-blue-400">
                <Clock3 className="h-4 w-4" />
              </span>
              <div>
                <h2 className="text-sm font-extrabold tracking-tight text-gray-950 dark:text-white">{t('inv.recentActivity')}</h2>
                <p className="text-[11px] text-gray-500 dark:text-gray-400">
                  {fundHistoryQuery.data?.pages[0]?.count ?? 0} Fund entries · {interimHistoryQuery.data?.pages[0]?.count ?? 0} Interim entries
                </p>
              </div>
            </div>
            <button
              type="button"
              onClick={() => setRecentModalOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-full bg-[#18181b] hover:bg-black px-4 py-2 text-xs font-bold text-white shadow-sm dark:bg-white dark:text-black cursor-pointer transition"
            >
              <span>{t('dash.viewRecent40')}</span>
              <ArrowUpRight className="h-3.5 w-3.5" />
            </button>
          </section>
        </div>
      )}

      {/* MY STOCK VEHICLES — CRISP FROSTED IMAGE GALLERY + BOTTOM GRADIENT POPUP */}
      {showVehicles && (
        <section className="space-y-3">
          <div className="virms-glass-card flex flex-wrap items-center justify-between gap-2 rounded-2xl px-4 py-2.5">
            <p className="text-xs font-medium text-gray-600 dark:text-gray-300">{t('inv.galleryHint')}</p>
            <span className="virms-glass-pill rounded-full px-3 py-1 text-xs font-bold text-gray-800 dark:text-gray-100">
              {profile.vehicles.length} {t('inv.activeVehicles')}
            </span>
          </div>

          {profile.vehicles.length === 0 ? (
            <div className="virms-glass-card rounded-[24px] p-8 text-center text-xs text-gray-500 dark:text-gray-400">
              No Investor-funded Vehicles are linked to your profile.
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4">
              {profile.vehicles.map((vehicle) => (
                <button
                  key={vehicle.vehicle_id}
                  type="button"
                  onClick={() => setSelectedVehicle(vehicle)}
                  aria-label={`${vehicle.registration} · ${vehicle.model}`}
                  className="group relative overflow-hidden rounded-[22px] virms-glass-card p-1.5 text-left transition hover:-translate-y-0.5 hover:shadow-xl cursor-pointer"
                >
                  <div className="relative overflow-hidden rounded-[16px] ring-1 ring-black/6 dark:ring-white/10">
                    <VehicleImageSlot
                      imageUrl={vehicle.image_url}
                      alt={`${vehicle.registration} · ${vehicle.model}`}
                      size="card"
                      className="!rounded-[16px]"
                    />
                    <div className="flex items-center justify-between gap-2 border-t border-black/5 bg-white/75 px-3 py-2 backdrop-blur-md dark:border-white/10 dark:bg-zinc-900/75">
                      <div className="min-w-0">
                        <p className="truncate text-xs font-extrabold text-gray-950 dark:text-white">{vehicle.registration}</p>
                        <p className="truncate text-[10px] font-medium text-gray-500 dark:text-gray-400">{vehicle.model} · {vehicle.branch_name}</p>
                      </div>
                      <span className="shrink-0 rounded-full bg-black/5 px-2 py-0.5 text-[9px] font-bold uppercase text-gray-700 dark:bg-white/10 dark:text-gray-200">
                        {vehicle.sale_status === 'NOT_SOLD' ? 'In stock' : vehicle.sale_status.replaceAll('_', ' ').toLowerCase()}
                      </span>
                    </div>
                  </div>
                  <span className="sr-only">{vehicle.registration} · {vehicle.model}</span>
                </button>
              ))}
            </div>
          )}
        </section>
      )}

      {/* INVESTOR FUND PAGE */}
      {routeKey === 'Investor Fund' && (
        <div className="space-y-3 sm:space-y-4">
          <section className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-5" aria-label="Fund summary">
            <Metric label="Fund credited" value={money(fund.credit_total)} />
            <Metric label="Principal returned" value={money(fund.principal_return_total)} />
            <Metric label="Committed to vehicles" value={money(fund.committed_vehicle_total)} />
            <Metric label="Usage adjustments" value={money(fund.use_adjustment_total)} />
            <Metric label="Ledger available" value={money(fund.ledger_available_amount)} highlighted className="col-span-2 sm:col-span-1" />
          </section>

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

          <section className="virms-glass-card rounded-[24px] p-4 sm:p-5">
            <SectionTitle icon={<ArrowDownLeft className="h-4 w-4 text-blue-600 dark:text-blue-400" />} title="Fund activity history" count={fundHistoryQuery.data?.pages[0]?.count ?? 0} />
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
                          {activityLabel(entry.activity_type)}{entry.vehicle_registration ? ` · ${entry.vehicle_registration}` : ''}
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
                        {money(entry.amount)}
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
          </section>
        </div>
      )}

      {/* PROFIT & INTERIM PAGE */}
      {routeKey === 'Investor Profit & Interim' && (
        <div className="space-y-3 sm:space-y-4">
          <section className="virms-glass-card rounded-[24px] p-4 sm:p-5 space-y-4">
            <SectionTitle icon={<TrendingUp className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />} title="Profit and Interim" count={profile.vehicle_results.length} />

            <div className="rounded-2xl border border-blue-200/80 bg-blue-50/75 px-3.5 py-2.5 text-[11px] leading-relaxed text-blue-950 backdrop-blur-sm dark:border-blue-800/50 dark:bg-blue-950/35 dark:text-blue-100">
              Vehicle results are grouped by Sale date using your Investor-specific calendar{profile.profit_calendar.duration_months ? ` (${profile.profit_calendar.duration_months} months)` : ''}. Gross Profit, Deal Profit paid, Interim paid, Loss, and applied Loss offset are separate recorded/calculation figures. An Accountant-confirmed snapshot records a reviewed calculation only; it does not establish a payable balance, authorize payment, or close settlement.
            </div>

            <div className="virms-glass-subcard rounded-2xl p-3.5 sm:p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-black/5 pb-2.5 dark:border-white/10">
                <div>
                  <p className="text-[10px] font-bold uppercase tracking-wider text-gray-500 dark:text-gray-400">
                    Profit periods · {profile.profit_period_status.replaceAll('_', ' ').toLowerCase()}
                  </p>
                  <p className="mt-0.5 text-[11px] text-gray-600 dark:text-gray-300">
                    {profile.profit_calendar.start_date ? `Starts ${formatDate(profile.profit_calendar.start_date)} · ${profile.profit_calendar.duration_months} months` : 'Calendar starts after the first Fund credit is recorded.'}
                  </p>
                </div>
              </div>

              {profile.profit_periods.length ? (
                <ul className="space-y-2.5">
                  {profile.profit_periods.map((period) => (
                    <li key={period.period_start} className="rounded-2xl border border-black/6 bg-white/75 p-3 sm:p-3.5 dark:border-white/10 dark:bg-zinc-900/65 space-y-2">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="text-xs font-extrabold text-gray-950 dark:text-white">
                          {formatDate(period.period_start)} – {formatDate(period.period_end)} · {period.result_count} Vehicle results
                        </span>
                        <span className="rounded-full bg-black/5 px-2.5 py-0.5 text-[10px] font-bold uppercase text-gray-600 dark:bg-white/10 dark:text-gray-300">
                          {period.reconciliation_status.replaceAll('_', ' ').toLowerCase()} · {period.paid_status.replaceAll('_', ' ').toLowerCase()}
                        </span>
                      </div>

                      <p className="rounded-xl bg-black/[0.03] px-2.5 py-1.5 text-[11px] font-medium tabular-nums text-gray-800 dark:bg-white/[0.04] dark:text-gray-200">
                        Gross profit {money(period.gross_investor_profit)} · Deal paid {money(period.deal_profit_paid)} · Interim paid {money(period.interim_paid)} · Loss {money(period.investor_loss_share)} · Offset {money(period.loss_offset_applied)}
                      </p>

                      {period.confirmed_snapshot && (
                        <div className="rounded-xl border border-black/6 bg-gray-50/90 px-3 py-2.5 text-[11px] dark:border-white/10 dark:bg-zinc-950/75 space-y-1">
                          <p className="font-bold text-gray-900 dark:text-white">
                            Last Accountant-confirmed calculation: {money(period.confirmed_snapshot.net_position)} · version {period.confirmed_snapshot.version} · {formatDate(period.confirmed_snapshot.confirmed_at)}
                          </p>
                          {period.confirmed_position && (
                            <p className="font-medium text-gray-700 dark:text-gray-300">
                              Confirmed position: {period.confirmed_position.kind.toLowerCase()} {money(period.confirmed_position.amount)} · Repaid/recovered {money(period.confirmed_position.recovery_received)} · Exit paid {money(period.confirmed_position.profit_paid)} · Future profit applied {money(period.confirmed_position.future_profit_applied)}
                            </p>
                          )}
                          {period.reconciliation_status === 'RESTATEMENT_REQUIRED' && period.confirmed_snapshot.pending_restatement_adjustment !== null && (
                            <p className="rounded-lg bg-amber-500/12 px-2 py-1 font-semibold text-amber-800 dark:text-amber-200">
                              Source records changed. Difference awaiting review: {money(period.confirmed_snapshot.pending_restatement_adjustment)}. This is not a payment or deduction.
                            </p>
                          )}
                          <p className="text-[10px] text-gray-500 dark:text-gray-400">
                            {period.confirmed_snapshot.notice ? `${period.confirmed_snapshot.notice} ` : ''}This signed calculation is not a payable or settlement.
                          </p>
                        </div>
                      )}
                      {!period.confirmed_snapshot && <p className="text-[10px] text-gray-500 dark:text-gray-400">Calculation is not yet Accountant-confirmed.</p>}
                    </li>
                  ))}
                </ul>
              ) : <Empty>No period calculation is available yet.</Empty>}
              {profile.unassigned_result_count > 0 && <p className="text-[11px] font-semibold text-amber-700 dark:text-amber-300">{profile.unassigned_result_count} result(s) need Accountant review and are not included.</p>}
            </div>

            <div className="grid gap-3 md:grid-cols-12">
              <div className="virms-glass-subcard rounded-2xl p-3.5 sm:p-4 md:col-span-4 flex flex-col justify-between">
                <div>
                  <p className="text-[10px] font-bold uppercase tracking-wider text-gray-500 dark:text-gray-400">Monthly Interim</p>
                  <p className="mt-1.5 text-xl font-extrabold tabular-nums text-gray-950 dark:text-white">{money(profile.interim.monthly_amount)}</p>
                  <p className="mt-1 text-[11px] text-gray-500 dark:text-gray-400">{profile.interim.status === 'CONFIGURED' ? `Effective ${formatDate(profile.interim.effective_date)}` : 'No current configuration'}</p>
                  <p className="mt-1 text-[11px] font-medium text-gray-700 dark:text-gray-300">
                    Payout: {profile.interim.payout_status.toLowerCase().replaceAll('_', ' ')}
                    {profile.interim.due_total && moneyPaise(profile.interim.due_total) > 0n ? ` · Due ${money(profile.interim.due_total)}` : ''}
                  </p>
                </div>
                {profile.interim.due_items && profile.interim.due_items.length > 0 && (
                  <ul className="mt-3 space-y-1.5 border-t border-black/5 pt-2.5 text-[11px] dark:border-white/10">
                    {profile.interim.due_items.map((item) => (
                      <li key={item.period_month} className="flex items-center justify-between gap-2 rounded-lg bg-black/[0.03] px-2.5 py-1 tabular-nums dark:bg-white/[0.04]">
                        <span className="font-medium">{item.period_label}</span>
                        <span className="font-bold text-amber-700 dark:text-amber-300">Due {money(item.remaining_amount)}</span>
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
                          Investor share {money(result.investor_share_amount)} · offset {money(result.loss_offset_applied)} · paid {money(result.deal_profit_paid)}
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
                      <strong className={`text-xs font-extrabold tabular-nums sm:text-right ${payment.is_reversed ? 'text-gray-400 line-through' : 'text-emerald-700 dark:text-emerald-300'}`}>{money(payment.amount)}</strong>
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
        <section className="virms-glass-card rounded-[24px] p-4 sm:p-5 space-y-4">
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
                Available principal {money(profile.exit_settlement.principal_available)} · Residual confirmed loss {money(profile.exit_settlement.residual_confirmed_loss)}
              </p>
              {profile.exit_settlement.overpayment_dispositions && profile.exit_settlement.overpayment_dispositions.length > 0 && (
                <ul className="space-y-1.5 border-t border-black/5 pt-2.5 text-[11px] dark:border-white/10">
                  {profile.exit_settlement.overpayment_dispositions.map((disp) => (
                    <li key={disp.id} className="rounded-xl bg-black/[0.03] px-3 py-2 dark:bg-white/[0.04]">
                      Restatement overpayment ({disp.disposition.replaceAll('_', ' ').toLowerCase()}): {money(disp.original_amount)} · Repaid {money(disp.repaid_total)} · Remaining open {money(disp.remaining_balance)}
                      {moneyPaise(disp.excess_amount) > 0n ? ` · Excess ${money(disp.excess_amount)} (refunded ${money(disp.refunded_total)}, due back ${money(disp.due_back_remaining)})` : ''}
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

      {/* VEHICLE GALLERY POPUP MODAL (HIGH-CLARITY IMAGE + SMOOTH BOTTOM GRADIENT DETAILS) */}
      {selectedVehicle && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-3 sm:p-6 backdrop-blur-sm"
          role="presentation"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) setSelectedVehicle(null);
          }}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-label={`${selectedVehicle.registration} · ${selectedVehicle.model}`}
            className="relative w-full max-w-2xl overflow-hidden rounded-[26px] border border-white/20 bg-zinc-950 shadow-2xl ring-1 ring-white/10"
          >
            <button
              type="button"
              aria-label={t('common.close')}
              onClick={() => setSelectedVehicle(null)}
              className="absolute right-3 top-3 z-20 flex h-9 w-9 items-center justify-center rounded-full border border-white/20 bg-black/60 text-white backdrop-blur-md hover:bg-black/80 cursor-pointer"
            >
              <X className="h-4 w-4" />
            </button>

            <div className="relative aspect-[4/3] min-h-[260px] w-full bg-zinc-900">
              {selectedVehicle.image_url ? (
                <img
                  src={selectedVehicle.image_url}
                  alt={`${selectedVehicle.registration} · ${selectedVehicle.model}`}
                  className="h-full w-full object-cover"
                />
              ) : (
                <div className="flex h-full w-full flex-col items-center justify-center gap-1.5 pb-16 text-zinc-500">
                  <CarFront className="h-10 w-10 text-[var(--theme-primary)]" />
                  <span className="text-[11px] font-bold">{t('veh.noPhoto')}</span>
                </div>
              )}

              {/* Compact Smooth Bottom Gradient Overlay */}
              <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/95 via-black/75 to-transparent px-4 pb-3.5 pt-8 text-white">
                <div className="flex items-center justify-between gap-2">
                  <div className="min-w-0">
                    <h2 className="truncate text-sm font-extrabold tracking-tight sm:text-base">
                      {selectedVehicle.registration} · {selectedVehicle.model}
                    </h2>
                    <p className="truncate text-[10px] sm:text-[11px] text-zinc-300">
                      Branch: {selectedVehicle.branch_name} · Sale/collection status: {selectedVehicle.sale_status.replaceAll('_', ' ').toLowerCase()}
                    </p>
                  </div>
                  <span className="shrink-0 rounded-full border border-white/20 bg-white/15 px-2.5 py-0.5 text-[9px] font-bold uppercase backdrop-blur-md">
                    {selectedVehicle.confirmed_result_status.replaceAll('_', ' ').toLowerCase()}
                  </span>
                </div>

                {selectedVehicle.confirmed_result && (
                  <div className="mt-2.5 grid grid-cols-3 gap-2 rounded-xl border border-white/15 bg-white/10 px-3 py-2 text-[11px] backdrop-blur-md">
                    <div>
                      <div className="text-[9px] text-zinc-300">{t('inv.investorShare')}</div>
                      <div className="font-extrabold tabular-nums">{money(selectedVehicle.confirmed_result.investor_share_amount)}</div>
                    </div>
                    <div>
                      <div className="text-[9px] text-zinc-300">{t('inv.dealProfitPaid')}</div>
                      <div className="font-extrabold tabular-nums">{money(selectedVehicle.confirmed_result.deal_profit_paid)}</div>
                    </div>
                    <div>
                      <div className="text-[9px] text-zinc-300">{t('inv.lossOffset')}</div>
                      <div className="font-extrabold tabular-nums">{money(selectedVehicle.confirmed_result.loss_offset_applied)}</div>
                    </div>
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* RECENT ACTIVITY 40-RECORD MODAL */}
      {recentModalOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/55 p-3 sm:p-6 backdrop-blur-xs"
          role="presentation"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) setRecentModalOpen(false);
          }}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-label={t('inv.recentActivity')}
            className="virms-glass-card flex max-h-[85vh] w-full max-w-3xl flex-col overflow-hidden rounded-[24px] p-4 sm:p-5 shadow-2xl"
          >
            <div className="mb-3 flex items-center justify-between border-b border-black/6 pb-3 dark:border-white/10">
              <h2 className="text-base font-extrabold text-gray-950 dark:text-white">{t('inv.recentActivity')}</h2>
              <button type="button" aria-label={t('common.close')} onClick={() => setRecentModalOpen(false)} className="rounded-full p-1.5 text-gray-500 hover:bg-black/5 dark:hover:bg-white/10 cursor-pointer">
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="overflow-y-auto space-y-2 pr-1">
              {fundHistory.slice(0, 40).map((entry) => (
                <div key={`${entry.activity_type}:${entry.id}`} className="virms-glass-subcard flex items-center justify-between gap-2 rounded-xl px-3.5 py-2.5 text-xs">
                  <div className="min-w-0">
                    <p className="font-bold truncate text-gray-950 dark:text-white">{activityLabel(entry.activity_type)}{entry.vehicle_registration ? ` · ${entry.vehicle_registration}` : ''}</p>
                    <p className="text-[10px] text-gray-500 dark:text-gray-400">{formatDate(entry.effective_at)} · {entry.branch_name}</p>
                  </div>
                  <strong className="tabular-nums shrink-0 text-gray-950 dark:text-white">{money(entry.amount)}</strong>
                </div>
              ))}
              {fundHistory.length === 0 && <Empty>No Fund credits, returns, or Vehicle commitments are recorded.</Empty>}
            </div>
          </div>
        </div>
      )}

      {/* PHONE & TABLET FLOATING BOTTOM NAV BAR (< 768px) — Segmented top bar handles md+ */}
      {onNavigateRoute && (
        <nav
          aria-label="Mobile floating navigation"
          className="fixed inset-x-3 bottom-3 z-40 mx-auto flex max-w-md items-center justify-around rounded-full border border-white/25 bg-[#18181b]/90 px-2 py-1.5 text-white shadow-2xl ring-1 ring-black/20 backdrop-blur-xl md:hidden"
        >
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = routeKey === item.key;
            return (
              <button
                key={item.key}
                type="button"
                onClick={() => goTo(item.key)}
                className={`flex flex-col items-center gap-0.5 rounded-full px-3 py-1 text-[10px] font-bold transition cursor-pointer ${
                  active ? 'bg-white text-black shadow-xs' : 'text-zinc-300 hover:text-white'
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                <span>{item.shortLabel}</span>
              </button>
            );
          })}
        </nav>
      )}
    </main>
  );
};

function Metric({ label, value, highlighted = false, className = '' }: { label: string; value: string; highlighted?: boolean; className?: string }) {
  return (
    <div className={`virms-glass-card rounded-2xl p-3.5 ${highlighted ? 'ring-1 ring-blue-500/25 dark:ring-blue-400/25' : ''} ${className}`}>
      <p className="text-[10px] font-bold uppercase tracking-wider text-gray-500 dark:text-gray-400">{label}</p>
      <p className={`mt-1.5 text-base sm:text-lg font-extrabold tabular-nums ${highlighted ? 'text-blue-700 dark:text-blue-300' : 'text-gray-950 dark:text-white'}`}>{value}</p>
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
    PRINCIPAL_RETURN: 'Principal returned',
    VEHICLE_COMMITMENT: 'Committed to Vehicle',
    COMMITMENT_ADJUSTMENT: 'Vehicle commitment corrected',
    CAPITAL_RECOVERY: 'Capital recovered from sale',
    PRINCIPAL_REFUND_DEBIT: 'Buyer principal refund reversal',
    EXIT_LOSS_ALLOCATION: 'Applied to Exit loss',
    CREDIT_ATTRIBUTION_IN: 'Fund credit transferred in',
    CREDIT_ATTRIBUTION_OUT: 'Fund credit transferred out',
  };
  return labels[type];
}

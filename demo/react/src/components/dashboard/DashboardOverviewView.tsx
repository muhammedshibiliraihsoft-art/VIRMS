import React, { useState } from 'react';
import { ArrowUpRight, Clock3, Layers, Wallet, Wrench, X } from 'lucide-react';
import { useQuery } from '@tanstack/react-query';
import { PrimaryBalanceCard } from '../PrimaryBalanceCard';
import { MetricGrid } from '../MetricCard';
import { PerformanceChart } from '../PerformanceChart';
import { InvestorUtilizationCard } from '../InvestorUtilizationCard';
import { RecentActivityTable } from '../RecentActivityTable';
import { useLanguage } from '../../i18n/LanguageContext';
import { ActivityItem } from '../../types';
import { useAuth } from '../../auth/AuthContext';
import { hasCompanyBranchReadRole, useCompanyModuleStates } from '../../api/queries';
import { phase5Api } from '../../api/phase5Api';
import { garageApi } from '../../api/garageApi';
import { queryKeys } from '../../api/queryKeys';
import { useAccountingEvents, useAccountingMonthlyTrend } from '../../api/accountingQueries';
import { accountingAccounts, PendingConfirmationItem } from '../../api/accountingApi';
import { PendingConfirmationsCard } from './PendingConfirmationsCard';

interface DashboardOverviewViewProps {
  onRecordReceipt: () => void;
  onNewSale: () => void;
  onOpenAccounts?: () => void;
  onSelectRoute?: (routeKey: string) => void;
  onSelectPendingItem?: (item: PendingConfirmationItem) => void;
  onSelectActivity: (item: ActivityItem) => void;
}

export const DashboardOverviewView: React.FC<DashboardOverviewViewProps> = ({
  onRecordReceipt,
  onNewSale,
  onOpenAccounts,
  onSelectRoute,
  onSelectPendingItem,
  onSelectActivity,
}) => {
  const { status, user, currentCompany } = useAuth();
  const { t } = useLanguage();
  const [recentModalOpen, setRecentModalOpen] = useState(false);
  const moduleStates = useCompanyModuleStates();
  const garageEnabled = moduleStates.isSuccess && moduleStates.data.modules.some((row) => row.code === 'garage' && row.state === 'enabled');
  const vehicleEnabled = moduleStates.isSuccess && moduleStates.data.modules.some((row) => row.code === 'vehicle_management' && row.state === 'enabled');
  const investmentEnabled = moduleStates.isSuccess && moduleStates.data.modules.some((row) => row.code === 'investment' && row.state === 'enabled');
  const canReadCompanyData = status === 'authenticated' && Boolean(currentCompany) && hasCompanyBranchReadRole(user);
  const companyId = currentCompany?.id;
  const userId = user?.id;
  const hasCompanyWideAccountingRole = Boolean(currentCompany?.company_wide_roles.some((role) => ['owner', 'accountant'].includes(role)));
  const soleAuthorizedBranchId = currentCompany && !currentCompany.branches_truncated && currentCompany.branches.length === 1
    ? currentCompany.branches[0].id
    : undefined;
  const canReadAnnualAccountingResult = hasCompanyWideAccountingRole || Boolean(soleAuthorizedBranchId);

  const vehicleSummaryQuery = useQuery({
    queryKey: userId && companyId ? ['companies', userId, companyId, 'vehicle-management', 'operational-summary'] : ['dashboard', 'vehicles', 'unavailable'],
    queryFn: ({ signal }) => {
      if (!companyId) throw new Error('A single authorized Company context is required.');
      return phase5Api.operationalSummary(companyId, {}, signal);
    },
    enabled: canReadCompanyData && vehicleEnabled,
    retry: false,
  });
  const garageJobsQuery = useQuery({
    queryKey: userId && companyId ? ['garage', userId, companyId, 'jobs', 'dashboard-summary'] : ['dashboard', 'garage-jobs', 'unavailable'],
    queryFn: ({ signal }) => {
      if (!companyId) throw new Error('A single authorized Company context is required.');
      return garageApi.jobSummary(companyId, undefined, signal);
    },
    enabled: canReadCompanyData && garageEnabled,
    retry: false,
  });
  const fundSummaryQuery = useQuery({
    queryKey: userId && companyId ? queryKeys.phase5.fundSummary(userId, companyId) : ['dashboard', 'fund-summary', 'unavailable'],
    queryFn: ({ signal }) => {
      if (!companyId) throw new Error('A single authorized Company context is required.');
      return phase5Api.fundSummary(companyId, {}, signal);
    },
    enabled: canReadCompanyData && investmentEnabled,
    retry: false,
  });
  const accountingTrendQuery = useAccountingMonthlyTrend({
    branchId: hasCompanyWideAccountingRole ? undefined : soleAuthorizedBranchId,
    enabled: canReadAnnualAccountingResult,
  });
  const accountsQuery = useQuery({
    queryKey: userId && companyId ? queryKeys.accountingAccounts(userId, companyId) : ['dashboard', 'cash-bank-accounts', 'unavailable'],
    queryFn: ({ signal }) => {
      if (!companyId) throw new Error('A single authorized Company context is required.');
      return accountingAccounts(companyId, signal);
    },
    enabled: canReadAnnualAccountingResult,
    retry: false,
  });
  const accountingEventsQuery = useAccountingEvents({ page: 1 });
  const accountingEventsPage2Query = useAccountingEvents({ page: 2, enabled: recentModalOpen });
  const fundPosition = fundSummaryQuery.data ? {
    used: Number(fundSummaryQuery.data.used_total),
    available: Number(fundSummaryQuery.data.available_amount),
    reserved: Number(fundSummaryQuery.data.reserved_amount),
  } : undefined;

  const mapEvent = (event: NonNullable<typeof accountingEventsQuery.data>['results'][number]): ActivityItem => ({
    id: event.id,
    code: event.source_reference || '—',
    title: event.event_type.replaceAll('_', ' '),
    subtitle: event.description || event.branch_name || 'Accounting event',
    amount: Number(event.amount) * event.effect_sign,
    status: event.reversal_of_id ? 'Reversal' : event.replaces_event_id ? 'Correction' : 'Recorded',
    statusVariant: event.reversal_of_id ? 'warning' : 'info',
    date: event.effective_at,
    type: 'accounting',
  });
  const activities = (accountingEventsQuery.data?.results ?? []).map(mapEvent);
  const recent40Activities = [
    ...activities,
    ...(accountingEventsPage2Query.data?.results ?? []).map(mapEvent),
  ].slice(0, 40);

  return (
    <div className="space-y-2.5 animate-in fade-in duration-150">
      {/* Top Row: Primary Balance + Top Metrics + Income Chart (Image 1 Exact Composition) */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-2.5 items-stretch">
        {/* Top Left: Primary Balance & Quick Actions (col-span-3) */}
        <div className="lg:col-span-3 min-w-0 flex flex-col">
          <PrimaryBalanceCard
            accounts={accountsQuery.data}
            isLoading={accountsQuery.isLoading}
            hasError={accountsQuery.isError || (!accountsQuery.data && !accountsQuery.isLoading)}
            onRecordReceipt={onRecordReceipt}
            onNewSale={onNewSale}
            onOpenAccounts={onOpenAccounts}
          />
        </div>

        {/* Top Middle: 4 Operational Metrics (col-span-4) */}
        <div className="lg:col-span-4 min-w-0 flex flex-col">
          <MetricGrid
            vehicleCount={vehicleSummaryQuery.data?.vehicle_count ?? null}
            soldVehicleCount={vehicleSummaryQuery.data?.sold_vehicle_count ?? null}
            buyerReceivable={vehicleSummaryQuery.data ? Number(vehicleSummaryQuery.data.buyer_receivable) : null}
            openJobsCount={garageJobsQuery.data?.open_jobs ?? null}
            vehiclesLoading={moduleStates.isLoading || vehicleSummaryQuery.isLoading}
            vehiclesError={!vehicleEnabled || vehicleSummaryQuery.isError || (!vehicleSummaryQuery.data && !vehicleSummaryQuery.isLoading)}
            garageLoading={moduleStates.isLoading || garageJobsQuery.isLoading}
            garageError={!garageEnabled || garageJobsQuery.isError || (!garageJobsQuery.data && !garageJobsQuery.isLoading)}
          />
        </div>

        {/* Top Right: Performance Chart (col-span-5) */}
        <div className="lg:col-span-5 min-w-0 flex flex-col">
          <PerformanceChart
            points={accountingTrendQuery.isError ? null : accountingTrendQuery.data?.monthly_trend.map((point) => ({
              label: point.label,
              income: Number(point.income_amount),
              expense: Number(point.expense_amount),
            })) ?? null}
            isLoading={accountingTrendQuery.isLoading}
            hasError={accountingTrendQuery.isError || (!accountingTrendQuery.data && !accountingTrendQuery.isLoading)}
          />
        </div>
      </div>

      {/* Two-Pool Split + Pending Confirmations: Compact Single Row on Desktop */}
      {hasCompanyWideAccountingRole ? (
        <TwoPoolSplitSection
          onSelectRoute={onSelectRoute}
          sideCard={
            canReadAnnualAccountingResult ? (
              <PendingConfirmationsCard
                compact
                className="h-full"
                branchId={undefined}
                onSelectItem={(item) => {
                  if (onSelectPendingItem) {
                    onSelectPendingItem(item);
                  } else if (onSelectRoute) {
                    onSelectRoute(item.target_route);
                  }
                }}
              />
            ) : undefined
          }
        />
      ) : (
        canReadAnnualAccountingResult && (
          <PendingConfirmationsCard
            branchId={soleAuthorizedBranchId}
            onSelectItem={(item) => {
              if (onSelectPendingItem) {
                onSelectPendingItem(item);
              } else if (onSelectRoute) {
                onSelectRoute(item.target_route);
              }
            }}
          />
        )
      )}

      {/* Preserve the reference Dashboard lower row: fund position beside activity. */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-3 items-start">
        <div className="lg:col-span-3 min-w-0">
          <InvestorUtilizationCard
            totalUsed={fundPosition?.used}
            availableAmount={fundPosition?.available}
            reservedAmount={fundPosition?.reserved}
            isLoading={moduleStates.isLoading || fundSummaryQuery.isLoading}
            hasError={!investmentEnabled || fundSummaryQuery.isError}
          />
        </div>
        <div className="lg:col-span-9 min-w-0">
          <div className="virms-glass-card rounded-[22px] p-4 flex flex-col justify-between">
            <div className="flex flex-wrap items-center justify-between gap-2 mb-2.5">
              <div className="flex items-center gap-2">
                <div className="w-7 h-7 rounded-full bg-[var(--theme-primary-soft)] text-[var(--theme-primary)] flex items-center justify-center">
                  <Clock3 className="w-3.5 h-3.5" />
                </div>
                <div>
                  <h3 className="text-sm font-bold text-gray-950 dark:text-white leading-tight">
                    {t('dash.recentActivities')}
                  </h3>
                  <p className="text-[11px] text-gray-500 dark:text-gray-400">
                    {accountingEventsQuery.data ? `${Math.min(40, accountingEventsQuery.data.count)} / ${accountingEventsQuery.data.count}` : '40'}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setRecentModalOpen(true)}
                className="inline-flex items-center gap-1.5 rounded-full bg-[#18181b] hover:bg-black dark:bg-white dark:text-black dark:hover:bg-gray-100 text-white px-3.5 py-1.5 text-[11px] font-bold transition cursor-pointer shadow-xs"
              >
                <span>{t('dash.viewRecent40')}</span>
                <ArrowUpRight className="w-3.5 h-3.5" />
              </button>
            </div>

            {accountingEventsQuery.isLoading ? (
              <p className="text-xs text-gray-500 py-2" role="status">{t('common.loading')}</p>
            ) : accountingEventsQuery.isError ? (
              <p className="text-xs text-amber-700 dark:text-amber-300 py-2">{t('common.unavailable')}</p>
            ) : activities.length === 0 ? (
              <p className="text-xs text-gray-500 py-2">No recorded activities.</p>
            ) : (
              <div className="divide-y divide-[#f0eae4] dark:divide-zinc-800/80">
                {activities.slice(0, 2).map((act) => (
                  <button
                    key={act.id}
                    type="button"
                    onClick={() => setRecentModalOpen(true)}
                    className="w-full py-1.5 flex items-center justify-between gap-3 text-left hover:bg-black/[0.02] dark:hover:bg-white/[0.02] rounded-lg px-1.5 transition cursor-pointer"
                  >
                    <div className="min-w-0 flex items-center gap-2">
                      <span className="text-[11px] font-bold text-gray-900 dark:text-white truncate max-w-[180px] sm:max-w-[260px]">
                        {act.code}
                      </span>
                      <span className="rounded-full bg-[var(--theme-primary-soft)] px-2 py-0.5 text-[9px] font-bold text-[var(--theme-primary)] shrink-0">
                        {act.title}
                      </span>
                    </div>
                    <div className="flex items-center gap-3 shrink-0 tabular-nums">
                      <span className="text-xs font-extrabold text-gray-950 dark:text-white">
                        ₹{Math.abs(act.amount).toLocaleString('en-IN')}
                      </span>
                      <span className="text-[10px] text-gray-500 hidden sm:inline">
                        {new Date(act.date).toLocaleDateString('en-IN')}
                      </span>
                    </div>
                  </button>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>

      {recentModalOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-3 sm:p-6 backdrop-blur-[2px]"
          role="presentation"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) setRecentModalOpen(false);
          }}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-label={t('dash.recent40Title')}
            className="w-full max-w-5xl max-h-[85vh] flex flex-col rounded-xl border border-gray-200 dark:border-zinc-800 bg-white dark:bg-zinc-900 shadow-2xl overflow-hidden"
          >
            <div className="flex items-center justify-between gap-2 px-5 py-3.5 border-b border-gray-200 dark:border-zinc-800 bg-gray-50/70 dark:bg-zinc-900/90">
              <h2 className="text-sm sm:text-base font-bold tracking-tight text-gray-950 dark:text-white">
                {t('dash.recent40Title')}
              </h2>
              <button
                type="button"
                aria-label={t('common.close')}
                onClick={() => setRecentModalOpen(false)}
                className="rounded-lg p-1.5 text-gray-500 hover:bg-gray-200/70 hover:text-gray-900 dark:hover:bg-zinc-800 dark:hover:text-white transition cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="flex-1 overflow-y-auto hide-scrollbar">
              <RecentActivityTable
                activities={recent40Activities}
                onSelectActivity={onSelectActivity}
                isLoading={accountingEventsQuery.isLoading || accountingEventsPage2Query.isLoading}
                hasError={accountingEventsQuery.isError}
                embedded
              />
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

function formatPoolInr(value: string | null | undefined): string {
  if (value === null || value === undefined || value === '') return 'Unavailable';
  const num = Number(value);
  if (!Number.isFinite(num)) return 'Unavailable';
  return new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    maximumFractionDigits: num % 1 === 0 ? 0 : 2,
  }).format(num);
}

function sumPoolAmounts(a: string | null | undefined, b: string | null | undefined): string | null {
  if (a === null || a === undefined || b === null || b === undefined) return null;
  const numA = Number(a);
  const numB = Number(b);
  if (!Number.isFinite(numA) || !Number.isFinite(numB)) return null;
  return (numA + numB).toFixed(2);
}

export const TwoPoolSplitSection: React.FC<{
  onSelectRoute?: (routeKey: string) => void;
  sideCard?: React.ReactNode;
}> = ({ onSelectRoute, sideCard }) => {
  const { status, user, currentCompany } = useAuth();
  const moduleStates = useCompanyModuleStates();
  const investmentEnabled = moduleStates.isSuccess && moduleStates.data.modules.some((row) => row.code === 'investment' && row.state === 'enabled');
  const garageEnabled = moduleStates.isSuccess && moduleStates.data.modules.some((row) => row.code === 'garage' && row.state === 'enabled');
  const canReadCompanyData = status === 'authenticated' && Boolean(currentCompany) && hasCompanyBranchReadRole(user);
  const companyId = currentCompany?.id;
  const userId = user?.id;

  const investorPoolQuery = useQuery({
    queryKey: userId && companyId ? ['companies', userId, companyId, 'investment', 'pool-summary'] : ['dashboard', 'investor-pool-summary', 'unavailable'],
    queryFn: ({ signal }) => {
      if (!companyId) throw new Error('A single authorized Company context is required.');
      return phase5Api.investorPoolSummary(companyId, signal);
    },
    enabled: canReadCompanyData && investmentEnabled,
    retry: false,
  });

  const companyPoolQuery = useQuery({
    queryKey: userId && companyId ? ['companies', userId, companyId, 'garage', 'company-pool-summary'] : ['dashboard', 'company-pool-summary', 'unavailable'],
    queryFn: ({ signal }) => {
      if (!companyId) throw new Error('A single authorized Company context is required.');
      return garageApi.companyPoolSummary(companyId, signal);
    },
    enabled: canReadCompanyData && garageEnabled,
    retry: false,
  });

  const inv = investorPoolQuery.data;
  const comp = companyPoolQuery.data;
  const garageCostsAndLabour = comp ? sumPoolAmounts(comp.garage_direct_costs_total, comp.labour_paid_total) : null;
  const netResultNum = comp ? Number(comp.net_accounting_result) : 0;

  const hasSideCard = Boolean(sideCard);

  return (
    <section
      aria-label="Two-Pool Split"
      className={
        hasSideCard
          ? 'grid grid-cols-1 xl:grid-cols-12 gap-2.5 items-stretch'
          : 'grid grid-cols-1 lg:grid-cols-2 gap-2.5 items-stretch'
      }
    >
      {/* Card 1: Investor Pool (Stock & Capital) — ZERO Company Running Capital */}
      <div
        className={`${
          hasSideCard ? 'xl:col-span-4' : ''
        } virms-glass-card rounded-[18px] p-3.5 flex flex-col justify-start gap-2.5 min-w-0`}
      >
        <div className="flex items-start justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <div className="w-7 h-7 rounded-full bg-blue-500/12 text-blue-600 dark:text-blue-400 flex items-center justify-center shrink-0">
              <Wallet className="w-3.5 h-3.5" />
            </div>
            <div className="min-w-0">
              <h3 className="text-xs sm:text-sm font-bold text-gray-950 dark:text-white truncate">
                Investor Pool (Stock &amp; Capital)
              </h3>
              <p className="text-[10px] sm:text-[11px] text-gray-500 dark:text-gray-400 truncate">
                Investor funds, stock vehicles &amp; buyer receivables
              </p>
            </div>
          </div>
          <div className="flex items-center gap-1 shrink-0">
            {inv && (
              <span className="rounded-full bg-blue-500/10 px-2 py-0.5 text-[10px] font-bold text-blue-700 dark:text-blue-300 whitespace-nowrap">
                {inv.active_investor_count} Investors
              </span>
            )}
            {onSelectRoute && (
              <button
                type="button"
                onClick={() => onSelectRoute('Investor Fund')}
                className="inline-flex items-center gap-0.5 rounded-full border border-[#e2d8ce] bg-white px-2 py-0.5 text-[10px] font-bold text-gray-700 hover:bg-gray-50 dark:border-zinc-700 dark:bg-zinc-900 dark:text-gray-200 cursor-pointer whitespace-nowrap"
              >
                Open <ArrowUpRight className="h-3 w-3" />
              </button>
            )}
          </div>
        </div>

        {moduleStates.isLoading || investorPoolQuery.isLoading ? (
          <p className="text-xs text-gray-500 py-2" role="status">Loading Investor Pool...</p>
        ) : !investmentEnabled || investorPoolQuery.isError || !inv ? (
          <p className="text-xs text-amber-700 dark:text-amber-300 py-2">Investor Pool summary unavailable.</p>
        ) : (
          <div className="space-y-2.5">
            <div className={`grid grid-cols-2 ${hasSideCard ? '' : 'sm:grid-cols-4'} gap-2`}>
              <div className="rounded-xl bg-black/[0.03] dark:bg-white/[0.04] p-2">
                <div className="text-[10px] font-semibold text-gray-500 dark:text-gray-400">Credited</div>
                <div className="text-xs sm:text-sm font-extrabold tabular-nums text-gray-950 dark:text-white mt-0.5">
                  {formatPoolInr(inv.credit_total)}
                </div>
              </div>
              <div className="rounded-xl bg-black/[0.03] dark:bg-white/[0.04] p-2">
                <div className="text-[10px] font-semibold text-gray-500 dark:text-gray-400">Deployed in Stock</div>
                <div className="text-xs sm:text-sm font-extrabold tabular-nums text-gray-950 dark:text-white mt-0.5">
                  {formatPoolInr(inv.used_total)}
                </div>
              </div>
              <div className="rounded-xl bg-black/[0.03] dark:bg-white/[0.04] p-2">
                <div className="text-[10px] font-semibold text-gray-500 dark:text-gray-400">Available</div>
                <div className="text-xs sm:text-sm font-extrabold tabular-nums text-emerald-700 dark:text-emerald-400 mt-0.5">
                  {formatPoolInr(inv.available_amount)}
                </div>
              </div>
              <div className="rounded-xl bg-black/[0.03] dark:bg-white/[0.04] p-2">
                <div className="text-[10px] font-semibold text-gray-500 dark:text-gray-400">Profit Payable</div>
                <div className="text-xs sm:text-sm font-extrabold tabular-nums text-gray-950 dark:text-white mt-0.5">
                  {formatPoolInr(inv.investor_profit_payable)}
                </div>
              </div>
            </div>

            <div className="grid grid-cols-2 gap-2 pt-2 border-t border-gray-100 dark:border-zinc-800/80 text-xs">
              <div>
                <div className="text-[10px] font-semibold text-gray-500 dark:text-gray-400">Stock Unsold / Sold</div>
                <div className="font-bold tabular-nums text-gray-900 dark:text-white mt-0.5">
                  {inv.unsold_stock_count} Unsold / {inv.sold_stock_count} Sold
                </div>
              </div>
              <div>
                <div className="text-[10px] font-semibold text-gray-500 dark:text-gray-400">Buyer Receivable</div>
                <div className="font-extrabold tabular-nums text-red-600 dark:text-red-400 mt-0.5">
                  {formatPoolInr(inv.stock_buyer_receivable)}
                </div>
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Card 2: Company & Garage Pool (Workshop, Running Capital & P&L) */}
      <div
        className={`${
          hasSideCard ? 'xl:col-span-5' : ''
        } virms-glass-card rounded-[18px] p-3.5 flex flex-col justify-start gap-2.5 min-w-0`}
      >
        <div className="flex items-start justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <div className="w-7 h-7 rounded-full bg-amber-500/12 text-amber-600 dark:text-amber-400 flex items-center justify-center shrink-0">
              <Wrench className="w-3.5 h-3.5" />
            </div>
            <div className="min-w-0">
              <h3 className="text-xs sm:text-sm font-bold text-gray-950 dark:text-white truncate">
                Company &amp; Garage Pool (Workshop, Running Capital &amp; P&amp;L)
              </h3>
              <p className="text-[10px] sm:text-[11px] text-gray-500 dark:text-gray-400 truncate">
                Running capital, customer jobs, expenses &amp; FIFO stock
              </p>
            </div>
          </div>
          <div className="flex items-center gap-1 shrink-0">
            {comp && (
              <span className="rounded-full bg-amber-500/10 px-2 py-0.5 text-[10px] font-bold text-amber-800 dark:text-amber-300 tabular-nums whitespace-nowrap">
                Cash: {formatPoolInr(comp.cash_bank_balance)}
              </span>
            )}
            {onSelectRoute && (
              <button
                type="button"
                onClick={() => onSelectRoute('Garage Jobs')}
                className="inline-flex items-center gap-0.5 rounded-full border border-[#e2d8ce] bg-white px-2 py-0.5 text-[10px] font-bold text-gray-700 hover:bg-gray-50 dark:border-zinc-700 dark:bg-zinc-900 dark:text-gray-200 cursor-pointer whitespace-nowrap"
              >
                Jobs <ArrowUpRight className="h-3 w-3" />
              </button>
            )}
          </div>
        </div>

        {moduleStates.isLoading || companyPoolQuery.isLoading ? (
          <p className="text-xs text-gray-500 py-2" role="status">Loading Company &amp; Garage Pool...</p>
        ) : !garageEnabled || companyPoolQuery.isError || !comp ? (
          <p className="text-xs text-amber-700 dark:text-amber-300 py-2">Company &amp; Garage Pool summary unavailable.</p>
        ) : (
          <div className="space-y-2">
            {/* Company Running Capital */}
            <div className="rounded-xl bg-black/[0.03] dark:bg-white/[0.04] p-2">
              <div className="flex items-center gap-1.5 text-[10px] font-bold uppercase tracking-wider text-gray-500 dark:text-gray-400 mb-1">
                <Layers className="w-3 h-3" />
                <span>Company Running Capital</span>
              </div>
              <div className="grid grid-cols-3 gap-2 text-xs">
                <div>
                  <div className="text-[10px] text-gray-500 dark:text-gray-400">Contributed</div>
                  <div className="font-extrabold tabular-nums text-gray-950 dark:text-white">{formatPoolInr(comp.running_capital_contributed)}</div>
                </div>
                <div>
                  <div className="text-[10px] text-gray-500 dark:text-gray-400">Recovered</div>
                  <div className="font-extrabold tabular-nums text-gray-950 dark:text-white">{formatPoolInr(comp.running_capital_recovered)}</div>
                </div>
                <div>
                  <div className="text-[10px] text-gray-500 dark:text-gray-400">Outstanding</div>
                  <div className="font-extrabold tabular-nums text-amber-700 dark:text-amber-300">{formatPoolInr(comp.running_capital_outstanding)}</div>
                </div>
              </div>
              {comp.investor_overdraft_outstanding && Number(comp.investor_overdraft_outstanding) > 0 && (
                <div className="mt-1.5 grid grid-cols-2 gap-2 border-t border-black/5 pt-1.5 text-xs dark:border-white/10">
                  <div>
                    <div className="text-[10px] text-rose-700 dark:text-rose-300">Investor Overdraft (Refill 1st)</div>
                    <div className="font-extrabold tabular-nums text-rose-700 dark:text-rose-300">{formatPoolInr(comp.investor_overdraft_outstanding)}</div>
                  </div>
                  {comp.total_company_capital_deployed && (
                    <div>
                      <div className="text-[10px] text-gray-500 dark:text-gray-400">Total Company Capital Deployed</div>
                      <div className="font-extrabold tabular-nums text-gray-950 dark:text-white">{formatPoolInr(comp.total_company_capital_deployed)}</div>
                    </div>
                  )}
                </div>
              )}
            </div>

            {/* Customer Vehicles */}
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
              <div>
                <div className="text-[10px] text-gray-500 dark:text-gray-400">Customer Jobs</div>
                <div className="font-bold tabular-nums text-gray-900 dark:text-white">
                  {comp.open_customer_jobs} Open / {comp.completed_customer_jobs} Done
                </div>
              </div>
              <div>
                <div className="text-[10px] text-gray-500 dark:text-gray-400">Billed</div>
                <div className="font-bold tabular-nums text-gray-900 dark:text-white">{formatPoolInr(comp.garage_billed_total)}</div>
              </div>
              <div>
                <div className="text-[10px] text-gray-500 dark:text-gray-400">Received</div>
                <div className="font-bold tabular-nums text-emerald-700 dark:text-emerald-400">{formatPoolInr(comp.garage_received_total)}</div>
              </div>
              <div>
                <div className="text-[10px] text-gray-500 dark:text-gray-400">Due</div>
                <div className="font-extrabold tabular-nums text-red-600 dark:text-red-400">{formatPoolInr(comp.garage_outstanding_total)}</div>
              </div>
            </div>

            {/* Garage Costs + Labour, Company Expenses, Net Result, Inventory FIFO Value */}
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 pt-2 border-t border-gray-100 dark:border-zinc-800/80 text-xs">
              <div>
                <div className="text-[10px] text-gray-500 dark:text-gray-400">Garage Costs + Labour</div>
                <div className="font-bold tabular-nums text-gray-900 dark:text-white">{formatPoolInr(garageCostsAndLabour)}</div>
              </div>
              <div>
                <div className="text-[10px] text-gray-500 dark:text-gray-400">Company Expenses</div>
                <div className="font-bold tabular-nums text-gray-900 dark:text-white">{formatPoolInr(comp.company_expenses_total)}</div>
              </div>
              <div>
                <div className="text-[10px] text-gray-500 dark:text-gray-400">Net Result</div>
                <div className={`font-extrabold tabular-nums ${netResultNum >= 0 ? 'text-emerald-700 dark:text-emerald-400' : 'text-red-600 dark:text-red-400'}`}>
                  {formatPoolInr(comp.net_accounting_result)}
                </div>
              </div>
              <div>
                <div className="text-[10px] text-gray-500 dark:text-gray-400">Inventory FIFO Value</div>
                <div className="font-bold tabular-nums text-gray-900 dark:text-white">{formatPoolInr(comp.inventory_fifo_value)}</div>
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Card 3: Optional Side Card (Pending Confirmations) */}
      {sideCard && <div className="xl:col-span-3 min-w-0 h-full">{sideCard}</div>}
    </section>
  );
};

export default DashboardOverviewView;

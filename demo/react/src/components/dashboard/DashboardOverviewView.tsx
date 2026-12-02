import React, { useState } from 'react';
import { ArrowUpRight, Clock3, X } from 'lucide-react';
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
import { accountingAccounts } from '../../api/accountingApi';

interface DashboardOverviewViewProps {
  onRecordReceipt: () => void;
  onNewSale: () => void;
  onOpenAccounts?: () => void;
  onSelectActivity: (item: ActivityItem) => void;
}

export const DashboardOverviewView: React.FC<DashboardOverviewViewProps> = ({
  onRecordReceipt,
  onNewSale,
  onOpenAccounts,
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
    <div className="space-y-3 sm:space-y-3.5 animate-in fade-in duration-150">
      {/* Top Row: Primary Balance + Top Metrics + Income Chart (Image 1 Exact Composition) */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-3 items-stretch">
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

export default DashboardOverviewView;

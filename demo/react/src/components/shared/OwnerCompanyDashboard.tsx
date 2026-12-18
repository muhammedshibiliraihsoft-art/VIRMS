import React, { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  ArrowUpRight,
  Building2,
  GitBranch,
  Landmark,
  Layers,
  Package,
  ShieldAlert,
  ShieldCheck,
  TrendingUp,
  Users,
  Wallet,
  Wrench,
} from 'lucide-react';
import {
  type AccountingAccount,
  type AccountingMonthlyTrend,
  type AccountingResult,
  type CompanyPeriodConfirmation,
  accountingEvents,
} from '../../api/accountingApi';
import {
  type CompanyPoolSummary,
  type GarageJob,
  type GarageJobSummary,
  type GarageRevenueSummary,
  garageApi,
} from '../../api/garageApi';
import { companyModuleStates } from '../../api/moduleApi';
import type { InvestorPoolSummary } from '../../api/phase5Api';
import { fetchTenantReport } from '../../api/reportsApi';
import { OwnerGarageJobDetailModal } from './OwnerReadOnlyDrawers';
import {
  type AttentionAlert,
  AttentionRadar,
  CollapsibleCard,
  KpiTile,
  SectionHeader,
  formatDate,
  money,
  moneyPaise,
  paiseToMoneyString,
} from './ownerPortalPrimitives';

type Props = {
  companyId: string;
  branchId?: string;
  loginId: string;
  branches?: Array<{ id: string; name: string }>;
  activeAccounts: AccountingAccount[];
  totalCashBankBalance: string;
  accountingResult?: AccountingResult;
  monthlyTrend?: AccountingMonthlyTrend;
  companyPool?: CompanyPoolSummary;
  companyPoolLoading?: boolean;
  investorPool?: InvestorPoolSummary;
  investorPoolLoading?: boolean;
  garageJobSummary?: GarageJobSummary;
  garageRevenueSummary?: GarageRevenueSummary;
  periodConfirmations?: CompanyPeriodConfirmation[];
  ownerDistributionSummary: {
    count: number;
    distributable: string;
    paid: string;
    outstanding: string;
  };
  lowStockCount: number;
  pendingExitCount: number;
  onSwitchToInvestorPool: () => void;
  onOpenReports?: () => void;
};

export const OwnerCompanyDashboard: React.FC<Props> = ({
  companyId,
  branchId,
  loginId,
  branches = [],
  activeAccounts,
  totalCashBankBalance,
  accountingResult,
  monthlyTrend,
  companyPool,
  companyPoolLoading = false,
  investorPool,
  investorPoolLoading = false,
  garageJobSummary,
  garageRevenueSummary,
  periodConfirmations = [],
  ownerDistributionSummary,
  lowStockCount,
  pendingExitCount,
  onSwitchToInvestorPool,
  onOpenReports,
}) => {
  const [companyLedgerOpen, setCompanyLedgerOpen] = useState(false);
  const [jobsOpen, setJobsOpen] = useState(false);
  const [branchPerfOpen, setBranchPerfOpen] = useState(false);
  const [marginOpen, setMarginOpen] = useState(false);
  const [labourOpen, setLabourOpen] = useState(false);
  const [runningCapOpen, setRunningCapOpen] = useState(false);
  const [auditOpen, setAuditOpen] = useState(false);
  const [modulesOpen, setModulesOpen] = useState(false);
  const [selectedJobId, setSelectedJobId] = useState<string | null>(null);

  const companyIncomeExpenseQuery = useQuery({
    queryKey: ['owner-portal', 'company-income-expense', companyId, branchId ?? 'all'],
    queryFn: ({ signal }) =>
      fetchTenantReport(
        {
          companyId,
          reportKey: 'investor-income-expense',
          branchId,
          investorId: 'company',
          page: 1,
          pageSize: 20,
        },
        signal,
      ),
    enabled: Boolean(companyId) && companyLedgerOpen,
    retry: false,
  });

  const customerJobsQuery = useQuery({
    queryKey: ['owner-portal', 'company-customer-jobs', companyId, branchId ?? 'all'],
    queryFn: ({ signal }) =>
      garageApi.jobs(companyId, 1, signal, { branchId, context: 'EXTERNAL_CUSTOMER' }),
    enabled: Boolean(companyId) && jobsOpen,
    retry: false,
  });

  const branchPerfQuery = useQuery({
    queryKey: ['owner-portal', 'company-garage-wise', companyId, branchId ?? 'all'],
    queryFn: ({ signal }) =>
      fetchTenantReport({ companyId, reportKey: 'garage-wise', branchId, page: 1, pageSize: 20 }, signal),
    enabled: Boolean(companyId) && branchPerfOpen,
    retry: false,
  });

  const productMarginQuery = useQuery({
    queryKey: ['owner-portal', 'company-product-margin', companyId, branchId ?? 'all'],
    queryFn: ({ signal }) =>
      fetchTenantReport({ companyId, reportKey: 'product-margin', branchId, page: 1, pageSize: 20 }, signal),
    enabled: Boolean(companyId) && marginOpen,
    retry: false,
  });

  const labourPeopleQuery = useQuery({
    queryKey: ['owner-portal', 'company-labour-people', companyId],
    queryFn: ({ signal }) => garageApi.people(companyId, 1, signal),
    enabled: Boolean(companyId) && labourOpen,
    retry: false,
  });

  const runningCapQuery = useQuery({
    queryKey: ['owner-portal', 'company-running-capital', companyId, branchId ?? 'all'],
    queryFn: ({ signal }) =>
      fetchTenantReport({ companyId, reportKey: 'running-capital', branchId, page: 1, pageSize: 25 }, signal),
    enabled: Boolean(companyId) && runningCapOpen,
    retry: false,
  });

  const auditEventsQuery = useQuery({
    queryKey: ['owner-portal', 'company-audit-events', companyId, branchId ?? 'all'],
    queryFn: ({ signal }) => accountingEvents(companyId, { branchId, page: 1 }, signal),
    enabled: Boolean(companyId) && auditOpen,
    retry: false,
  });

  const moduleStatesQuery = useQuery({
    queryKey: ['owner-portal', 'company-module-states', companyId],
    queryFn: ({ signal }) => companyModuleStates(companyId, signal),
    enabled: Boolean(companyId) && modulesOpen,
    retry: false,
  });

  const exPoolLiquidity = useMemo(() => {
    if (!investorPool) return null;
    const bankPaise = moneyPaise(totalCashBankBalance);
    const poolAvailPaise = moneyPaise(investorPool.available_amount);
    return paiseToMoneyString(bankPaise - poolAvailPaise);
  }, [totalCashBankBalance, investorPool]);

  const netResultValue = companyPool?.net_accounting_result ?? accountingResult?.accounting_result_amount;
  const recognizedIncome = companyPool?.recognized_income ?? accountingResult?.income_amount;
  const recognizedExpense = companyPool?.recognized_expense ?? accountingResult?.expense_amount;
  const netResultPositive = moneyPaise(netResultValue) >= 0n;

  const garageCostsAndLabour = useMemo(() => {
    if (!companyPool) return null;
    const total = moneyPaise(companyPool.garage_direct_costs_total) + moneyPaise(companyPool.labour_paid_total);
    return paiseToMoneyString(total);
  }, [companyPool]);

  const overdraftPaise = moneyPaise(companyPool?.investor_overdraft_outstanding);

  const companyAlerts = useMemo<AttentionAlert[]>(() => {
    const list: AttentionAlert[] = [];
    const garageDue = companyPool?.garage_outstanding_total ?? garageRevenueSummary?.outstanding_total;
    if (moneyPaise(garageDue) > 0n) {
      list.push({ id: 'garage-due', label: 'Garage Customer Due', value: money(garageDue), tone: 'amber' });
    }
    if (moneyPaise(companyPool?.running_capital_outstanding) > 0n) {
      list.push({
        id: 'rc-due',
        label: 'Running Capital Out',
        value: money(companyPool?.running_capital_outstanding),
        tone: 'indigo',
      });
    }
    if (overdraftPaise > 0n) {
      list.push({
        id: 'inv-od',
        label: 'Investor Overdraft (Refill 1st)',
        value: money(companyPool?.investor_overdraft_outstanding),
        tone: 'rose',
      });
    }
    if (lowStockCount > 0) {
      list.push({ id: 'low-stock', label: 'Low-Stock Parts', value: String(lowStockCount), tone: 'amber' });
    }
    if (moneyPaise(ownerDistributionSummary.outstanding) > 0n) {
      list.push({
        id: 'owner-due',
        label: 'Owner Payout Due',
        value: money(ownerDistributionSummary.outstanding),
        tone: 'blue',
      });
    }
    const corrCount =
      (accountingResult?.corrected_event_count ?? 0) +
      (accountingResult?.reversal_event_count ?? 0) +
      (accountingResult?.reallocation_event_count ?? 0);
    if (corrCount > 0) {
      list.push({
        id: 'audit-corr',
        label: 'Corrections / Reversals',
        value: String(corrCount),
        tone: 'indigo',
      });
    }
    return list;
  }, [companyPool, garageRevenueSummary, overdraftPaise, lowStockCount, ownerDistributionSummary, accountingResult]);

  const flaggedAuditEvents = useMemo(
    () =>
      (auditEventsQuery.data?.results ?? []).filter(
        (ev) => Boolean(ev.reversal_of_id || ev.replaces_event_id),
      ),
    [auditEventsQuery.data?.results],
  );

  return (
    <div className="flex flex-col gap-2.5 sm:gap-3" aria-label="Company Dashboard">
      {/* 1. PULSE SECTION */}
      <section className="virms-glass-card rounded-2xl p-4 sm:p-5 grid grid-cols-1 gap-3 lg:grid-cols-12 items-center">
        <div className="lg:col-span-5 min-w-0 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1 rounded-full bg-amber-500/12 px-2 py-0.5 text-[9px] font-bold uppercase tracking-wider text-amber-800 dark:bg-amber-500/20 dark:text-amber-300">
              <Building2 className="h-3 w-3" /> Company &amp; Garage Pool
            </span>
            {onOpenReports && (
              <button
                type="button"
                onClick={onOpenReports}
                className="rounded-full bg-black/5 px-2 py-0.5 text-[9px] font-bold uppercase text-gray-700 hover:bg-black/10 dark:bg-white/10 dark:text-gray-200 cursor-pointer"
              >
                All Reports →
              </button>
            )}
          </div>
          <p className="text-[10px] font-bold uppercase tracking-widest text-gray-500 dark:text-gray-400 pt-0.5">
            Cash &amp; Bank Balance ({activeAccounts.length} active)
          </p>
          <p className="truncate text-2xl sm:text-3xl font-black tracking-tight tabular-nums text-gray-950 dark:text-white">
            {money(totalCashBankBalance)}
          </p>
          {investorPool && (
            <p className="text-[11px] font-medium text-gray-600 dark:text-gray-300">
              Includes Pool Available {money(investorPool.available_amount)} · Company liquidity{' '}
              <span className="font-bold tabular-nums">{money(exPoolLiquidity)}</span>
            </p>
          )}
          <p className="text-[10px] text-gray-500 dark:text-gray-400 truncate">
            Signed in as {loginId || 'Owner'}
          </p>
        </div>

        <div className="lg:col-span-7 grid grid-cols-2 sm:grid-cols-3 gap-2 min-w-0">
          <div className="virms-glass-subcard rounded-xl p-2.5 min-w-0">
            <p className="truncate text-[10px] font-bold uppercase text-gray-500 dark:text-gray-400">
              Company Net Result
            </p>
            <p
              className={`truncate text-sm sm:text-base font-extrabold tabular-nums mt-0.5 ${
                netResultPositive
                  ? 'text-emerald-700 dark:text-emerald-300'
                  : 'text-rose-700 dark:text-rose-300'
              }`}
            >
              {money(netResultValue)}
            </p>
            <p className="truncate text-[10px] text-gray-500 dark:text-gray-400 mt-0.5">
              Profit &amp; Loss
            </p>
          </div>
          <div className="virms-glass-subcard rounded-xl p-2.5 min-w-0">
            <p className="truncate text-[10px] font-bold uppercase text-gray-500 dark:text-gray-400">
              Company Income / Exp
            </p>
            <p className="truncate text-xs sm:text-sm font-extrabold tabular-nums text-emerald-700 dark:text-emerald-300 mt-0.5">
              +{money(recognizedIncome)}
            </p>
            <p className="truncate text-[11px] font-bold tabular-nums text-rose-700 dark:text-rose-300">
              -{money(recognizedExpense)}
            </p>
          </div>
          <div className="virms-glass-subcard rounded-xl p-2.5 min-w-0 col-span-2 sm:col-span-1">
            <p className="truncate text-[10px] font-bold uppercase text-gray-500 dark:text-gray-400">
              Owner Due
            </p>
            <p className="truncate text-sm sm:text-base font-extrabold tabular-nums text-amber-700 dark:text-amber-300 mt-0.5">
              {money(ownerDistributionSummary.outstanding)}
            </p>
            <p className="truncate text-[10px] text-gray-500 dark:text-gray-400 mt-0.5">
              Paid: {money(ownerDistributionSummary.paid)}
            </p>
          </div>
        </div>
      </section>

      <AttentionRadar
        title="Company Attention"
        calmMessage="All Company operations & accounts clear"
        alerts={companyAlerts}
      />

      <section className="grid grid-cols-2 gap-2.5 lg:grid-cols-4" aria-label="Company overview metrics">
        <KpiTile
          label="Running Capital Due"
          value={
            companyPoolLoading && !companyPool
              ? 'Loading…'
              : money(companyPool?.running_capital_outstanding ?? '0.00')
          }
          subtext={
            overdraftPaise > 0n
              ? `Overdraft refill 1st: ${money(companyPool?.investor_overdraft_outstanding)}`
              : `Contributed: ${money(companyPool?.running_capital_contributed ?? '0.00')}`
          }
          tone={overdraftPaise > 0n ? 'rose' : 'amber'}
          icon={<Layers className="h-3.5 w-3.5" />}
        />
        <KpiTile
          label="Garage Customer Jobs"
          value={`${companyPool?.open_customer_jobs ?? garageJobSummary?.open_jobs ?? 0} Open`}
          subtext={`Completed: ${companyPool?.completed_customer_jobs ?? garageJobSummary?.completed_jobs ?? 0}`}
          tone="indigo"
          icon={<Wrench className="h-3.5 w-3.5" />}
        />
        <KpiTile
          label="Garage Outstanding"
          value={money(companyPool?.garage_outstanding_total ?? garageRevenueSummary?.outstanding_total)}
          subtext={`Received: ${money(companyPool?.garage_received_total ?? garageRevenueSummary?.actual_receipts_total)}`}
          tone="emerald"
          icon={<TrendingUp className="h-3.5 w-3.5" />}
        />
        <KpiTile
          label="Inventory & Costs"
          value={
            companyPool
              ? money(companyPool.inventory_fifo_value)
              : `${lowStockCount} Low Stock`
          }
          subtext={
            companyPool
              ? `Costs+Labour: ${money(garageCostsAndLabour)} · Low: ${lowStockCount}`
              : `Company expenses: ${money(accountingResult?.expense_amount)}`
          }
          tone={lowStockCount > 0 ? 'amber' : 'blue'}
          icon={<Package className="h-3.5 w-3.5" />}
        />
      </section>

      {/* 2. OPERATIONS SECTION */}
      <SectionHeader title="Operations" subtitle="Customer workshop, branches, parts & technicians" />

      <CollapsibleCard
        title="Customer Garage Jobs & Receivables"
        summaryText={`${companyPool?.open_customer_jobs ?? garageJobSummary?.open_jobs ?? 0} open · Due ${money(companyPool?.garage_outstanding_total ?? garageRevenueSummary?.outstanding_total)}`}
        count={customerJobsQuery.data?.count ?? companyPool?.customer_vehicle_count}
        onToggle={setJobsOpen}
        icon={<Wrench className="h-4 w-4 text-indigo-600 dark:text-indigo-400" />}
      >
        {customerJobsQuery.isLoading ? (
          <p className="text-xs text-gray-500">Loading customer jobs…</p>
        ) : !(customerJobsQuery.data?.results.length) ? (
          <p className="text-xs text-gray-500 dark:text-gray-400">No external customer jobs recorded.</p>
        ) : (
          <ul className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {customerJobsQuery.data.results.slice(0, 12).map((job: GarageJob) => (
              <li key={job.id}>
                <button
                  type="button"
                  onClick={() => setSelectedJobId(job.id)}
                  className="virms-glass-subcard w-full rounded-xl p-3 text-left space-y-1 hover:ring-1 hover:ring-indigo-500/30 transition cursor-pointer"
                >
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
                    Customer: {job.contact_name || '—'} · {job.branch_name}
                  </p>
                  <div className="flex items-center justify-between text-[11px] pt-0.5">
                    <span className="text-gray-500 dark:text-gray-400">Charge: {money(job.customer_charge)}</span>
                    <span className="font-bold tabular-nums text-amber-700 dark:text-amber-300">
                      Due: {money(job.outstanding)}
                    </span>
                  </div>
                </button>
              </li>
            ))}
          </ul>
        )}
      </CollapsibleCard>

      <CollapsibleCard
        title="Branch / Garage-wise Performance"
        summaryText="Compare jobs, receipts & workshop costs across Branches"
        count={branches.length || undefined}
        onToggle={setBranchPerfOpen}
        icon={<GitBranch className="h-4 w-4 text-blue-600 dark:text-blue-400" />}
      >
        {branchPerfQuery.isLoading ? (
          <p className="text-xs text-gray-500">Loading branch performance…</p>
        ) : branchPerfQuery.isError ? (
          <p className="text-xs text-amber-700 dark:text-amber-300">Could not load branch comparison.</p>
        ) : !(branchPerfQuery.data?.rows.length) ? (
          <p className="text-xs text-gray-500 dark:text-gray-400">No branch performance rows available.</p>
        ) : (
          <ul className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {branchPerfQuery.data.rows.map((row, idx) => (
              <li key={`${String(row.branch_name)}-${idx}`} className="virms-glass-subcard rounded-xl p-3 space-y-1 text-xs">
                <div className="flex items-center justify-between gap-2">
                  <strong className="truncate text-gray-950 dark:text-white">{String(row.branch_name ?? 'Branch')}</strong>
                  <span className="text-[10px] font-bold text-gray-500 dark:text-gray-400">
                    {String(row.job_count ?? row.jobs_count ?? 0)} jobs
                  </span>
                </div>
                <div className="flex items-center justify-between text-[11px] text-gray-600 dark:text-gray-300">
                  <span>Receipts: {String(row.garage_receipts ?? row.receipts ?? '—')}</span>
                  <span>Costs: {String(row.customer_costs ?? row.garage_costs ?? row.costs ?? '—')}</span>
                </div>
              </li>
            ))}
          </ul>
        )}
      </CollapsibleCard>

      <CollapsibleCard
        title="Parts Inventory & Product Margin"
        summaryText={`FIFO Stock: ${money(companyPool?.inventory_fifo_value)} · Low stock alerts: ${lowStockCount}`}
        onToggle={setMarginOpen}
        icon={<Package className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />}
      >
        {productMarginQuery.isLoading ? (
          <p className="text-xs text-gray-500">Loading product margin…</p>
        ) : productMarginQuery.isError ? (
          <p className="text-xs text-amber-700 dark:text-amber-300">Could not load product margin analysis.</p>
        ) : !(productMarginQuery.data?.rows.length) ? (
          <p className="text-xs text-gray-500 dark:text-gray-400">No issued parts margin recorded yet.</p>
        ) : (
          <ul className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {productMarginQuery.data.rows.slice(0, 10).map((row, idx) => (
              <li key={`${String(row.product)}-${idx}`} className="virms-glass-subcard rounded-xl px-3 py-2 flex items-center justify-between gap-2 text-xs">
                <div className="min-w-0">
                  <p className="truncate font-bold text-gray-950 dark:text-white">{String(row.product ?? 'Product')}</p>
                  <p className="text-[10px] text-gray-500 dark:text-gray-400">
                    Qty: {String(row.issued_qty ?? 0)} · Margin {String(row.margin_pct ?? '0%')}
                  </p>
                </div>
                <strong className="shrink-0 tabular-nums text-emerald-700 dark:text-emerald-300">
                  {String(row.margin ?? '—')}
                </strong>
              </li>
            ))}
          </ul>
        )}
      </CollapsibleCard>

      <CollapsibleCard
        title="Technicians & Labour Payouts"
        summaryText={`Total Labour Paid: ${money(companyPool?.labour_paid_total ?? '0.00')}`}
        count={labourPeopleQuery.data?.count}
        onToggle={setLabourOpen}
        icon={<Users className="h-4 w-4 text-amber-600 dark:text-amber-400" />}
      >
        {labourPeopleQuery.isLoading ? (
          <p className="text-xs text-gray-500">Loading technicians…</p>
        ) : !(labourPeopleQuery.data?.results.length) ? (
          <p className="text-xs text-gray-500 dark:text-gray-400">No workshop technicians recorded.</p>
        ) : (
          <ul className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {labourPeopleQuery.data.results.map((person) => (
              <li key={person.id} className="virms-glass-subcard rounded-xl px-3 py-2 flex items-center justify-between gap-2 text-xs">
                <div className="min-w-0">
                  <p className="truncate font-bold text-gray-950 dark:text-white">{person.name}</p>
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

      {/* 3. CAPITAL & P&L SECTION */}
      <SectionHeader title="Capital & P&L" subtitle="Company liquidity, running capital & company-only cashflows" />

      <CollapsibleCard
        title="Company Running Capital Vehicles"
        summaryText={`Outstanding: ${money(companyPool?.running_capital_outstanding ?? '0.00')} · Recovered: ${money(companyPool?.running_capital_recovered ?? '0.00')}`}
        onToggle={setRunningCapOpen}
        icon={<Layers className="h-4 w-4 text-indigo-600 dark:text-indigo-400" />}
      >
        {runningCapQuery.isLoading ? (
          <p className="text-xs text-gray-500">Loading running capital ledger…</p>
        ) : runningCapQuery.isError ? (
          <p className="text-xs text-amber-700 dark:text-amber-300">Could not load running capital details.</p>
        ) : !(runningCapQuery.data?.rows.length) ? (
          <p className="text-xs text-gray-500 dark:text-gray-400">No Company Running Capital deployed on vehicles.</p>
        ) : (
          <ul className="space-y-2">
            {runningCapQuery.data.rows.slice(0, 15).map((row, idx) => (
              <li key={`${String(row.vehicle)}-${idx}`} className="virms-glass-subcard rounded-xl px-3 py-2 flex items-center justify-between gap-2 text-xs">
                <div className="min-w-0">
                  <p className="truncate font-bold text-gray-950 dark:text-white">{String(row.vehicle ?? 'Vehicle')}</p>
                  <p className="truncate text-[10px] text-gray-500 dark:text-gray-400">
                    {String(row.branch_name ?? 'Branch')} · Recovered: {String(row.recovered ?? '0.00')}
                  </p>
                </div>
                <strong className="shrink-0 tabular-nums text-amber-700 dark:text-amber-300">
                  {String(row.outstanding ?? row.contributed ?? '0.00')}
                </strong>
              </li>
            ))}
          </ul>
        )}
      </CollapsibleCard>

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
              <li
                key={acc.id}
                className="virms-glass-subcard rounded-xl px-3 py-2.5 flex items-center justify-between gap-2 min-w-0"
              >
                <div className="min-w-0">
                  <p className="truncate text-xs font-bold text-gray-900 dark:text-white">{acc.label}</p>
                  <p className="text-[10px] uppercase tracking-wide text-gray-500 dark:text-gray-400">
                    {acc.account_type}
                  </p>
                </div>
                <strong className="shrink-0 text-xs font-extrabold tabular-nums text-gray-950 dark:text-white">
                  {money(acc.current_balance)}
                </strong>
              </li>
            ))}
          </ul>
        )}
      </CollapsibleCard>

      <CollapsibleCard
        title="Company Monthly Income vs Expense"
        summaryText="Company Share, Garage Revenue, Other Income & Company Expenses only"
        count={monthlyTrend?.monthly_trend.length ?? 0}
        icon={<TrendingUp className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />}
      >
        {!monthlyTrend?.monthly_trend.length ? (
          <p className="text-xs text-gray-500 dark:text-gray-400">No monthly trend points available yet.</p>
        ) : (
          <ul className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {monthlyTrend.monthly_trend.slice(-6).map((pt) => (
              <li key={pt.period} className="virms-glass-subcard rounded-xl p-3 space-y-1.5">
                <p className="text-xs font-extrabold text-gray-900 dark:text-white">{pt.label}</p>
                <div className="flex items-center justify-between text-[11px]">
                  <span className="text-gray-500 dark:text-gray-400">Company Income</span>
                  <span className="font-bold tabular-nums text-emerald-700 dark:text-emerald-300">
                    {money(pt.income_amount)}
                  </span>
                </div>
                <div className="flex items-center justify-between text-[11px]">
                  <span className="text-gray-500 dark:text-gray-400">Company Expense</span>
                  <span className="font-bold tabular-nums text-rose-700 dark:text-rose-300">
                    {money(pt.expense_amount)}
                  </span>
                </div>
              </li>
            ))}
          </ul>
        )}
      </CollapsibleCard>

      <CollapsibleCard
        title="Company-Only Income & Expenses"
        summaryText="Tap to inspect recent Company-attributed income & expense entries (excludes Investor Pool)"
        count={companyIncomeExpenseQuery.data?.pagination.total_count}
        onToggle={setCompanyLedgerOpen}
        icon={<Building2 className="h-4 w-4 text-amber-600 dark:text-amber-400" />}
      >
        {companyIncomeExpenseQuery.isLoading ? (
          <p className="text-xs text-gray-500">Loading Company entries…</p>
        ) : companyIncomeExpenseQuery.isError ? (
          <p className="text-xs text-amber-700 dark:text-amber-300">
            Could not load Company income &amp; expense breakdown.
          </p>
        ) : !(companyIncomeExpenseQuery.data?.rows.length) ? (
          <p className="text-xs text-gray-500 dark:text-gray-400">No Company-only entries recorded yet.</p>
        ) : (
          <ul className="space-y-2">
            {companyIncomeExpenseQuery.data.rows.slice(0, 15).map((row, idx) => {
              const isIncome = String(row.entry_type) === 'Income';
              const amtValue = isIncome ? row.income : row.expense;
              return (
                <li
                  key={`${String(row.recorded_at)}-${idx}`}
                  className="virms-glass-subcard rounded-xl px-3 py-2.5 flex items-center justify-between gap-2"
                >
                  <div className="min-w-0">
                    <p className="truncate text-xs font-bold text-gray-950 dark:text-white">
                      {String(row.category || 'Company Entry')}
                      {row.reference && row.reference !== '—' ? ` · ${String(row.reference)}` : ''}
                    </p>
                    <p className="truncate text-[10px] text-gray-500 dark:text-gray-400">
                      {String(row.recorded_at)} · {String(row.branch_name || 'Company')}
                      {row.description && row.description !== '—' ? ` · ${String(row.description)}` : ''}
                    </p>
                  </div>
                  <strong
                    className={`shrink-0 text-xs font-extrabold tabular-nums ${
                      isIncome
                        ? 'text-emerald-700 dark:text-emerald-300'
                        : 'text-rose-700 dark:text-rose-300'
                    }`}
                  >
                    {isIncome ? '+' : '-'}
                    {money(amtValue !== null && amtValue !== undefined ? String(amtValue) : null)}
                  </strong>
                </li>
              );
            })}
          </ul>
        )}
      </CollapsibleCard>

      {/* 4. GOVERNANCE & AUDIT SECTION */}
      <SectionHeader title="Governance & Audit" subtitle="Owner payouts, corrections & active setup" />

      <CollapsibleCard
        title="Owner Distribution Periods"
        summaryText={`${ownerDistributionSummary.count} periods · Distributable ${money(ownerDistributionSummary.distributable)} · Due ${money(ownerDistributionSummary.outstanding)}`}
        count={ownerDistributionSummary.count}
        icon={<ShieldCheck className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />}
      >
        {periodConfirmations.length === 0 ? (
          <p className="text-xs text-gray-500 dark:text-gray-400">No confirmed company distribution periods yet.</p>
        ) : (
          <ul className="space-y-2">
            {periodConfirmations.map((period) => (
              <li key={period.id} className="virms-glass-subcard rounded-xl p-3 text-xs space-y-1">
                <div className="flex items-center justify-between gap-2">
                  <strong className="text-gray-950 dark:text-white">
                    {period.period_type.toUpperCase()} · {formatDate(period.period_start)} – {formatDate(period.period_end)}
                  </strong>
                  <span className="font-extrabold tabular-nums text-emerald-700 dark:text-emerald-300">
                    {money(period.distributable_amount)}
                  </span>
                </div>
                <p className="text-[11px] text-gray-500 dark:text-gray-400">
                  Confirmed {formatDate(period.confirmed_at)} · {period.owner_allocation_snapshot.length} recipients
                </p>
              </li>
            ))}
          </ul>
        )}
      </CollapsibleCard>

      <CollapsibleCard
        title="Corrections, Reversals & Audit Trail"
        summaryText={`Corrections: ${accountingResult?.corrected_event_count ?? 0} · Reversals: ${accountingResult?.reversal_event_count ?? 0} · Reallocations: ${accountingResult?.reallocation_event_count ?? 0}`}
        count={(accountingResult?.corrected_event_count ?? 0) + (accountingResult?.reversal_event_count ?? 0)}
        onToggle={setAuditOpen}
        icon={<ShieldAlert className="h-4 w-4 text-rose-600 dark:text-rose-400" />}
      >
        {auditEventsQuery.isLoading ? (
          <p className="text-xs text-gray-500">Loading audit events…</p>
        ) : flaggedAuditEvents.length === 0 ? (
          <p className="text-xs text-gray-500 dark:text-gray-400">No correction or reversal events in recent transactions.</p>
        ) : (
          <ul className="space-y-1.5">
            {flaggedAuditEvents.map((ev) => (
              <li key={ev.id} className="virms-glass-subcard rounded-xl px-3 py-2 flex items-center justify-between gap-2 text-xs">
                <div className="min-w-0">
                  <p className="truncate font-bold text-gray-950 dark:text-white">
                    {ev.reversal_of_id ? 'Reversal' : 'Correction'} · {ev.description || ev.event_type.replaceAll('_', ' ')}
                  </p>
                  <p className="text-[10px] text-gray-500 dark:text-gray-400">
                    {formatDate(ev.effective_at)} · {ev.branch_name || 'Company'}
                  </p>
                </div>
                <strong className="shrink-0 tabular-nums text-rose-700 dark:text-rose-300">
                  {money(ev.amount)}
                </strong>
              </li>
            ))}
          </ul>
        )}
      </CollapsibleCard>

      <CollapsibleCard
        title="Branches & Active Modules"
        summaryText={`${branches.length} authorized branches · inspect module availability`}
        count={branches.length || undefined}
        onToggle={setModulesOpen}
        icon={<GitBranch className="h-4 w-4 text-gray-600 dark:text-gray-300" />}
      >
        <div className="space-y-2.5 text-xs">
          {branches.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {branches.map((b) => (
                <span key={b.id} className="rounded-full bg-black/5 px-2.5 py-1 text-[11px] font-bold text-gray-800 dark:bg-white/10 dark:text-gray-200">
                  {b.name}
                </span>
              ))}
            </div>
          )}
          {moduleStatesQuery.isLoading ? (
            <p className="text-xs text-gray-500">Loading module states…</p>
          ) : moduleStatesQuery.data?.modules.length ? (
            <div className="flex flex-wrap gap-1.5">
              {moduleStatesQuery.data.modules.map((m) => (
                <span
                  key={m.code}
                  className={`rounded-full px-2.5 py-0.5 text-[10px] font-bold uppercase ${
                    m.state === 'enabled'
                      ? 'bg-emerald-500/12 text-emerald-700 dark:bg-emerald-500/20 dark:text-emerald-300'
                      : 'bg-gray-200 text-gray-600 dark:bg-zinc-800 dark:text-gray-400'
                  }`}
                >
                  {m.code.replaceAll('_', ' ')} · {m.state}
                </span>
              ))}
            </div>
          ) : null}
        </div>
      </CollapsibleCard>

      {/* 5. ISOLATED INVESTOR POOL BRIDGE */}
      <SectionHeader title="Investor Pool Bridge" subtitle="Overall status snapshot (tap to switch)" />

      <section
        className="virms-glass-card rounded-2xl p-4 ring-1 ring-blue-500/20 dark:ring-blue-400/25 space-y-3"
        aria-label="Overall Investor Pool Status"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2.5 min-w-0">
            <span className="rounded-xl bg-blue-500/12 p-2 text-blue-600 dark:bg-blue-500/20 dark:text-blue-300 shrink-0">
              <Wallet className="h-4 w-4" />
            </span>
            <div className="min-w-0">
              <h2 className="text-sm font-extrabold text-gray-950 dark:text-white truncate">
                Investor Pool Status (Overall)
              </h2>
              <p className="text-[11px] text-gray-500 dark:text-gray-400 truncate">
                Separate capital pool · {investorPool?.active_investor_count ?? 0} active investors ·{' '}
                {pendingExitCount} pending exits
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={onSwitchToInvestorPool}
            className="inline-flex h-8 shrink-0 items-center gap-1 rounded-full bg-blue-600 px-3 text-[11px] font-bold text-white shadow-xs hover:bg-blue-700 active:scale-95 transition cursor-pointer"
          >
            <span>Open Investor Pool</span>
            <ArrowUpRight className="h-3.5 w-3.5" />
          </button>
        </div>

        {investorPoolLoading && !investorPool ? (
          <p className="text-xs text-gray-500 dark:text-gray-400">Loading Investor Pool summary…</p>
        ) : !investorPool ? (
          <p className="text-xs text-amber-700 dark:text-amber-300">
            Investor Pool summary is currently unavailable.
          </p>
        ) : (
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2">
            <div className="virms-glass-subcard rounded-xl p-2.5 min-w-0">
              <p className="truncate text-[10px] font-bold uppercase text-gray-500 dark:text-gray-400">
                Pool Credited
              </p>
              <p className="truncate text-xs sm:text-sm font-extrabold tabular-nums text-gray-950 dark:text-white mt-0.5">
                {money(investorPool.credit_total)}
              </p>
            </div>
            <div className="virms-glass-subcard rounded-xl p-2.5 min-w-0">
              <p className="truncate text-[10px] font-bold uppercase text-gray-500 dark:text-gray-400">
                Deployed in Stock
              </p>
              <p className="truncate text-xs sm:text-sm font-extrabold tabular-nums text-indigo-700 dark:text-indigo-300 mt-0.5">
                {money(investorPool.used_total)}
              </p>
            </div>
            <div className="virms-glass-subcard rounded-xl p-2.5 min-w-0">
              <p className="truncate text-[10px] font-bold uppercase text-gray-500 dark:text-gray-400">
                Pool Available
              </p>
              <p className="truncate text-xs sm:text-sm font-extrabold tabular-nums text-blue-700 dark:text-blue-300 mt-0.5">
                {money(investorPool.available_amount)}
              </p>
            </div>
            <div className="virms-glass-subcard rounded-xl p-2.5 min-w-0">
              <p className="truncate text-[10px] font-bold uppercase text-gray-500 dark:text-gray-400">
                Stock Unsold / Sold
              </p>
              <p className="truncate text-xs sm:text-sm font-extrabold tabular-nums text-gray-950 dark:text-white mt-0.5">
                {investorPool.unsold_stock_count} / {investorPool.sold_stock_count}
              </p>
            </div>
            <div className="virms-glass-subcard rounded-xl p-2.5 min-w-0">
              <p className="truncate text-[10px] font-bold uppercase text-gray-500 dark:text-gray-400">
                Buyer Receivable
              </p>
              <p className="truncate text-xs sm:text-sm font-extrabold tabular-nums text-rose-700 dark:text-rose-300 mt-0.5">
                {money(investorPool.stock_buyer_receivable)}
              </p>
            </div>
            <div className="virms-glass-subcard rounded-xl p-2.5 min-w-0">
              <p className="truncate text-[10px] font-bold uppercase text-gray-500 dark:text-gray-400">
                Profit &amp; Interim Due
              </p>
              <p className="truncate text-xs sm:text-sm font-extrabold tabular-nums text-amber-700 dark:text-amber-300 mt-0.5">
                {money(
                  paiseToMoneyString(
                    moneyPaise(investorPool.investor_profit_payable) +
                      moneyPaise(investorPool.interim_due_total),
                  ),
                )}
              </p>
            </div>
          </div>
        )}
      </section>

      {selectedJobId && (
        <OwnerGarageJobDetailModal
          companyId={companyId}
          jobId={selectedJobId}
          onClose={() => setSelectedJobId(null)}
        />
      )}
    </div>
  );
};

import React, { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  AlertTriangle,
  ArrowLeft,
  CarFront,
  ChevronDown,
  Clock3,
  Receipt,
  Search,
  ShieldCheck,
  TrendingUp,
  Users,
  Wallet,
  X,
} from 'lucide-react';
import {
  type InvestorPoolBreakdownRow,
  type InvestorPoolSummary,
  type InvestorPortalSnapshot,
  type VehicleRegisterRow,
  phase5Api,
} from '../../api/phase5Api';
import { queryKeys } from '../../api/queryKeys';
import { fetchTenantReport } from '../../api/reportsApi';
import { OwnerVehicleDetailModal } from './OwnerReadOnlyDrawers';
import { BalanceBreakdownModal } from './BalanceBreakdownModal';
import {
  type AttentionAlert,
  AttentionRadar,
  CollapsibleCard,
  KpiTile,
  SectionHeader,
  formatDate,
  money,
  moneyPaise,
} from './ownerPortalPrimitives';

type Props = {
  userId: string;
  companyId: string;
  branchId?: string;
  investorPool?: InvestorPoolSummary;
  investorPoolLoading?: boolean;
  pendingExitCount: number;
  onBackToCompany?: () => void;
  onOpenReports?: () => void;
};

export const OwnerInvestorDetailModal: React.FC<{
  userId: string;
  companyId: string;
  investorId: string;
  investorSummary?: InvestorPoolBreakdownRow;
  onClose: () => void;
}> = ({ userId, companyId, investorId, investorSummary, onClose }) => {
  const [profitMode, setProfitMode] = useState<'NET' | 'GROSS'>('NET');
  const [vehFilter, setVehFilter] = useState<'ALL' | 'IN_STOCK' | 'ADVANCED' | 'SOLD'>('ALL');
  const [expandedVehicleId, setExpandedVehicleId] = useState<string | null>(null);

  const detailQuery = useQuery({
    queryKey: queryKeys.phase5.investorPortalForOwner(userId, companyId, investorId),
    queryFn: ({ signal }) => phase5Api.investorPortalForOwner(companyId, investorId, signal),
    enabled: Boolean(companyId && investorId),
    retry: false,
  });

  const snapshot: InvestorPortalSnapshot | undefined = detailQuery.data;

  const filteredVehicles = useMemo(() => {
    if (!snapshot) return [];
    if (vehFilter === 'ALL') return snapshot.vehicles;
    return snapshot.vehicles.filter((v) => {
      const ds = v.display_status || (v.sale_status !== 'NOT_SOLD' ? 'SOLD' : 'IN_STOCK');
      return ds === vehFilter;
    });
  }, [snapshot, vehFilter]);

  const activeProfit = useMemo(() => {
    if (!snapshot?.profit_summary) return null;
    return profitMode === 'GROSS'
      ? (snapshot.profit_summary.gross ?? snapshot.profit_summary)
      : (snapshot.profit_summary.net ?? snapshot.profit_summary);
  }, [snapshot, profitMode]);

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-black/50 backdrop-blur-[2px]"
      role="dialog"
      aria-modal="true"
      aria-label={`Investor Portfolio · ${snapshot?.name ?? investorSummary?.name ?? 'Investor'}`}
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="flex h-full w-full max-w-3xl flex-col overflow-y-auto border-l border-black/10 bg-slate-50 p-4 sm:p-5 shadow-2xl dark:border-zinc-800 dark:bg-zinc-950 gap-3">
        {/* Modal Header */}
        <div className="flex items-start justify-between gap-3 border-b border-black/5 pb-3 dark:border-zinc-800">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-[10px] font-bold uppercase tracking-widest text-blue-600 dark:text-blue-400">
                Investor Portfolio Subset
              </span>
              <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/12 px-2 py-0.5 text-[9px] font-bold uppercase text-emerald-700 dark:bg-emerald-500/20 dark:text-emerald-300">
                <ShieldCheck className="h-3 w-3" /> Read-Only
              </span>
            </div>
            <h2 className="mt-0.5 truncate text-lg font-extrabold text-gray-950 dark:text-white">
              {snapshot?.name ?? investorSummary?.name ?? 'Investor'}
            </h2>
            <p className="text-[11px] text-gray-500 dark:text-gray-400">
              {investorSummary?.default_fund_account_label
                ? `Default account: ${investorSummary.default_fund_account_label} · `
                : ''}
              Cycle #{investorSummary?.cycle_number ?? 1}
              {snapshot ? ` · ${snapshot.fund_position.status.replaceAll('_', ' ')}` : ''}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close investor portfolio"
            className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-black/5 text-gray-700 hover:bg-black/10 dark:bg-white/10 dark:text-gray-200 cursor-pointer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {detailQuery.isLoading ? (
          <div className="virms-glass-card rounded-2xl p-4 animate-pulse space-y-2.5" role="status">
            <div className="h-4 w-40 rounded bg-slate-200 dark:bg-zinc-800" />
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
              <div className="h-16 rounded-xl bg-slate-100 dark:bg-zinc-800/70" />
              <div className="h-16 rounded-xl bg-slate-100 dark:bg-zinc-800/70" />
              <div className="h-16 rounded-xl bg-slate-100 dark:bg-zinc-800/70" />
              <div className="h-16 rounded-xl bg-slate-100 dark:bg-zinc-800/70" />
            </div>
          </div>
        ) : detailQuery.isError || !snapshot ? (
          <div className="rounded-2xl border border-amber-200 bg-amber-50 p-4 text-xs text-amber-900 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-200">
            Could not load full portfolio details for this Investor.
          </div>
        ) : (
          <div className="flex flex-col gap-3">
            {/* Fund Position */}
            <section className="grid grid-cols-2 sm:grid-cols-4 gap-2" aria-label="Investor fund position">
              <div className="virms-glass-card rounded-xl p-3">
                <p className="text-[10px] font-bold uppercase text-gray-500 dark:text-gray-400">Credited</p>
                <p className="text-sm font-extrabold tabular-nums text-gray-950 dark:text-white mt-0.5">
                  {money(snapshot.fund_position.credit_total)}
                </p>
              </div>
              <div className="virms-glass-card rounded-xl p-3">
                <p className="text-[10px] font-bold uppercase text-gray-500 dark:text-gray-400">Committed</p>
                <p className="text-sm font-extrabold tabular-nums text-indigo-700 dark:text-indigo-300 mt-0.5">
                  {money(snapshot.fund_position.committed_vehicle_total)}
                </p>
              </div>
              <div className="virms-glass-card rounded-xl p-3">
                <p className="text-[10px] font-bold uppercase text-gray-500 dark:text-gray-400">Returned</p>
                <p className="text-sm font-extrabold tabular-nums text-gray-950 dark:text-white mt-0.5">
                  {money(snapshot.fund_position.principal_return_total)}
                </p>
              </div>
              <div className="virms-glass-card rounded-xl p-3">
                <p className="text-[10px] font-bold uppercase text-gray-500 dark:text-gray-400">Available</p>
                <p className="text-sm font-extrabold tabular-nums text-emerald-700 dark:text-emerald-300 mt-0.5">
                  {money(snapshot.fund_position.ledger_available_amount)}
                </p>
              </div>
            </section>

            {/* Running Capital & Profit Summary */}
            <section className="virms-glass-card rounded-2xl p-3.5 space-y-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="text-xs font-extrabold uppercase tracking-wider text-gray-700 dark:text-gray-200">
                    Profit &amp; Interim Summary
                  </h3>
                  <p className="text-[11px] text-gray-500 dark:text-gray-400">
                    Interim: {snapshot.interim.status === 'CONFIGURED' ? `${money(snapshot.interim.monthly_amount)} / mo` : 'Not configured'} ·{' '}
                    Due: {money(snapshot.interim.due_total ?? '0.00')} · Running Capital on Vehicles:{' '}
                    <span className="font-bold text-gray-800 dark:text-gray-200">
                      {money(snapshot.fund_position.company_running_capital_on_vehicles ?? '0.00')}
                    </span>
                  </p>
                </div>
                <div className="inline-flex rounded-full bg-black/5 p-0.5 dark:bg-white/10">
                  {(['NET', 'GROSS'] as const).map((mode) => (
                    <button
                      key={mode}
                      type="button"
                      onClick={() => setProfitMode(mode)}
                      className={`rounded-full px-2.5 py-1 text-[10px] font-bold cursor-pointer transition ${
                        profitMode === mode
                          ? 'bg-blue-600 text-white'
                          : 'text-gray-600 dark:text-gray-300'
                      }`}
                    >
                      {mode}
                    </button>
                  ))}
                </div>
              </div>

              {activeProfit ? (
                <div className="grid grid-cols-3 gap-2 text-xs">
                  <div className="virms-glass-subcard rounded-xl p-2.5">
                    <p className="text-[10px] text-gray-500 dark:text-gray-400">Total Deal Profit</p>
                    <p className="font-extrabold tabular-nums text-gray-950 dark:text-white mt-0.5">
                      {money(activeProfit.total_profit)}
                    </p>
                  </div>
                  <div className="virms-glass-subcard rounded-xl p-2.5">
                    <p className="text-[10px] text-gray-500 dark:text-gray-400">Investor Share</p>
                    <p className="font-extrabold tabular-nums text-emerald-700 dark:text-emerald-300 mt-0.5">
                      {money(activeProfit.investor_profit)}
                    </p>
                  </div>
                  <div className="virms-glass-subcard rounded-xl p-2.5">
                    <p className="text-[10px] text-gray-500 dark:text-gray-400">Company Share</p>
                    <p className="font-extrabold tabular-nums text-blue-700 dark:text-blue-300 mt-0.5">
                      {money(activeProfit.company_profit)}
                    </p>
                  </div>
                </div>
              ) : (
                <p className="text-xs text-amber-700 dark:text-amber-300">
                  Profit summary requires manual review.
                </p>
              )}
            </section>

            {/* 6M / Annual Profit Periods */}
            {snapshot.profit_periods.length > 0 && (
              <CollapsibleCard
                title="6M / Annual Profit Periods"
                summaryText={`Period reconciliation status: ${snapshot.profit_period_status.replaceAll('_', ' ')}`}
                count={snapshot.profit_periods.length}
                icon={<TrendingUp className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />}
              >
                <ul className="space-y-1.5 text-xs">
                  {snapshot.profit_periods.map((pp) => (
                    <li
                      key={`${pp.period_start}-${pp.period_end}`}
                      className="virms-glass-subcard rounded-xl px-3 py-2 flex items-center justify-between gap-2"
                    >
                      <div className="min-w-0">
                        <p className="font-bold text-gray-950 dark:text-white">
                          {formatDate(pp.period_start)} – {formatDate(pp.period_end)}
                        </p>
                        <p className="text-[10px] text-gray-500 dark:text-gray-400">
                          {pp.reconciliation_status.replaceAll('_', ' ')} · Interim: {money(pp.interim_paid)}
                        </p>
                      </div>
                      <strong className="shrink-0 tabular-nums text-emerald-700 dark:text-emerald-300">
                        {money(pp.gross_investor_profit)}
                      </strong>
                    </li>
                  ))}
                </ul>
              </CollapsibleCard>
            )}

            {/* Expense Breakdown by Category */}
            <CollapsibleCard
              title="Investor Expense & Purchase Breakdown"
              summaryText="Grouped by category across funded vehicles"
              count={snapshot.expense_breakdown?.length ?? 0}
              defaultOpen
              icon={<Receipt className="h-4 w-4 text-rose-600 dark:text-rose-400" />}
            >
              {!(snapshot.expense_breakdown?.length) ? (
                <p className="text-xs text-gray-500 dark:text-gray-400">No purchase or expense entries recorded.</p>
              ) : (
                <ul className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                  {snapshot.expense_breakdown.map((item, idx) => (
                    <li
                      key={`${item.source_kind}-${item.category}-${idx}`}
                      className="virms-glass-subcard rounded-xl px-3 py-2 flex items-center justify-between gap-2"
                    >
                      <div className="min-w-0">
                        <p className="truncate text-xs font-bold text-gray-950 dark:text-white">{item.category}</p>
                        <p className="text-[10px] text-gray-500 dark:text-gray-400">
                          {item.source_kind} · {item.entry_count} entries
                        </p>
                      </div>
                      <strong className="shrink-0 text-xs font-extrabold tabular-nums text-gray-950 dark:text-white">
                        {money(item.amount)}
                      </strong>
                    </li>
                  ))}
                </ul>
              )}
            </CollapsibleCard>

            {/* Funded Stock Vehicles & Per-Vehicle Expenses */}
            <CollapsibleCard
              title="Funded Stock Vehicles & Expenses"
              summaryText="Tap any vehicle to inspect purchase, expense items, sale & profit"
              count={snapshot.vehicles.length}
              defaultOpen
              icon={<CarFront className="h-4 w-4 text-blue-600 dark:text-blue-400" />}
            >
              <div className="flex flex-wrap items-center gap-1.5 mb-2.5">
                {(['ALL', 'IN_STOCK', 'ADVANCED', 'SOLD'] as const).map((statusKey) => (
                  <button
                    key={statusKey}
                    type="button"
                    onClick={() => setVehFilter(statusKey)}
                    className={`rounded-full px-2.5 py-1 text-[11px] font-bold cursor-pointer transition ${
                      vehFilter === statusKey
                        ? 'bg-blue-600 text-white'
                        : 'bg-black/5 text-gray-700 dark:bg-white/10 dark:text-gray-200'
                    }`}
                  >
                    {statusKey.replaceAll('_', ' ')}
                  </button>
                ))}
              </div>

              {filteredVehicles.length === 0 ? (
                <p className="text-xs text-gray-500 dark:text-gray-400">No vehicles in this filter.</p>
              ) : (
                <ul className="space-y-2">
                  {filteredVehicles.map((v) => {
                    const isOpen = expandedVehicleId === v.vehicle_id;
                    const displayStatus = v.display_status || (v.sale_status !== 'NOT_SOLD' ? 'SOLD' : 'IN_STOCK');
                    return (
                      <li key={v.vehicle_id} className="virms-glass-subcard rounded-xl p-3">
                        <button
                          type="button"
                          onClick={() => setExpandedVehicleId(isOpen ? null : v.vehicle_id)}
                          aria-expanded={isOpen}
                          className="flex w-full items-center justify-between gap-2 text-left cursor-pointer min-w-0"
                        >
                          <div className="min-w-0 flex-1">
                            <div className="flex items-center gap-2 min-w-0">
                              <span className="truncate text-xs font-extrabold text-gray-950 dark:text-white">
                                {v.registration} · {v.model}
                              </span>
                              <span className="shrink-0 rounded-full bg-blue-500/12 px-2 py-0.5 text-[10px] font-bold text-blue-700 dark:bg-blue-500/20 dark:text-blue-300">
                                {displayStatus.replaceAll('_', ' ')}
                              </span>
                            </div>
                            <p className="truncate text-[10px] text-gray-500 dark:text-gray-400 mt-0.5">
                              {v.branch_name} · Acquisition: {money(v.acquisition_cost)} · Expenses: {money(v.expenses_total)}
                            </p>
                          </div>
                          <div className="flex items-center gap-2 shrink-0">
                            <span className="text-xs font-extrabold tabular-nums text-gray-950 dark:text-white">
                              {money(v.investor_fund_used)}
                            </span>
                            <ChevronDown className={`h-4 w-4 text-gray-500 transition-transform ${isOpen ? 'rotate-180' : ''}`} />
                          </div>
                        </button>

                        {isOpen && (
                          <div className="mt-2.5 pt-2.5 border-t border-black/5 dark:border-white/10 space-y-2.5">
                            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-[11px]">
                              <div>
                                <p className="text-gray-500 dark:text-gray-400">Investor Fund Used</p>
                                <p className="font-bold tabular-nums text-gray-950 dark:text-white">
                                  {money(v.investor_fund_used)}
                                </p>
                              </div>
                              <div>
                                <p className="text-gray-500 dark:text-gray-400">Running Capital</p>
                                <p className="font-bold tabular-nums text-amber-700 dark:text-amber-300">
                                  {money(v.company_running_capital_used ?? '0.00')}
                                </p>
                              </div>
                              <div>
                                <p className="text-gray-500 dark:text-gray-400">Net Profit</p>
                                <p className="font-bold tabular-nums text-emerald-700 dark:text-emerald-300">
                                  {money(v.net_profit)}
                                </p>
                              </div>
                              <div>
                                <p className="text-gray-500 dark:text-gray-400">Investor Share</p>
                                <p className="font-bold tabular-nums text-blue-700 dark:text-blue-300">
                                  {money(v.confirmed_result?.investor_share_amount)}
                                </p>
                              </div>
                            </div>

                            {v.fund_entries && v.fund_entries.length > 0 && (
                              <div className="space-y-1">
                                <p className="text-[10px] font-bold uppercase tracking-wider text-gray-500 dark:text-gray-400">
                                  Purchase &amp; Expense Entries ({v.fund_entries.length})
                                </p>
                                <ul className="space-y-1">
                                  {v.fund_entries.map((entry) => (
                                    <li
                                      key={entry.id}
                                      className="flex items-center justify-between gap-2 rounded-lg bg-black/[0.03] px-2.5 py-1.5 text-[11px] dark:bg-white/[0.04]"
                                    >
                                      <div className="min-w-0">
                                        <span className="font-semibold text-gray-900 dark:text-white truncate block">
                                          {entry.category_label}
                                        </span>
                                        <span className="text-[10px] text-gray-500 dark:text-gray-400">
                                          {formatDate(entry.effective_at)} · {entry.branch_name} · {entry.source_kind}
                                        </span>
                                      </div>
                                      <span className="shrink-0 font-bold tabular-nums text-gray-900 dark:text-white">
                                        {money(entry.amount)}
                                      </span>
                                    </li>
                                  ))}
                                </ul>
                              </div>
                            )}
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
      </div>
    </div>
  );
};

export const OwnerInvestorPoolDashboard: React.FC<Props> = ({
  userId,
  companyId,
  branchId,
  investorPool,
  investorPoolLoading = false,
  pendingExitCount,
  onBackToCompany,
  onOpenReports,
}) => {
  const [searchTerm, setSearchTerm] = useState('');
  const [statusFilter, setStatusFilter] = useState<'all' | 'active' | 'inactive'>('all');
  const [selectedInvestorId, setSelectedInvestorId] = useState<string | null>(null);
  const [selectedVehicle, setSelectedVehicle] = useState<{ id: string; title: string } | null>(null);
  const [stockOpen, setStockOpen] = useState(false);
  const [stockStatus, setStockStatus] = useState<'all' | 'unsold' | 'advanced' | 'sold'>('all');
  const [receivablesOpen, setReceivablesOpen] = useState(false);
  const [poolFlowsOpen, setPoolFlowsOpen] = useState(false);
  const [interimOpen, setInterimOpen] = useState(false);
  const [exitsOpen, setExitsOpen] = useState(false);
  const [flowsInvestorId, setFlowsInvestorId] = useState<string>('all');
  const [poolBreakdownOpen, setPoolBreakdownOpen] = useState(false);

  const breakdownQuery = useQuery({
    queryKey: queryKeys.phase5.investorPoolBreakdown(userId, companyId, branchId),
    queryFn: ({ signal }) => phase5Api.investorPoolBreakdown(companyId, { branchId }, signal),
    enabled: Boolean(companyId),
    retry: false,
  });

  const stockVehiclesQuery = useQuery({
    queryKey: ['owner-portal', 'pool-stock-vehicles', companyId, branchId ?? 'all', stockStatus],
    queryFn: ({ signal }) =>
      phase5Api.vehicleRegister(
        companyId,
        { page: 1, branchId, context: 'stock', status: stockStatus },
        signal,
      ),
    enabled: Boolean(companyId) && stockOpen,
    retry: false,
  });

  const buyerReceivablesQuery = useQuery({
    queryKey: ['owner-portal', 'pool-buyer-receivables', companyId, branchId ?? 'all'],
    queryFn: ({ signal }) =>
      fetchTenantReport(
        { companyId, reportKey: 'buyer-receivables', branchId, page: 1, pageSize: 20 },
        signal,
      ),
    enabled: Boolean(companyId) && receivablesOpen,
    retry: false,
  });

  const poolFlowsQuery = useQuery({
    queryKey: ['owner-portal', 'investor-pool-flows', companyId, branchId ?? 'all', flowsInvestorId],
    queryFn: ({ signal }) =>
      fetchTenantReport(
        {
          companyId,
          reportKey: 'investor-income-expense',
          branchId,
          investorId: flowsInvestorId === 'all' ? undefined : flowsInvestorId,
          page: 1,
          pageSize: 30,
        },
        signal,
      ),
    enabled: Boolean(companyId) && poolFlowsOpen,
    retry: false,
  });

  const interimQuery = useQuery({
    queryKey: ['owner-portal', 'pool-interim-overview', companyId, branchId ?? 'all'],
    queryFn: ({ signal }) => phase5Api.interimOverview(companyId, { branchId }, signal),
    enabled: Boolean(companyId) && interimOpen,
    retry: false,
  });

  const exitsQuery = useQuery({
    queryKey: ['owner-portal', 'pool-exit-requests', companyId],
    queryFn: ({ signal }) => phase5Api.companyExitRequests(companyId, { page: 1 }, signal),
    enabled: Boolean(companyId) && exitsOpen,
    retry: false,
  });

  const allInvestors = breakdownQuery.data?.investors ?? [];

  const filteredInvestors = useMemo(() => {
    const q = searchTerm.trim().toLowerCase();
    return allInvestors.filter((inv) => {
      if (statusFilter === 'active' && !inv.is_active) return false;
      if (statusFilter === 'inactive' && inv.is_active) return false;
      if (q && !inv.name.toLowerCase().includes(q)) return false;
      return true;
    });
  }, [allInvestors, searchTerm, statusFilter]);

  const investorFlowRows = useMemo(
    () => (poolFlowsQuery.data?.rows ?? []).filter((r) => String(r.investor_name || '') !== 'Company'),
    [poolFlowsQuery.data?.rows],
  );

  const selectedSummary = useMemo(
    () => allInvestors.find((row) => row.investor_id === selectedInvestorId),
    [allInvestors, selectedInvestorId],
  );

  const manualReviewCount = useMemo(
    () => allInvestors.filter((row) => row.manual_review_required).length,
    [allInvestors],
  );

  const poolAlerts = useMemo<AttentionAlert[]>(() => {
    const list: AttentionAlert[] = [];
    if (moneyPaise(investorPool?.stock_buyer_receivable) > 0n) {
      list.push({
        id: 'buyer-due',
        label: 'Buyer Receivables',
        value: money(investorPool?.stock_buyer_receivable),
        tone: 'rose',
      });
    }
    if (moneyPaise(investorPool?.stock_refund_obligation) > 0n) {
      list.push({
        id: 'refund-due',
        label: 'Refund Obligations',
        value: money(investorPool?.stock_refund_obligation),
        tone: 'rose',
      });
    }
    if ((investorPool?.interim_due_count ?? 0) > 0) {
      list.push({
        id: 'interim-due',
        label: 'Interim Due',
        value: money(investorPool?.interim_due_total),
        tone: 'amber',
      });
    }
    if (pendingExitCount > 0) {
      list.push({
        id: 'exit-queue',
        label: 'Exit Notices',
        value: String(pendingExitCount),
        tone: 'indigo',
      });
    }
    if (manualReviewCount > 0) {
      list.push({
        id: 'manual-rev',
        label: 'Manual Review',
        value: String(manualReviewCount),
        tone: 'amber',
      });
    }
    return list;
  }, [investorPool, pendingExitCount, manualReviewCount]);

  return (
    <div className="flex flex-col gap-2.5 sm:gap-3" aria-label="Investor Pool Dashboard">
      {/* 1. PULSE SECTION */}
      <section className="virms-glass-card rounded-2xl p-4 sm:p-5 grid grid-cols-1 gap-3 lg:grid-cols-12 items-center">
        <div className="lg:col-span-5 min-w-0 space-y-1">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="inline-flex items-center gap-1 rounded-full bg-blue-500/12 px-2 py-0.5 text-[9px] font-bold uppercase tracking-wider text-blue-700 dark:bg-blue-500/20 dark:text-blue-300">
              <Wallet className="h-3 w-3" /> Investor Pool
            </span>
            {branchId && (
              <span className="rounded-full bg-black/5 px-2 py-0.5 text-[9px] font-bold uppercase text-gray-600 dark:bg-white/10 dark:text-gray-300">
                Company-wide Fund · Branch Vehicles
              </span>
            )}
            {onOpenReports && (
              <button
                type="button"
                onClick={onOpenReports}
                className="rounded-full bg-black/5 px-2 py-0.5 text-[9px] font-bold uppercase text-gray-700 hover:bg-black/10 dark:bg-white/10 dark:text-gray-200 cursor-pointer"
              >
                Pool Reports →
              </button>
            )}
          </div>
          <button
            type="button"
            onClick={() => setPoolBreakdownOpen(true)}
            className="block w-full rounded-xl px-1.5 py-0.5 -mx-1.5 text-left transition hover:bg-black/5 dark:hover:bg-white/5 cursor-pointer"
          >
            <p className="text-[10px] font-bold uppercase tracking-widest text-gray-500 dark:text-gray-400 pt-0.5">
              Pool Available ({investorPool?.active_investor_count ?? 0} active investors)
            </p>
            <p className="truncate text-2xl sm:text-3xl font-black tracking-tight tabular-nums text-blue-700 dark:text-blue-300">
              {investorPoolLoading && !investorPool ? 'Loading…' : money(investorPool?.available_amount)}
            </p>
          </button>
          {onBackToCompany && (
            <button
              type="button"
              onClick={onBackToCompany}
              className="inline-flex items-center gap-1 text-[11px] font-bold text-gray-600 hover:text-gray-950 dark:text-gray-300 dark:hover:text-white cursor-pointer pt-0.5"
            >
              <ArrowLeft className="h-3 w-3" /> Back to Company Dashboard
            </button>
          )}
        </div>

        <div className="lg:col-span-7 grid grid-cols-2 sm:grid-cols-3 gap-2 min-w-0">
          <div className="virms-glass-subcard rounded-xl p-2.5 min-w-0">
            <p className="truncate text-[10px] font-bold uppercase text-gray-500 dark:text-gray-400">
              Pool Credited
            </p>
            <p className="truncate text-sm sm:text-base font-extrabold tabular-nums text-gray-950 dark:text-white mt-0.5">
              {money(investorPool?.credit_total)}
            </p>
            <p className="truncate text-[10px] text-gray-500 dark:text-gray-400 mt-0.5">
              Returned: {money(investorPool?.principal_return_total)}
            </p>
          </div>
          <div className="virms-glass-subcard rounded-xl p-2.5 min-w-0">
            <p className="truncate text-[10px] font-bold uppercase text-gray-500 dark:text-gray-400">
              Deployed in Stock
            </p>
            <p className="truncate text-sm sm:text-base font-extrabold tabular-nums text-indigo-700 dark:text-indigo-300 mt-0.5">
              {money(investorPool?.used_total)}
            </p>
            <p className="truncate text-[10px] text-gray-500 dark:text-gray-400 mt-0.5">
              Reserved: {money(investorPool?.reserved_amount)}
            </p>
          </div>
          <div className="virms-glass-subcard rounded-xl p-2.5 min-w-0 col-span-2 sm:col-span-1">
            <p className="truncate text-[10px] font-bold uppercase text-gray-500 dark:text-gray-400">
              Profit Payable
            </p>
            <p className="truncate text-sm sm:text-base font-extrabold tabular-nums text-emerald-700 dark:text-emerald-300 mt-0.5">
              {money(investorPool?.investor_profit_payable)}
            </p>
            <p className="truncate text-[10px] text-gray-500 dark:text-gray-400 mt-0.5">
              Share total: {money(investorPool?.investor_share_total)}
            </p>
          </div>
        </div>
      </section>

      <AttentionRadar
        title="Pool Attention"
        calmMessage="Investor Pool collections & schedules clear"
        alerts={poolAlerts}
      />

      <section className="grid grid-cols-2 gap-2.5 lg:grid-cols-4" aria-label="Investor pool metrics">
        <KpiTile
          label="Stock Vehicles (Unsold / Sold)"
          value={`${investorPool?.unsold_stock_count ?? 0} / ${investorPool?.sold_stock_count ?? 0}`}
          subtext={`Total funded stock: ${investorPool?.stock_vehicle_count ?? 0}`}
          tone="blue"
          icon={<CarFront className="h-3.5 w-3.5" />}
        />
        <KpiTile
          label="Stock Buyer Receivable"
          value={money(investorPool?.stock_buyer_receivable)}
          subtext={`Refund obligation: ${money(investorPool?.stock_refund_obligation)}`}
          tone="rose"
          icon={<TrendingUp className="h-3.5 w-3.5" />}
        />
        <KpiTile
          label="Interim Payout Due"
          value={money(investorPool?.interim_due_total)}
          subtext={`${investorPool?.interim_due_count ?? 0} due cycles`}
          tone="amber"
          icon={<Clock3 className="h-3.5 w-3.5" />}
        />
        <KpiTile
          label="Pending Exit Requests"
          value={String(pendingExitCount)}
          subtext="Company-level notice queue"
          tone={pendingExitCount > 0 ? 'amber' : 'zinc'}
          icon={<ShieldCheck className="h-3.5 w-3.5" />}
        />
      </section>

      {/* 2. INVESTORS SECTION */}
      <SectionHeader title="Investors" subtitle="Individual investor accounts & read-only portfolio subsets" />

      <section className="virms-glass-card rounded-2xl p-3.5 sm:p-4 space-y-3" aria-label="Per-investor accounts">
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-center gap-2">
            <Users className="h-4 w-4 text-blue-600 dark:text-blue-400 shrink-0" />
            <div>
              <h2 className="text-sm font-extrabold text-gray-950 dark:text-white">
                Individual Investor Accounts
              </h2>
              <p className="text-[11px] text-gray-500 dark:text-gray-400">
                Tap any Investor to open their vehicles, expenses &amp; portfolio breakdown
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-1.5">
            {(['all', 'active', 'inactive'] as const).map((st) => (
              <button
                key={st}
                type="button"
                onClick={() => setStatusFilter(st)}
                className={`rounded-full px-2.5 py-1 text-[11px] font-bold cursor-pointer transition ${
                  statusFilter === st
                    ? 'bg-blue-600 text-white'
                    : 'bg-black/5 text-gray-700 dark:bg-white/10 dark:text-gray-200'
                }`}
              >
                {st === 'all' ? 'All' : st === 'active' ? 'Active' : 'Inactive'}
              </button>
            ))}
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-gray-400" />
              <input
                type="search"
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
                placeholder="Search investor..."
                aria-label="Search investors"
                className="w-40 sm:w-48 rounded-full border border-black/10 bg-white/75 pl-8 pr-3 py-1 text-xs text-gray-900 placeholder:text-gray-400 focus:outline-none focus:ring-2 focus:ring-blue-500/40 dark:border-white/10 dark:bg-zinc-900/70 dark:text-white"
              />
            </div>
          </div>
        </div>

        {breakdownQuery.isLoading ? (
          <p className="text-xs text-gray-500">Loading individual investor accounts…</p>
        ) : breakdownQuery.isError ? (
          <p className="text-xs text-amber-700 dark:text-amber-300">
            Could not load individual investor breakdown.
          </p>
        ) : filteredInvestors.length === 0 ? (
          <p className="text-xs text-gray-500 dark:text-gray-400">No investors match the filter.</p>
        ) : (
          <ul className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
            {filteredInvestors.map((inv) => (
              <li key={inv.investor_id} className="virms-glass-subcard rounded-2xl p-3.5 space-y-2.5">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="truncate text-sm font-extrabold text-gray-950 dark:text-white">
                        {inv.name}
                      </span>
                      <span
                        className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-bold uppercase ${
                          inv.is_active
                            ? 'bg-emerald-500/12 text-emerald-700 dark:bg-emerald-500/20 dark:text-emerald-300'
                            : 'bg-gray-200 text-gray-600 dark:bg-zinc-800 dark:text-gray-400'
                        }`}
                      >
                        {inv.is_active ? 'Active' : 'Inactive'}
                      </span>
                      {inv.exit_status !== 'NONE' && (
                        <span className="shrink-0 rounded-full bg-rose-500/12 px-2 py-0.5 text-[10px] font-bold uppercase text-rose-700 dark:bg-rose-500/20 dark:text-rose-300">
                          {inv.exit_status.replaceAll('_', ' ')}
                        </span>
                      )}
                    </div>
                    <p className="text-[11px] text-gray-500 dark:text-gray-400 mt-0.5 truncate">
                      Cycle #{inv.cycle_number} · Stock: {inv.unsold_stock_count} Unsold / {inv.sold_stock_count} Sold
                      {inv.default_fund_account_label ? ` · ${inv.default_fund_account_label}` : ''}
                    </p>
                  </div>

                  <button
                    type="button"
                    onClick={() => setSelectedInvestorId(inv.investor_id)}
                    className="shrink-0 rounded-full bg-blue-600 px-3 py-1 text-[11px] font-bold text-white hover:bg-blue-700 active:scale-95 transition cursor-pointer"
                  >
                    View Portfolio
                  </button>
                </div>

                {inv.manual_review_required ? (
                  <p className="text-[11px] font-semibold text-amber-700 dark:text-amber-300">
                    Fund recovery review required — inspect portfolio for details.
                  </p>
                ) : (
                  <div className="grid grid-cols-3 sm:grid-cols-5 gap-2 pt-2 border-t border-black/5 dark:border-white/10 text-[11px]">
                    <div>
                      <p className="text-[10px] text-gray-500 dark:text-gray-400">Credited</p>
                      <p className="font-bold tabular-nums text-gray-950 dark:text-white">
                        {money(inv.credit_total)}
                      </p>
                    </div>
                    <div>
                      <p className="text-[10px] text-gray-500 dark:text-gray-400">Deployed</p>
                      <p className="font-bold tabular-nums text-indigo-700 dark:text-indigo-300">
                        {money(inv.used_total)}
                      </p>
                    </div>
                    <div>
                      <p className="text-[10px] text-gray-500 dark:text-gray-400">Available</p>
                      <p className="font-extrabold tabular-nums text-emerald-700 dark:text-emerald-300">
                        {money(inv.available_amount)}
                      </p>
                    </div>
                    <div>
                      <p className="text-[10px] text-gray-500 dark:text-gray-400">Profit Payable</p>
                      <p className="font-bold tabular-nums text-blue-700 dark:text-blue-300">
                        {money(inv.investor_profit_payable)}
                      </p>
                    </div>
                    <div>
                      <p className="text-[10px] text-gray-500 dark:text-gray-400">Interim Due</p>
                      <p className="font-bold tabular-nums text-amber-700 dark:text-amber-300">
                        {money(inv.interim_due_amount)}
                      </p>
                    </div>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* 3. STOCK & SALES SECTION */}
      <SectionHeader title="Stock & Sales" subtitle="Funded vehicles, buyer receivables & refund watchlist" />

      <CollapsibleCard
        title="Stock Vehicles Watchlist"
        summaryText={`${investorPool?.unsold_stock_count ?? 0} unsold · ${investorPool?.sold_stock_count ?? 0} sold · tap vehicle for full breakdown`}
        count={investorPool?.stock_vehicle_count}
        onToggle={setStockOpen}
        icon={<CarFront className="h-4 w-4 text-blue-600 dark:text-blue-400" />}
      >
        <div className="flex flex-wrap items-center gap-1.5 mb-2.5">
          {(['all', 'unsold', 'advanced', 'sold'] as const).map((st) => (
            <button
              key={st}
              type="button"
              onClick={() => setStockStatus(st)}
              className={`rounded-full px-2.5 py-1 text-[11px] font-bold cursor-pointer transition ${
                stockStatus === st
                  ? 'bg-blue-600 text-white'
                  : 'bg-black/5 text-gray-700 dark:bg-white/10 dark:text-gray-200'
              }`}
            >
              {st === 'all' ? 'All' : st === 'unsold' ? 'In Stock' : st === 'advanced' ? 'Advanced' : 'Sold'}
            </button>
          ))}
        </div>

        {stockVehiclesQuery.isLoading ? (
          <p className="text-xs text-gray-500">Loading stock vehicles…</p>
        ) : !(stockVehiclesQuery.data?.results.length) ? (
          <p className="text-xs text-gray-500 dark:text-gray-400">No stock vehicles match the filter.</p>
        ) : (
          <ul className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {stockVehiclesQuery.data.results.slice(0, 12).map((v: VehicleRegisterRow) => (
              <li key={v.id}>
                <button
                  type="button"
                  onClick={() => setSelectedVehicle({ id: v.id, title: `${v.registration} · ${v.model}` })}
                  className="virms-glass-subcard w-full rounded-xl p-3 text-left flex items-center justify-between gap-2 hover:ring-1 hover:ring-blue-500/30 transition cursor-pointer"
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5">
                      <span className="truncate text-xs font-extrabold text-gray-950 dark:text-white">
                        {v.registration}
                      </span>
                      <span className="shrink-0 rounded-full bg-blue-500/12 px-2 py-0.5 text-[10px] font-bold text-blue-700 dark:bg-blue-500/20 dark:text-blue-300">
                        {v.status.replaceAll('_', ' ')}
                      </span>
                    </div>
                    <p className="truncate text-[11px] text-gray-500 dark:text-gray-400 mt-0.5">
                      {v.model} · {v.person || '—'} · {v.branch_name}
                    </p>
                  </div>
                  <strong className="shrink-0 text-xs font-extrabold tabular-nums text-gray-950 dark:text-white">
                    {money(v.total_cost)}
                  </strong>
                </button>
              </li>
            ))}
          </ul>
        )}
      </CollapsibleCard>

      <CollapsibleCard
        title="Buyer Receivables & Refund Watchlist"
        summaryText={`Buyer due: ${money(investorPool?.stock_buyer_receivable)} · Refunds due: ${money(investorPool?.stock_refund_obligation)}`}
        onToggle={setReceivablesOpen}
        icon={<AlertTriangle className="h-4 w-4 text-rose-600 dark:text-rose-400" />}
      >
        {buyerReceivablesQuery.isLoading ? (
          <p className="text-xs text-gray-500">Loading buyer receivables…</p>
        ) : buyerReceivablesQuery.isError ? (
          <p className="text-xs text-amber-700 dark:text-amber-300">Could not load buyer receivables.</p>
        ) : !(buyerReceivablesQuery.data?.rows.length) ? (
          <p className="text-xs text-gray-500 dark:text-gray-400">No unpaid buyer receivables recorded.</p>
        ) : (
          <ul className="space-y-2">
            {buyerReceivablesQuery.data.rows.slice(0, 15).map((row, idx) => (
              <li
                key={`${String(row.vehicle ?? row.registration)}-${idx}`}
                className="virms-glass-subcard rounded-xl px-3 py-2 flex items-center justify-between gap-2 text-xs"
              >
                <div className="min-w-0">
                  <p className="truncate font-bold text-gray-950 dark:text-white">
                    {String(row.vehicle ?? row.registration ?? 'Vehicle')} · {String(row.buyer ?? 'Buyer')}
                  </p>
                  <p className="truncate text-[10px] text-gray-500 dark:text-gray-400">
                    Sale: {String(row.sale_price ?? '—')} · Received: {String(row.received ?? '—')}
                  </p>
                </div>
                <strong className="shrink-0 tabular-nums text-rose-700 dark:text-rose-300">
                  {String(row.balance_due ?? row.receivable ?? row.outstanding ?? '—')}
                </strong>
              </li>
            ))}
          </ul>
        )}
      </CollapsibleCard>

      {/* 4. POOL FLOWS SECTION */}
      <SectionHeader title="Pool Flows" subtitle="Vehicle purchases, vehicle expenses, buyer receipts & payouts" />

      <CollapsibleCard
        title="Investor Pool Expenses & Cashflows"
        summaryText="Vehicle purchases, vehicle expenses, buyer receipts & investor payouts (excludes Company overhead)"
        count={investorFlowRows.length || undefined}
        onToggle={setPoolFlowsOpen}
        icon={<Receipt className="h-4 w-4 text-indigo-600 dark:text-indigo-400" />}
      >
        <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
          <label className="flex items-center gap-2 text-[11px] font-bold text-gray-600 dark:text-gray-300">
            <span>Filter Investor:</span>
            <select
              value={flowsInvestorId}
              onChange={(e) => setFlowsInvestorId(e.target.value)}
              className="rounded-lg border border-black/10 bg-white px-2.5 py-1 text-xs font-semibold text-gray-900 dark:border-white/10 dark:bg-zinc-900 dark:text-white"
            >
              <option value="all">All Investors</option>
              {allInvestors.map((inv) => (
                <option key={inv.investor_id} value={inv.investor_id}>
                  {inv.name}
                </option>
              ))}
            </select>
          </label>
        </div>

        {poolFlowsQuery.isLoading ? (
          <p className="text-xs text-gray-500">Loading Investor Pool flows…</p>
        ) : poolFlowsQuery.isError ? (
          <p className="text-xs text-amber-700 dark:text-amber-300">
            Could not load Investor Pool expenses and receipts.
          </p>
        ) : investorFlowRows.length === 0 ? (
          <p className="text-xs text-gray-500 dark:text-gray-400">No Investor Pool entries recorded yet.</p>
        ) : (
          <ul className="space-y-2">
            {investorFlowRows.slice(0, 20).map((row, idx) => {
              const isIncome = String(row.entry_type) === 'Income';
              const amtValue = isIncome ? row.income : row.expense;
              return (
                <li
                  key={`${String(row.recorded_at)}-${idx}`}
                  className="virms-glass-subcard rounded-xl px-3 py-2.5 flex items-center justify-between gap-2"
                >
                  <div className="min-w-0">
                    <p className="truncate text-xs font-bold text-gray-950 dark:text-white">
                      {String(row.investor_name || 'Investor')} · {String(row.category || 'Entry')}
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

      {/* 5. PAYOUTS & EXITS SECTION */}
      <SectionHeader title="Payouts & Exits" subtitle="Monthly interim schedule & exit notices" />

      <CollapsibleCard
        title="Monthly Interim Payout Schedule"
        summaryText={`${investorPool?.interim_due_count ?? 0} due cycles · Total ${money(investorPool?.interim_due_total ?? '0.00')}`}
        count={interimQuery.data?.due_items.length ?? investorPool?.interim_due_count}
        onToggle={setInterimOpen}
        icon={<Clock3 className="h-4 w-4 text-amber-600 dark:text-amber-400" />}
      >
        {interimQuery.isLoading ? (
          <p className="text-xs text-gray-500">Loading interim schedule…</p>
        ) : !(interimQuery.data?.due_items.length) ? (
          <p className="text-xs text-gray-500 dark:text-gray-400">No interim payouts currently due.</p>
        ) : (
          <ul className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {interimQuery.data.due_items.map((item) => (
              <li
                key={`${item.investor_id}-${item.period_month}`}
                className="virms-glass-subcard rounded-xl px-3 py-2 flex items-center justify-between gap-2 text-xs"
              >
                <div className="min-w-0">
                  <p className="truncate font-bold text-gray-950 dark:text-white">{item.investor_name}</p>
                  <p className="text-[10px] text-gray-500 dark:text-gray-400">{item.period_label}</p>
                </div>
                <strong className="shrink-0 tabular-nums text-amber-700 dark:text-amber-300">
                  {money(item.configured_amount)}
                </strong>
              </li>
            ))}
          </ul>
        )}
      </CollapsibleCard>

      <CollapsibleCard
        title="Exit Requests & Notice Tracker"
        summaryText="3-month notice deadlines, extensions & settlement status"
        count={exitsQuery.data?.count ?? pendingExitCount}
        onToggle={setExitsOpen}
        icon={<ShieldCheck className="h-4 w-4 text-rose-600 dark:text-rose-400" />}
      >
        {exitsQuery.isLoading ? (
          <p className="text-xs text-gray-500">Loading exit requests…</p>
        ) : !(exitsQuery.data?.results.length) ? (
          <p className="text-xs text-gray-500 dark:text-gray-400">No investor exit requests.</p>
        ) : (
          <ul className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {exitsQuery.data.results.map((req) => (
              <li key={req.id} className="virms-glass-subcard rounded-xl p-3 space-y-1 text-xs">
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate font-bold text-gray-950 dark:text-white">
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

      {poolBreakdownOpen && (
        <BalanceBreakdownModal
          companyId={companyId}
          metric="investor_pool_available"
          branchId={branchId}
          onClose={() => setPoolBreakdownOpen(false)}
        />
      )}

      {selectedInvestorId && (
        <OwnerInvestorDetailModal
          userId={userId}
          companyId={companyId}
          investorId={selectedInvestorId}
          investorSummary={selectedSummary}
          onClose={() => setSelectedInvestorId(null)}
        />
      )}

      {selectedVehicle && (
        <OwnerVehicleDetailModal
          companyId={companyId}
          vehicleId={selectedVehicle.id}
          vehicleTitle={selectedVehicle.title}
          onClose={() => setSelectedVehicle(null)}
        />
      )}
    </div>
  );
};

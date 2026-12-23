import React, { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  Search,
  Printer,
  Download,
  FileSpreadsheet,
  Building2,
  Calendar,
  ChevronLeft,
  ChevronRight,
  AlertCircle,
  Users,
} from 'lucide-react';
import { Data, Garage } from '../../types';
import { useAuth } from '../../auth/AuthContext';
import { useAccountingBranches } from '../../api/accountingQueries';
import { phase5Api } from '../../api/phase5Api';
import { downloadTenantReportXlsx, fetchTenantReport, useReportQuery, type LiveReportResponse } from '../../api/reportsApi';
import { downloadFormalCsv, type FormalDocumentSpec } from '../../utils/formalPrint';
import { istDateString } from '../../utils/istDate';
import { FormalPrintModal } from './FormalPrintModal';
import { ReportColorHint } from './ReportColorHint';
import {
  getActivityBadgeClass,
  getAmountTextClass,
  getSummaryCardValueClass,
  isBadgeColumn,
  resolveActiveColorHints,
} from './reportColorPalette';

interface ReportShellProps {
  activeRoute: string;
  data?: Data;
  garages?: Garage[];
  selectedGarage: string;
  onSelectGarage: (garageId: string) => void;
  onSelectRoute?: (routeKey: string) => void;
}

const ALL_REPORT_CARDS = [
  { id: 'Company Consolidated', title: 'Company Consolidated', category: 'Executive', desc: 'Combined operational results, revenues and expenses' },
  { id: 'Garage-wise', title: 'Garage-wise Performance', category: 'Branch', desc: 'Attributed components and receipts by workshop' },
  { id: 'Vehicle Cost', title: 'Vehicle Cost Ledger', category: 'Vehicles', desc: 'Purchase, expense and parts issue breakdown' },
  { id: 'Investor Fund Report', title: 'Investor Fund Report', category: 'Investment', desc: 'Capital summary, per-Investor vehicle cost & detailed fund utilization' },
  { id: 'Investor Fund Utilization', title: 'Investor Fund Utilization', category: 'Investment', desc: 'Chronological fund rotation timeline: Credits, Vehicle Uses, Recoveries & Returns', companyWideOnly: true },
  { id: 'Investor Income & Expense', title: 'Investor Income & Expense', category: 'Investment', desc: 'Chronological Income & Expense register filterable by type and Investor' },
  { id: 'Company Expenses', title: 'Expense Register', category: 'Accounting', desc: 'Vehicle and company operational expenses' },
  { id: 'Garage Jobs', title: 'Garage Jobs & Work Orders', category: 'Operations', desc: 'Work order billings, receipts and balances' },
  { id: 'Inventory Current Stock', title: 'Inventory Current Stock', category: 'Inventory', desc: 'FIFO batch costs, quantities and valuations' },
  { id: 'Inventory Purchases', title: 'Inventory Purchases', category: 'Inventory', desc: 'Procurement history and received FIFO batches' },
  { id: 'Inventory Issues', title: 'Inventory Issues', category: 'Inventory', desc: 'Parts dispensed to vehicles and job cards' },
  { id: 'Product Margin', title: 'Product Margin Analysis', category: 'Inventory', desc: 'Realized parts markup and FIFO profit margin' },
  { id: 'Sales', title: 'Vehicle Sales Register', category: 'Sales', desc: 'Vehicle sales agreements and price adjustments' },
  { id: 'Buyer Receivables', title: 'Buyer Receivables Aging', category: 'Sales', desc: 'Outstanding balances on vehicle sales' },
  { id: 'Customer Garage Receivables', title: 'Customer Garage Receivables', category: 'Operations', desc: 'Unpaid customer repair and service invoices' },
  { id: 'Running Capital', title: 'Running Capital Ledger', category: 'Accounting', desc: 'Vehicle-linked company capital and recoveries' },
  { id: 'Company Result', title: 'Operational Cash Result', category: 'Financial', desc: 'Operating cash flow and margin components' },
  { id: 'Owner Distribution', title: 'Owner Distribution', category: 'Governance', desc: 'Confirmed Company periods, Owner snapshots and partial payouts', companyWideOnly: true },
];

function formatDecimalINR(val: string | number | null | undefined): string {
  if (val === undefined || val === null || val === '') return '—';
  const num = typeof val === 'number' ? val : Number(val);
  if (!Number.isFinite(num)) return String(val);
  const sign = num < 0 ? '-' : '';
  return `${sign}₹${Math.abs(num).toLocaleString('en-IN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

export const ReportShell: React.FC<ReportShellProps> = ({
  activeRoute,
  selectedGarage,
  onSelectGarage,
}) => {
  const { user, currentCompany } = useAuth();
  const branchesQuery = useAccountingBranches();
  const branches = branchesQuery.data ?? [];
  const companyWideRoles = currentCompany?.company_wide_roles ?? [];
  const isCompanyWideReader =
    companyWideRoles.includes('owner') || companyWideRoles.includes('accountant');

  const isDirectory = activeRoute === 'All Reports' || activeRoute === 'Reports';
  const [searchInput, setSearchInput] = useState('');
  const [searchQuery, setSearchQuery] = useState('');
  const [fromDate, setFromDate] = useState('');
  const [toDate, setToDate] = useState('');
  const [entryType, setEntryType] = useState<'all' | 'income' | 'expense'>('all');
  const [investorId, setInvestorId] = useState<string>('all');
  const [detailMode, setDetailMode] = useState<'summary' | 'detailed'>('summary');
  const [page, setPage] = useState(1);
  const [activeReportKey, setActiveReportKey] = useState<string>(
    isDirectory ? 'Company Consolidated' : activeRoute,
  );

  const currentReportKey = isDirectory ? activeReportKey : activeRoute;
  const isIncomeExpenseReport =
    currentReportKey === 'Investor Income & Expense' ||
    currentReportKey === 'investor-income-expense';
  const isFundUtilizationReport =
    currentReportKey === 'Investor Fund Report' ||
    currentReportKey === 'investor-fund-report' ||
    currentReportKey === 'Investor Fund Utilization' ||
    currentReportKey === 'investor-fund-utilization';
  const isVehicleCostReport =
    currentReportKey === 'Vehicle Cost' ||
    currentReportKey === 'vehicle-cost';
  const supportsInvestorFilter =
    isIncomeExpenseReport || isFundUtilizationReport || isVehicleCostReport;
  const supportsDetailMode = isVehicleCostReport || isFundUtilizationReport;

  const visibleReportCards = ALL_REPORT_CARDS.filter(
    (card) => !('companyWideOnly' in card && card.companyWideOnly) || isCompanyWideReader,
  );

  const isFundUtilizationOnly =
    currentReportKey === 'Investor Fund Utilization' ||
    currentReportKey === 'investor-fund-utilization';

  useEffect(() => {
    if (isFundUtilizationOnly) {
      setDetailMode('detailed');
    } else if (isFundUtilizationReport || isVehicleCostReport) {
      setDetailMode('summary');
    }
  }, [isFundUtilizationOnly, isFundUtilizationReport, isVehicleCostReport]);

  const investorsQuery = useQuery({
    queryKey: ['reports', 'investors', currentCompany?.id ?? ''],
    queryFn: ({ signal }) => phase5Api.investors(currentCompany?.id ?? '', 1, signal),
    enabled: Boolean(currentCompany?.id && supportsInvestorFilter),
  });
  const investors = investorsQuery.data?.results ?? [];

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setSearchQuery(searchInput.trim());
      setPage(1);
    }, 250);
    return () => window.clearTimeout(timer);
  }, [searchInput]);

  useEffect(() => {
    setPage(1);
  }, [currentReportKey, selectedGarage, fromDate, toDate, entryType, investorId, detailMode]);

  useEffect(() => {
    if (!isCompanyWideReader && selectedGarage === 'all' && branches.length === 1) {
      onSelectGarage(branches[0].id);
    }
  }, [branches, isCompanyWideReader, onSelectGarage, selectedGarage]);

  const effectiveBranchId =
    selectedGarage && selectedGarage !== 'all' ? selectedGarage : undefined;

  const reportQuery = useReportQuery({
    userId: user?.id,
    companyId: currentCompany?.id ?? '',
    reportKey: currentReportKey,
    branchId: effectiveBranchId,
    fromDate: fromDate || undefined,
    toDate: toDate || undefined,
    search: searchQuery || undefined,
    entryType: isIncomeExpenseReport ? entryType : undefined,
    investorId: supportsInvestorFilter ? investorId : undefined,
    detailMode: supportsDetailMode ? detailMode : undefined,
    page,
    pageSize: 50,
    enabled: Boolean(currentCompany?.id),
  });

  const report = reportQuery.data;
  const fallbackCard = ALL_REPORT_CARDS.find((c) => c.id === currentReportKey);
  const reportTitle = report?.name ?? fallbackCard?.title ?? currentReportKey;
  const reportDescription = report?.description ?? fallbackCard?.desc ?? '';
  const columns = report?.columns ?? [];
  const rows = report?.rows ?? [];
  const summary = report?.summary ?? [];
  const pagination = report?.pagination;
  const activeColorHints = resolveActiveColorHints(columns, rows, summary);

  const [printOpen, setPrintOpen] = useState(false);
  const [printLoading, setPrintLoading] = useState(false);
  const [printError, setPrintError] = useState<string | null>(null);
  const [printSpec, setPrintSpec] = useState<FormalDocumentSpec | null>(null);

  const buildReportPrintSpec = (payload: LiveReportResponse): FormalDocumentSpec => {
    const isInvFund =
      payload.report_key === 'investor-fund-report' ||
      payload.report_key === 'investor-fund-utilization';
    return {
      companyName: currentCompany?.name ?? 'VIRMS',
      investorName: isInvFund ? payload.filters.investor_label || 'All Investors' : undefined,
      branchName: payload.filters.branch_name,
      title: payload.name,
      subtitle: payload.description,
      documentCode: payload.report_key.toUpperCase(),
      orientation: payload.columns.length >= 6 || isInvFund ? 'landscape' : 'portrait',
      metadata: isInvFund
        ? []
        : [
            { label: 'Branch Scope', value: payload.filters.branch_name },
            {
              label: 'Date Range',
              value:
                payload.filters.from_date || payload.filters.to_date
                  ? `${payload.filters.from_date ?? 'Start'} to ${payload.filters.to_date ?? 'Today'}`
                  : 'All Dates',
            },
            { label: 'Search Filter', value: payload.filters.search || 'None' },
            ...(payload.filters.detail_mode
              ? [
                  {
                    label: 'Detail Mode',
                    value: payload.filters.detail_mode === 'detailed' ? 'Detailed' : 'Undetailed',
                  },
                ]
              : []),
            { label: 'Records', value: String(payload.pagination.total_count) },
          ],
      kpis: payload.summary,
      sections:
        payload.sections && payload.sections.length > 0
          ? payload.sections.map((sec) => ({
              title: sec.title,
              subtitle: sec.subtitle,
              columns: sec.columns,
              rows: sec.rows,
              totals: sec.totals ?? null,
            }))
          : [
              {
                columns: payload.columns,
                rows: payload.rows,
                totals: payload.totals ?? null,
              },
            ],
    };
  };

  const buildReportParams = () => ({
    companyId: currentCompany!.id,
    reportKey: currentReportKey,
    branchId: effectiveBranchId,
    fromDate: fromDate || undefined,
    toDate: toDate || undefined,
    search: searchInput.trim() || undefined,
    entryType: isIncomeExpenseReport ? entryType : undefined,
    investorId: supportsInvestorFilter ? investorId : undefined,
    detailMode: supportsDetailMode ? detailMode : undefined,
    exportAll: true,
  });

  const handleOpenPrint = async () => {
    if (!currentCompany?.id) return;
    setPrintOpen(true);
    setPrintLoading(true);
    setPrintError(null);
    try {
      const full = await fetchTenantReport(buildReportParams());
      setPrintSpec(buildReportPrintSpec(full));
    } catch (err) {
      setPrintError(err instanceof Error ? err.message : 'Could not load report for printing.');
    } finally {
      setPrintLoading(false);
    }
  };

  const handleDownloadCsv = async () => {
    if (!currentCompany?.id) return;
    try {
      const full = await fetchTenantReport(buildReportParams());
      downloadFormalCsv(
        `${full.report_key}-${istDateString()}`,
        [{ columns: full.columns, rows: full.rows, totals: full.totals ?? null }],
      );
    } catch (err) {
      setPrintOpen(true);
      setPrintError(err instanceof Error ? err.message : 'Could not export CSV.');
    }
  };

  const handleDownloadExcel = async () => {
    if (!currentCompany?.id) return;
    try {
      await downloadTenantReportXlsx(buildReportParams());
    } catch (err) {
      setPrintOpen(true);
      setPrintError(err instanceof Error ? err.message : 'Could not export Excel workbook.');
    }
  };

  const formatValue = (val: string | number | null | undefined, format?: string) => {
    if (val === undefined || val === null || val === '') return '—';
    if (format === 'currency') return formatDecimalINR(val);
    if (format === 'number') {
      const num = typeof val === 'number' ? val : Number(val);
      return Number.isFinite(num) ? num.toLocaleString('en-IN') : String(val);
    }
    return String(val);
  };

  return (
    <div className="space-y-4 sm:space-y-5 animate-in fade-in duration-150">
      {/* Top Header */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-3 pb-2 border-b border-[#f2ebe5] dark:border-zinc-800">
        <div>
          <div className="text-[10px] font-extrabold uppercase tracking-widest text-[var(--theme-primary)]">
            REPORTS &amp; ANALYTICS
          </div>
          <h1 className="text-xl sm:text-2xl font-extrabold text-gray-950 dark:text-white tracking-tight mt-0.5">
            {reportTitle}
          </h1>
          <p className="text-xs text-gray-500 dark:text-gray-400 mt-0.5 font-medium">
            {reportDescription}
          </p>
        </div>

        {/* Global Controls */}
        <div className="flex items-center gap-2 flex-wrap">
          {/* Type Filter for Investor Income & Expense */}
          {isIncomeExpenseReport && (
            <div
              role="group"
              aria-label="Filter by entry type"
              className="flex items-center p-0.5 rounded-full bg-white dark:bg-zinc-800 border border-[#e2d8ce] dark:border-zinc-700 text-xs font-semibold"
            >
              {(['all', 'income', 'expense'] as const).map((opt) => (
                <button
                  key={opt}
                  type="button"
                  onClick={() => setEntryType(opt)}
                  className={`px-3 py-1 rounded-full text-xs font-bold capitalize transition cursor-pointer ${
                    entryType === opt
                      ? 'bg-[#18181b] text-white dark:bg-white dark:text-black'
                      : 'text-gray-600 dark:text-gray-300 hover:text-gray-900 dark:hover:text-white'
                  }`}
                >
                  {opt === 'all' ? 'All' : opt === 'income' ? 'Income' : 'Expense'}
                </button>
              ))}
            </div>
          )}

          {/* Summary (Undetailed) vs Detailed Toggle */}
          {supportsDetailMode && (
            <div
              role="group"
              aria-label="Report detail mode"
              className="flex items-center p-0.5 rounded-full bg-white dark:bg-zinc-800 border border-[#e2d8ce] dark:border-zinc-700 text-xs font-semibold"
            >
              {(['summary', 'detailed'] as const).map((modeOpt) => (
                <button
                  key={modeOpt}
                  type="button"
                  onClick={() => setDetailMode(modeOpt)}
                  className={`px-3 py-1 rounded-full text-xs font-bold transition cursor-pointer ${
                    detailMode === modeOpt
                      ? 'bg-[#18181b] text-white dark:bg-white dark:text-black'
                      : 'text-gray-600 dark:text-gray-300 hover:text-gray-900 dark:hover:text-white'
                  }`}
                >
                  {modeOpt === 'summary' ? 'Undetailed' : 'Detailed'}
                </button>
              ))}
            </div>
          )}

          {/* Investor Filter */}
          {supportsInvestorFilter && (
            <div className="flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-white dark:bg-zinc-800 border border-[#e2d8ce] dark:border-zinc-700 text-xs font-semibold text-gray-700 dark:text-gray-300">
              <Users className="w-3.5 h-3.5 text-gray-500" />
              <select
                aria-label="Filter by investor"
                value={investorId}
                onChange={(e) => setInvestorId(e.target.value)}
                className="bg-transparent border-none focus:outline-none cursor-pointer pr-2 font-bold"
              >
                <option value="all">All Investors</option>
                {!isFundUtilizationReport && <option value="company">Company Only</option>}
                {investors.map((inv) => (
                  <option key={inv.id} value={inv.id}>
                    {inv.name}
                  </option>
                ))}
              </select>
            </div>
          )}

          {/* Branch Selector */}
          <div className="flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-white dark:bg-zinc-800 border border-[#e2d8ce] dark:border-zinc-700 text-xs font-semibold text-gray-700 dark:text-gray-300">
            <Building2 className="w-3.5 h-3.5 text-gray-500" />
            <select
              aria-label="Report Branch"
              value={selectedGarage}
              onChange={(e) => onSelectGarage(e.target.value)}
              className="bg-transparent border-none focus:outline-none cursor-pointer pr-2 font-bold"
            >
              <option value="all">
                {isCompanyWideReader ? 'All Authorized Branches' : 'Assigned Branches'}
              </option>
              {branches.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.name}
                </option>
              ))}
            </select>
          </div>

          {/* Date Range */}
          <div className="flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-white dark:bg-zinc-800 border border-[#e2d8ce] dark:border-zinc-700 text-xs font-semibold text-gray-700 dark:text-gray-300">
            <Calendar className="w-3.5 h-3.5 text-gray-500" />
            <input
              type="date"
              aria-label="From date"
              value={fromDate}
              onChange={(e) => setFromDate(e.target.value)}
              className="bg-transparent border-none focus:outline-none text-xs font-semibold"
            />
            <span className="text-gray-400">–</span>
            <input
              type="date"
              aria-label="To date"
              value={toDate}
              onChange={(e) => setToDate(e.target.value)}
              className="bg-transparent border-none focus:outline-none text-xs font-semibold"
            />
          </div>

          <button
            type="button"
            onClick={handleDownloadExcel}
            title="Export Excel (.xlsx)"
            aria-label="Export Excel"
            className="h-8 px-3 rounded-full bg-emerald-600 text-white hover:bg-emerald-700 flex items-center gap-1.5 text-xs font-semibold transition cursor-pointer"
          >
            <FileSpreadsheet className="w-3.5 h-3.5" />
            <span className="hidden sm:inline">Excel</span>
          </button>

          <button
            type="button"
            onClick={handleDownloadCsv}
            title="Export CSV"
            aria-label="Export CSV"
            className="h-8 px-3 rounded-full bg-white dark:bg-zinc-800 border border-[#e2d8ce] dark:border-zinc-700 hover:bg-gray-50 flex items-center gap-1.5 text-xs font-semibold text-gray-700 dark:text-gray-200 transition cursor-pointer"
          >
            <Download className="w-3.5 h-3.5" />
            <span className="hidden sm:inline">CSV</span>
          </button>

          <button
            type="button"
            onClick={() => void handleOpenPrint()}
            title="Print / Save A4 PDF"
            aria-label="Print report"
            className="h-8 px-3 rounded-full bg-[#18181b] text-white hover:bg-black flex items-center gap-1.5 text-xs font-semibold transition cursor-pointer"
          >
            <Printer className="w-3.5 h-3.5" />
            <span>Print / A4 PDF</span>
          </button>

          <ReportColorHint activeKeys={activeColorHints} />
        </div>
      </div>

      {/* Report Switcher Pills (If in Directory mode) */}
      {isDirectory && (
        <div className="flex items-center gap-1.5 overflow-x-auto pb-1 scrollbar-none">
          {visibleReportCards.map((r) => (
            <button
              key={r.id}
              type="button"
              onClick={() => setActiveReportKey(r.id)}
              className={`px-3 py-1.5 rounded-full text-xs font-bold whitespace-nowrap transition cursor-pointer ${
                activeReportKey === r.id
                  ? 'bg-[#18181b] text-white shadow-2xs'
                  : 'bg-white dark:bg-zinc-800 text-gray-600 dark:text-gray-300 border border-[#e2d8ce] dark:border-zinc-700 hover:bg-gray-50'
              }`}
            >
              {r.title}
            </button>
          ))}
        </div>
      )}

      {/* Error State */}
      {reportQuery.isError && (
        <div
          role="alert"
          className="flex items-center gap-2 rounded-2xl border border-red-200 bg-red-50 px-4 py-3 text-xs font-medium text-red-800 dark:border-red-900 dark:bg-red-950/30 dark:text-red-200"
        >
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>
            {reportQuery.error instanceof Error
              ? reportQuery.error.message
              : 'Report could not be loaded. No sample values are shown.'}
          </span>
        </div>
      )}

      {/* KPI Cards */}
      {summary.length > 0 && (
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3">
          {summary.map((card, idx) => (
            <div
              key={idx}
              className={`rounded-[24px] p-3.5 px-4 flex flex-col justify-between min-h-[80px] ${
                idx === 0
                  ? 'dashboard-card-orange text-white shadow-xs'
                  : 'dashboard-card-solid'
              }`}
            >
              <span
                className={`text-[11px] font-medium leading-none ${
                  idx === 0 ? 'text-white/90' : 'text-gray-500 dark:text-gray-400'
                }`}
              >
                {card.label}
              </span>
              <span
                className={`text-xl sm:text-2xl font-bold tracking-tight my-auto ${
                  idx === 0
                    ? 'text-white'
                    : getSummaryCardValueClass(card.label, card.value) ?? 'text-gray-950 dark:text-white'
                }`}
              >
                {card.value}
              </span>
            </div>
          ))}
        </div>
      )}

      {/* Report Table Card */}
      <div className="dashboard-card-solid rounded-[24px] overflow-hidden">
        {/* Table Search & Tools */}
        <div className="p-4 px-5 border-b border-[#f0e7df] dark:border-zinc-800 flex items-center justify-between gap-3 flex-wrap">
          <div className="relative flex-1 min-w-[200px] max-w-xs">
            <Search className="w-3.5 h-3.5 absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
            <input
              type="text"
              placeholder={`Search ${reportTitle.toLowerCase()}...`}
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
              className="w-full pl-8 pr-3 py-1.5 rounded-full text-xs bg-gray-50 dark:bg-zinc-800/60 border border-[#e2d8ce] dark:border-zinc-700 text-gray-900 dark:text-white focus:outline-none focus:ring-1 focus:ring-[var(--theme-primary)]"
            />
          </div>

          <div className="text-xs font-semibold text-gray-500 dark:text-gray-400">
            {reportQuery.isPending
              ? 'Loading report…'
              : `${pagination?.total_count ?? rows.length} record${(pagination?.total_count ?? rows.length) !== 1 ? 's' : ''}`}
          </div>
        </div>

        {/* High-density Data Table */}
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              {columns.some((c) => Boolean(c.group)) ? (
                <>
                  <tr className="border-b border-[#f0e7df] dark:border-zinc-800 bg-gray-50/50 dark:bg-zinc-800/30">
                    {(() => {
                      const nodes: React.ReactNode[] = [];
                      for (let i = 0; i < columns.length; ) {
                        const col = columns[i];
                        if (!col.group) {
                          nodes.push(
                            <th
                              key={col.key}
                              rowSpan={2}
                              className={`py-2 px-4 text-[11px] font-bold text-gray-600 dark:text-gray-300 uppercase tracking-wider align-bottom ${
                                col.align === 'right'
                                  ? 'text-right'
                                  : col.align === 'center'
                                  ? 'text-center'
                                  : 'text-left'
                              }`}
                            >
                              {col.label}
                            </th>,
                          );
                          i += 1;
                          continue;
                        }
                        const groupName = col.group;
                        let span = 0;
                        while (i + span < columns.length && columns[i + span].group === groupName) {
                          span += 1;
                        }
                        nodes.push(
                          <th
                            key={`group-${groupName}-${i}`}
                            colSpan={span}
                            className="py-2 px-4 text-center text-[11px] font-bold text-gray-700 dark:text-gray-200 uppercase tracking-wider border-b border-[#e5dcd3] dark:border-zinc-700"
                          >
                            {groupName}
                          </th>,
                        );
                        i += span;
                      }
                      return nodes;
                    })()}
                  </tr>
                  <tr className="border-b border-[#f0e7df] dark:border-zinc-800 bg-gray-50/50 dark:bg-zinc-800/30">
                    {columns
                      .filter((c) => Boolean(c.group))
                      .map((col) => (
                        <th
                          key={col.key}
                          className={`py-1.5 px-3 text-[10px] font-bold text-gray-500 dark:text-gray-400 uppercase tracking-wider ${
                            col.align === 'right'
                              ? 'text-right'
                              : col.align === 'center'
                              ? 'text-center'
                              : 'text-left'
                          }`}
                        >
                          {col.label}
                        </th>
                      ))}
                  </tr>
                </>
              ) : (
                <tr className="border-b border-[#f0e7df] dark:border-zinc-800 bg-gray-50/50 dark:bg-zinc-800/30">
                  {columns.map((col) => (
                    <th
                      key={col.key}
                      className={`py-3 px-4 text-[11px] font-bold text-gray-600 dark:text-gray-300 uppercase tracking-wider ${
                        col.align === 'right'
                          ? 'text-right'
                          : col.align === 'center'
                          ? 'text-center'
                          : 'text-left'
                      }`}
                    >
                      {col.label}
                    </th>
                  ))}
                </tr>
              )}
            </thead>
            <tbody className="divide-y divide-[#f5ede5] dark:divide-zinc-800/60">
              {reportQuery.isPending ? (
                <tr>
                  <td
                    colSpan={Math.max(1, columns.length)}
                    className="py-12 text-center text-xs text-gray-500 dark:text-gray-400 font-medium"
                  >
                    Loading live report data…
                  </td>
                </tr>
              ) : rows.length === 0 ? (
                <tr>
                  <td
                    colSpan={Math.max(1, columns.length)}
                    className="py-12 text-center text-xs text-gray-500 dark:text-gray-400 font-medium"
                  >
                    No matching records found.
                  </td>
                </tr>
              ) : (
                rows.map((row, rowIdx) => (
                  <tr
                    key={rowIdx}
                    className="hover:bg-gray-50/70 dark:hover:bg-zinc-800/40 transition-colors"
                  >
                    {columns.map((col) => {
                      const rawCell = row[col.key];
                      const badgeCls = isBadgeColumn(col.key)
                        ? getActivityBadgeClass(rawCell)
                        : null;
                      const amountCls =
                        col.format === 'currency'
                          ? getAmountTextClass(col.key, rawCell, row)
                          : null;
                      return (
                        <td
                          key={col.key}
                          className={`py-3 px-4 font-medium ${
                            amountCls ?? 'text-gray-900 dark:text-gray-100'
                          } ${
                            col.align === 'right'
                              ? 'text-right font-mono font-semibold'
                              : col.align === 'center'
                              ? 'text-center'
                              : 'text-left'
                          }`}
                        >
                          {badgeCls ? (
                            <span
                              className={`inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-bold whitespace-nowrap ${badgeCls}`}
                            >
                              {formatValue(rawCell, col.format)}
                            </span>
                          ) : (
                            formatValue(rawCell, col.format)
                          )}
                        </td>
                      );
                    })}
                  </tr>
                ))
              )}
            </tbody>
            {report?.totals && columns.length > 0 && (
              <tfoot>
                <tr className="border-t-2 border-[#e2d8ce] dark:border-zinc-700 bg-gray-50/80 dark:bg-zinc-800/50 font-bold">
                  {columns.map((col) => {
                    const totalVal = report.totals?.[col.key];
                    const totalCls =
                      col.format === 'currency'
                        ? getAmountTextClass(col.key, totalVal, report.totals ?? undefined)
                        : null;
                    return (
                      <td
                        key={col.key}
                        className={`py-3 px-4 ${
                          totalCls ?? 'text-gray-950 dark:text-white'
                        } ${
                          col.align === 'right'
                            ? 'text-right font-mono'
                            : col.align === 'center'
                            ? 'text-center'
                            : 'text-left'
                        }`}
                      >
                        {formatValue(totalVal, col.format)}
                      </td>
                    );
                  })}
                </tr>
              </tfoot>
            )}
          </table>
        </div>

        {/* Server Pagination Controls */}
        {pagination && pagination.total_pages > 1 && (
          <div className="px-5 py-3 border-t border-[#f0e7df] dark:border-zinc-800 flex items-center justify-between text-xs text-gray-600 dark:text-gray-300">
            <span>
              Page {pagination.page} of {pagination.total_pages}
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={pagination.page <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                className="px-2.5 py-1 rounded-lg border border-[#e2d8ce] dark:border-zinc-700 disabled:opacity-40 flex items-center gap-1 cursor-pointer"
              >
                <ChevronLeft className="w-3.5 h-3.5" /> Prev
              </button>
              <button
                type="button"
                disabled={pagination.page >= pagination.total_pages}
                onClick={() => setPage((p) => p + 1)}
                className="px-2.5 py-1 rounded-lg border border-[#e2d8ce] dark:border-zinc-700 disabled:opacity-40 flex items-center gap-1 cursor-pointer"
              >
                Next <ChevronRight className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>
        )}
      </div>
      {printOpen && (
        <FormalPrintModal
          spec={printSpec}
          csvFilename={printSpec ? `${currentReportKey.toLowerCase().replace(/\s+/g, '-')}-${istDateString()}` : undefined}
          onDownloadExcel={currentCompany?.id ? handleDownloadExcel : undefined}
          isLoading={printLoading}
          error={printError}
          onClose={() => setPrintOpen(false)}
        />
      )}
    </div>
  );
};

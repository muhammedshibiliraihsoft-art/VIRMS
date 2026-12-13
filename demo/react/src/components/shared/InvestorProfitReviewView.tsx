import React, { FormEvent, useEffect, useState } from 'react';
import { AlertTriangle, Printer, RefreshCw } from 'lucide-react';
import { FormalPrintModal } from './FormalPrintModal';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useAuth } from '../../auth/AuthContext';
import { accountingAccounts } from '../../api/accountingApi';
import { authApi } from '../../api/authApi';
import { InvestorProfitPosition, phase5Api } from '../../api/phase5Api';
import { InvestorProfitRepaymentForm } from './InvestorProfitRepaymentForm';
import { InvestorProfitFutureAdjustmentForm } from './InvestorProfitFutureAdjustmentForm';
import { InvestorExitPrincipalPaymentForm } from './InvestorExitPrincipalPaymentForm';
import { InvestorExitLossApplicationForm } from './InvestorExitLossApplicationForm';
import { InvestorExitProfitPaymentForm } from './InvestorExitProfitPaymentForm';
import { queryKeys } from '../../api/queryKeys';
import { ProfitCalendarSettings } from './Phase5WorkspaceView';

import { PageKpiRow } from './PageKpiRow';

function money(value: string) {
  if (!/^-?\d+\.\d{2}$/.test(value)) return '—';
  const negative = value.startsWith('-');
  const unsigned = negative ? value.slice(1) : value;
  const [whole, fraction] = unsigned.split('.');
  const grouped = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 0 }).format(BigInt(whole));
  return `${negative ? '-' : ''}₹${grouped}.${fraction}`;
}

function date(value: string | null) {
  if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return '—';
  const [year, month, day] = value.split('-').map(Number);
  return new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium' }).format(new Date(year, month - 1, day, 12));
}

export const InvestorProfitReviewView: React.FC<{ mode?: 'profit' | 'settlement' }> = ({ mode = 'profit' }) => {
  const { user, currentCompany } = useAuth();
  const queryClient = useQueryClient();
  const canWrite = Boolean(currentCompany?.company_wide_roles.includes('accountant'));
  const canReadConsolidated = Boolean(
    currentCompany?.company_wide_roles.includes('accountant') ||
    currentCompany?.company_wide_roles.includes('owner'),
  );
  const [investorId, setInvestorId] = useState('');
  const [portalLoginId, setPortalLoginId] = useState('');
  const [revokeReason, setRevokeReason] = useState('');
  const [reconciliationReasons, setReconciliationReasons] = useState<Record<string, string>>({});
  const [positionReasons, setPositionReasons] = useState<Record<string, string>>({});
  const [repayment, setRepayment] = useState<{ companyId: string; investorId: string; position: InvestorProfitPosition } | null>(null);
  const [futureAdjustment, setFutureAdjustment] = useState<{ companyId: string; investorId: string; position: InvestorProfitPosition; periodEnd: string } | null>(null);
  const localDateTimeValue = () => {
    const d = new Date();
    d.setMinutes(d.getMinutes() - d.getTimezoneOffset());
    return d.toISOString().slice(0, 16);
  };
  const [noticeDeadline, setNoticeDeadline] = useState('');
  const [noticeReason, setNoticeReason] = useState('');
  const [cancellationReviewReason, setCancellationReviewReason] = useState('');
  const [exitCloseReason, setExitCloseReason] = useState('');
  const [earlyClosure, setEarlyClosure] = useState(false);
  const [overpaymentDispositionChoice, setOverpaymentDispositionChoice] = useState<Record<string, 'KEEP_OPEN' | 'WAIVE'>>({});
  const [overpaymentDispositionReason, setOverpaymentDispositionReason] = useState<Record<string, string>>({});
  const [repayForms, setRepayForms] = useState<Record<string, { branchId: string; accountId: string; amount: string; effectiveAt: string; note: string }>>({});
  const [editForms, setEditForms] = useState<Record<string, { open: boolean; appliedAmount: string; note: string; reason: string }>>({});
  const [excessChoiceForms, setExcessChoiceForms] = useState<Record<string, { choice: 'KEEP_DUE_BACK' | 'REFUND'; reason: string }>>({});
  const [refundForms, setRefundForms] = useState<Record<string, { branchId: string; accountId: string; amount: string; effectiveAt: string; reason: string }>>({});
  const [actionError, setActionError] = useState<string | null>(null);
  const [printOpen, setPrintOpen] = useState(false);

  const investorsQuery = useQuery({
    queryKey: currentCompany && user
      ? queryKeys.phase5.investors(user.id, currentCompany.id, 1)
      : ['phase8', 'investors-unavailable'],
    queryFn: async ({ signal }) => {
      if (!currentCompany) throw new Error('A verified Company is required.');
      const rows = [];
      let page = 1;
      let result = await phase5Api.investors(currentCompany.id, page, signal);
      rows.push(...result.results);
      while (result.next) {
        result = await phase5Api.investors(currentCompany.id, ++page, signal);
        rows.push(...result.results);
      }
      return rows;
    },
    enabled: Boolean(user && currentCompany && canReadConsolidated),
    retry: false,
  });

  useEffect(() => {
    const rows = investorsQuery.data ?? [];
    if (!rows.some((row) => row.id === investorId)) setInvestorId(rows[0]?.id ?? '');
  }, [investorId, investorsQuery.data]);

  useEffect(() => {
    setNoticeDeadline('');
    setNoticeReason('');
    setCancellationReviewReason('');
  }, [investorId]);

  const projectionKey = user && currentCompany && investorId
      ? queryKeys.phase5.investorProfitPeriodProjection(user.id, currentCompany.id, investorId)
      : ['phase8', 'investor-profit-periods-unavailable'];
  const projectionQuery = useQuery({
    queryKey: projectionKey,
    queryFn: ({ signal }) => currentCompany && investorId
      ? phase5Api.investorProfitPeriodProjection(currentCompany.id, investorId, signal)
      : Promise.reject(new Error('Select an Investor.')),
    enabled: Boolean(user && currentCompany && canReadConsolidated && investorId),
    retry: false,
  });

  const positionMutation = useMutation({
    mutationFn: (input: { reconciliation_id: string; expected_source_version: string; reason: string }) =>
      currentCompany && user && investorId
        ? phase5Api.confirmInvestorProfitPosition(currentCompany.id, user.id, investorId, input)
        : Promise.reject(new Error('Select an Investor.')),
    onSuccess: async () => {
      setPositionReasons({});
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: projectionKey }),
        queryClient.invalidateQueries({ queryKey: exitKey }),
      ]);
    },
  });
  const reconciliationMutation = useMutation({
    mutationFn: (input: { period_start: string; expected_source_version: string; reason: string }) =>
      currentCompany && user && investorId
        ? phase5Api.reconcileInvestorProfitPeriod(currentCompany.id, user.id, investorId, input)
        : Promise.reject(new Error('A verified Company, Accountant and Investor are required.')),
    onSuccess: async (reconciliation, input) => {
      queryClient.setQueryData<Awaited<ReturnType<typeof phase5Api.investorProfitPeriodProjection>>>(
        projectionKey,
        (current) => current ? ({
          ...current,
          periods: current.periods.map((period) => period.period_start === input.period_start ? {
            ...period,
            reconciliation_status: 'RECONCILED',
            reconciliation_id: reconciliation.id,
            reconciliation_version: reconciliation.version,
            last_reconciled_net_position: reconciliation.net_position,
            last_restatement_adjustment: reconciliation.restatement_adjustment,
          } : period),
        }) : current,
      );
      setReconciliationReasons((current) => ({
        ...current,
        [investorId + ':' + input.period_start]: '',
      }));
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: projectionKey }),
        queryClient.invalidateQueries({ queryKey: exitKey }),
      ]);
    },
  });

  const bindingKey = user && currentCompany && investorId
    ? queryKeys.phase5.investorPortalBinding(user.id, currentCompany.id, investorId)
    : ['phase10', 'portal-binding-unavailable'];
  const exitKey = user && currentCompany && investorId
    ? ['companies', user.id, currentCompany.id, 'phase8', 'investor-exit-requests', investorId]
    : ['phase8', 'investor-exit-unavailable'];
  const exitQuery = useQuery({
    queryKey: exitKey,
    queryFn: ({ signal }) => currentCompany && investorId
      ? phase5Api.investorExitRequests(currentCompany.id, investorId, signal)
      : Promise.reject(new Error('Select an Investor.')),
    enabled: Boolean(user && currentCompany && canReadConsolidated && investorId),
    retry: false,
  });
  const companyExitQueueQuery = useQuery({
    queryKey: user && currentCompany
      ? ['companies', user.id, currentCompany.id, 'phase8', 'company-exit-requests']
      : ['phase8', 'company-exit-unavailable'],
    queryFn: ({ signal }) => currentCompany && phase5Api.companyExitRequests
      ? phase5Api.companyExitRequests(currentCompany.id, undefined, signal)
      : Promise.resolve({ count: 0, next: null, previous: null, results: [] }),
    enabled: Boolean(user && currentCompany && canReadConsolidated),
    retry: false,
  });
  const activeExit = exitQuery.data?.results.find((entry) => entry.status === 'REQUESTED' || entry.status === 'CANCELLATION_PENDING');
  const settledExits = (exitQuery.data?.results ?? []).filter((entry) => entry.status === 'SETTLED' || entry.status === 'CANCELLED');
  const focusedExit = activeExit ?? (exitQuery.data?.results ?? []).find((entry) => entry.status === 'SETTLED');
  const settlementQuery = useQuery({
    queryKey: activeExit && user && currentCompany
      ? [...exitKey, activeExit.id, 'settlement-position']
      : ['phase8', 'exit-settlement-unavailable'],
    queryFn: ({ signal }) => currentCompany && investorId && activeExit
      ? phase5Api.investorExitSettlementPosition(currentCompany.id, investorId, activeExit.id, signal)
      : Promise.reject(new Error('An open Exit request is required.')),
    enabled: Boolean(user && currentCompany && canReadConsolidated && investorId && activeExit),
    retry: false,
  });
  const settlementHistoryQuery = useQuery({
    queryKey: focusedExit && user && currentCompany
      ? [...exitKey, focusedExit.id, 'settlement-history']
      : ['phase8', 'exit-settlement-history-unavailable'],
    queryFn: ({ signal }) => currentCompany && investorId && focusedExit && phase5Api.investorExitSettlementHistory
      ? phase5Api.investorExitSettlementHistory(currentCompany.id, investorId, focusedExit.id, signal)
      : Promise.resolve(null),
    enabled: Boolean(user && currentCompany && canReadConsolidated && investorId && focusedExit),
    retry: false,
  });
  const hasDispositions = Boolean(
    (settlementQuery.data?.overpayment_dispositions?.length ?? 0) > 0 ||
    (settlementHistoryQuery.data?.overpayment_dispositions?.length ?? 0) > 0,
  );
  const branchesQuery = useQuery({
    queryKey: user && currentCompany ? queryKeys.phase5.branches(user.id, currentCompany.id) : ['phase8', 'exit-branches-none'],
    queryFn: async ({ signal }) => {
      if (!currentCompany) return [];
      const rows = [];
      let pageNumber = 1;
      let pageResult = await authApi.phase5Branches(currentCompany.id, pageNumber, signal);
      rows.push(...pageResult.results);
      while (pageResult.next) {
        pageNumber += 1;
        pageResult = await authApi.phase5Branches(currentCompany.id, pageNumber, signal);
        rows.push(...pageResult.results);
      }
      return rows;
    },
    enabled: Boolean(user && currentCompany && canReadConsolidated && canWrite && hasDispositions),
    retry: false,
  });
  const accountsQuery = useQuery({
    queryKey: user && currentCompany ? ['phase8', user.id, 'exit-accounts', currentCompany.id] : ['phase8', 'exit-accounts-none'],
    queryFn: ({ signal }) => currentCompany
      ? accountingAccounts(currentCompany.id, signal).then((rows) => rows.filter((a) => a.is_active))
      : Promise.resolve([]),
    enabled: Boolean(user && currentCompany && canReadConsolidated && canWrite && hasDispositions),
    retry: false,
  });
  const extendNoticeMutation = useMutation({
    mutationFn: () => currentCompany && user && investorId && activeExit && noticeDeadline
      ? phase5Api.extendInvestorExitNotice(currentCompany.id, user.id, investorId, activeExit.id, new Date(noticeDeadline).toISOString(), noticeReason)
      : Promise.reject(new Error('Select an active Exit request and deadline.')),
    onSuccess: async () => {
      setNoticeDeadline('');
      setNoticeReason('');
      await queryClient.invalidateQueries({ queryKey: exitKey });
      await companyExitQueueQuery.refetch();
    },
  });
  const cancellationReviewMutation = useMutation({
    mutationFn: (approve: boolean) => currentCompany && user && investorId && activeExit
      ? phase5Api.reviewInvestorExitCancellation(currentCompany.id, user.id, investorId, activeExit.id, approve, cancellationReviewReason)
      : Promise.reject(new Error('Select a pending Exit cancellation.')),
    onSuccess: async () => {
      setCancellationReviewReason('');
      await queryClient.invalidateQueries({ queryKey: exitKey });
      await companyExitQueueQuery.refetch();
    },
  });
  const exitCloseMutation = useMutation({
    mutationFn: () => currentCompany && user && investorId && activeExit && settlementQuery.data
      ? phase5Api.closeInvestorExitSettlement(currentCompany.id, user.id, investorId, activeExit.id,
          { expected_source_version: settlementQuery.data.source_version, reason: exitCloseReason, early_closure: earlyClosure })
      : Promise.reject(new Error('Reload the current Exit settlement before closing.')),
    onSuccess: async () => {
      setExitCloseReason('');
      setEarlyClosure(false);
      await queryClient.invalidateQueries({ queryKey: exitKey });
      await companyExitQueueQuery.refetch();
    },
  });
  const dispositionMutation = useMutation({
    mutationFn: (input: { positionId: string; disposition: 'KEEP_OPEN' | 'WAIVE'; reason: string }) =>
      currentCompany && user && investorId && activeExit
        ? phase5Api.recordExitOverpaymentDisposition(currentCompany.id, user.id, investorId, activeExit.id, {
            position_id: input.positionId,
            disposition: input.disposition,
            reason: input.reason,
          })
        : Promise.reject(new Error('Active Exit is required.')),
    onSuccess: async (_data, vars) => {
      setActionError(null);
      setOverpaymentDispositionReason((prev) => ({ ...prev, [vars.positionId]: '' }));
      await Promise.all([
        settlementQuery.refetch(),
        settlementHistoryQuery.refetch(),
        queryClient.invalidateQueries({ queryKey: projectionKey }),
      ]);
    },
    onError: (err) => setActionError(err instanceof Error ? err.message : 'Overpayment disposition failed.'),
  });
  const repayOverpaymentMutation = useMutation({
    mutationFn: (input: { exitId: string; dispositionId: string; branchId: string; accountId: string; amount: string; effectiveAt: string; note: string }) =>
      currentCompany && user && investorId
        ? phase5Api.recordExitOverpaymentRepayment(currentCompany.id, user.id, investorId, input.exitId, input.dispositionId, {
            branch_id: input.branchId,
            account_id: input.accountId,
            amount: input.amount,
            effective_at: new Date(input.effectiveAt).toISOString(),
            note: input.note,
          })
        : Promise.reject(new Error('Investor context is required.')),
    onSuccess: async (_data, vars) => {
      setActionError(null);
      setRepayForms((prev) => {
        const next = { ...prev };
        delete next[vars.dispositionId];
        return next;
      });
      await Promise.all([
        settlementHistoryQuery.refetch(),
        ...(activeExit ? [settlementQuery.refetch()] : []),
        queryClient.invalidateQueries({ queryKey: projectionKey }),
        ...(user && currentCompany ? [queryClient.invalidateQueries({ queryKey: queryKeys.accountingBase(user.id, currentCompany.id) })] : []),
      ]);
    },
    onError: (err) => setActionError(err instanceof Error ? err.message : 'Repayment failed.'),
  });
  const editRepaymentMutation = useMutation({
    mutationFn: (input: { exitId: string; repaymentId: string; appliedAmount: string; note: string; reason: string }) =>
      currentCompany && user && investorId
        ? phase5Api.editExitOverpaymentRepayment(currentCompany.id, user.id, investorId, input.exitId, input.repaymentId, {
            applied_amount: input.appliedAmount,
            note: input.note,
            reason: input.reason,
          })
        : Promise.reject(new Error('Investor context is required.')),
    onSuccess: async (_data, vars) => {
      setActionError(null);
      setEditForms((prev) => {
        const next = { ...prev };
        delete next[vars.repaymentId];
        return next;
      });
      await Promise.all([
        settlementHistoryQuery.refetch(),
        ...(activeExit ? [settlementQuery.refetch()] : []),
        queryClient.invalidateQueries({ queryKey: projectionKey }),
      ]);
    },
    onError: (err) => setActionError(err instanceof Error ? err.message : 'Repayment edit failed.'),
  });
  const excessChoiceMutation = useMutation({
    mutationFn: (input: { exitId: string; dispositionId: string; choice: 'KEEP_DUE_BACK' | 'REFUND'; reason: string }) =>
      currentCompany && user && investorId
        ? phase5Api.recordExitOverpaymentExcessChoice(currentCompany.id, user.id, investorId, input.exitId, input.dispositionId, {
            choice: input.choice,
            reason: input.reason,
          })
        : Promise.reject(new Error('Investor context is required.')),
    onSuccess: async () => {
      setActionError(null);
      await Promise.all([
        settlementHistoryQuery.refetch(),
        ...(activeExit ? [settlementQuery.refetch()] : []),
        queryClient.invalidateQueries({ queryKey: projectionKey }),
      ]);
    },
    onError: (err) => setActionError(err instanceof Error ? err.message : 'Excess choice failed.'),
  });
  const refundExcessMutation = useMutation({
    mutationFn: (input: { exitId: string; dispositionId: string; branchId: string; accountId: string; amount: string; effectiveAt: string; reason: string }) =>
      currentCompany && user && investorId
        ? phase5Api.recordExitOverpaymentRefund(currentCompany.id, user.id, investorId, input.exitId, input.dispositionId, {
            branch_id: input.branchId,
            account_id: input.accountId,
            amount: input.amount,
            effective_at: new Date(input.effectiveAt).toISOString(),
            reason: input.reason,
          })
        : Promise.reject(new Error('Investor context is required.')),
    onSuccess: async (_data, vars) => {
      setActionError(null);
      setRefundForms((prev) => {
        const next = { ...prev };
        delete next[vars.dispositionId];
        return next;
      });
      await Promise.all([
        settlementHistoryQuery.refetch(),
        ...(activeExit ? [settlementQuery.refetch()] : []),
        queryClient.invalidateQueries({ queryKey: projectionKey }),
        ...(user && currentCompany ? [queryClient.invalidateQueries({ queryKey: queryKeys.accountingBase(user.id, currentCompany.id) })] : []),
      ]);
    },
    onError: (err) => setActionError(err instanceof Error ? err.message : 'Excess refund failed.'),
  });
  const bindingQuery = useQuery({
    queryKey: bindingKey,
    queryFn: ({ signal }) => currentCompany && investorId
      ? phase5Api.investorPortalBinding(currentCompany.id, investorId, signal)
      : Promise.reject(new Error('Select an Investor.')),
    enabled: Boolean(user && currentCompany && canWrite && investorId),
    retry: false,
  });
  const bindMutation = useMutation({
    mutationFn: () => currentCompany && user && investorId
      ? phase5Api.bindInvestorPortalAccount(currentCompany.id, user.id, investorId, portalLoginId)
      : Promise.reject(new Error('A verified Company and Investor are required.')),
    onSuccess: async () => {
      setPortalLoginId('');
      await queryClient.invalidateQueries({ queryKey: bindingKey });
    },
  });
  const revokeMutation = useMutation({
    mutationFn: () => currentCompany && user && bindingQuery.data
      ? phase5Api.revokeInvestorPortalBinding(currentCompany.id, user.id, bindingQuery.data.id, revokeReason)
      : Promise.reject(new Error('An active portal binding is required.')),
    onSuccess: async () => {
      setRevokeReason('');
      await queryClient.invalidateQueries({ queryKey: bindingKey });
    },
  });

  const refresh = () => {
    void investorsQuery.refetch();
    if (investorId) void projectionQuery.refetch();
    if (investorId && canWrite) void bindingQuery.refetch();
    if (investorId) void exitQuery.refetch();
    if (activeExit) void settlementQuery.refetch();
  };

  const submitBinding = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (portalLoginId.trim()) bindMutation.mutate();
  };

  const submitRevocation = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (revokeReason.trim()) revokeMutation.mutate();
  };

  const submitReconciliation = (
    event: FormEvent<HTMLFormElement>,
    periodStart: string,
    periodEnd: string,
    sourceVersion: string | null,
  ) => {
    event.preventDefault();
    const reason = reconciliationReasons[investorId + ':' + periodStart + ':' + periodEnd]?.trim() ?? '';
    if (sourceVersion && reason.length >= 3 && !reconciliationMutation.isPending) {
      reconciliationMutation.mutate({
        period_start: periodStart,
        expected_source_version: sourceVersion,
        reason,
      });
    }
  };

  const periods = projectionQuery.data?.periods ?? [];
  const currentPositions = periods.flatMap(({ confirmed_position }) =>
    confirmed_position?.is_current ? [confirmed_position] : [],
  );
  const blockedPeriods = periods.filter((row) =>
    row.reconciliation_status === 'RESTATEMENT_REQUIRED' || row.reconciliation_status === 'SOURCE_REVIEW_REQUIRED',
  );
  const interimPaid = periods.reduce((total, row) => total + BigInt(row.interim_paid.replace('.', '')), 0n);
  const absoluteInterim = interimPaid < 0n ? -interimPaid : interimPaid;
  const interimText = money(`${interimPaid < 0n ? '-' : ''}${absoluteInterim / 100n}.${String(absoluteInterim % 100n).padStart(2, '0')}`);
  const kpiStatus = canReadConsolidated && (investorsQuery.isLoading || projectionQuery.isLoading)
    ? 'loading'
    : canReadConsolidated && projectionQuery.isSuccess && projectionQuery.data.investor_id === investorId &&
        projectionQuery.data.status !== 'CALENDAR_NOT_AVAILABLE'
      ? 'ready'
      : 'unavailable';

  return (
    <main className="mx-auto flex w-full max-w-6xl flex-col gap-3 pb-8" aria-label="Investor Profit review">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-gray-200 pb-3 dark:border-zinc-800">
        <div>
          <p className="text-[10px] font-bold uppercase tracking-widest text-[var(--theme-primary)]">Phase 8 · Source calculation</p>
          <h1 className="mt-1 text-xl font-extrabold text-gray-950 dark:text-white sm:text-2xl">Investor Profit period review</h1>
          <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">Confirmed Vehicle results grouped by the Investor’s Sale-date calendar.</p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={!projectionQuery.data}
            onClick={() => setPrintOpen(true)}
            className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-[#18181b] px-3 text-xs font-bold text-white disabled:opacity-40 cursor-pointer"
          >
            <Printer className="h-3.5 w-3.5" />
            Print Statement
          </button>
          <button type="button" onClick={refresh} disabled={investorsQuery.isFetching || projectionQuery.isFetching} className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-gray-200 bg-white px-3 text-xs font-bold disabled:opacity-50 dark:border-zinc-700 dark:bg-zinc-900">
            <RefreshCw className={`h-3.5 w-3.5 ${investorsQuery.isFetching || projectionQuery.isFetching ? 'animate-spin' : ''}`} />Refresh
          </button>
        </div>
      </header>

      <PageKpiRow status={kpiStatus} items={mode === 'settlement' ? [
        { label: 'Confirmed Positions', value: String(currentPositions.length) },
        { label: 'Payable Positions', value: String(currentPositions.filter((position) => position.kind === 'PAYABLE').length) },
        { label: 'Recoverable Positions', value: String(currentPositions.filter((position) => position.kind === 'RECOVERABLE').length) },
        { label: 'Blocking Periods', value: String(blockedPeriods.length) },
      ] : [
        { label: 'Investor Periods', value: String(periods.length) },
        { label: 'Reconciled Periods', value: String(periods.filter((row) => row.reconciliation_status === 'RECONCILED').length) },
        { label: 'Review Required', value: String(blockedPeriods.length) },
        { label: 'Confirmed Interim Paid', value: interimText },
      ]} />

      {!canReadConsolidated ? (
        <Notice>This consolidated Investor calculation covers every Branch and is available only to a Company-level Accountant or Owner in this Company.</Notice>
      ) : investorsQuery.isPending ? (
        <p role="status" className="rounded-xl border border-gray-200 bg-white p-4 text-xs text-gray-500 dark:border-zinc-800 dark:bg-zinc-900">Loading Investor records…</p>
      ) : investorsQuery.isError ? (
        <Notice tone="error">Investor records could not be loaded. Refresh and verify your Company access.</Notice>
      ) : investorsQuery.data?.length === 0 ? (
        <Notice>No active Investor records are available for this Company.</Notice>
      ) : (
        <>
          {(companyExitQueueQuery.data?.results.length ?? 0) > 0 && (
            <section className="rounded-xl border border-gray-200 bg-white p-3 dark:border-zinc-800 dark:bg-zinc-900" aria-label="Company Exit queue">
              <div className="flex items-center justify-between gap-2">
                <h2 className="text-sm font-extrabold text-gray-950 dark:text-white">Company Exit requests queue</h2>
                <span className="rounded-full bg-gray-100 px-2 py-0.5 text-[10px] font-bold text-gray-600 dark:bg-zinc-800 dark:text-gray-300">
                  {companyExitQueueQuery.data?.count ?? companyExitQueueQuery.data?.results.length ?? 0}
                </span>
              </div>
              <ul className="mt-2 divide-y divide-gray-100 text-xs dark:divide-zinc-800">
                {companyExitQueueQuery.data!.results.map((item) => (
                  <li key={item.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                    <div>
                      <span className="font-bold">{item.investor_name || item.investor_id}</span>
                      <span className="ml-2 rounded bg-gray-100 px-1.5 py-0.5 text-[10px] font-bold uppercase dark:bg-zinc-800">
                        {item.status.replaceAll('_', ' ')}
                      </span>
                      <p className="mt-0.5 text-[10px] text-gray-500">
                        Requested {new Date(item.requested_at).toLocaleDateString()} · Deadline {new Date(item.notice_deadline).toLocaleDateString()}
                        {item.closure?.is_early_closure ? ' · Early closure' : ''}
                      </p>
                    </div>
                    {item.investor_id && (
                      <button
                        type="button"
                        onClick={() => setInvestorId(item.investor_id!)}
                        disabled={investorId === item.investor_id}
                        className="h-8 rounded-lg border border-gray-200 px-2.5 text-[11px] font-bold disabled:opacity-50 dark:border-zinc-700"
                      >
                        {investorId === item.investor_id ? 'Selected' : 'Open review'}
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            </section>
          )}

          <label className="max-w-lg text-xs font-bold text-gray-700 dark:text-gray-300">
            Investor
            <select value={investorId} disabled={extendNoticeMutation.isPending || cancellationReviewMutation.isPending} onChange={(event) => setInvestorId(event.target.value)} className="mt-1 h-9 w-full rounded-lg border border-gray-200 bg-white px-2.5 text-xs disabled:opacity-50 dark:border-zinc-700 dark:bg-zinc-900">
              {(investorsQuery.data ?? []).map((investor) => <option key={investor.id} value={investor.id}>{investor.name}</option>)}
            </select>
          </label>

          {!canWrite && (
            <Notice>Read-only view (Company Owner). Recording reconciliations, confirmations, portal bindings, and Exit settlements requires a Company-level Accountant.</Notice>
          )}

          {mode === 'profit' && user && currentCompany && investorId && (
            <ProfitCalendarSettings
              key={investorId}
              companyId={currentCompany.id}
              userId={user.id}
              investorId={investorId}
              investorName={(investorsQuery.data ?? []).find((row) => row.id === investorId)?.name ?? 'Investor'}
              enabled
              canWrite={canWrite}
            />
          )}

          {canWrite && (
          <section className="rounded-xl border border-gray-200 bg-white p-3 dark:border-zinc-800 dark:bg-zinc-900" aria-label="Investor portal access">
            <div className="mb-2"><h2 className="text-sm font-extrabold text-gray-950 dark:text-white">Investor Portal access</h2><p className="mt-1 text-[11px] text-gray-500">Link one verified Company login to this Investor. Passwords are never requested or shown.</p></div>
            {bindingQuery.isPending ? <p role="status" className="text-xs text-gray-500">Checking current access…</p> : bindingQuery.isError ? <p role="alert" className="text-xs text-red-700 dark:text-red-300">Portal access could not be checked. Refresh before changing it.</p> : bindingQuery.data ? (
              <div className="flex flex-col gap-2 sm:flex-row sm:items-end">
                <div className="min-w-0 flex-1"><p className="text-xs font-bold">Active account: {bindingQuery.data.login_id}</p><p className="mt-0.5 text-[10px] text-gray-500">Linked {date(bindingQuery.data.effective_from.slice(0, 10))}</p></div>
                <form onSubmit={submitRevocation} className="flex flex-col gap-2 sm:flex-row sm:items-end">
                  <label className="text-[10px] font-bold text-gray-600 dark:text-gray-300">Reason to revoke<input value={revokeReason} onChange={(event) => setRevokeReason(event.target.value)} maxLength={500} required className="mt-1 h-9 w-full rounded-lg border border-gray-200 bg-white px-2.5 text-xs dark:border-zinc-700 dark:bg-zinc-900 sm:w-56" /></label>
                  <button type="submit" disabled={!revokeReason.trim() || revokeMutation.isPending} className="h-9 shrink-0 rounded-lg border border-red-300 px-3 text-xs font-bold text-red-700 disabled:opacity-50 dark:border-red-900 dark:text-red-300">{revokeMutation.isPending ? 'Revoking…' : 'Revoke access'}</button>
                </form>
              </div>
            ) : (
              <form onSubmit={submitBinding} className="flex flex-col gap-2 sm:flex-row sm:items-end">
                <label className="min-w-0 flex-1 text-[10px] font-bold text-gray-600 dark:text-gray-300">Verified login ID<input value={portalLoginId} onChange={(event) => setPortalLoginId(event.target.value)} autoComplete="off" maxLength={150} required className="mt-1 h-9 w-full rounded-lg border border-gray-200 bg-white px-2.5 text-xs dark:border-zinc-700 dark:bg-zinc-900" /></label>
                <button type="submit" disabled={!portalLoginId.trim() || bindMutation.isPending} className="h-9 shrink-0 rounded-lg bg-[#18181b] px-3 text-xs font-bold text-white disabled:opacity-50 dark:bg-white dark:text-black">{bindMutation.isPending ? 'Linking…' : 'Link Investor login'}</button>
              </form>
            )}
            {(bindMutation.error || revokeMutation.error) && <p role="alert" className="mt-2 text-xs text-red-700 dark:text-red-300">{(bindMutation.error || revokeMutation.error) instanceof Error ? (bindMutation.error || revokeMutation.error as Error).message : 'Portal access could not be changed.'}</p>}
          </section>
          )}

          <section className="rounded-xl border border-gray-200 bg-white p-3 dark:border-zinc-800 dark:bg-zinc-900" aria-label="Investor Exit notice">
            <h2 className="text-sm font-extrabold text-gray-950 dark:text-white">Investor Exit notice</h2>
            {exitQuery.isPending ? <p role="status" className="mt-2 text-xs text-gray-500">Loading Exit requests…</p> : exitQuery.isError ? <p role="alert" className="mt-2 text-xs text-red-700 dark:text-red-300">Exit requests could not be loaded.</p> : !activeExit ? <p className="mt-2 text-xs text-gray-500">No open Exit request.</p> : <>
              <p className="mt-2 text-xs text-gray-600 dark:text-gray-300">{activeExit.status.replaceAll('_', ' ')} · Current deadline: {new Date(activeExit.notice_deadline).toLocaleString()}</p>
              {(activeExit.notice_extensions?.length ?? 0) > 0 && (
                <ul className="mt-2 space-y-1 rounded-lg bg-gray-50 px-2.5 py-2 text-[10px] text-gray-600 dark:bg-zinc-950 dark:text-gray-300">
                  {activeExit.notice_extensions!.map((ext) => (
                    <li key={ext.id}>Extension #{ext.version}: {new Date(ext.previous_deadline).toLocaleDateString()} → {new Date(ext.deadline).toLocaleDateString()} · {ext.reason}</li>
                  ))}
                </ul>
              )}
              {activeExit.status === 'CANCELLATION_PENDING' && <div className="mt-2 rounded-lg border border-amber-200 bg-amber-50 p-2.5 dark:border-amber-900 dark:bg-amber-950/30">
                <p className="text-xs font-bold text-amber-900 dark:text-amber-100">Investor requested cancellation</p>
                <p className="mt-1 text-[11px] text-amber-900 dark:text-amber-100">Investor's reason: {activeExit.cancellation_reason || 'Not provided'}</p>
                {canWrite && <>
                  <label className="mt-2 block text-[10px] font-bold">Review note (optional)<input value={cancellationReviewReason} onChange={(event) => setCancellationReviewReason(event.target.value)} maxLength={500} className="mt-1 block h-9 w-full rounded-lg border border-amber-200 bg-white px-2 text-xs dark:border-amber-900 dark:bg-zinc-900" /></label>
                  <div className="mt-2 flex flex-wrap gap-2"><button type="button" disabled={cancellationReviewMutation.isPending || extendNoticeMutation.isPending} onClick={() => cancellationReviewMutation.mutate(true)} className="h-9 rounded-lg bg-[#18181b] px-3 text-xs font-bold text-white disabled:opacity-50 dark:bg-white dark:text-black">Approve cancellation</button><button type="button" disabled={cancellationReviewMutation.isPending || extendNoticeMutation.isPending} onClick={() => cancellationReviewMutation.mutate(false)} className="h-9 rounded-lg border border-gray-300 px-3 text-xs font-bold disabled:opacity-50 dark:border-zinc-700">Keep Exit open</button></div>
                  <p className="mt-1 text-[10px] text-amber-900 dark:text-amber-100">Approval cancels the Exit request. Neither option moves money.</p>
                </>}
                {cancellationReviewMutation.error && <p role="alert" className="mt-1 text-xs text-red-700 dark:text-red-300">{cancellationReviewMutation.error instanceof Error ? cancellationReviewMutation.error.message : 'Cancellation review failed.'}</p>}
              </div>}
              {canWrite && (
                <>
                  <form className="mt-2 flex flex-wrap items-end gap-2" onSubmit={(event) => { event.preventDefault(); if (noticeDeadline && noticeReason.trim().length >= 3) extendNoticeMutation.mutate(); }}>
                    <label className="text-[10px] font-bold">New deadline<input type="datetime-local" required value={noticeDeadline} onChange={(event) => setNoticeDeadline(event.target.value)} className="mt-1 block h-9 rounded-lg border border-gray-200 px-2 text-xs dark:border-zinc-700 dark:bg-zinc-900" /></label>
                    <label className="min-w-40 flex-1 text-[10px] font-bold">Reason<input required minLength={3} maxLength={500} value={noticeReason} onChange={(event) => setNoticeReason(event.target.value)} className="mt-1 block h-9 w-full rounded-lg border border-gray-200 px-2 text-xs dark:border-zinc-700 dark:bg-zinc-900" /></label>
                    <button type="submit" disabled={extendNoticeMutation.isPending || cancellationReviewMutation.isPending} className="h-9 rounded-lg bg-[#18181b] px-3 text-xs font-bold text-white disabled:opacity-50 dark:bg-white dark:text-black">{extendNoticeMutation.isPending ? 'Saving…' : 'Extend notice'}</button>
                  </form>
                  <p className="mt-1 text-[10px] text-gray-500">This records an extension; it does not settle the Exit or move money.</p>
                </>
              )}
              {extendNoticeMutation.error && <p role="alert" className="mt-1 text-xs text-red-700 dark:text-red-300">{extendNoticeMutation.error instanceof Error ? extendNoticeMutation.error.message : 'Notice extension failed.'}</p>}
              <div className="mt-3 rounded-lg border border-gray-200 p-2.5 dark:border-zinc-700" aria-label="Current Exit settlement review">
                <h3 className="text-xs font-extrabold">Current settlement review</h3>
                {settlementQuery.isPending ? <p role="status" className="mt-1 text-[11px] text-gray-500">Checking current fund, Vehicles and confirmed periods…</p> : settlementQuery.isError || !settlementQuery.data ? <p role="alert" className="mt-1 text-[11px] text-red-700 dark:text-red-300">Settlement sources could not be verified. No settlement was created.</p> : (() => {
                  const s = settlementQuery.data;
                  const nonNoticeBlockers = s.blockers.filter((b) => b !== 'EXIT_NOTICE_NOT_EXPIRED');
                  const noticeNotExpired = s.blockers.includes('EXIT_NOTICE_NOT_EXPIRED');
                  const allConfirmedZeroOrDisposed = s.confirmed_positions.every(
                    (item) => (item.kind === 'BALANCED' && Number(item.amount) === 0) || Boolean(item.overpayment_disposition),
                  );
                  const canCloseNow = !nonNoticeBlockers.length && (!noticeNotExpired || earlyClosure) && s.principal_available === '0.00' && Number(s.residual_confirmed_loss) === 0 && allConfirmedZeroOrDisposed;
                  return <>
                    <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-[11px]">
                      <p>Available principal: <strong>{s.principal_available === null ? 'Needs review' : money(s.principal_available)}</strong></p>
                      <p>Confirmed residual Loss: <strong>{money(s.residual_confirmed_loss)}</strong></p>
                      <p>Vehicles reviewed: <strong>{s.vehicles.length}</strong></p>
                    </div>
                    {s.vehicles.length > 0 && (
                      <div className="mt-2 rounded-md border border-gray-100 p-2 text-[11px] dark:border-zinc-800">
                        <p className="text-[10px] font-bold uppercase text-gray-400">Vehicles under review</p>
                        <ul className="mt-1 space-y-0.5">
                          {s.vehicles.map((v) => (
                            <li key={v.vehicle_id} className="flex justify-between gap-2">
                              <span className="font-semibold">{v.label}</span>
                              <span className="text-gray-500">{v.status.replaceAll('_', ' ')}</span>
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}
                    {s.confirmed_positions.length > 0 && (
                      <div className="mt-2 rounded-md border border-gray-100 p-2 text-[11px] dark:border-zinc-800">
                        <p className="text-[10px] font-bold uppercase text-gray-400">Confirmed Profit periods</p>
                        <ul className="mt-1 space-y-2">
                          {s.confirmed_positions.map((pos) => (
                            <li key={pos.id} className="space-y-1 border-b border-gray-100 pb-1.5 last:border-none last:pb-0 dark:border-zinc-800">
                              <div className="flex flex-wrap justify-between gap-2">
                                <span>{date(pos.period_start)} – {date(pos.period_end)} · {pos.kind}</span>
                                <strong className="tabular-nums">{money(pos.amount)}</strong>
                              </div>
                              {pos.overpayment_disposition ? (
                                <p className="text-[10px] font-semibold text-emerald-700 dark:text-emerald-300">
                                  Overpayment disposition: {pos.overpayment_disposition.disposition.replaceAll('_', ' ')} · {pos.overpayment_disposition.reason}
                                </p>
                              ) : canWrite && pos.eligible_for_overpayment_disposition && (
                                <div className="flex flex-wrap items-end gap-2 rounded bg-amber-50 p-2 text-[10px] dark:bg-amber-950/30">
                                  <label className="font-bold">
                                    Overpayment action
                                    <select
                                      value={overpaymentDispositionChoice[pos.id] ?? 'KEEP_OPEN'}
                                      onChange={(e) => setOverpaymentDispositionChoice((prev) => ({ ...prev, [pos.id]: e.target.value as 'KEEP_OPEN' | 'WAIVE' }))}
                                      className="mt-0.5 block h-8 rounded border border-gray-200 bg-white px-2 text-[11px] dark:border-zinc-700 dark:bg-zinc-900"
                                    >
                                      <option value="KEEP_OPEN">Keep open for collection</option>
                                      <option value="WAIVE">Waive with reason</option>
                                    </select>
                                  </label>
                                  <label className="min-w-40 flex-1 font-bold">
                                    Reason
                                    <input
                                      value={overpaymentDispositionReason[pos.id] ?? ''}
                                      onChange={(e) => setOverpaymentDispositionReason((prev) => ({ ...prev, [pos.id]: e.target.value }))}
                                      minLength={3}
                                      maxLength={500}
                                      placeholder="Documented reason"
                                      className="mt-0.5 block h-8 w-full rounded border border-gray-200 bg-white px-2 text-[11px] dark:border-zinc-700 dark:bg-zinc-900"
                                    />
                                  </label>
                                  <button
                                    type="button"
                                    disabled={dispositionMutation.isPending || (overpaymentDispositionReason[pos.id] ?? '').trim().length < 3}
                                    onClick={() => dispositionMutation.mutate({
                                      positionId: pos.id,
                                      disposition: overpaymentDispositionChoice[pos.id] ?? 'KEEP_OPEN',
                                      reason: overpaymentDispositionReason[pos.id] ?? '',
                                    })}
                                    className="h-8 rounded bg-[#18181b] px-2.5 font-bold text-white disabled:opacity-50 dark:bg-white dark:text-black"
                                  >
                                    Save disposition
                                  </button>
                                </div>
                              )}
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}
                    {s.blockers.length ? <div className="mt-2 rounded-md bg-amber-50 p-2 text-[10px] text-amber-950 dark:bg-amber-950/30 dark:text-amber-100">
                      <p className="font-bold">Settlement is blocked until these positions are resolved:</p>
                      <ul className="mt-1 list-disc pl-4">{s.blockers.map((blocker) => <li key={blocker}>{blocker.replaceAll('_', ' ')}</li>)}</ul>
                    </div> : <p className="mt-2 text-[10px] font-bold text-emerald-700 dark:text-emerald-300">Current sources are ready for authorized settlement review.</p>}
                    {canWrite && s.principal_available && Number(s.principal_available) > 0 &&
                      nonNoticeBlockers.length === 0 && currentCompany && user &&
                      <InvestorExitPrincipalPaymentForm companyId={currentCompany.id} userId={user.id} investorId={investorId} position={s}
                        onSaved={async () => { await settlementQuery.refetch(); await settlementHistoryQuery.refetch(); }} />}
                    {canWrite && s.confirmed_losses.length > 0 && nonNoticeBlockers.length === 0 && currentCompany && user &&
                      <InvestorExitLossApplicationForm companyId={currentCompany.id} userId={user.id} investorId={investorId} position={s}
                        onSaved={async () => { await settlementQuery.refetch(); await settlementHistoryQuery.refetch(); }} />}
                    {s.confirmed_positions.some((item) => item.kind === 'PAYABLE' && item.is_current && item.amount !== '0.00') &&
                      (s.principal_available !== '0.00' || s.residual_confirmed_loss !== '0.00') &&
                      <p className="mt-2 text-[10px] text-amber-800 dark:text-amber-200">Settle Principal and confirmed Loss first.</p>}
                    {canWrite && s.confirmed_positions.some((item) => item.kind === 'PAYABLE' && item.is_current && item.amount !== '0.00') &&
                      s.principal_available === '0.00' && s.residual_confirmed_loss === '0.00' &&
                      nonNoticeBlockers.length === 0 && currentCompany && user &&
                      <InvestorExitProfitPaymentForm companyId={currentCompany.id} userId={user.id} investorId={investorId} position={s}
                        onSaved={async () => { await settlementQuery.refetch(); await settlementHistoryQuery.refetch(); }} />}
                    {canWrite && !nonNoticeBlockers.length && s.principal_available === '0.00' && Number(s.residual_confirmed_loss) === 0 && allConfirmedZeroOrDisposed && currentCompany && user && (
                      <form className="mt-2 space-y-2 border-t border-gray-200 pt-2 dark:border-zinc-700" onSubmit={(event) => { event.preventDefault(); if (canCloseNow && exitCloseReason.trim().length >= 3) exitCloseMutation.mutate(); }}>
                        {noticeNotExpired && (
                          <label className="flex items-center gap-2 text-[11px] font-semibold text-amber-800 dark:text-amber-200">
                            <input type="checkbox" checked={earlyClosure} onChange={(e) => setEarlyClosure(e.target.checked)} className="h-4 w-4" />
                            Approve exceptional early closure (before 3-month notice expires)
                          </label>
                        )}
                        <div className="flex flex-wrap items-end gap-2">
                          <label className="min-w-40 flex-1 text-[10px] font-bold">Final settlement reason<input required minLength={3} maxLength={500} value={exitCloseReason} onChange={(event) => setExitCloseReason(event.target.value)} className="mt-1 block h-9 w-full rounded-lg border border-gray-200 px-2 text-xs dark:border-zinc-700 dark:bg-zinc-900" /></label>
                          <button type="submit" disabled={!canCloseNow || exitCloseMutation.isPending} className="h-9 rounded-lg bg-[#18181b] px-3 text-xs font-bold text-white disabled:opacity-50 dark:bg-white dark:text-black">{exitCloseMutation.isPending ? 'Closing…' : 'Close settled Exit'}</button>
                        </div>
                        {exitCloseMutation.error && <p role="alert" className="w-full text-xs text-red-700">{exitCloseMutation.error instanceof Error ? exitCloseMutation.error.message : 'Exit closure failed.'}</p>}
                      </form>
                    )}
                    <p className="mt-1 text-[10px] text-gray-500">Review order: {s.settlement_order.join(' → ')}. Principal payment records only the actual partial payment; it does not close Exit.</p>
                  </>;
                })()}
              </div>
            </>}
            {settledExits.length > 0 && (
              <div className="mt-3 border-t border-gray-100 pt-2 text-[11px] dark:border-zinc-800">
                <p className="text-[10px] font-bold uppercase text-gray-400">Past Exit requests</p>
                <ul className="mt-1 space-y-1">
                  {settledExits.map((row) => (
                    <li key={row.id} className="flex flex-wrap justify-between gap-2">
                      <span>{row.status} · requested {new Date(row.requested_at).toLocaleDateString()}{row.closure?.is_early_closure ? ' (early closure)' : ''}</span>
                      {row.closure && <span className="text-gray-500">Closed {new Date(row.closure.closed_at).toLocaleDateString()}</span>}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {settlementHistoryQuery.data && (
              <div className="mt-3 space-y-2 border-t border-gray-100 pt-3 text-xs dark:border-zinc-800" aria-label="Exit settlement history">
                <h3 className="text-xs font-extrabold">Settlement ledger &amp; overpayment follow-up</h3>
                {actionError && <p role="alert" className="text-xs text-red-700 dark:text-red-300">{actionError}</p>}
                {(settlementHistoryQuery.data.principal_payments.length > 0 ||
                  settlementHistoryQuery.data.loss_applications.length > 0 ||
                  settlementHistoryQuery.data.profit_payments.length > 0) && (
                  <div className="grid gap-2 text-[11px] sm:grid-cols-3">
                    <div className="rounded bg-gray-50 p-2 dark:bg-zinc-950">
                      <p className="font-bold">Principal paid ({settlementHistoryQuery.data.principal_payments.length})</p>
                      {settlementHistoryQuery.data.principal_payments.map((p) => (
                        <p key={p.id} className="mt-0.5 tabular-nums">{money(p.amount)} · {p.account_label} · {p.reference}</p>
                      ))}
                    </div>
                    <div className="rounded bg-gray-50 p-2 dark:bg-zinc-950">
                      <p className="font-bold">Losses applied ({settlementHistoryQuery.data.loss_applications.length})</p>
                      {settlementHistoryQuery.data.loss_applications.map((l) => (
                        <p key={l.id} className="mt-0.5 tabular-nums">{l.vehicle_label}: {money(l.amount)} ({l.source.toLowerCase()})</p>
                      ))}
                    </div>
                    <div className="rounded bg-gray-50 p-2 dark:bg-zinc-950">
                      <p className="font-bold">Profit paid ({settlementHistoryQuery.data.profit_payments.length})</p>
                      {settlementHistoryQuery.data.profit_payments.map((pp) => (
                        <p key={pp.id} className="mt-0.5 tabular-nums">{money(pp.amount)} · {pp.account_label}</p>
                      ))}
                    </div>
                  </div>
                )}
                {settlementHistoryQuery.data.overpayment_dispositions.map((disp) => {
                  const defaultBranch = branchesQuery.data?.[0]?.id ?? '';
                  const defaultAccount = accountsQuery.data?.[0]?.id ?? '';
                  const repay = repayForms[disp.id] ?? { branchId: defaultBranch, accountId: defaultAccount, amount: '', effectiveAt: '', note: '' };
                  const exChoice = excessChoiceForms[disp.id] ?? { choice: disp.excess_choice ?? 'REFUND', reason: '' };
                  const refForm = refundForms[disp.id] ?? { branchId: defaultBranch, accountId: defaultAccount, amount: '', effectiveAt: '', reason: '' };
                  return (
                    <div key={disp.id} className="space-y-2 rounded-lg border border-gray-200 p-2.5 text-[11px] dark:border-zinc-700">
                      <div className="flex flex-wrap justify-between gap-2">
                        <span className="font-bold">Overpayment disposition: {disp.disposition.replaceAll('_', ' ')}</span>
                        <span className="tabular-nums">Original {money(disp.original_amount)} · Repaid {money(disp.total_repaid)} · Remaining {money(disp.remaining_open_amount)}</span>
                      </div>
                      <p className="text-[10px] text-gray-500">Reason: {disp.reason}</p>
                      {disp.repayments.length > 0 && (
                        <ul className="space-y-1.5 border-t border-gray-100 pt-1.5 dark:border-zinc-800">
                          {disp.repayments.map((rep) => {
                            const edit = editForms[rep.id] ?? { open: false, appliedAmount: rep.applied_amount, note: rep.note, reason: '' };
                            return (
                              <li key={rep.id} className="space-y-1 rounded bg-gray-50 p-2 dark:bg-zinc-950">
                                <div className="flex flex-wrap items-center justify-between gap-2">
                                  <span className="tabular-nums">Applied {money(rep.applied_amount)} (Receipt {money(rep.receipt_amount)}) · {rep.note}</span>
                                  {canWrite && (
                                    <button type="button" onClick={() => setEditForms((prev) => ({ ...prev, [rep.id]: { ...edit, open: !edit.open } }))} className="h-7 rounded border border-gray-200 px-2 text-[10px] font-bold dark:border-zinc-700">
                                      {edit.open ? 'Cancel edit' : 'Edit entry'}
                                    </button>
                                  )}
                                </div>
                                {rep.has_corrections && (
                                  <p className="text-[10px] text-amber-700 dark:text-amber-300">Edited ({rep.correction_history.length} revision(s)); Accounting cash receipt stays immutable.</p>
                                )}
                                {canWrite && edit.open && (
                                  <form className="flex flex-wrap items-end gap-2 pt-1" onSubmit={(e) => {
                                    e.preventDefault();
                                    editRepaymentMutation.mutate({ exitId: disp.exit_request_id, repaymentId: rep.id, appliedAmount: edit.appliedAmount, note: edit.note, reason: edit.reason });
                                  }}>
                                    <label className="text-[10px] font-bold">Applied amount<input type="number" step="0.01" min="0" required value={edit.appliedAmount} onChange={(e) => setEditForms((p) => ({ ...p, [rep.id]: { ...edit, appliedAmount: e.target.value } }))} className="mt-0.5 block h-8 w-28 rounded border px-2 text-[11px]" /></label>
                                    <label className="min-w-32 flex-1 text-[10px] font-bold">Note<input value={edit.note} onChange={(e) => setEditForms((p) => ({ ...p, [rep.id]: { ...edit, note: e.target.value } }))} className="mt-0.5 block h-8 w-full rounded border px-2 text-[11px]" /></label>
                                    <label className="min-w-36 flex-1 text-[10px] font-bold">Correction reason<input required minLength={3} value={edit.reason} onChange={(e) => setEditForms((p) => ({ ...p, [rep.id]: { ...edit, reason: e.target.value } }))} className="mt-0.5 block h-8 w-full rounded border px-2 text-[11px]" /></label>
                                    <button type="submit" disabled={editRepaymentMutation.isPending} className="h-8 rounded bg-[#18181b] px-2.5 text-[10px] font-bold text-white dark:bg-white dark:text-black">Save edit</button>
                                  </form>
                                )}
                              </li>
                            );
                          })}
                        </ul>
                      )}
                      {canWrite && disp.disposition === 'KEEP_OPEN' && (
                        <form className="flex flex-wrap items-end gap-2 border-t border-gray-100 pt-2 dark:border-zinc-800" onSubmit={(e) => {
                          e.preventDefault();
                          repayOverpaymentMutation.mutate({
                            exitId: disp.exit_request_id,
                            dispositionId: disp.id,
                            branchId: repay.branchId || defaultBranch,
                            accountId: repay.accountId || defaultAccount,
                            amount: repay.amount,
                            effectiveAt: repay.effectiveAt || localDateTimeValue(),
                            note: repay.note,
                          });
                        }}>
                          <label className="text-[10px] font-bold">Branch
                            <select value={repay.branchId || defaultBranch} onChange={(e) => setRepayForms((p) => ({ ...p, [disp.id]: { ...repay, branchId: e.target.value } }))} className="mt-0.5 block h-8 rounded border px-2 text-[11px]">
                              {(branchesQuery.data ?? []).map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
                            </select>
                          </label>
                          <label className="text-[10px] font-bold">Cash/Bank account
                            <select value={repay.accountId || defaultAccount} onChange={(e) => setRepayForms((p) => ({ ...p, [disp.id]: { ...repay, accountId: e.target.value } }))} className="mt-0.5 block h-8 rounded border px-2 text-[11px]">
                              {(accountsQuery.data ?? []).map((a) => <option key={a.id} value={a.id}>{a.label}</option>)}
                            </select>
                          </label>
                          <label className="text-[10px] font-bold">Amount<input type="number" step="0.01" min="0.01" required value={repay.amount} onChange={(e) => setRepayForms((p) => ({ ...p, [disp.id]: { ...repay, amount: e.target.value } }))} className="mt-0.5 block h-8 w-28 rounded border px-2 text-[11px]" /></label>
                          <label className="text-[10px] font-bold">Date<input type="datetime-local" required value={repay.effectiveAt} onChange={(e) => setRepayForms((p) => ({ ...p, [disp.id]: { ...repay, effectiveAt: e.target.value } }))} className="mt-0.5 block h-8 rounded border px-2 text-[11px]" /></label>
                          <label className="min-w-36 flex-1 text-[10px] font-bold">Note<input required minLength={3} value={repay.note} onChange={(e) => setRepayForms((p) => ({ ...p, [disp.id]: { ...repay, note: e.target.value } }))} className="mt-0.5 block h-8 w-full rounded border px-2 text-[11px]" /></label>
                          <button type="submit" disabled={repayOverpaymentMutation.isPending} className="h-8 rounded bg-[#18181b] px-2.5 text-[10px] font-bold text-white dark:bg-white dark:text-black">Record post-Exit repayment</button>
                        </form>
                      )}
                      {Number(disp.excess_amount) > 0 && (
                        <div className="space-y-2 border-t border-amber-200 bg-amber-50 p-2 dark:border-amber-900 dark:bg-amber-950/30">
                          <p className="font-bold">Excess repayment detected: {money(disp.excess_amount)} · Refunded {money(disp.total_refunded)} · Due back remaining {money(disp.excess_due_back_remaining)}</p>
                          {canWrite && (
                          <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => {
                            e.preventDefault();
                            excessChoiceMutation.mutate({ exitId: disp.exit_request_id, dispositionId: disp.id, choice: exChoice.choice, reason: exChoice.reason });
                          }}>
                            <label className="text-[10px] font-bold">Excess disposition
                              <select value={exChoice.choice} onChange={(e) => setExcessChoiceForms((p) => ({ ...p, [disp.id]: { ...exChoice, choice: e.target.value as 'KEEP_DUE_BACK' | 'REFUND' } }))} className="mt-0.5 block h-8 rounded border px-2 text-[11px]">
                                <option value="KEEP_DUE_BACK">Keep open as due back to Investor</option>
                                <option value="REFUND">Refund excess separately</option>
                              </select>
                            </label>
                            <label className="min-w-36 flex-1 text-[10px] font-bold">Reason<input required minLength={3} value={exChoice.reason} onChange={(e) => setExcessChoiceForms((p) => ({ ...p, [disp.id]: { ...exChoice, reason: e.target.value } }))} className="mt-0.5 block h-8 w-full rounded border px-2 text-[11px]" /></label>
                            <button type="submit" disabled={excessChoiceMutation.isPending} className="h-8 rounded border border-gray-300 bg-white px-2.5 text-[10px] font-bold dark:border-zinc-700 dark:bg-zinc-900">Set excess choice</button>
                          </form>
                          )}
                          {canWrite && disp.excess_choice === 'REFUND' && Number(disp.excess_due_back_remaining) > 0 && (
                            <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => {
                              e.preventDefault();
                              refundExcessMutation.mutate({
                                exitId: disp.exit_request_id,
                                dispositionId: disp.id,
                                branchId: refForm.branchId || defaultBranch,
                                accountId: refForm.accountId || defaultAccount,
                                amount: refForm.amount,
                                effectiveAt: refForm.effectiveAt || localDateTimeValue(),
                                reason: refForm.reason,
                              });
                            }}>
                              <label className="text-[10px] font-bold">Branch
                                <select value={refForm.branchId || defaultBranch} onChange={(e) => setRefundForms((p) => ({ ...p, [disp.id]: { ...refForm, branchId: e.target.value } }))} className="mt-0.5 block h-8 rounded border px-2 text-[11px]">
                                  {(branchesQuery.data ?? []).map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
                                </select>
                              </label>
                              <label className="text-[10px] font-bold">Account
                                <select value={refForm.accountId || defaultAccount} onChange={(e) => setRefundForms((p) => ({ ...p, [disp.id]: { ...refForm, accountId: e.target.value } }))} className="mt-0.5 block h-8 rounded border px-2 text-[11px]">
                                  {(accountsQuery.data ?? []).map((a) => <option key={a.id} value={a.id}>{a.label}</option>)}
                                </select>
                              </label>
                              <label className="text-[10px] font-bold">Refund amount<input type="number" step="0.01" min="0.01" max={disp.excess_due_back_remaining} required value={refForm.amount} onChange={(e) => setRefundForms((p) => ({ ...p, [disp.id]: { ...refForm, amount: e.target.value } }))} className="mt-0.5 block h-8 w-28 rounded border px-2 text-[11px]" /></label>
                              <label className="text-[10px] font-bold">Date<input type="datetime-local" required value={refForm.effectiveAt} onChange={(e) => setRefundForms((p) => ({ ...p, [disp.id]: { ...refForm, effectiveAt: e.target.value } }))} className="mt-0.5 block h-8 rounded border px-2 text-[11px]" /></label>
                              <label className="min-w-32 flex-1 text-[10px] font-bold">Reason<input required minLength={3} value={refForm.reason} onChange={(e) => setRefundForms((p) => ({ ...p, [disp.id]: { ...refForm, reason: e.target.value } }))} className="mt-0.5 block h-8 w-full rounded border px-2 text-[11px]" /></label>
                              <button type="submit" disabled={refundExcessMutation.isPending} className="h-8 rounded bg-[#18181b] px-2.5 text-[10px] font-bold text-white dark:bg-white dark:text-black">Record refund</button>
                            </form>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </section>

          {repayment && currentCompany && user && repayment.companyId === currentCompany.id && repayment.investorId === investorId && (
            <div
              className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/50 p-3 pt-6 backdrop-blur-[1px] sm:items-center sm:p-6"
              role="presentation"
              onMouseDown={(event) => {
                if (event.target === event.currentTarget) setRepayment(null);
              }}
            >
              <div className="w-full max-w-xl rounded-2xl bg-white p-4 shadow-2xl dark:bg-zinc-900">
                <InvestorProfitRepaymentForm companyId={currentCompany.id} userId={user.id} investorId={investorId}
                  position={repayment.position} onClose={() => setRepayment(null)} />
              </div>
            </div>
          )}
          {futureAdjustment && currentCompany && user && futureAdjustment.companyId === currentCompany.id && futureAdjustment.investorId === investorId && (
            <div
              className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/50 p-3 pt-6 backdrop-blur-[1px] sm:items-center sm:p-6"
              role="presentation"
              onMouseDown={(event) => {
                if (event.target === event.currentTarget) setFutureAdjustment(null);
              }}
            >
              <div className="w-full max-w-xl rounded-2xl bg-white p-4 shadow-2xl dark:bg-zinc-900">
                <InvestorProfitFutureAdjustmentForm companyId={currentCompany.id} userId={user.id} investorId={investorId}
                  position={futureAdjustment.position} onClose={() => setFutureAdjustment(null)}
                  targets={(projectionQuery.data?.periods ?? []).filter((period) =>
                    period.period_start > futureAdjustment.periodEnd && period.confirmed_position?.is_current &&
                    period.confirmed_position.kind === 'PAYABLE').flatMap((period) => period.future_profit_targets ?? [])} />
              </div>
            </div>
          )}
          {projectionQuery.isPending ? (
            <p role="status" className="rounded-xl border border-gray-200 bg-white p-4 text-xs text-gray-500 dark:border-zinc-800 dark:bg-zinc-900">Calculating from confirmed Vehicle results…</p>
          ) : projectionQuery.isError || !projectionQuery.data ? (
            <Notice tone="error">The period calculation is unavailable. No payable or payment has been created.</Notice>
          ) : (
            <>
              <div className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2.5 text-[11px] text-amber-950 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-100">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                <p><strong>Calculation and source confirmation only.</strong> Confirming a period stores an audited calculation snapshot and any restatement difference. It does not create a payable, change Investor principal, post Cash/Bank, or mark Profit paid. Exit settlement and recovery remain separate workflows.</p>
              </div>

              <section className="rounded-xl border border-gray-200 bg-white p-3 dark:border-zinc-800 dark:bg-zinc-900">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h2 className="text-sm font-extrabold text-gray-950 dark:text-white">Period calculation</h2>
                    <p className="mt-1 text-[11px] text-gray-500">Calendar: {projectionQuery.data.calendar.duration_months ?? '—'} months · Starts {date(projectionQuery.data.calendar.start_date)}</p>
                  </div>
                  <span className="rounded-full bg-amber-100 px-2 py-1 text-[10px] font-bold text-amber-900 dark:bg-amber-950 dark:text-amber-100">{projectionQuery.data.status.replaceAll('_', ' ')}</span>
                </div>
                {projectionQuery.data.periods.length === 0 ? (
                  <p className="py-4 text-xs text-gray-500">No complete period calculation is available.</p>
                ) : (
                  <div className="mt-2 overflow-x-auto">
                    <table className="w-full min-w-[850px] border-collapse text-left text-xs">
                      <thead><tr className="border-b border-gray-200 text-[10px] uppercase tracking-wide text-gray-500 dark:border-zinc-700"><th className="py-2 pr-3">Period</th><th className="py-2 pr-3">Gross Investor Profit</th><th className="py-2 pr-3">Deal Profit paid</th><th className="py-2 pr-3">Interim paid</th><th className="py-2 pr-3">Investor Loss share</th><th className="py-2 pr-3">Loss offset applied</th><th className="py-2 pr-3">Results</th><th className="py-2">Status</th></tr></thead>
                      <tbody>{projectionQuery.data.periods.map((period) => {
                        const reasonKey = investorId + ':' + period.period_start + ':' + period.period_end;
                        const canConfirm = Boolean(
                          period.source_version &&
                          projectionQuery.data.unassigned_result_count === 0 &&
                          ['NOT_RECONCILED', 'RESTATEMENT_REQUIRED'].includes(period.reconciliation_status),
                        );
                        const hasEligibleFutureTarget = projectionQuery.data.periods.some(
                          (other) =>
                            other.period_start > period.period_end &&
                            other.confirmed_position?.is_current &&
                            other.confirmed_position.kind === 'PAYABLE' &&
                            (other.future_profit_targets?.length ?? 0) > 0,
                        );
                        return <tr key={`${period.period_start}:${period.period_end}`} className="border-b border-gray-100 align-top dark:border-zinc-800">
                          <td className="py-2 pr-3 font-semibold">{date(period.period_start)} – {date(period.period_end)}</td>
                          <td className="py-2 pr-3 tabular-nums">{money(period.gross_investor_profit)}</td>
                          <td className="py-2 pr-3 tabular-nums">{money(period.deal_profit_paid)}</td>
                          <td className="py-2 pr-3 tabular-nums">{money(period.interim_paid)}</td>
                          <td className="py-2 pr-3 tabular-nums">{money(period.investor_loss_share)}</td>
                          <td className="py-2 pr-3 tabular-nums">{money(period.loss_offset_applied)}</td>
                          <td className="py-2 pr-3 tabular-nums">{period.result_count}</td>
                          <td className="min-w-56 py-2 text-[10px]">
                            {period.reconciliation_status === 'RECONCILED' ? (
                              <div className="font-bold text-emerald-700 dark:text-emerald-300">
                                <p>RECONCILED · v{period.reconciliation_version}</p>
                                <p className="mt-1 font-normal text-gray-600 dark:text-gray-300">Position (not payable): {money(period.last_reconciled_net_position ?? '')}</p>
                                <p className="font-normal text-gray-600 dark:text-gray-300">Restatement: {money(period.last_restatement_adjustment ?? '')}</p>
                                {period.confirmed_position?.is_current ? (
                                  <div className="mt-1">
                                    <p>Confirmed {period.confirmed_position.kind.toLowerCase()}: {money(period.confirmed_position.amount)}</p>
                                    {canWrite && period.confirmed_position.kind === 'RECOVERABLE' && <button type="button"
                                      onClick={() => setRepayment({ companyId: currentCompany!.id, investorId, position: period.confirmed_position! })}
                                      className="mt-1 h-8 rounded-lg border border-gray-200 px-2.5 text-[10px] dark:border-zinc-700">
                                      Record Investor repayment
                                    </button>}
                                    {canWrite && period.confirmed_position.kind === 'RECOVERABLE' && <button type="button"
                                      disabled={!hasEligibleFutureTarget}
                                      title={hasEligibleFutureTarget ? undefined : 'No reconciled future PAYABLE period with unpaid Profit target is available'}
                                      onClick={() => setFutureAdjustment({ companyId: currentCompany!.id, investorId,
                                        position: period.confirmed_position!, periodEnd: period.period_end })}
                                      className="ml-1 mt-1 h-8 rounded-lg border border-gray-200 px-2.5 text-[10px] disabled:opacity-50 dark:border-zinc-700">
                                      Adjust against future Profit
                                    </button>}
                                  </div>
                                ) : canWrite ? (
                                  <form className="mt-2 flex flex-col gap-1.5" onSubmit={(event) => {
                                    event.preventDefault();
                                    if (period.reconciliation_id && period.source_version) positionMutation.mutate({
                                      reconciliation_id: period.reconciliation_id,
                                      expected_source_version: period.source_version,
                                      reason: positionReasons[reasonKey] ?? '',
                                    });
                                  }}>
                                    <input aria-label={'Position confirmation reason for ' + date(period.period_start)}
                                      value={positionReasons[reasonKey] ?? ''}
                                      onChange={(event) => setPositionReasons((current) => ({ ...current, [reasonKey]: event.target.value }))}
                                      className="h-9 rounded-lg border border-gray-200 px-2 text-xs font-normal dark:border-zinc-700 dark:bg-zinc-950"
                                      placeholder="Position confirmation reason" required minLength={3} maxLength={500} />
                                    <button type="submit" disabled={positionMutation.isPending || (positionReasons[reasonKey] ?? '').trim().length < 3 || projectionQuery.data.unassigned_result_count > 0}
                                      className="h-8 self-start rounded-lg bg-gray-900 px-2.5 text-[10px] text-white disabled:opacity-50 dark:bg-white dark:text-black">
                                      Confirm payable / recoverable
                                    </button>
                                  </form>
                                ) : (
                                  <p className="mt-1 font-normal text-gray-500">Position confirmation pending Accountant review.</p>
                                )}
                              </div>
                            ) : period.reconciliation_status === 'SOURCE_REVIEW_REQUIRED' ? (
                              <span className="font-bold text-amber-700 dark:text-amber-300">SOURCE REVIEW REQUIRED</span>
                            ) : canWrite ? (
                              <form onSubmit={(event) => submitReconciliation(event, period.period_start, period.period_end, period.source_version)}>
                                {period.reconciliation_status === 'RESTATEMENT_REQUIRED' && (
                                  <p className="mb-1 font-bold text-amber-700 dark:text-amber-300">
                                    RESTATEMENT REQUIRED · previous position {money(period.last_reconciled_net_position ?? '')} · change {money(period.pending_restatement_adjustment ?? '')}
                                  </p>
                                )}
                                {period.reconciliation_status === 'NOT_RECONCILED' && (
                                  <p className="mb-1 font-bold">NOT RECONCILED</p>
                                )}
                                <label className="block text-gray-600 dark:text-gray-300">
                                  <span className="sr-only">Reason for reconciliation starting {date(period.period_start)}</span>
                                  <input
                                    aria-label={'Reason for reconciliation starting ' + date(period.period_start)}
                                    value={reconciliationReasons[reasonKey] ?? ''}
                                    onChange={(event) => setReconciliationReasons((current) => ({ ...current, [reasonKey]: event.target.value }))}
                                    minLength={3}
                                    maxLength={500}
                                    required
                                    placeholder="Reason for review"
                                    className="h-8 w-full rounded-md border border-gray-200 bg-white px-2 text-[10px] dark:border-zinc-700 dark:bg-zinc-950"
                                  />
                                </label>
                                <button
                                  type="submit"
                                  disabled={!canConfirm || (reconciliationReasons[reasonKey] ?? '').trim().length < 3 || reconciliationMutation.isPending}
                                  className="mt-1 h-8 rounded-md bg-[#18181b] px-2.5 text-[10px] font-bold text-white disabled:opacity-50 dark:bg-white dark:text-black"
                                >
                                  {reconciliationMutation.isPending && reconciliationMutation.variables?.period_start === period.period_start
                                    ? 'Saving…'
                                    : period.reconciliation_status === 'RESTATEMENT_REQUIRED' ? 'Confirm restatement' : 'Confirm period'}
                                </button>
                                {projectionQuery.data.unassigned_result_count > 0 && (
                                  <p className="mt-1 text-amber-700 dark:text-amber-300">Review unassigned results before confirming.</p>
                                )}
                              </form>
                            ) : (
                              <span className="font-bold text-amber-700 dark:text-amber-300">
                                {period.reconciliation_status === 'RESTATEMENT_REQUIRED' ? 'RESTATEMENT REQUIRED' : 'NOT RECONCILED'}
                              </span>
                            )}
                          </td>
                        </tr>;
                      })}</tbody>
                    </table>
                  </div>
                )}
                {positionMutation.error && <p role="alert" className="mt-2 text-xs text-red-700 dark:text-red-300">{positionMutation.error instanceof Error ? positionMutation.error.message : 'Position confirmation failed.'}</p>}
                {reconciliationMutation.error && <p role="alert" className="mt-2 text-xs text-red-700 dark:text-red-300">{reconciliationMutation.error instanceof Error ? reconciliationMutation.error.message : 'Period confirmation failed. No success was recorded.'}</p>}
                {projectionQuery.data.unassigned_result_count > 0 && <p className="mt-2 text-[11px] font-semibold text-amber-700 dark:text-amber-300">{projectionQuery.data.unassigned_result_count} result(s) need review and are excluded.</p>}
              </section>
            </>
          )}
        </>
      )}
      {printOpen && projectionQuery.data && (
        <FormalPrintModal
          spec={{
            companyName: currentCompany?.name ?? 'VIRMS',
            title: mode === 'settlement' ? 'Investor Exit & Settlement Statement' : 'Investor Profit Period Statement',
            subtitle: `Investor: ${(investorsQuery.data ?? []).find((r) => r.id === investorId)?.name ?? investorId}`,
            orientation: 'landscape',
            kpis: [
              { label: 'Investor Periods', value: String(periods.length) },
              { label: 'Confirmed Positions', value: String(currentPositions.length) },
              { label: 'Confirmed Interim Paid', value: interimText },
            ],
            sections: [
              {
                title: 'Profit Periods',
                columns: [
                  { key: 'period', label: 'Period', align: 'left', format: 'text' },
                  { key: 'status', label: 'Status', align: 'left', format: 'text' },
                  { key: 'gross', label: 'Gross Profit', align: 'right', format: 'currency' },
                  { key: 'interim', label: 'Interim Paid', align: 'right', format: 'currency' },
                  { key: 'loss', label: 'Loss Share', align: 'right', format: 'currency' },
                  { key: 'net', label: 'Net Position', align: 'right', format: 'currency' },
                ],
                rows: periods.map((p) => ({
                  period: `${p.period_start} → ${p.period_end}`,
                  status: p.reconciliation_status.replaceAll('_', ' '),
                  gross: p.gross_investor_profit,
                  interim: p.interim_paid,
                  loss: p.investor_loss_share,
                  net: p.last_reconciled_net_position ?? p.confirmed_position?.amount ?? '0.00',
                })),
              },
            ],
            signatures: ['Prepared By', 'Company Accountant', 'Investor'],
          }}
          csvFilename={`investor-profit-${investorId.slice(0, 8)}`}
          onClose={() => setPrintOpen(false)}
        />
      )}
    </main>
  );
};

function Notice({ children, tone = 'default' }: React.PropsWithChildren<{ tone?: 'default' | 'error' }>) {
  return <p role={tone === 'error' ? 'alert' : 'status'} className={`rounded-xl border px-3 py-3 text-xs ${tone === 'error' ? 'border-red-200 bg-red-50 text-red-800 dark:border-red-900 dark:bg-red-950/30 dark:text-red-200' : 'border-gray-200 bg-white text-gray-600 dark:border-zinc-800 dark:bg-zinc-900 dark:text-gray-300'}`}>{children}</p>;
}

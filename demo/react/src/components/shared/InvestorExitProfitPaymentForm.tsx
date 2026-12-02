import React, { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { accountingAccounts } from '../../api/accountingApi';
import { authApi } from '../../api/authApi';
import { InvestorExitSettlementPosition, phase5Api } from '../../api/phase5Api';
import { queryKeys } from '../../api/queryKeys';

export function InvestorExitProfitPaymentForm({ companyId, userId, investorId, position, onSaved }: {
  companyId: string; userId: string; investorId: string; position: InvestorExitSettlementPosition; onSaved: () => Promise<void>;
}) {
  const client = useQueryClient();
  const [branchId, setBranchId] = useState(''); const [accountId, setAccountId] = useState('');
  const [amount, setAmount] = useState(''); const [reason, setReason] = useState('');
  const [effectiveAt, setEffectiveAt] = useState(() => new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16));
  const payable = position.confirmed_positions.filter((item) => item.kind === 'PAYABLE' && item.is_current && Number(item.amount) > 0);
  const [selectedPositionId, setSelectedPositionId] = useState(() => payable[0]?.id ?? '');
  const selectedPosition = payable.find((item) => item.id === selectedPositionId) ?? payable[0];
  const options = useQuery({
    queryKey: ['companies', userId, companyId, 'phase8', 'exit-payment-inputs'],
    queryFn: async ({ signal }) => {
      const [accounts, branches] = await Promise.all([accountingAccounts(companyId, signal), (async () => {
        let page = await authApi.phase5Branches(companyId, 1, signal); const result = [...page.results];
        for (let n = 2; page.next; n++) { page = await authApi.phase5Branches(companyId, n, signal); result.push(...page.results); }
        return result;
      })()]);
      return { accounts: accounts.filter((account) => account.is_active), branches };
    }, retry: false,
  });
  const mutation = useMutation({
    mutationFn: () => phase5Api.recordInvestorExitProfitPayment(companyId, userId, investorId, position.exit_request_id, {
      position_id: selectedPosition.id, branch_id: branchId, account_id: accountId, amount,
      effective_at: new Date(effectiveAt).toISOString(), expected_source_version: position.source_version, reason: reason.trim(),
    }),
    onSuccess: async () => { await onSaved(); await client.invalidateQueries({ queryKey: queryKeys.accountingBase(userId, companyId) }); },
  });
  const control = 'h-9 min-w-0 rounded-lg border border-gray-200 bg-white px-2 text-xs dark:border-zinc-700 dark:bg-zinc-950';
  if (!payable.length || !selectedPosition) return null;
  return <form aria-label="Exit Profit payment" className="mt-2 rounded-lg border border-gray-200 p-2.5 dark:border-zinc-700"
    onSubmit={(event) => { event.preventDefault(); if (!mutation.isPending) mutation.mutate(); }}>
    <p className="mb-2 text-[11px] font-bold">Pay current confirmed Profit · payable {selectedPosition.amount}</p>
    {options.isPending ? <p role="status" className="text-xs">Loading payment accounts and Branches…</p> : options.isError ?
      <p role="alert" className="text-xs text-red-700">Could not load payment options. <button type="button" onClick={() => void options.refetch()}>Retry</button></p> :
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
        {payable.length > 1 && (
          <select aria-label="Exit Profit period" className={control} value={selectedPosition.id} onChange={(e) => setSelectedPositionId(e.target.value)} required>
            {payable.map((item) => <option key={item.id} value={item.id}>{item.period_start} – {item.period_end} ({item.amount})</option>)}
          </select>
        )}
        <select aria-label="Exit Profit payment Branch" className={control} value={branchId} onChange={(e) => setBranchId(e.target.value)} required>
          <option value="">Select Branch</option>{options.data?.branches.map((branch) => <option key={branch.id} value={branch.id}>{branch.name}</option>)}
        </select>
        <select aria-label="Exit Profit Cash / Bank account" className={control} value={accountId} onChange={(e) => setAccountId(e.target.value)} required>
          <option value="">Select Cash / Bank</option>{options.data?.accounts.map((account) => <option key={account.id} value={account.id}>{account.label}</option>)}
        </select>
        <input aria-label="Exit Profit amount" className={control} inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} required placeholder="0.00" />
        <input aria-label="Exit Profit payment date" type="datetime-local" className={control} value={effectiveAt} onChange={(e) => setEffectiveAt(e.target.value)} required />
        <input aria-label="Exit Profit payment reason" className={control} value={reason} onChange={(e) => setReason(e.target.value)} required minLength={3} maxLength={500} placeholder="Reason" />
      </div>}
    {mutation.error && <p role="alert" className="mt-2 text-xs text-red-700">{mutation.error instanceof Error ? mutation.error.message : 'Payment failed.'}</p>}
    <div className="mt-2 flex justify-end"><button type="submit" disabled={!options.data || !branchId || !accountId || !amount || !effectiveAt || reason.trim().length < 3 || mutation.isPending}
      className="h-8 rounded-lg bg-gray-900 px-3 text-xs font-bold text-white disabled:opacity-50 dark:bg-white dark:text-black">{mutation.isPending ? 'Saving…' : 'Record partial payment'}</button></div>
  </form>;
}

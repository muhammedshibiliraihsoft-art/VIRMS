import React, { useId, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { accountingAccounts } from '../../api/accountingApi';
import { garageApi, GarageReceipt } from '../../api/garageApi';
import { queryKeys } from '../../api/queryKeys';
import { istDateTimeLocal, istLocalToIso } from '../../utils/istDate';

interface Props { companyId: string; userId: string; jobId: string; receipt: GarageReceipt; canCorrect: boolean; disabled?: boolean; onBusyChange: (busy: boolean) => void }

function localTime(value: string): string {
  return istDateTimeLocal(value);
}

export const GarageReceiptCorrection: React.FC<Props> = ({ companyId, userId, jobId, receipt, canCorrect, disabled = false, onBusyChange }) => {
  const client = useQueryClient();
  const formId = useId();
  const [mode, setMode] = useState<'' | 'REVERSE_ONLY' | 'REVERSE_AND_REPLACE'>('');
  const [open, setOpen] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [page, setPage] = useState(1);
  const [reason, setReason] = useState('');
  const [accountId, setAccountId] = useState('');
  const [amount, setAmount] = useState(receipt.amount);
  const [effectiveAt, setEffectiveAt] = useState(() => localTime(receipt.effective_at));
  const [confirmed, setConfirmed] = useState(false);
  const [snapshot, setSnapshot] = useState<{ eventId: string; effectiveAt: string } | null>(null);
  const changed = open && snapshot !== null && (snapshot.eventId !== receipt.event_id || !!receipt.is_void);
  const history = useQuery({ queryKey: ['garage', userId, companyId, 'receipt-corrections', jobId, receipt.id, page], queryFn: ({ signal }) => garageApi.receiptCorrectionHistory(companyId, jobId, receipt.id, page, signal), enabled: historyOpen, retry: false });
  const accounts = useQuery({ queryKey: queryKeys.accountingAccounts(userId, companyId), queryFn: ({ signal }) => accountingAccounts(companyId, signal), enabled: open && mode === 'REVERSE_AND_REPLACE' && canCorrect, retry: false });
  const mutation = useMutation({ mutationFn: () => {
    if (!mode || !confirmed || !reason.trim() || !snapshot || changed) throw new Error('Choose the correction and confirm it.');
    const replacement = mode === 'REVERSE_AND_REPLACE' ? { account_id: accountId, amount, effective_at: effectiveAt === localTime(snapshot.effectiveAt) ? snapshot.effectiveAt : istLocalToIso(effectiveAt) } : undefined;
    return garageApi.correctReceipt(companyId, userId, jobId, receipt.id, { expected_event_id: snapshot.eventId, outcome: mode, reason: reason.trim(), ...(replacement ? { replacement } : {}) });
  }, onMutate: () => onBusyChange(true), onSuccess: async () => {
    await Promise.all([
      client.invalidateQueries({ queryKey: ['garage', userId, companyId, 'history', jobId] }),
      client.invalidateQueries({ queryKey: ['garage', userId, companyId, 'receipts', jobId] }),
      client.invalidateQueries({ queryKey: ['garage', userId, companyId, 'receipt-corrections', jobId, receipt.id] }),
      client.invalidateQueries({ queryKey: queryKeys.accountingBase(userId, companyId) }),
      client.invalidateQueries({ queryKey: ['garage', userId, companyId, 'jobs'] }),
      client.invalidateQueries({ queryKey: ['garage', userId, companyId, 'job', jobId] }),
      client.invalidateQueries({ queryKey: ['garage', userId, companyId, 'print', jobId] }),
    ]);
    setOpen(false); setMode(''); setReason(''); setConfirmed(false); setAccountId('');
  }, onSettled: () => onBusyChange(false) });
  const input = 'w-full rounded border border-gray-300 px-3 py-2 text-xs dark:bg-zinc-900';
  return <div className="space-y-2"><div className="flex flex-wrap gap-2"><button type="button" onClick={() => setHistoryOpen(value => !value)} className="rounded border border-gray-300 px-2 py-1 text-xs">{historyOpen ? 'Hide correction history' : 'Correction history'}</button>{canCorrect && !receipt.is_void && <button type="button" disabled={disabled || mutation.isPending} onClick={() => { mutation.reset(); setMode(''); setReason(''); setAccountId(''); setAmount(receipt.amount); setEffectiveAt(localTime(receipt.effective_at)); setConfirmed(false); setSnapshot({ eventId: receipt.event_id, effectiveAt: receipt.effective_at }); setOpen(true); }} className="rounded border border-gray-300 px-2 py-1 text-xs">Correct receipt</button>}</div>
    {historyOpen && <div className="space-y-1 text-xs">{history.isPending && <p role="status">Loading correction history…</p>}{history.isError && <p role="alert" className="text-red-600">Correction history could not be loaded. <button type="button" onClick={() => void history.refetch()} className="underline">Retry</button></p>}{history.isSuccess && <>{history.data.results.length === 0 && <p className="text-gray-500">No corrections.</p>}<ol className="space-y-1">{history.data.results.map(row => <li key={row.id}>₹{row.previous_amount} → {row.replacement_amount === null ? 'Voided' : `₹${row.replacement_amount}`} · {row.reason} · {new Date(row.created_at).toLocaleString()}</li>)}</ol><div className="flex gap-3"><button type="button" disabled={!history.data.previous} onClick={() => setPage(p => p - 1)} className="disabled:opacity-40">Previous</button><span>Page {page}</span><button type="button" disabled={!history.data.next} onClick={() => setPage(p => p + 1)} className="disabled:opacity-40">Next</button></div></>}</div>}
    {changed && <p role="alert" className="text-xs text-red-600">This receipt changed. Close this form and reopen it to review the latest details. <button type="button" onClick={() => setOpen(false)} className="underline">Close form</button></p>}
    {open && canCorrect && !receipt.is_void && <form onSubmit={event => { event.preventDefault(); if (!disabled && !changed && !mutation.isPending && reason.trim()) mutation.mutate(); }} className="space-y-2 rounded border border-gray-200 p-3 dark:border-zinc-800"><fieldset disabled={disabled || mutation.isPending} className="space-y-2"><h4 className="text-xs font-bold">Correct receipt ₹{receipt.amount}</h4><label htmlFor={`${formId}-mode`} className="block text-xs">What happened?</label><select id={`${formId}-mode`} required value={mode} onChange={event => { setMode(event.target.value as typeof mode); setConfirmed(false); }} className={input}><option value="">Choose an option</option><option value="REVERSE_AND_REPLACE">Receipt happened; correct its details</option><option value="REVERSE_ONLY">Receipt did not happen or was duplicated</option></select>
      {mode === 'REVERSE_AND_REPLACE' && <><label htmlFor={`${formId}-account`} className="block text-xs">Actual Cash / Bank account</label><select id={`${formId}-account`} required value={accountId} onChange={event => setAccountId(event.target.value)} className={input}><option value="">Select account</option>{accounts.data?.filter(row => row.is_active).map(row => <option key={row.id} value={row.id}>{row.label} · {row.account_type}</option>)}</select>{accounts.isPending && <p role="status" className="text-xs">Loading accounts…</p>}{accounts.isError && <p role="alert" className="text-xs text-red-600">Accounts could not be loaded. <button type="button" onClick={() => void accounts.refetch()} className="underline">Retry</button></p>}<label htmlFor={`${formId}-amount`} className="block text-xs">Actual amount</label><input id={`${formId}-amount`} type="number" min="0.01" step="0.01" required value={amount} onChange={event => setAmount(event.target.value)} className={input} /><label htmlFor={`${formId}-date`} className="block text-xs">Actual receipt date and time</label><input id={`${formId}-date`} type="datetime-local" required value={effectiveAt} onClick={event => { try { (event.currentTarget as HTMLInputElement & { showPicker?: () => void }).showPicker?.(); } catch {} }} onChange={event => { if (event.target.value) setEffectiveAt(event.target.value); }} className={input + ' [color-scheme:light] dark:[color-scheme:dark]'} /></>}
      <label htmlFor={`${formId}-reason`} className="block text-xs">Reason</label><input id={`${formId}-reason`} required maxLength={500} value={reason} onChange={event => setReason(event.target.value)} className={input} /><label className="flex items-start gap-2 text-xs"><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} required /><span>I checked the actual receipt and confirm this correction.</span></label>{mutation.isError && <p role="alert" className="text-xs text-red-600">{mutation.error instanceof Error ? mutation.error.message : 'Correction failed.'}</p>}<div className="flex gap-2"><button type="submit" disabled={changed || mutation.isPending || !mode || !confirmed || !reason.trim() || (mode === 'REVERSE_AND_REPLACE' && (!accounts.isSuccess || !accountId))} className="rounded bg-[var(--theme-primary)] px-3 py-2 text-xs text-white disabled:opacity-40">{mutation.isPending ? 'Saving…' : 'Confirm correction'}</button><button type="button" onClick={() => setOpen(false)} className="rounded border border-gray-300 px-3 py-2 text-xs">Cancel</button></div></fieldset></form>}
  </div>;
};

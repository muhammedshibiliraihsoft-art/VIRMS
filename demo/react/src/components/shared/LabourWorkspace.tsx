import React, { useEffect, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { accountingAccounts } from '../../api/accountingApi';
import { authApi } from '../../api/authApi';
import { garageApi, LabourPerson } from '../../api/garageApi';
import { queryKeys } from '../../api/queryKeys';
import { hasCompanyBranchReadRole, useCompanyModuleStates } from '../../api/queries';
import { useAuth } from '../../auth/AuthContext';
import { LabourPaymentCorrection } from './LabourPaymentCorrection';

function currentLocalTime(): string {
  const now = new Date();
  now.setMinutes(now.getMinutes() - now.getTimezoneOffset());
  return now.toISOString().slice(0, 16);
}

export const LabourWorkspace: React.FC = () => {
  const { user, status, currentCompany } = useAuth();
  const client = useQueryClient();
  const modules = useCompanyModuleStates();
  const companyId = currentCompany?.id ?? '';
  const userId = user?.id ?? '';
  const allowed = status === 'authenticated' && !!companyId && hasCompanyBranchReadRole(user);
  const labourOn = modules.isSuccess && modules.data.modules.some(row => row.code === 'labour' && row.state === 'enabled');
  const accountingOn = modules.isSuccess && modules.data.modules.some(row => row.code === 'accounting' && row.state === 'enabled');
  const canWrite = !!currentCompany?.roles.includes('accountant') && labourOn;
  const [page, setPage] = useState(1);
  const [branchPage, setBranchPage] = useState(1);
  const [paymentPage, setPaymentPage] = useState(1);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [selectedFallback, setSelectedFallback] = useState<LabourPerson | null>(null);
  const [creating, setCreating] = useState(false);
  const [paying, setPaying] = useState(false);
  const [editing, setEditing] = useState(false);
  const [correctionBusy, setCorrectionBusy] = useState(false);
  const [editName, setEditName] = useState('');
  const [editPhone, setEditPhone] = useState('');
  const [editVersion, setEditVersion] = useState('');
  const [name, setName] = useState('');
  const [phone, setPhone] = useState('');
  const [branchId, setBranchId] = useState('');
  const [amount, setAmount] = useState('');
  const [accountId, setAccountId] = useState('');
  const [note, setNote] = useState('');
  const [effectiveAt, setEffectiveAt] = useState(currentLocalTime);
  const branches = useQuery({ queryKey: queryKeys.branches(userId, companyId, branchPage), queryFn: ({ signal }) => authApi.branches(companyId, branchPage, signal), enabled: allowed && canWrite && creating, retry: false });
  const people = useQuery({ queryKey: ['labour', userId, companyId, 'people', page], queryFn: ({ signal }) => garageApi.people(companyId, page, signal), enabled: allowed, retry: false });
  const livePerson = selectedId ? people.data?.results.find(person => person.id === selectedId) ?? null : null;
  const selected = useMemo(() => {
    if (!selectedId) return null;
    if (!livePerson) return selectedFallback?.id === selectedId ? selectedFallback : null;
    if (!selectedFallback || selectedFallback.id !== selectedId) return livePerson;
    if (livePerson.status_version !== selectedFallback.status_version) {
      return livePerson.status_version > selectedFallback.status_version ? livePerson : selectedFallback;
    }
    return livePerson.updated_at >= selectedFallback.updated_at ? livePerson : selectedFallback;
  }, [selectedId, livePerson, selectedFallback]);
  const editChanged = editing && selected !== null && selected.updated_at !== editVersion;
  const payments = useQuery({ queryKey: ['labour', userId, companyId, 'payments', selected?.id, paymentPage], queryFn: ({ signal }) => garageApi.payments(companyId, selected!.id, paymentPage, signal), enabled: allowed && !!selected, retry: false });
  const accounts = useQuery({ queryKey: queryKeys.accountingAccounts(userId, companyId), queryFn: ({ signal }) => accountingAccounts(companyId, signal), enabled: allowed && paying && accountingOn, retry: false });
  const invalidatePeople = () => client.invalidateQueries({ queryKey: ['labour', userId, companyId, 'people'] });
  const [nameError, setNameError] = useState<string | null>(null);
  const [editNameError, setEditNameError] = useState<string | null>(null);
  const create = useMutation({ mutationFn: () => garageApi.createPerson(companyId, userId, { branch_id: branchId, name: name.trim(), phone: phone.trim() }), onSuccess: async person => { await invalidatePeople(); setSelectedId(person.id); setSelectedFallback(person); setCreating(false); setName(''); setPhone(''); setBranchId(''); setNameError(null); } });
  const update = useMutation({ mutationFn: (person: LabourPerson) => garageApi.updatePerson(companyId, userId, person.id, { name: editName.trim(), phone: editPhone.trim(), expected_updated_at: editVersion }), onSuccess: async person => { await invalidatePeople(); setSelectedId(person.id); setSelectedFallback(person); setEditing(false); setEditNameError(null); }, onError: () => { void invalidatePeople(); } });
  const changeStatus = useMutation({ mutationFn: (person: LabourPerson) => garageApi.setPersonStatus(companyId, userId, person.id, !person.is_active, person.status_version), onSuccess: async person => { await invalidatePeople(); setSelectedId(person.id); setSelectedFallback(person); if (!person.is_active) setPaying(false); }, onError: () => { void invalidatePeople(); } });
  const payment = useMutation({ mutationFn: (person: LabourPerson) => garageApi.payPerson(companyId, userId, person.id, { account_id: accountId, amount, effective_at: new Date(effectiveAt).toISOString(), note: note.trim() }), onSuccess: async (_result, person) => { await Promise.all([client.invalidateQueries({ queryKey: ['labour', userId, companyId, 'payments', person.id] }), client.invalidateQueries({ queryKey: queryKeys.accountingBase(userId, companyId) })]); setPaying(false); setAmount(''); setAccountId(''); setNote(''); } });
  const busy = correctionBusy || create.isPending || update.isPending || changeStatus.isPending || payment.isPending;
  useEffect(() => { setSelectedId(null); setSelectedFallback(null); setCreating(false); setPaying(false); setEditing(false); setPage(1); setPaymentPage(1); setBranchPage(1); setNameError(null); setEditNameError(null); }, [companyId, userId]);
  const inputClass = 'w-full rounded border border-gray-300 px-3 py-2 text-xs dark:bg-zinc-900';

  if (!allowed) return <p className="text-sm text-gray-500">A permitted Company account is required.</p>;
  return <div className="space-y-3">
    <div className="flex items-center justify-between gap-2"><h2 className="text-sm font-bold">Labour</h2>{canWrite && !creating && <button type="button" disabled={busy} onClick={() => { create.reset(); setNameError(null); setName(''); setPhone(''); setBranchId(''); setCreating(true); }} className="rounded-full bg-[var(--theme-primary)] px-3 py-2 text-xs text-white disabled:opacity-40">Add person</button>}</div>
    {creating && canWrite && (
      <div
        className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/50 p-3 pt-6 backdrop-blur-[1px] sm:items-center sm:p-6"
        role="presentation"
        onMouseDown={event => {
          if (event.target === event.currentTarget && !busy) setCreating(false);
        }}
      >
        <form onSubmit={event => { event.preventDefault(); if (!name.trim()) { setNameError('Name is required.'); return; } setNameError(null); if (branchId) create.mutate(); }} className="w-full max-w-lg max-h-[90vh] overflow-y-auto space-y-2 rounded-2xl border border-gray-200 bg-white p-5 shadow-2xl dark:border-zinc-800 dark:bg-zinc-900"><fieldset disabled={busy} className="space-y-2"><h3 className="text-xs font-bold">New labour person</h3><label htmlFor="labour-name" className="block text-xs">Name</label><input id="labour-name" required maxLength={160} value={name} onChange={event => setName(event.target.value)} className={inputClass} />{nameError && <p role="alert" className="text-xs text-red-600">{nameError}</p>}<label htmlFor="labour-phone" className="block text-xs">Phone (optional)</label><input id="labour-phone" maxLength={40} value={phone} onChange={event => setPhone(event.target.value)} className={inputClass} /><label htmlFor="labour-branch" className="block text-xs">Branch</label><select id="labour-branch" value={branchId} onChange={event => setBranchId(event.target.value)} required className={inputClass}><option value="">Select branch</option>{branches.data?.results.map(branch => <option key={branch.id} value={branch.id}>{branch.name}</option>)}</select>{branches.isPending && <p role="status" className="text-xs">Loading branches…</p>}{branches.isError && <p role="alert" className="text-xs text-red-600">Branches could not be loaded.</p>}<div className="flex gap-3 text-xs"><button type="button" disabled={!branches.data?.previous} onClick={() => { setBranchId(''); setBranchPage(p => p - 1); }} className="disabled:opacity-40">Previous</button><span>Page {branchPage}</span><button type="button" disabled={!branches.data?.next} onClick={() => { setBranchId(''); setBranchPage(p => p + 1); }} className="disabled:opacity-40">Next</button></div>{create.isError && <p role="alert" className="text-xs text-red-600">{create.error instanceof Error ? create.error.message : 'Could not save.'}</p>}<div className="flex gap-2"><button type="submit" className="rounded bg-[var(--theme-primary)] px-3 py-2 text-xs text-white">Save</button><button type="button" onClick={() => setCreating(false)} className="rounded border border-gray-300 px-3 py-2 text-xs">Cancel</button></div></fieldset></form>
      </div>
    )}
    {people.isPending && <p role="status" className="text-xs">Loading labour people…</p>}{people.isError && <p role="alert" className="text-xs text-red-600">Labour records could not be loaded. <button type="button" onClick={() => void people.refetch()} className="underline">Retry</button></p>}
    {people.isSuccess && <section aria-label="Labour people" className="rounded-xl border border-gray-200 dark:border-zinc-800">{people.data.results.length === 0 && <p className="p-3 text-xs text-gray-500">No labour people found.</p>}{people.data.results.map(person => <button type="button" disabled={busy} key={person.id} onClick={() => { setSelectedId(person.id); setSelectedFallback(person); setPaymentPage(1); setPaying(false); setEditing(false); setEditNameError(null); changeStatus.reset(); payment.reset(); update.reset(); }} className="flex w-full justify-between gap-2 border-b border-gray-100 p-3 text-left text-xs last:border-0 dark:border-zinc-800"><span><strong>{person.name}</strong><span className="block text-gray-500">{person.branch_name}{person.phone ? ` · ${person.phone}` : ''}</span></span><span>{person.is_active ? 'Active' : 'Inactive'}</span></button>)}<div className="flex gap-3 p-3 text-xs"><button type="button" disabled={!people.data.previous} onClick={() => setPage(p => p - 1)} className="disabled:opacity-40">Previous</button><span>Page {page}</span><button type="button" disabled={!people.data.next} onClick={() => setPage(p => p + 1)} className="disabled:opacity-40">Next</button></div></section>}
    {selected && (
      <div
        className="fixed inset-0 z-40 flex items-start justify-center overflow-y-auto bg-black/50 p-3 pt-6 backdrop-blur-[1px] sm:items-center sm:p-6"
        role="presentation"
        onMouseDown={event => {
          if (event.target === event.currentTarget && !busy) { setSelectedId(null); setSelectedFallback(null); }
        }}
      >
        <section aria-label="Labour details" className="w-full max-w-2xl max-h-[90vh] overflow-y-auto space-y-3 rounded-2xl border border-gray-200 bg-white p-5 shadow-2xl dark:border-zinc-800 dark:bg-zinc-900"><div className="flex justify-between gap-2"><h3 className="text-sm font-semibold">{selected.name} · {selected.branch_name}</h3><button type="button" disabled={busy} onClick={() => { setSelectedId(null); setSelectedFallback(null); }} className="text-xs">Close</button></div>{canWrite && <div className="flex flex-wrap gap-2"><button type="button" disabled={busy} onClick={() => { setEditName(selected.name); setEditPhone(selected.phone); setEditVersion(selected.updated_at); setEditNameError(null); setEditing(true); setPaying(false); update.reset(); }} className="rounded border border-gray-300 px-3 py-2 text-xs">Edit details</button><button type="button" disabled={busy} onClick={() => changeStatus.mutate(selected)} className="rounded border border-gray-300 px-3 py-2 text-xs">{selected.is_active ? 'Deactivate' : 'Activate'}</button>{selected.is_active && accountingOn && <button type="button" disabled={busy} onClick={() => { payment.reset(); setEffectiveAt(currentLocalTime()); setEditing(false); setPaying(true); }} className="rounded border border-gray-300 px-3 py-2 text-xs">Record payment</button>}</div>}{changeStatus.isError && <p role="alert" className="text-xs text-red-600">{changeStatus.error instanceof Error ? changeStatus.error.message : 'Status change failed.'}</p>}
      {editing && canWrite && <form onSubmit={event => { event.preventDefault(); if (!editName.trim()) { setEditNameError('Name is required.'); return; } setEditNameError(null); if (!editChanged && !busy) update.mutate(selected); }} className="space-y-2 rounded border border-gray-200 p-3 dark:border-zinc-800"><fieldset disabled={busy} className="space-y-2"><h4 className="text-xs font-bold">Edit labour details</h4><label htmlFor="labour-edit-name" className="block text-xs">Name</label><input id="labour-edit-name" required maxLength={160} value={editName} onChange={event => setEditName(event.target.value)} className={inputClass} />{editNameError && <p role="alert" className="text-xs text-red-600">{editNameError}</p>}<label htmlFor="labour-edit-phone" className="block text-xs">Phone (optional)</label><input id="labour-edit-phone" maxLength={40} value={editPhone} onChange={event => setEditPhone(event.target.value)} className={inputClass} />{editChanged && <p role="alert" className="text-xs text-red-600">Labour details changed. Cancel and reopen the form to review the latest information.</p>}{update.isError && <p role="alert" className="text-xs text-red-600">{update.error instanceof Error ? update.error.message : 'Details could not be saved.'}</p>}<div className="flex gap-2"><button type="submit" disabled={editChanged} className="rounded bg-[var(--theme-primary)] px-3 py-2 text-xs text-white disabled:opacity-40">Save details</button><button type="button" onClick={() => setEditing(false)} className="rounded border border-gray-300 px-3 py-2 text-xs">Cancel</button></div></fieldset></form>}
      {paying && canWrite && accountingOn && <form onSubmit={event => { event.preventDefault(); if (accountId && amount && effectiveAt) payment.mutate(selected); }} className="space-y-2 rounded border border-gray-200 p-3 dark:border-zinc-800"><fieldset disabled={busy} className="space-y-2"><h4 className="text-xs font-bold">Actual labour payment</h4><label htmlFor="labour-account" className="block text-xs">Cash / Bank account</label><select id="labour-account" value={accountId} onChange={event => setAccountId(event.target.value)} required className={inputClass}><option value="">Select account</option>{accounts.data?.filter(account => account.is_active).map(account => <option key={account.id} value={account.id}>{account.label} · {account.account_type}</option>)}</select>{accounts.isPending && <p role="status" className="text-xs">Loading accounts…</p>}{accounts.isError && <p role="alert" className="text-xs text-red-600">Accounts could not be loaded.</p>}<label htmlFor="labour-amount" className="block text-xs">Amount</label><input id="labour-amount" type="number" min="0.01" step="0.01" required value={amount} onChange={event => setAmount(event.target.value)} className={inputClass} /><label htmlFor="labour-date" className="block text-xs">Payment date and time</label><input id="labour-date" type="datetime-local" required value={effectiveAt} onChange={event => setEffectiveAt(event.target.value)} className={inputClass} /><label htmlFor="labour-note" className="block text-xs">Note (optional)</label><input id="labour-note" maxLength={500} value={note} onChange={event => setNote(event.target.value)} className={inputClass} />{payment.isError && <p role="alert" className="text-xs text-red-600">{payment.error instanceof Error ? payment.error.message : 'Payment failed.'}</p>}<div className="flex gap-2"><button type="submit" disabled={!accounts.isSuccess} className="rounded bg-[var(--theme-primary)] px-3 py-2 text-xs text-white disabled:opacity-40">Record payment</button><button type="button" onClick={() => setPaying(false)} className="rounded border border-gray-300 px-3 py-2 text-xs">Cancel</button></div></fieldset></form>}
      <h4 className="text-xs font-bold">Payment history</h4>{payments.isPending && <p role="status" className="text-xs">Loading payments…</p>}{payments.isError && <p role="alert" className="text-xs text-red-600">Payments could not be loaded.</p>}{payments.isSuccess && <><ul className="space-y-3 text-xs">{payments.data.results.map(row => <li key={row.id} className="space-y-2"><p>{row.is_void ? 'Voided payment' : `₹${row.amount}`} · {new Date(row.effective_at).toLocaleString()}{row.note ? ` · ${row.note}` : ''}</p><LabourPaymentCorrection companyId={companyId} userId={userId} personId={selected.id} payment={row} disabled={busy} canCorrect={!!canWrite && accountingOn} onBusyChange={setCorrectionBusy} /></li>)}</ul>{payments.data.results.length === 0 && <p className="text-xs text-gray-500">No payments recorded.</p>}<div className="flex gap-3 text-xs"><button type="button" disabled={busy || !payments.data.previous} onClick={() => setPaymentPage(p => p - 1)} className="disabled:opacity-40">Previous</button><span>Page {paymentPage}</span><button type="button" disabled={busy || !payments.data.next} onClick={() => setPaymentPage(p => p + 1)} className="disabled:opacity-40">Next</button></div></>}
        </section>
      </div>
    )}
  </div>;
};

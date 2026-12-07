import React, { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { garageApi, GarageJob } from '../../api/garageApi';
import { phase5Api, VehicleRegisterRow } from '../../api/phase5Api';

interface Props { companyId: string; userId: string; onCreated: (job: GarageJob) => void; onClose: () => void; onBusyChange?: (busy: boolean) => void }

const isStockEligible = (row: VehicleRegisterRow) => row.contexts.includes('STOCK') && !row.is_sold && row.status !== 'SOLD';
const hasOpenCustomerJob = (row: VehicleRegisterRow) => row.customer_status === 'IN_SERVICE';
const previousCustomerName = (row: VehicleRegisterRow) => (row.customer_contact && row.customer_contact !== 'Multiple jobs' ? row.customer_contact : '');
const previousCustomerPhone = (row: VehicleRegisterRow) => row.customer_phone ?? '';
const vehicleLabel = (row: VehicleRegisterRow) => {
  if (row.contexts.includes('STOCK')) return row.is_sold || row.status === 'SOLD' ? ' · Sold Stock' : ' · Stock';
  if (row.contexts.includes('EXTERNAL_CUSTOMER')) return ' · Customer';
  return '';
};

export const GarageNewJob: React.FC<Props> = ({ companyId, userId, onCreated, onClose, onBusyChange }) => {
  const [searchInput, setSearchInput] = useState('');
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [vehicle, setVehicle] = useState<VehicleRegisterRow | null>(null);
  const [context, setContext] = useState<'STOCK' | 'EXTERNAL_CUSTOMER'>('EXTERNAL_CUSTOMER');
  const [name, setName] = useState('');
  const [phone, setPhone] = useState('');
  const [contactFromHistory, setContactFromHistory] = useState(false);
  const [contactEditing, setContactEditing] = useState(false);
  const vehicles = useQuery({
    queryKey: ['garage', userId, companyId, 'vehicle-register-selection', search, page],
    queryFn: ({ signal }) => phase5Api.vehicleRegister(companyId, { page, search, context: 'all' }, signal),
    retry: false,
  });
  const selectVehicle = (next: VehicleRegisterRow | null) => {
    setVehicle(next);
    setName(next ? previousCustomerName(next) : '');
    setPhone(next ? previousCustomerPhone(next) : '');
    setContactFromHistory(Boolean(next && (previousCustomerName(next) || previousCustomerPhone(next))));
    setContactEditing(false);
    setContext(next && isStockEligible(next) ? 'STOCK' : 'EXTERNAL_CUSTOMER');
  };
  const create = useMutation({ mutationFn: () => {
    if (!vehicle) throw new Error('Select a vehicle.');
    return garageApi.createJob(companyId, userId, { vehicle_id: vehicle.id, branch_id: vehicle.branch_id, context, contact_name: context === 'EXTERNAL_CUSTOMER' ? name.trim() : '', contact_phone: context === 'EXTERNAL_CUSTOMER' ? phone.trim() : '' });
  }, onMutate: () => onBusyChange?.(true), onSuccess: (job) => onCreated(job), onSettled: () => onBusyChange?.(false) });
  const stockDisabled = Boolean(vehicle && !isStockEligible(vehicle));
  const openCustomerJobBlocked = context === 'EXTERNAL_CUSTOMER' && Boolean(vehicle && hasOpenCustomerJob(vehicle));
  const stockContextBlocked = context === 'STOCK' && stockDisabled;
  const contactLocked = contactFromHistory && !contactEditing;

  return <section aria-label="New Garage Job" className="space-y-3 rounded-xl border border-gray-200 bg-white p-4 dark:border-zinc-800 dark:bg-zinc-900">
    <div className="flex items-center justify-between gap-2"><h2 className="text-sm font-bold">New job</h2><button type="button" disabled={create.isPending} onClick={onClose} className="text-xs">Close</button></div>
    <fieldset disabled={create.isPending} className="space-y-3">
    <form onSubmit={event => { event.preventDefault(); setPage(1); setSearch(searchInput.trim()); }} className="flex gap-2"><label htmlFor="garage-vehicle-search" className="sr-only">Search vehicles</label><input id="garage-vehicle-search" value={searchInput} onChange={event => setSearchInput(event.target.value)} placeholder="Vehicle registration, model or customer" className="min-w-0 flex-1 rounded border border-gray-300 px-3 py-2 text-xs dark:bg-zinc-900" /><button type="submit" className="rounded border border-gray-300 px-3 py-2 text-xs">Search</button></form>
    {vehicles.isPending && <p role="status" className="text-xs">Loading vehicles…</p>}
    {vehicles.isError && <p role="alert" className="text-xs text-red-600">Vehicles could not be loaded. <button type="button" onClick={() => void vehicles.refetch()} className="underline">Retry</button></p>}
    {vehicles.isSuccess && <><label htmlFor="garage-vehicle" className="block text-xs font-semibold">Vehicle</label><select id="garage-vehicle" value={vehicle && vehicles.data.results.some(row => row.id === vehicle.id) ? vehicle.id : ''} onChange={event => selectVehicle(vehicles.data.results.find(row => row.id === event.target.value) ?? null)} className="w-full rounded border border-gray-300 px-3 py-2 text-xs dark:bg-zinc-900"><option value="">Select vehicle</option>{vehicles.data.results.map(row => <option key={row.id} value={row.id}>{row.registration} · {row.model} · {row.branch_name}{vehicleLabel(row)}</option>)}</select><div className="flex gap-3 text-xs"><button type="button" disabled={!vehicles.data.previous} onClick={() => setPage(p => p - 1)} className="disabled:opacity-40">Previous</button><span>Page {page}</span><button type="button" disabled={!vehicles.data.next} onClick={() => setPage(p => p + 1)} className="disabled:opacity-40">Next</button></div></>}
    {vehicle && <p className="text-xs">Selected: <strong>{vehicle.registration} · {vehicle.model}</strong> — {vehicle.branch_name}{vehicle.customer_contact && vehicle.customer_contact !== 'Multiple jobs' ? ` · ${vehicle.customer_contact}` : ''}</p>}
    <form onSubmit={event => { event.preventDefault(); if (vehicle && !openCustomerJobBlocked && !stockContextBlocked && (context !== 'EXTERNAL_CUSTOMER' || name.trim())) create.mutate(); }} className="space-y-3">
      <label className="block text-xs font-semibold" htmlFor="garage-context">Job type</label><select id="garage-context" value={context} onChange={event => setContext(event.target.value as typeof context)} className="w-full rounded border border-gray-300 px-3 py-2 text-xs dark:bg-zinc-900"><option value="STOCK" disabled={stockDisabled}>Stock vehicle</option><option value="EXTERNAL_CUSTOMER">External customer</option></select>
      {stockDisabled && <p className="text-xs text-gray-500">Stock vehicle jobs require an active unsold Stock Vehicle Purchase.</p>}
      {context === 'EXTERNAL_CUSTOMER' && <><div className="flex items-center justify-between gap-2"><label className="block text-xs font-semibold" htmlFor="garage-customer-name">Customer name</label>{contactFromHistory && !contactEditing && <button type="button" onClick={() => setContactEditing(true)} className="text-xs underline">Change</button>}</div><input id="garage-customer-name" value={name} onChange={event => setName(event.target.value)} maxLength={160} required readOnly={contactLocked} className="w-full rounded border border-gray-300 px-3 py-2 text-xs read-only:bg-gray-50 read-only:text-gray-500 dark:bg-zinc-900 dark:read-only:bg-zinc-800" /><label className="block text-xs font-semibold" htmlFor="garage-customer-phone">Phone (optional)</label><input id="garage-customer-phone" value={phone} onChange={event => setPhone(event.target.value)} maxLength={40} readOnly={contactLocked} className="w-full rounded border border-gray-300 px-3 py-2 text-xs read-only:bg-gray-50 read-only:text-gray-500 dark:bg-zinc-900 dark:read-only:bg-zinc-800" />{contactFromHistory && <p className="text-xs text-gray-500">{contactLocked ? 'Auto-filled from the previous Job. Use Change to correct it.' : 'Editing the auto-filled contact for this Job only.'}</p>}</>}
      {openCustomerJobBlocked && <p role="alert" className="text-xs text-red-600">This Vehicle already has an open customer Job. Complete or reopen that Job from the Jobs list instead of creating another one.</p>}
      {create.isError && <p role="alert" className="text-xs text-red-600">{create.error instanceof Error ? create.error.message : 'Job could not be saved.'}</p>}
      <button type="submit" disabled={!vehicle || openCustomerJobBlocked || stockContextBlocked || create.isPending} className="rounded bg-[var(--theme-primary)] px-3 py-2 text-xs text-white disabled:opacity-40">{create.isPending ? 'Saving…' : 'Save job'}</button>
    </form></fieldset>
  </section>;
};

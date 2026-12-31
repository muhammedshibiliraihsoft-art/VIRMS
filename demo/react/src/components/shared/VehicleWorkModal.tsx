import React, { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { X } from 'lucide-react';
import { garageApi, VehicleWorkDay } from '../../api/garageApi';
import { phase5Api, VehicleRegisterRow } from '../../api/phase5Api';
import { istDateString, shiftIstDate } from '../../utils/istDate';
import { GlassSelect } from './GlassSelect';
import { ManualAttendanceModal } from './ManualAttendanceModal';

type WorkVehicle = Pick<VehicleRegisterRow, 'id' | 'registration' | 'model' | 'branch_name'>;

interface Props {
  companyId: string;
  userId: string;
  canWrite: boolean;
  initialVehicle?: WorkVehicle | null;
  initialDate?: string;
  initialMode?: 'view' | 'edit';
  onClose: () => void;
}

interface EditorProps {
  day: VehicleWorkDay;
  companyId: string;
  userId: string;
  canWrite: boolean;
  onBusyChange: (busy: boolean) => void;
  onSaved?: () => void;
  onCancel?: () => void;
}

function formatDisplayDate(isoDate: string): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec((isoDate || '').trim());
  if (!match) return isoDate;
  return `${match[3]}-${match[2]}-${match[1]}`;
}

function WorkerEditor({ day, companyId, userId, canWrite, onBusyChange, onOpenAttendance, onSaved, onCancel }: EditorProps & { onOpenAttendance: () => void }) {
  const queryClient = useQueryClient();
  const [selected, setSelected] = useState(() => new Set(day.workers.map(worker => worker.id)));
  const attendance = useQuery({
    queryKey: ['vehicle-work', userId, companyId, 'attendance', day.work_date],
    queryFn: ({ signal }) => garageApi.dailyAttendance(companyId, { date: day.work_date, isActive: true }, signal),
    retry: false,
  });
  const save = useMutation({
    mutationFn: () => garageApi.saveVehicleWorkDay(companyId, userId, day.vehicle_id, {
      work_date: day.work_date,
      person_ids: Array.from(selected),
      expected_version: day.version,
    }),
    onMutate: () => onBusyChange(true),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['vehicle-work', userId, companyId, day.vehicle_id] }),
        queryClient.invalidateQueries({ queryKey: ['labour-recent', userId, companyId] }),
        queryClient.invalidateQueries({ queryKey: ['companies', userId, companyId, 'vehicle-management'] }),
      ]);
      onSaved?.();
    },
    onSettled: () => onBusyChange(false),
  });
  const workers = (attendance.data?.results ?? []).filter(
    row => row.attendance?.status === 'PRESENT' || row.attendance?.status === 'HALF_DAY',
  );
  const missing = day.workers.filter(worker => !workers.some(row => row.person.id === worker.id));

  return (
    <section className="space-y-2" aria-label="Workers">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-sm font-bold">Workers</h3>
        <div className="flex items-center gap-2">
          {canWrite && (
            <button
              type="button"
              onClick={onOpenAttendance}
              className="rounded-full border border-[#e2d8ce] bg-white/80 px-2.5 py-1 text-[10px] font-bold text-[var(--theme-primary)] transition active:scale-95 dark:border-zinc-700 dark:bg-zinc-800 cursor-pointer"
            >
              + Mark attendance
            </button>
          )}
          <span className="text-xs text-gray-500">{selected.size} selected</span>
        </div>
      </div>
      {attendance.isPending && <p role="status" className="text-xs">Loading workers…</p>}
      {attendance.isError && <p role="alert" className="text-xs text-red-600">Workers could not be loaded. <button type="button" className="underline" onClick={() => void attendance.refetch()}>Try again</button></p>}
      {attendance.isSuccess && workers.length === 0 && missing.length === 0 && (
        <div className="rounded-2xl border border-dashed border-[#e2d8ce] bg-white/60 p-3 text-center text-xs text-gray-600 dark:border-zinc-700 dark:bg-zinc-800/50 dark:text-gray-300">
          <p>No workers have attendance for this day.</p>
          {canWrite && (
            <button
              type="button"
              onClick={onOpenAttendance}
              className="mt-2 inline-flex min-h-9 items-center justify-center rounded-full bg-[var(--theme-primary)] px-3.5 text-[11px] font-bold text-white cursor-pointer"
            >
              Mark manual attendance
            </button>
          )}
        </div>
      )}
      {attendance.isSuccess && missing.length > 0 && <p role="alert" className="text-xs text-amber-700 dark:text-amber-300">Some saved workers are unavailable. Remove them before saving.</p>}
      {attendance.isSuccess && [...workers.map(row => ({ id: row.person.id, name: row.person.name, branch: row.person.branch_name })), ...missing.map(worker => ({ ...worker, branch: '' }))].map(worker => (
        <label key={worker.id} className="flex min-h-11 items-center gap-3 rounded-lg border border-[#e5ddd4] px-3 py-2 text-xs dark:border-zinc-700">
          <input
            type="checkbox"
            checked={selected.has(worker.id)}
            disabled={!canWrite || save.isPending}
            onChange={event => setSelected(previous => {
              const next = new Set(previous);
              if (event.target.checked) next.add(worker.id);
              else next.delete(worker.id);
              return next;
            })}
          />
          <span className="min-w-0"><span className="font-bold">{worker.name}</span>{worker.branch && <span className="ml-2 text-gray-500">{worker.branch}</span>}</span>
        </label>
      ))}
      {save.isError && <p role="alert" className="text-xs text-red-600">{save.error instanceof Error ? save.error.message : 'Could not save workers.'}</p>}
      {save.isSuccess && <p role="status" className="text-xs text-emerald-700">Workers saved.</p>}
      <div className="flex flex-wrap items-center gap-2">
        {canWrite && (
          <button
            type="button"
            disabled={!attendance.isSuccess || save.isPending || missing.some(worker => selected.has(worker.id))}
            onClick={() => save.mutate()}
            className="min-h-10 rounded-lg bg-[var(--theme-primary)] px-4 text-xs font-bold text-white disabled:opacity-40 cursor-pointer"
          >
            {save.isPending ? 'Saving…' : 'Save workers'}
          </button>
        )}
        {onCancel && (
          <button
            type="button"
            disabled={save.isPending}
            onClick={onCancel}
            className="min-h-10 rounded-lg border border-[#e5ddd4] bg-white px-4 text-xs font-bold text-gray-700 hover:bg-gray-50 disabled:opacity-40 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-200 cursor-pointer"
          >
            Back
          </button>
        )}
      </div>
    </section>
  );
}

export function VehicleWorkModal({ companyId, userId, canWrite, initialVehicle = null, initialDate, initialMode, onClose }: Props) {
  const closeRef = useRef<HTMLButtonElement>(null);
  const dialogRef = useRef<HTMLDivElement>(null);
  const [vehicle, setVehicle] = useState<WorkVehicle | null>(initialVehicle);
  const [date, setDate] = useState(() => initialDate || istDateString());
  const [mode, setMode] = useState<'view' | 'edit'>(() => initialMode ?? (initialVehicle ? 'view' : 'edit'));
  const [vehicleContext, setVehicleContext] = useState<'customer' | 'stock'>('customer');
  const [searchInput, setSearchInput] = useState('');
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [historyPage, setHistoryPage] = useState(1);
  const [showHistory, setShowHistory] = useState(() => Boolean(initialVehicle));
  const [busy, setBusy] = useState(false);
  const [attendanceModalOpen, setAttendanceModalOpen] = useState(false);
  const vehicles = useQuery({
    queryKey: ['vehicle-work', userId, companyId, 'search', vehicleContext, search, page],
    queryFn: ({ signal }) => phase5Api.vehicleRegister(companyId, { page, search, context: vehicleContext }, signal),
    enabled: !initialVehicle,
    retry: false,
  });
  const day = useQuery({
    queryKey: ['vehicle-work', userId, companyId, vehicle?.id, 'day', date],
    queryFn: ({ signal }) => garageApi.vehicleWorkDay(companyId, vehicle!.id, date, signal),
    enabled: Boolean(vehicle && date),
    retry: false,
  });
  const summary = useQuery({
    queryKey: ['vehicle-work', userId, companyId, vehicle?.id, 'summary'],
    queryFn: ({ signal }) => garageApi.vehicleWorkSummary(companyId, vehicle!.id, signal),
    enabled: Boolean(vehicle && mode === 'edit'),
    retry: false,
  });
  const history = useQuery({
    queryKey: ['vehicle-work', userId, companyId, vehicle?.id, 'history', historyPage],
    queryFn: ({ signal }) => garageApi.vehicleWorkHistory(companyId, vehicle!.id, historyPage, signal),
    enabled: Boolean(vehicle && mode === 'edit' && showHistory),
    retry: false,
  });

  useEffect(() => {
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    closeRef.current?.focus();
    return () => previous?.focus();
  }, []);

  return (
    <>
      <div
        className="fixed inset-0 z-[70] flex items-center justify-center bg-slate-900/35 p-4 backdrop-blur-md"
        onClick={event => event.stopPropagation()}
        onMouseDown={event => event.stopPropagation()}
      >
      <div ref={dialogRef} role="dialog" aria-modal="true" aria-label="Vehicle workers" className="flex max-h-[90dvh] w-full max-w-lg flex-col rounded-3xl border border-white/85 bg-white/85 shadow-[inset_0_1px_1.5px_rgba(255,255,255,0.95),0_24px_60px_rgba(15,23,42,0.22)] backdrop-blur-2xl dark:border-white/15 dark:bg-zinc-900/88" onKeyDown={event => {
        if (event.key === 'Escape' && !busy) { event.preventDefault(); onClose(); }
        if (event.key !== 'Tab') return;
        const focusable = Array.from(dialogRef.current?.querySelectorAll<HTMLElement>('button:not([disabled]), input:not([disabled]), select:not([disabled]), [href], [tabindex]:not([tabindex="-1"])') ?? []);
        if (!focusable.length) return;
        if (event.shiftKey && document.activeElement === focusable[0]) { event.preventDefault(); focusable[focusable.length - 1].focus(); }
        else if (!event.shiftKey && document.activeElement === focusable[focusable.length - 1]) { event.preventDefault(); focusable[0].focus(); }
      }}>
        <header className="flex items-center justify-between gap-3 border-b border-[#e5ddd4]/70 px-4 py-3 dark:border-white/10">
          <h2 className="text-sm font-extrabold">Vehicle workers</h2>
          <button ref={closeRef} type="button" aria-label="Close vehicle workers" disabled={busy} onClick={onClose} className="flex h-10 w-10 items-center justify-center rounded-full border border-white/85 bg-white/75 text-gray-700 shadow-[inset_0_1px_1px_rgba(255,255,255,0.9),0_2px_8px_rgba(15,23,42,0.08)] backdrop-blur-xl transition active:scale-95 disabled:opacity-40 dark:border-white/15 dark:bg-zinc-800/80 dark:text-gray-200 cursor-pointer"><X className="h-4 w-4" /></button>
        </header>
        <div className="space-y-4 overflow-y-auto p-4 pb-[max(1rem,env(safe-area-inset-bottom))] text-gray-950 dark:text-white">
          {!initialVehicle && (
            <fieldset disabled={busy} className="space-y-2">
              <div className="grid grid-cols-2 gap-1.5 rounded-2xl border border-white/80 bg-white/60 p-1 shadow-[inset_0_1px_1px_rgba(255,255,255,0.9)] dark:border-white/10 dark:bg-zinc-950/60" role="tablist" aria-label="Vehicle type">
                {(
                  [
                    { value: 'customer', label: 'Customer Vehicle' },
                    { value: 'stock', label: 'Stock Vehicle' },
                  ] as const
                ).map(option => {
                  const active = vehicleContext === option.value;
                  return (
                    <button
                      key={option.value}
                      type="button"
                      role="tab"
                      aria-selected={active}
                      disabled={busy}
                      onClick={() => {
                        if (active) return;
                        setVehicleContext(option.value);
                        setVehicle(null);
                        setPage(1);
                        setHistoryPage(1);
                        setShowHistory(false);
                      }}
                      className={`h-9 rounded-xl px-3 text-xs font-extrabold transition cursor-pointer ${
                        active
                          ? 'bg-[#18181b] text-white shadow-xs dark:bg-white dark:text-black'
                          : 'text-gray-700 hover:bg-white/80 dark:text-gray-300 dark:hover:bg-zinc-800/70'
                      }`}
                    >
                      {option.label}
                    </button>
                  );
                })}
              </div>
              <form className="flex gap-2" onSubmit={event => { event.preventDefault(); if (!busy) { setPage(1); setSearch(searchInput.trim()); } }}>
                <label className="sr-only" htmlFor="vehicle-work-search">Search vehicles</label>
                <input id="vehicle-work-search" value={searchInput} disabled={busy} onChange={event => setSearchInput(event.target.value)} placeholder={vehicleContext === 'stock' ? 'Search stock vehicle number or model' : 'Search customer vehicle number or model'} className="h-10 min-w-0 flex-1 rounded-2xl border border-white/80 bg-white/75 px-3 text-xs shadow-[inset_0_1px_1px_rgba(255,255,255,0.9),0_2px_8px_rgba(15,23,42,0.05)] backdrop-blur-xl focus:border-[var(--theme-primary)] focus:outline-none dark:border-white/10 dark:bg-zinc-950/70" />
                <button type="submit" disabled={busy} className="min-h-10 rounded-2xl border border-white/80 bg-white/75 px-3.5 text-xs font-bold shadow-[inset_0_1px_1px_rgba(255,255,255,0.9),0_2px_8px_rgba(15,23,42,0.05)] backdrop-blur-xl dark:border-white/10 dark:bg-zinc-800/80 cursor-pointer">Search</button>
              </form>
              {vehicles.isPending && <p role="status" className="text-xs">Loading vehicles…</p>}
              {vehicles.isError && <p role="alert" className="text-xs text-red-600">Vehicles could not be loaded. <button type="button" className="underline" onClick={() => void vehicles.refetch()}>Try again</button></p>}
              {vehicles.isSuccess && <>
                <label htmlFor="vehicle-work-vehicle" className="block text-xs font-bold">
                  {vehicleContext === 'stock' ? 'Stock Vehicle' : 'Customer Vehicle'}
                </label>
                <GlassSelect
                  id="vehicle-work-vehicle"
                  ariaLabel="Vehicle"
                  placeholder={vehicleContext === 'stock' ? 'Choose stock vehicle' : 'Choose customer vehicle'}
                  value={vehicle && vehicles.data.results.some(row => row.id === vehicle.id) ? vehicle.id : ''}
                  disabled={busy}
                  options={vehicles.data.results.map(row => ({
                    value: row.id,
                    label: `${row.registration} · ${row.model}`,
                    sublabel: row.type ? `${row.type} · ${row.branch_name}` : row.branch_name,
                  }))}
                  onChange={nextId => {
                    setVehicle(vehicles.data.results.find(row => row.id === nextId) ?? null);
                    setHistoryPage(1);
                    setShowHistory(false);
                  }}
                />
                <div className="flex gap-3 text-xs"><button type="button" disabled={!vehicles.data.previous} onClick={() => setPage(previous => previous - 1)} className="min-h-10 disabled:opacity-40">Previous</button><span className="self-center">Page {page}</span><button type="button" disabled={!vehicles.data.next} onClick={() => setPage(previous => previous + 1)} className="min-h-10 disabled:opacity-40">Next</button></div>
              </>}
            </fieldset>
          )}
          {vehicle && mode === 'view' && (
            <div className="space-y-4">
              <div>
                <p className="text-sm font-extrabold text-gray-950 dark:text-white">
                  {vehicle.registration} · {vehicle.model}
                  {vehicle.branch_name ? (
                    <span className="font-medium text-gray-500 dark:text-gray-400"> — {vehicle.branch_name}</span>
                  ) : null}
                </p>
                <p className="mt-0.5 text-xs text-gray-500 dark:text-gray-400">{formatDisplayDate(date)}</p>
              </div>

              <section className="space-y-2" aria-label="Assigned workers">
                <h3 className="text-xs font-bold uppercase tracking-wide text-gray-500 dark:text-gray-400">
                  Workers
                </h3>
                {day.isPending && <p role="status" className="text-xs">Loading workers…</p>}
                {day.isError && (
                  <p role="alert" className="text-xs text-red-600">
                    Work could not be loaded.{' '}
                    <button type="button" className="underline" onClick={() => void day.refetch()}>
                      Try again
                    </button>
                  </p>
                )}
                {day.data && day.data.workers.length === 0 && (
                  <p className="rounded-xl border border-dashed border-[#e5ddd4] px-3 py-4 text-center text-xs text-gray-500 dark:border-zinc-700 dark:text-gray-400">
                    No workers assigned for this date.
                  </p>
                )}
                {day.data && day.data.workers.length > 0 && (
                  <ul className="divide-y divide-[#efe7df] rounded-2xl border border-[#e5ddd4] bg-white/70 dark:divide-zinc-800 dark:border-zinc-700 dark:bg-zinc-900/50">
                    {day.data.workers.map((worker) => (
                      <li
                        key={worker.id}
                        className="flex items-center px-3.5 py-2.5 text-xs font-bold text-gray-950 dark:text-white"
                      >
                        {worker.name}
                      </li>
                    ))}
                  </ul>
                )}
              </section>

              {canWrite && (
                <div className="pt-1">
                  <button
                    type="button"
                    onClick={() => setMode('edit')}
                    className="min-h-10 w-full rounded-xl bg-[var(--theme-primary)] px-4 text-xs font-bold text-white transition hover:opacity-95 active:scale-[0.99] cursor-pointer"
                  >
                    {day.data && day.data.workers.length === 0 ? 'Add / Edit workers' : 'Edit'}
                  </button>
                </div>
              )}
            </div>
          )}
          {vehicle && mode === 'edit' && <>
            <p className="text-xs"><strong>{vehicle.registration} · {vehicle.model}</strong> — {vehicle.branch_name}</p>
            {summary.isPending && <p role="status" className="text-xs">Loading summary…</p>}
            {summary.isError && <p role="alert" className="text-xs text-red-600">Summary could not be loaded.</p>}
            {summary.data && <div className="grid grid-cols-3 gap-2 rounded-lg bg-gray-50 p-3 text-xs dark:bg-zinc-800"><span><strong>{summary.data.worker_count}</strong><br />Workers</span><span><strong>{summary.data.work_days}</strong><br />Work days</span><span><strong>{summary.data.worker_days}</strong><br />Worker days</span></div>}
            <label className="block text-xs font-bold" htmlFor="vehicle-work-date">Date</label>
            <div className="flex flex-wrap items-center gap-1.5">
              <button
                type="button"
                disabled={busy}
                aria-label="Previous day"
                onClick={() => setDate(prev => shiftIstDate(prev, -1))}
                className="h-10 shrink-0 rounded-lg border border-gray-300 bg-white px-2.5 text-xs font-bold hover:bg-gray-50 disabled:opacity-40 dark:border-zinc-700 dark:bg-zinc-900 dark:hover:bg-zinc-800 cursor-pointer"
              >
                ‹ Prev
              </button>
              <input
                id="vehicle-work-date"
                type="date"
                max={istDateString()}
                value={date}
                disabled={busy}
                onChange={event => {
                  if (event.target.value) setDate(event.target.value);
                }}
                onClick={event => {
                  try {
                    (event.currentTarget as HTMLInputElement & { showPicker?: () => void }).showPicker?.();
                  } catch {}
                }}
                className="h-10 min-w-[140px] flex-1 rounded-lg border border-gray-300 bg-white px-3 text-xs font-semibold [color-scheme:light] dark:border-zinc-700 dark:bg-zinc-950 dark:text-white dark:[color-scheme:dark]"
              />
              <button
                type="button"
                disabled={busy || date >= istDateString()}
                aria-label="Next day"
                onClick={() => {
                  const next = shiftIstDate(date, 1);
                  const today = istDateString();
                  setDate(next > today ? today : next);
                }}
                className="h-10 shrink-0 rounded-lg border border-gray-300 bg-white px-2.5 text-xs font-bold hover:bg-gray-50 disabled:opacity-40 dark:border-zinc-700 dark:bg-zinc-900 dark:hover:bg-zinc-800 cursor-pointer"
              >
                Next ›
              </button>
              {date !== istDateString() && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => setDate(istDateString())}
                  className="h-10 shrink-0 rounded-lg border border-[var(--theme-primary)]/40 bg-[var(--theme-primary)]/10 px-2.5 text-xs font-bold text-[var(--theme-primary)] hover:bg-[var(--theme-primary)]/20 disabled:opacity-40 cursor-pointer"
                >
                  Today
                </button>
              )}
            </div>
            {date && day.isPending && <p role="status" className="text-xs">Loading work…</p>}
            {day.isError && <p role="alert" className="text-xs text-red-600">Work could not be loaded. <button type="button" className="underline" onClick={() => void day.refetch()}>Try again</button></p>}
            {day.data && (
              <WorkerEditor
                key={`${day.data.vehicle_id}:${day.data.work_date}:${day.data.version}`}
                day={day.data}
                companyId={companyId}
                userId={userId}
                canWrite={canWrite}
                onBusyChange={setBusy}
                onOpenAttendance={() => setAttendanceModalOpen(true)}
                onSaved={() => setMode('view')}
                onCancel={() => setMode('view')}
              />
            )}
            <button type="button" className="min-h-10 text-xs font-bold underline" onClick={() => setShowHistory(previous => !previous)}>{showHistory ? 'Hide work history' : 'View work history'}</button>
            {showHistory && history.isPending && <p role="status" className="text-xs">Loading history…</p>}
            {showHistory && history.isError && <p role="alert" className="text-xs text-red-600">History could not be loaded.</p>}
            {showHistory && history.data && <div className="space-y-2 text-xs">{history.data.results.length === 0 && <p>No work recorded yet.</p>}{history.data.results.map(row => <div key={row.work_date} className="rounded-lg border p-2 dark:border-zinc-700"><strong>{row.work_date}</strong><span className="ml-2">{row.workers.length} workers</span><p className="mt-1">{row.workers.map(worker => worker.name).join(', ')}</p></div>)}<div className="flex gap-3"><button type="button" disabled={!history.data.previous} onClick={() => setHistoryPage(previous => previous - 1)} className="min-h-10 disabled:opacity-40">Previous</button><span className="self-center">Page {historyPage}</span><button type="button" disabled={!history.data.next} onClick={() => setHistoryPage(previous => previous + 1)} className="min-h-10 disabled:opacity-40">Next</button></div></div>}
          </>}
        </div>
      </div>
      </div>
      {attendanceModalOpen && (
        <ManualAttendanceModal
          companyId={companyId}
          userId={userId}
          initialDate={date}
          onClose={() => setAttendanceModalOpen(false)}
        />
      )}
    </>
  );
}

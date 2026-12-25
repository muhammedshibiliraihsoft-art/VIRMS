import React, { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { X } from 'lucide-react';
import { garageApi, LabourOvertimeEntry, OvertimeCreditPreview } from '../../api/garageApi';
import { istDateString, shiftIstDate } from '../../utils/istDate';
import { formatPaiseDecimal, parseStrictPaise } from '../../utils/money';
import { SalaryCreditReviewDialog } from './SalaryCreditReviewDialog';
import { GlassSelect } from './GlassSelect';
import { ManualAttendanceModal } from './ManualAttendanceModal';

interface Props {
  companyId: string;
  userId: string;
  initialPerson?: { id: string; name: string } | null;
  canManageCredit?: boolean;
  onClose: () => void;
}

type OvertimeBody = Parameters<typeof garageApi.saveOvertime>[3];
type OvertimeChange = { entry: LabourOvertimeEntry; body: OvertimeBody };

export function OvertimeModal({ companyId, userId, initialPerson = null, canManageCredit = false, onClose }: Props) {
  const client = useQueryClient();
  const dialogRef = useRef<HTMLDivElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  const [date, setDate] = useState(istDateString);
  const [personId, setPersonId] = useState(initialPerson?.id ?? '');
  const [hours, setHours] = useState('');
  const [rate, setRate] = useState('');
  const [defaultRate, setDefaultRate] = useState('');
  const [editing, setEditing] = useState<LabourOvertimeEntry | null>(null);
  const [addFormOpen, setAddFormOpen] = useState(false);
  const [rateOpen, setRateOpen] = useState(false);
  const [page, setPage] = useState(1);
  const [message, setMessage] = useState('');
  const [attendanceModalOpen, setAttendanceModalOpen] = useState(false);
  const [creditReview, setCreditReview] = useState<{ preview: OvertimeCreditPreview; change: OvertimeChange } | null>(null);
  const attendance = useQuery({
    queryKey: ['overtime', userId, companyId, 'attendance', date],
    queryFn: ({ signal }) => garageApi.dailyAttendance(companyId, { date, isActive: true }, signal),
    enabled: Boolean(date),
    retry: false,
  });
  const eligible = (attendance.data?.results ?? []).filter(row => row.attendance?.status === 'PRESENT' || row.attendance?.status === 'HALF_DAY');
  const hasAttendance = eligible.some(row => row.person.id === personId);
  const currentRate = useQuery({
    queryKey: ['overtime', userId, companyId, personId, 'rate', date],
    queryFn: ({ signal }) => garageApi.overtimeRate(companyId, personId, date, signal),
    enabled: Boolean(personId && date),
    retry: false,
  });
  const entries = useQuery({
    queryKey: ['overtime', userId, companyId, personId, 'entries', date, page],
    queryFn: ({ signal }) => garageApi.overtimeEntries(companyId, personId, date, page, signal),
    enabled: Boolean(personId && date),
    retry: false,
  });

  useEffect(() => {
    if (!editing) setRate(currentRate.data?.hourly_rate ?? '');
    setDefaultRate(currentRate.data?.hourly_rate ?? '');
  }, [currentRate.data?.hourly_rate, date, personId, editing]);
  useEffect(() => {
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    closeRef.current?.focus();
    return () => previous?.focus();
  }, []);

  const refresh = async () => {
    await Promise.all([
      client.invalidateQueries({ queryKey: ['overtime', userId, companyId, personId] }),
      client.invalidateQueries({ queryKey: ['labour', userId, companyId] }),
      client.invalidateQueries({ queryKey: ['garage', userId, companyId] }),
    ]);
  };
  const save = useMutation({
    mutationFn: ({ body, entryId }: { body: OvertimeBody; entryId?: string }) => garageApi.saveOvertime(companyId, userId, personId, body, entryId),
    onSuccess: async (_result, variables) => {
      setEditing(null);
      setAddFormOpen(false);
      setCreditReview(null);
      setHours('');
      setMessage(variables.body.is_void ? 'Overtime removed.' : 'Overtime saved.');
      await refresh();
    },
  });
  const review = useMutation({
    mutationFn: (change: OvertimeChange) => garageApi.previewOvertimeCredit(companyId, personId, change.entry.id, change.body),
    onSuccess: (preview, change) => {
      if ((parseStrictPaise(preview.paid_total) ?? 0n) > 0n || change.body.is_void) {
        setCreditReview({ preview, change });
      } else {
        save.mutate({ entryId: change.entry.id, body: { ...change.body, credit_preview_token: preview.token } });
      }
    },
  });
  const saveDefault = useMutation({
    mutationFn: () => garageApi.setOvertimeRate(companyId, userId, personId, {
      effective_on: date, hourly_rate: defaultRate, expected_version: currentRate.data!.version,
    }),
    onSuccess: async () => { setRateOpen(false); setMessage('Default rate saved.'); await refresh(); },
  });
  const hoursValue = parseStrictPaise(hours);
  const rateValue = parseStrictPaise(rate);
  const amount = hoursValue !== null && hoursValue > 0n && hoursValue <= 2400n && rateValue !== null && rateValue >= 0n
    ? formatPaiseDecimal((hoursValue * rateValue + 50n) / 100n)
    : null;
  const busy = save.isPending || review.isPending || saveDefault.isPending || Boolean(creditReview);
  const resetContext = () => { setEditing(null); setAddFormOpen(false); setHours(''); setPage(1); setMessage(''); setRateOpen(false); };

  return (
    <>
    <div
      className="fixed inset-0 z-[70] flex items-center justify-center bg-slate-900/35 p-4 backdrop-blur-md"
      onMouseDown={event => {
        if (event.target === event.currentTarget && !busy) onClose();
      }}
    >
      <div ref={dialogRef} role="dialog" aria-modal="true" aria-label="Overtime" className="flex max-h-[90dvh] w-full max-w-lg flex-col rounded-3xl border border-white/85 bg-white/85 shadow-[inset_0_1px_1.5px_rgba(255,255,255,0.95),0_24px_60px_rgba(15,23,42,0.22)] backdrop-blur-2xl dark:border-white/15 dark:bg-zinc-900/88" onKeyDown={event => {
        if (event.key === 'Escape' && !busy) { event.preventDefault(); onClose(); }
        if (event.key !== 'Tab') return;
        const focusable = Array.from(dialogRef.current?.querySelectorAll<HTMLElement>('button:not([disabled]), input:not([disabled]), select:not([disabled]), [href], [tabindex]:not([tabindex="-1"])') ?? []);
        if (!focusable.length) return;
        if (event.shiftKey && document.activeElement === focusable[0]) { event.preventDefault(); focusable[focusable.length - 1].focus(); }
        else if (!event.shiftKey && document.activeElement === focusable[focusable.length - 1]) { event.preventDefault(); focusable[0].focus(); }
      }}>
        <header className="flex items-center justify-between border-b border-[#e5ddd4]/70 px-4 py-3 dark:border-white/10">
          <h2 className="text-sm font-extrabold">Overtime</h2>
          <button ref={closeRef} type="button" aria-label="Close overtime" disabled={busy} onClick={onClose} className="flex h-10 w-10 items-center justify-center rounded-full border border-white/85 bg-white/75 text-gray-700 shadow-[inset_0_1px_1px_rgba(255,255,255,0.9),0_2px_8px_rgba(15,23,42,0.08)] backdrop-blur-xl transition active:scale-95 disabled:opacity-40 dark:border-white/15 dark:bg-zinc-800/80 dark:text-gray-200 cursor-pointer"><X className="h-4 w-4" /></button>
        </header>
        <div className="space-y-3 overflow-y-auto p-4 pb-[max(1rem,env(safe-area-inset-bottom))] text-gray-950 dark:text-white">
          <label className="block text-xs font-bold" htmlFor="overtime-date">Date</label>
          <div className="flex flex-wrap items-center gap-1.5">
            <button
              type="button"
              disabled={busy}
              aria-label="Previous day"
              onClick={() => { setDate(prev => shiftIstDate(prev, -1)); resetContext(); }}
              className="h-10 shrink-0 rounded-xl border border-gray-300 bg-white px-2.5 text-xs font-bold hover:bg-gray-50 disabled:opacity-40 dark:border-zinc-700 dark:bg-zinc-900 dark:hover:bg-zinc-800 cursor-pointer"
            >
              ‹ Prev
            </button>
            <input
              id="overtime-date"
              type="date"
              max={istDateString()}
              value={date}
              disabled={busy}
              onClick={event => {
                try {
                  (event.currentTarget as HTMLInputElement & { showPicker?: () => void }).showPicker?.();
                } catch {}
              }}
              onChange={event => { if (event.target.value) { setDate(event.target.value); resetContext(); } }}
              className="h-10 min-w-[140px] flex-1 rounded-2xl border border-white/80 bg-white/75 px-3 text-xs font-semibold shadow-[inset_0_1px_1px_rgba(255,255,255,0.9),0_2px_8px_rgba(15,23,42,0.05)] backdrop-blur-xl [color-scheme:light] dark:border-white/10 dark:bg-zinc-950/70 dark:text-white dark:[color-scheme:dark]"
            />
            <button
              type="button"
              disabled={busy || date >= istDateString()}
              aria-label="Next day"
              onClick={() => {
                const next = shiftIstDate(date, 1);
                const today = istDateString();
                setDate(next > today ? today : next);
                resetContext();
              }}
              className="h-10 shrink-0 rounded-xl border border-gray-300 bg-white px-2.5 text-xs font-bold hover:bg-gray-50 disabled:opacity-40 dark:border-zinc-700 dark:bg-zinc-900 dark:hover:bg-zinc-800 cursor-pointer"
            >
              Next ›
            </button>
            {date !== istDateString() && (
              <button
                type="button"
                disabled={busy}
                onClick={() => { setDate(istDateString()); resetContext(); }}
                className="h-10 shrink-0 rounded-xl border border-[var(--theme-primary)]/40 bg-[var(--theme-primary)]/10 px-2.5 text-xs font-bold text-[var(--theme-primary)] hover:bg-[var(--theme-primary)]/20 disabled:opacity-40 cursor-pointer"
              >
                Today
              </button>
            )}
          </div>
          {attendance.isPending && <p role="status" className="text-xs">Loading workers…</p>}
          {attendance.isError && <p role="alert" className="text-xs text-red-600">Workers could not be loaded. <button type="button" className="underline" onClick={() => void attendance.refetch()}>Try again</button></p>}
          {initialPerson ? <p className="text-xs"><strong>{initialPerson.name}</strong></p> : <>
            <div className="flex items-center justify-between gap-2">
              <label className="block text-xs font-bold" htmlFor="overtime-person">Worker</label>
              {canManageCredit && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => setAttendanceModalOpen(true)}
                  className="rounded-full border border-[#e2d8ce] bg-white/80 px-2.5 py-1 text-[10px] font-bold text-[var(--theme-primary)] transition active:scale-95 dark:border-zinc-700 dark:bg-zinc-800 cursor-pointer"
                >
                  + Mark attendance
                </button>
              )}
            </div>
            <GlassSelect
              id="overtime-person"
              ariaLabel="Worker"
              placeholder="Choose worker"
              value={hasAttendance ? personId : ''}
              disabled={!attendance.isSuccess || busy}
              options={eligible.map(row => ({
                value: row.person.id,
                label: row.person.name,
                sublabel: row.person.branch_name,
              }))}
              onChange={nextId => {
                setPersonId(nextId);
                resetContext();
              }}
            />
          </>}
          {initialPerson && attendance.isSuccess && !hasAttendance && <p role="status" className="text-xs text-amber-700 dark:text-amber-300">Mark attendance before adding overtime.</p>}
          {personId && <>
            {currentRate.isPending && <p role="status" className="text-xs">Loading rate…</p>}
            {currentRate.isError && <p role="alert" className="text-xs text-red-600">Rate could not be loaded.</p>}
            {currentRate.isSuccess && <>
              <div className="flex items-center justify-between gap-2 text-xs"><span>Default rate: {currentRate.data.hourly_rate === null ? 'Not set' : `₹${currentRate.data.hourly_rate} / hour`}</span><button type="button" disabled={busy} className="min-h-10 font-bold underline" onClick={() => setRateOpen(previous => !previous)}>{rateOpen ? 'Cancel' : 'Change default'}</button></div>
              {rateOpen && <form className="flex flex-wrap items-end gap-2 rounded-lg border border-[#e5ddd4] p-3 dark:border-zinc-700" onSubmit={event => { event.preventDefault(); setMessage(''); saveDefault.mutate(); }}>
                <label className="min-w-0 flex-1 text-xs font-bold">Rate per hour<input aria-label="Default rate per hour" type="number" min="0" step="0.01" required value={defaultRate} onChange={event => setDefaultRate(event.target.value)} className="mt-1 h-10 w-full rounded-lg border border-gray-300 px-2 dark:border-zinc-700 dark:bg-zinc-950" /></label>
                <button type="submit" disabled={busy} className="min-h-10 rounded-lg border px-3 text-xs font-bold">Save default</button>
              </form>}
            </>}
            {saveDefault.isError && <p role="alert" className="text-xs text-red-600">{saveDefault.error instanceof Error ? saveDefault.error.message : 'Could not save the rate.'}</p>}
            {hasAttendance && currentRate.isSuccess && !addFormOpen && !editing && (
              <button
                type="button"
                disabled={busy}
                onClick={() => {
                  setEditing(null);
                  setHours('');
                  setRate(currentRate.data.hourly_rate ?? '');
                  setMessage('');
                  setAddFormOpen(true);
                }}
                className="min-h-10 w-full rounded-xl bg-[var(--theme-primary)] px-4 text-xs font-bold text-white transition hover:opacity-95 cursor-pointer"
              >
                + Add overtime
              </button>
            )}
            {hasAttendance && currentRate.isSuccess && (addFormOpen || editing) && <form className="space-y-2 rounded-lg border border-[#e5ddd4] p-3 dark:border-zinc-700" onSubmit={event => {
              event.preventDefault();
              if (amount === null) return;
              setMessage('');
              const body: OvertimeBody = { work_date: date, hours, hourly_rate: rate, expected_version: editing?.version ?? 0 };
              if (editing) review.mutate({ entry: editing, body });
              else save.mutate({ body });
            }}>
              <h3 className="text-xs font-bold">{editing ? 'Edit overtime' : 'Add overtime'}</h3>
              <div className="grid grid-cols-2 gap-2">
                <label className="text-xs font-bold">Hours<input aria-label="Overtime hours" type="number" min="0.01" max="24" step="0.01" required value={hours} onChange={event => setHours(event.target.value)} className="mt-1 h-10 w-full rounded-lg border border-gray-300 px-2 dark:border-zinc-700 dark:bg-zinc-950" /></label>
                <label className="text-xs font-bold">Rate per hour<input aria-label="Overtime rate per hour" type="number" min="0" step="0.01" required value={rate} onChange={event => setRate(event.target.value)} className="mt-1 h-10 w-full rounded-lg border border-gray-300 px-2 dark:border-zinc-700 dark:bg-zinc-950" /></label>
              </div>
              <p className="text-xs">Amount: <strong>{amount === null ? '—' : `₹${amount}`}</strong></p>
              <div className="flex gap-2">
                <button type="submit" disabled={busy || amount === null} className="min-h-10 rounded-lg bg-[var(--theme-primary)] px-4 text-xs font-bold text-white disabled:opacity-40 cursor-pointer">{save.isPending ? 'Saving…' : 'Save overtime'}</button>
                <button type="button" disabled={busy} onClick={() => { setEditing(null); setAddFormOpen(false); setHours(''); }} className="min-h-10 px-2 text-xs underline cursor-pointer">{editing ? 'Cancel edit' : 'Cancel'}</button>
              </div>
            </form>}
            {!creditReview && (save.isError || review.isError) && <p role="alert" className="text-xs text-red-600">{(save.error || review.error) instanceof Error ? (save.error || review.error as Error)?.message : 'Could not save overtime.'}</p>}
            {message && <p role="status" className="text-xs text-emerald-700">{message}</p>}
            <h3 className="text-xs font-bold">Overtime for this day</h3>
            {entries.isPending && <p role="status" className="text-xs">Loading overtime…</p>}
            {entries.isError && <p role="alert" className="text-xs text-red-600">Overtime could not be loaded.</p>}
            {entries.data && <div className="space-y-2 text-xs">{entries.data.results.length === 0 && <p>No overtime yet.</p>}{entries.data.results.map(entry => <div key={entry.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border p-2 dark:border-zinc-700"><span>{entry.hours} hours · ₹{entry.hourly_rate}/hour · ₹{entry.earned_amount}{entry.is_void ? ' · Removed' : ''}</span>{!entry.is_void && hasAttendance && <span className="flex gap-2"><button type="button" disabled={busy} className="min-h-10 underline cursor-pointer" onClick={() => { setEditing(entry); setAddFormOpen(true); setHours(entry.hours); setRate(entry.hourly_rate); setMessage(''); }}>Edit</button><button type="button" disabled={busy} className="min-h-10 text-red-700 underline cursor-pointer" onClick={() => { setMessage(''); review.mutate({ entry, body: { work_date: entry.work_date, hours: entry.hours, hourly_rate: entry.hourly_rate, expected_version: entry.version, is_void: true } }); }}>Remove</button></span>}</div>)}<div className="flex gap-3"><button type="button" disabled={!entries.data.previous} onClick={() => setPage(previous => previous - 1)} className="min-h-10 disabled:opacity-40">Previous</button><span className="self-center">Page {page}</span><button type="button" disabled={!entries.data.next} onClick={() => setPage(previous => previous + 1)} className="min-h-10 disabled:opacity-40">Next</button></div></div>}
          </>}
        </div>
        <footer className="flex justify-end border-t border-[#e5ddd4]/70 px-4 py-3 dark:border-white/10">
          <button
            type="button"
            disabled={busy}
            onClick={onClose}
            className="min-h-10 rounded-full border border-[#e2d8ce] bg-white/80 px-4 text-xs font-bold text-gray-700 hover:bg-gray-50 disabled:opacity-40 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-200 cursor-pointer"
          >
            Close
          </button>
        </footer>
      </div>
    </div>
    {creditReview && <SalaryCreditReviewDialog preview={creditReview.preview} canChoose={canManageCredit} busy={save.isPending}
      error={save.isError ? (save.error instanceof Error ? save.error.message : 'Could not save overtime.') : null}
      onCancel={() => { setCreditReview(null); save.reset(); }}
      onConfirm={choice => save.mutate({ entryId: creditReview.change.entry.id, body: {
        ...creditReview.change.body, credit_preview_token: creditReview.preview.token,
        ...(choice ? { credit_choice: choice } : {}),
      } })}
    />}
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

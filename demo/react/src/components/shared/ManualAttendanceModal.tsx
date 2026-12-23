import React, { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CheckCircle2, X } from 'lucide-react';
import { garageApi, type LabourAttendanceStatus } from '../../api/garageApi';
import { istDateString, shiftIstDate } from '../../utils/istDate';

interface ManualAttendanceModalProps {
  companyId: string;
  userId: string;
  initialDate?: string;
  onClose: () => void;
  onSaved?: () => void;
}

interface DraftRow {
  status: LabourAttendanceStatus;
  worked_hours: string;
  note: string;
  expected_revision_version: number | null;
}

const STATUS_OPTIONS: Array<{ value: LabourAttendanceStatus; label: string; activeClass: string }> = [
  {
    value: 'PRESENT',
    label: 'Present',
    activeClass: 'bg-emerald-600 text-white border-emerald-600',
  },
  {
    value: 'HALF_DAY',
    label: 'Half Day',
    activeClass: 'bg-amber-500 text-white border-amber-500',
  },
  {
    value: 'ABSENT',
    label: 'Absent',
    activeClass: 'bg-rose-600 text-white border-rose-600',
  },
];

export const ManualAttendanceModal: React.FC<ManualAttendanceModalProps> = ({
  companyId,
  userId,
  initialDate,
  onClose,
  onSaved,
}) => {
  const queryClient = useQueryClient();
  const closeRef = useRef<HTMLButtonElement>(null);
  const [date, setDate] = useState(initialDate || istDateString());
  const [drafts, setDrafts] = useState<Record<string, DraftRow>>({});
  const [savedMessage, setSavedMessage] = useState<string | null>(null);

  const daily = useQuery({
    queryKey: ['labour', userId, companyId, 'daily-attendance', date, 'manual-modal'],
    queryFn: ({ signal }) => garageApi.dailyAttendance(companyId, { date, isActive: true }, signal),
    enabled: Boolean(companyId && date),
    retry: false,
  });

  useEffect(() => {
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    closeRef.current?.focus();
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !save.isPending) onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => {
      window.removeEventListener('keydown', onKeyDown);
      previous?.focus();
    };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const save = useMutation({
    mutationFn: () => {
      const entries = Object.entries(drafts).map(([person_id, row]) => ({
        person_id,
        status: row.status,
        worked_hours: row.worked_hours,
        note: row.note,
        expected_revision_version: row.expected_revision_version,
      }));
      return garageApi.bulkMarkAttendance(companyId, userId, {
        attendance_date: date,
        source: 'MANUAL',
        entries,
      });
    },
    onSuccess: async () => {
      const count = Object.keys(drafts).length;
      setDrafts({});
      setSavedMessage(`Attendance saved for ${count} worker${count === 1 ? '' : 's'}.`);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['labour', userId, companyId] }),
        queryClient.invalidateQueries({ queryKey: ['vehicle-work', userId, companyId] }),
        queryClient.invalidateQueries({ queryKey: ['overtime', userId, companyId] }),
      ]);
      onSaved?.();
    },
  });

  const rows = daily.data?.results ?? [];

  const markAllPresent = () => {
    setSavedMessage(null);
    const next: Record<string, DraftRow> = {};
    for (const row of rows) {
      const p = row.person;
      const att = row.attendance;
      next[p.id] = {
        status: 'PRESENT',
        worked_hours:
          p.wage_type === 'HOURLY'
            ? att?.worked_hours && Number(att.worked_hours) > 0
              ? att.worked_hours
              : '8.00'
            : att?.worked_hours ?? '0.00',
        note: att?.note ?? '',
        expected_revision_version: att?.revision_version ?? null,
      };
    }
    setDrafts(next);
  };

  return (
    <div
      className="fixed inset-0 z-[80] flex items-center justify-center bg-slate-900/40 p-4 backdrop-blur-md"
      onClick={() => {
        if (!save.isPending) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Manual attendance"
        className="flex max-h-[88dvh] w-full max-w-lg flex-col rounded-3xl border-[1.5px] border-white/90 bg-white/90 shadow-[inset_0_1.5px_2px_rgba(255,255,255,0.95),0_24px_60px_rgba(15,23,42,0.22)] backdrop-blur-2xl dark:border-white/15 dark:bg-zinc-900/92"
        onClick={(event) => event.stopPropagation()}
      >
        <header className="flex items-center justify-between gap-3 border-b border-[#e5ddd4]/60 px-4 py-3 dark:border-white/10">
          <div>
            <h2 className="text-sm font-extrabold text-gray-950 dark:text-white">Manual Attendance</h2>
            <p className="text-[10px] text-gray-500 dark:text-gray-400">Tap Present, Half Day or Absent — no Face ID needed</p>
          </div>
          <button
            ref={closeRef}
            type="button"
            aria-label="Close manual attendance"
            disabled={save.isPending}
            onClick={onClose}
            className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full border border-white/85 bg-white/75 text-gray-700 shadow-[inset_0_1px_1px_rgba(255,255,255,0.9),0_2px_8px_rgba(15,23,42,0.08)] backdrop-blur-xl transition active:scale-95 disabled:opacity-40 dark:border-white/15 dark:bg-zinc-800/80 dark:text-gray-200 cursor-pointer"
          >
            <X className="h-4 w-4" />
          </button>
        </header>

        <div className="flex-1 space-y-3 overflow-y-auto p-4 text-gray-950 dark:text-white">
          <div className="flex flex-wrap items-end justify-between gap-2">
            <div className="min-w-0 flex-1 text-xs font-bold">
              <label htmlFor="manual-attendance-date">Date</label>
              <div className="mt-1 flex flex-wrap items-center gap-1.5">
                <button
                  type="button"
                  disabled={save.isPending}
                  aria-label="Previous day"
                  onClick={() => {
                    setDate((prev) => shiftIstDate(prev, -1));
                    setDrafts({});
                    setSavedMessage(null);
                  }}
                  className="h-10 shrink-0 rounded-2xl border border-white/85 bg-white/80 px-2.5 text-xs font-bold shadow-[0_2px_8px_rgba(15,23,42,0.05)] disabled:opacity-40 dark:border-white/15 dark:bg-zinc-950/75 cursor-pointer"
                >
                  ‹ Prev
                </button>
                <input
                  id="manual-attendance-date"
                  type="date"
                  max={istDateString()}
                  value={date}
                  disabled={save.isPending}
                  onChange={(event) => {
                    if (event.target.value) {
                      setDate(event.target.value);
                      setDrafts({});
                      setSavedMessage(null);
                    }
                  }}
                  onClick={(event) => {
                    try {
                      (event.currentTarget as HTMLInputElement & { showPicker?: () => void }).showPicker?.();
                    } catch {}
                  }}
                  className="h-10 min-w-[130px] flex-1 rounded-2xl border border-white/85 bg-white/80 px-3 text-xs font-semibold shadow-[inset_0_1px_1px_rgba(255,255,255,0.9),0_2px_8px_rgba(15,23,42,0.05)] [color-scheme:light] dark:border-white/15 dark:bg-zinc-950/75 dark:text-white dark:[color-scheme:dark]"
                />
                <button
                  type="button"
                  disabled={save.isPending || date >= istDateString()}
                  aria-label="Next day"
                  onClick={() => {
                    const next = shiftIstDate(date, 1);
                    const today = istDateString();
                    setDate(next > today ? today : next);
                    setDrafts({});
                    setSavedMessage(null);
                  }}
                  className="h-10 shrink-0 rounded-2xl border border-white/85 bg-white/80 px-2.5 text-xs font-bold shadow-[0_2px_8px_rgba(15,23,42,0.05)] disabled:opacity-40 dark:border-white/15 dark:bg-zinc-950/75 cursor-pointer"
                >
                  Next ›
                </button>
              </div>
            </div>
            {rows.length > 0 && (
              <button
                type="button"
                disabled={save.isPending}
                onClick={markAllPresent}
                className="min-h-10 shrink-0 rounded-2xl border border-emerald-200 bg-emerald-50/90 px-3 text-[11px] font-bold text-emerald-800 transition active:scale-95 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300 cursor-pointer"
              >
                Mark all Present
              </button>
            )}
          </div>

          {savedMessage && (
            <p role="status" className="flex items-center gap-1.5 rounded-2xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-semibold text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300">
              <CheckCircle2 className="h-4 w-4 shrink-0" />
              <span>{savedMessage}</span>
            </p>
          )}
          {save.isError && (
            <p role="alert" className="rounded-2xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-semibold text-rose-700 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-300">
              {save.error instanceof Error ? save.error.message : 'Attendance could not be saved.'}
            </p>
          )}

          {daily.isPending && <p role="status" className="py-4 text-center text-xs text-gray-500">Loading workers…</p>}
          {daily.isError && (
            <p role="alert" className="py-4 text-center text-xs text-rose-600">
              Could not load workers.{' '}
              <button type="button" className="underline font-bold" onClick={() => void daily.refetch()}>
                Retry
              </button>
            </p>
          )}

          {daily.isSuccess && rows.length === 0 && (
            <p className="py-6 text-center text-xs text-gray-500">No active workers found.</p>
          )}

          {daily.isSuccess && rows.length > 0 && (
            <div className="space-y-2">
              {rows.map(({ person, attendance }) => {
                const draft = drafts[person.id];
                const currentStatus = draft?.status ?? attendance?.status;
                const currentHours =
                  draft?.worked_hours ??
                  attendance?.worked_hours ??
                  (person.wage_type === 'HOURLY' ? '8.00' : '0.00');

                const pickStatus = (nextStatus: LabourAttendanceStatus) => {
                  setSavedMessage(null);
                  let nextHours = currentHours;
                  if (person.wage_type === 'HOURLY') {
                    if (nextStatus === 'ABSENT') nextHours = '0.00';
                    else if (Number(currentHours) <= 0) nextHours = nextStatus === 'HALF_DAY' ? '4.00' : '8.00';
                  }
                  setDrafts((prev) => ({
                    ...prev,
                    [person.id]: {
                      status: nextStatus,
                      worked_hours: nextHours,
                      note: prev[person.id]?.note ?? attendance?.note ?? '',
                      expected_revision_version: attendance?.revision_version ?? null,
                    },
                  }));
                };

                return (
                  <div
                    key={person.id}
                    className="rounded-2xl border border-white/85 bg-white/75 p-3 shadow-[inset_0_1px_1px_rgba(255,255,255,0.9),0_2px_10px_rgba(15,23,42,0.05)] dark:border-white/10 dark:bg-zinc-800/70"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="min-w-0">
                        <p className="truncate text-xs font-extrabold text-gray-950 dark:text-white">{person.name}</p>
                        <p className="truncate text-[10px] text-gray-500 dark:text-gray-400">
                          {person.branch_name}
                          {attendance?.source ? ` · ${attendance.source}` : ''}
                        </p>
                      </div>
                      {attendance?.status && !draft && (
                        <span className="shrink-0 rounded-full bg-gray-100 px-2 py-0.5 text-[9px] font-bold uppercase text-gray-600 dark:bg-zinc-700 dark:text-gray-200">
                          Saved: {attendance.status.replace('_', ' ')}
                        </span>
                      )}
                    </div>
                    <div className="mt-2 grid grid-cols-3 gap-1.5">
                      {STATUS_OPTIONS.map((opt) => {
                        const active = currentStatus === opt.value;
                        return (
                          <button
                            key={opt.value}
                            type="button"
                            disabled={save.isPending}
                            onClick={() => pickStatus(opt.value)}
                            className={`min-h-10 rounded-xl border px-2 text-[11px] font-bold transition active:scale-95 cursor-pointer ${
                              active
                                ? opt.activeClass
                                : 'border-[#e2d8ce] bg-white/90 text-gray-700 hover:bg-gray-50 dark:border-zinc-700 dark:bg-zinc-900 dark:text-gray-200'
                            }`}
                          >
                            {opt.label}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        <footer className="flex items-center gap-2 border-t border-[#e5ddd4]/60 p-3.5 pb-[max(0.875rem,env(safe-area-inset-bottom))] dark:border-white/10">
          <button
            type="button"
            disabled={save.isPending}
            onClick={onClose}
            className="min-h-11 rounded-full border border-[#e2d8ce] bg-white/80 px-4 text-xs font-bold text-gray-700 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-200 cursor-pointer"
          >
            Close
          </button>
          <button
            type="button"
            disabled={save.isPending || Object.keys(drafts).length === 0}
            onClick={() => save.mutate()}
            className="min-h-11 flex-1 rounded-full bg-[#18181b] px-4 text-xs font-extrabold text-white transition hover:bg-black disabled:opacity-40 dark:bg-white dark:text-zinc-950 cursor-pointer"
          >
            {save.isPending
              ? 'Saving…'
              : `Save attendance (${Object.keys(drafts).length})`}
          </button>
        </footer>
      </div>
    </div>
  );
};

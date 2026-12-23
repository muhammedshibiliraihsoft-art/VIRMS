import React, { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { CalendarCheck2, Car, ChevronDown, ChevronUp, Search } from 'lucide-react';
import { garageApi } from '../../api/garageApi';
import { istDateString, shiftIstDate } from '../../utils/istDate';
import { VehicleWorkModal } from './VehicleWorkModal';

interface Props {
  mode: 'attendance' | 'vehicle_work';
  companyId: string;
  userId: string;
  branchId?: string;
  canWrite: boolean;
  onOpenAttendanceDate: (date: string) => void;
}

type PresetKey = 'today' | 'yesterday' | '7d' | '30d' | 'custom';

function formatDayHeading(isoDate: string): string {
  const today = istDateString();
  const yesterday = shiftIstDate(today, -1);
  const parsed = new Date(`${isoDate}T00:00:00+05:30`);
  const pretty = Number.isNaN(parsed.getTime())
    ? isoDate
    : parsed.toLocaleDateString('en-IN', {
        weekday: 'short',
        day: '2-digit',
        month: 'short',
        year: 'numeric',
      });
  if (isoDate === today) return `Today · ${pretty}`;
  if (isoDate === yesterday) return `Yesterday · ${pretty}`;
  return pretty;
}

export const LabourRecentTab: React.FC<Props> = ({
  mode,
  companyId,
  userId,
  branchId,
  canWrite,
  onOpenAttendanceDate,
}) => {
  const today = istDateString();
  const [preset, setPreset] = useState<PresetKey>('7d');
  const [fromDate, setFromDate] = useState(() => shiftIstDate(today, -6));
  const [toDate, setToDate] = useState(today);
  const [search, setSearch] = useState('');
  const [expandedDates, setExpandedDates] = useState<Record<string, boolean>>({});
  const [workTarget, setWorkTarget] = useState<{
    id: string;
    registration: string;
    model: string;
    branch_name: string;
    date: string;
  } | null>(null);

  const applyPreset = (next: PresetKey) => {
    setPreset(next);
    const now = istDateString();
    if (next === 'today') {
      setFromDate(now);
      setToDate(now);
    } else if (next === 'yesterday') {
      const y = shiftIstDate(now, -1);
      setFromDate(y);
      setToDate(y);
    } else if (next === '7d') {
      setFromDate(shiftIstDate(now, -6));
      setToDate(now);
    } else if (next === '30d') {
      setFromDate(shiftIstDate(now, -29));
      setToDate(now);
    }
  };

  const recentQuery = useQuery({
    queryKey: ['labour-recent', userId, companyId, branchId ?? '', fromDate, toDate, search.trim()],
    queryFn: ({ signal }) =>
      garageApi.recentActivity(
        companyId,
        {
          fromDate,
          toDate,
          branchId: branchId || undefined,
          search: search.trim() || undefined,
        },
        signal,
      ),
    enabled: Boolean(userId && companyId && fromDate && toDate),
    retry: false,
  });

  const summary = recentQuery.data?.summary;
  const attendanceDays = recentQuery.data?.attendance_days ?? [];
  const vehicleWorkDays = recentQuery.data?.vehicle_work_days ?? [];

  const toggleDate = (d: string) =>
    setExpandedDates((prev) => ({ ...prev, [d]: !prev[d] }));

  const emptyLabel = useMemo(() => {
    if (mode === 'attendance') {
      return 'No attendance records found for this date range.';
    }
    return 'No vehicle work logs found for this date range.';
  }, [mode]);

  return (
    <section
      aria-label={mode === 'attendance' ? 'Recent Attendance' : 'Recent Vehicle Work'}
      className="space-y-3"
    >
      {/* Filters */}
      <div className="space-y-2 rounded-xl border border-[#e5ddd4] bg-white p-3 dark:border-zinc-800 dark:bg-zinc-900">
        <div className="flex flex-wrap items-center gap-1.5">
          {(
            [
              ['today', 'Today'],
              ['yesterday', 'Yesterday'],
              ['7d', 'Last 7 Days'],
              ['30d', 'Last 30 Days'],
            ] as Array<[PresetKey, string]>
          ).map(([key, label]) => (
            <button
              key={key}
              type="button"
              onClick={() => applyPreset(key)}
              className={`rounded-full px-3 py-1.5 text-[11px] font-bold transition cursor-pointer ${
                preset === key
                  ? 'bg-[#18181b] text-white dark:bg-white dark:text-black'
                  : 'border border-[#e2d8ce] bg-[#faf7f4] text-gray-700 hover:bg-gray-100 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-200'
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            <input
              type="date"
              aria-label="From date"
              max={toDate || today}
              value={fromDate}
              onChange={(e) => {
                if (e.target.value) {
                  setPreset('custom');
                  setFromDate(e.target.value);
                }
              }}
              className="h-9 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-xs [color-scheme:light] dark:border-zinc-700 dark:bg-zinc-950 dark:text-white dark:[color-scheme:dark]"
            />
            <span className="text-[11px] font-semibold text-gray-400">to</span>
            <input
              type="date"
              aria-label="To date"
              min={fromDate}
              max={today}
              value={toDate}
              onChange={(e) => {
                if (e.target.value) {
                  setPreset('custom');
                  setToDate(e.target.value);
                }
              }}
              className="h-9 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-xs [color-scheme:light] dark:border-zinc-700 dark:bg-zinc-950 dark:text-white dark:[color-scheme:dark]"
            />
          </div>

          <div className="relative flex-1 sm:max-w-xs">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-gray-400" />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder={
                mode === 'attendance'
                  ? 'Search worker name…'
                  : 'Search vehicle (e.g. WagonR) or worker…'
              }
              className="h-9 w-full rounded-full border border-[#e2d8ce] bg-white pl-9 pr-3 text-xs text-gray-900 outline-none focus:border-[var(--theme-primary)] dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
            />
          </div>
        </div>
      </div>

      {/* Mode-specific summary strip (strictly separated!) */}
      {summary && mode === 'attendance' && (
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          <div className="rounded-xl border border-[#e5ddd4] bg-white p-2.5 dark:border-zinc-800 dark:bg-zinc-900">
            <div className="text-[10px] font-bold uppercase text-gray-500">Days</div>
            <div className="text-sm font-extrabold text-gray-950 dark:text-white">
              {summary.attendance_days_count}
            </div>
          </div>
          <div className="rounded-xl border border-emerald-200 bg-emerald-50/70 p-2.5 dark:border-emerald-900/50 dark:bg-emerald-950/30">
            <div className="text-[10px] font-bold uppercase text-emerald-700 dark:text-emerald-400">
              Present
            </div>
            <div className="text-sm font-extrabold text-emerald-800 dark:text-emerald-300">
              {summary.present_total}
            </div>
          </div>
          <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-2.5 dark:border-amber-900/50 dark:bg-amber-950/30">
            <div className="text-[10px] font-bold uppercase text-amber-700 dark:text-amber-400">
              Half Day
            </div>
            <div className="text-sm font-extrabold text-amber-800 dark:text-amber-300">
              {summary.half_day_total}
            </div>
          </div>
          <div className="rounded-xl border border-red-200 bg-red-50/70 p-2.5 dark:border-red-900/50 dark:bg-red-950/30">
            <div className="text-[10px] font-bold uppercase text-red-700 dark:text-red-400">
              Absent
            </div>
            <div className="text-sm font-extrabold text-red-800 dark:text-red-300">
              {summary.absent_total}
            </div>
          </div>
        </div>
      )}

      {summary && mode === 'vehicle_work' && (
        <div className="grid grid-cols-2 gap-2 sm:max-w-md">
          <div className="rounded-xl border border-[#e5ddd4] bg-white p-2.5 dark:border-zinc-800 dark:bg-zinc-900">
            <div className="text-[10px] font-bold uppercase text-gray-500">Work Days</div>
            <div className="text-sm font-extrabold text-gray-950 dark:text-white">
              {summary.vehicle_work_days_count}
            </div>
          </div>
          <div className="rounded-xl border border-sky-200 bg-sky-50/70 p-2.5 dark:border-sky-900/50 dark:bg-sky-950/30">
            <div className="text-[10px] font-bold uppercase text-sky-700 dark:text-sky-400">
              Vehicle Entries
            </div>
            <div className="text-sm font-extrabold text-sky-800 dark:text-sky-300">
              {summary.vehicle_work_entries}
            </div>
          </div>
        </div>
      )}

      {recentQuery.isPending && (
        <p role="status" className="py-8 text-center text-xs text-gray-500">
          Loading recent {mode === 'attendance' ? 'attendance' : 'vehicle work'}…
        </p>
      )}
      {recentQuery.isError && (
        <div role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-xs text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
          Could not load recent history.{' '}
          <button type="button" onClick={() => void recentQuery.refetch()} className="font-bold underline cursor-pointer">
            Try again
          </button>
        </div>
      )}

      {/* Attendance Only View */}
      {recentQuery.isSuccess && mode === 'attendance' && (
        attendanceDays.length === 0 ? (
          <div className="rounded-xl border border-dashed border-[#e2d8ce] bg-white p-8 text-center text-xs text-gray-500 dark:border-zinc-700 dark:bg-zinc-900">
            <CalendarCheck2 className="mx-auto mb-2 h-6 w-6 opacity-40" />
            <p className="font-semibold">{emptyLabel}</p>
          </div>
        ) : (
          <div className="space-y-2.5">
            {attendanceDays.map((day) => {
              const expanded = Boolean(expandedDates[day.date]);
              return (
                <article
                  key={day.date}
                  className="rounded-xl border border-[#e5ddd4] bg-white p-3.5 dark:border-zinc-800 dark:bg-zinc-900"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <button
                      type="button"
                      onClick={() => toggleDate(day.date)}
                      className="flex items-center gap-2 text-left cursor-pointer"
                    >
                      <span className="text-xs font-extrabold text-gray-950 dark:text-white">
                        {formatDayHeading(day.date)}
                      </span>
                      {expanded ? (
                        <ChevronUp className="h-3.5 w-3.5 text-gray-400" />
                      ) : (
                        <ChevronDown className="h-3.5 w-3.5 text-gray-400" />
                      )}
                    </button>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[10px] font-bold text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300">
                        {day.present_count} Present
                      </span>
                      <span className="rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 text-[10px] font-bold text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-300">
                        {day.half_day_count} Half Day
                      </span>
                      <span className="rounded-full border border-red-200 bg-red-50 px-2 py-0.5 text-[10px] font-bold text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
                        {day.absent_count} Absent
                      </span>
                      <button
                        type="button"
                        onClick={() => onOpenAttendanceDate(day.date)}
                        className="rounded-full border border-[#e2d8ce] px-2.5 py-0.5 text-[10px] font-bold text-[var(--theme-primary)] hover:bg-gray-50 dark:border-zinc-700 dark:hover:bg-zinc-800 cursor-pointer"
                      >
                        Open / Edit
                      </button>
                    </div>
                  </div>

                  {expanded && (
                    <div className="mt-3 grid grid-cols-1 gap-2 border-t border-[#f0e7df] pt-2.5 text-[11px] dark:border-zinc-800 sm:grid-cols-3">
                      <div>
                        <div className="mb-1 font-bold text-emerald-700 dark:text-emerald-400">
                          Present ({day.present_count})
                        </div>
                        <div className="flex flex-wrap gap-1">
                          {day.present_workers.length === 0 ? (
                            <span className="text-gray-400">—</span>
                          ) : (
                            day.present_workers.map((w) => (
                              <span
                                key={w.id}
                                className="rounded-md bg-emerald-50 px-1.5 py-0.5 font-medium text-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-300"
                              >
                                {w.name}
                              </span>
                            ))
                          )}
                        </div>
                      </div>
                      <div>
                        <div className="mb-1 font-bold text-amber-700 dark:text-amber-400">
                          Half Day ({day.half_day_count})
                        </div>
                        <div className="flex flex-wrap gap-1">
                          {day.half_day_workers.length === 0 ? (
                            <span className="text-gray-400">—</span>
                          ) : (
                            day.half_day_workers.map((w) => (
                              <span
                                key={w.id}
                                className="rounded-md bg-amber-50 px-1.5 py-0.5 font-medium text-amber-800 dark:bg-amber-950/50 dark:text-amber-300"
                              >
                                {w.name}
                              </span>
                            ))
                          )}
                        </div>
                      </div>
                      <div>
                        <div className="mb-1 font-bold text-red-700 dark:text-red-400">
                          Absent ({day.absent_count})
                        </div>
                        <div className="flex flex-wrap gap-1">
                          {day.absent_workers.length === 0 ? (
                            <span className="text-gray-400">—</span>
                          ) : (
                            day.absent_workers.map((w) => (
                              <span
                                key={w.id}
                                className="rounded-md bg-red-50 px-1.5 py-0.5 font-medium text-red-800 dark:bg-red-950/50 dark:text-red-300"
                              >
                                {w.name}
                              </span>
                            ))
                          )}
                        </div>
                      </div>
                    </div>
                  )}
                </article>
              );
            })}
          </div>
        )
      )}

      {/* Vehicle Work Only View */}
      {recentQuery.isSuccess && mode === 'vehicle_work' && (
        vehicleWorkDays.length === 0 ? (
          <div className="rounded-xl border border-dashed border-[#e2d8ce] bg-white p-8 text-center text-xs text-gray-500 dark:border-zinc-700 dark:bg-zinc-900">
            <Car className="mx-auto mb-2 h-6 w-6 opacity-40" />
            <p className="font-semibold">{emptyLabel}</p>
          </div>
        ) : (
          <div className="space-y-2.5">
            {vehicleWorkDays.map((day) => (
              <article
                key={day.date}
                className="rounded-xl border border-[#e5ddd4] bg-white p-3.5 dark:border-zinc-800 dark:bg-zinc-900"
              >
                <div className="mb-2 flex items-center justify-between">
                  <h3 className="text-xs font-extrabold text-gray-950 dark:text-white">
                    {formatDayHeading(day.date)}
                  </h3>
                  <span className="text-[11px] font-semibold text-gray-500">
                    {day.vehicles.length} vehicle{day.vehicles.length !== 1 ? 's' : ''}
                  </span>
                </div>
                <div className="divide-y divide-[#f2ebe5] dark:divide-zinc-800">
                  {day.vehicles.map((v) => (
                    <button
                      key={`${day.date}-${v.vehicle_id}`}
                      type="button"
                      onClick={() =>
                        setWorkTarget({
                          id: v.vehicle_id,
                          registration: v.registration,
                          model: v.model,
                          branch_name: v.branch_name,
                          date: day.date,
                        })
                      }
                      className="flex w-full flex-col gap-1.5 py-2.5 text-left transition hover:bg-gray-50/70 dark:hover:bg-zinc-800/40 sm:flex-row sm:items-center sm:justify-between cursor-pointer"
                    >
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="text-xs font-extrabold text-gray-950 dark:text-white">
                            {v.registration}
                          </span>
                          <span className="text-xs text-gray-500">· {v.model}</span>
                          {v.branch_name && (
                            <span className="rounded-full border border-[#e5ddd4] px-2 py-0 text-[10px] font-semibold text-gray-500 dark:border-zinc-700 dark:text-gray-400">
                              {v.branch_name}
                            </span>
                          )}
                        </div>
                      </div>
                      <div className="flex flex-wrap items-center gap-1">
                        {v.workers.map((w) => (
                          <span
                            key={w.id}
                            className="rounded-full border border-sky-200 bg-sky-50 px-2 py-0.5 text-[10px] font-bold text-sky-800 dark:border-sky-900 dark:bg-sky-950/50 dark:text-sky-300"
                          >
                            {w.name}
                          </span>
                        ))}
                        <span className="ml-1 text-[10px] font-bold text-[var(--theme-primary)]">
                          Open →
                        </span>
                      </div>
                    </button>
                  ))}
                </div>
              </article>
            ))}
          </div>
        )
      )}

      {workTarget && (
        <VehicleWorkModal
          companyId={companyId}
          userId={userId}
          canWrite={canWrite}
          initialVehicle={{
            id: workTarget.id,
            registration: workTarget.registration,
            model: workTarget.model,
            branch_name: workTarget.branch_name,
          }}
          initialDate={workTarget.date}
          initialMode="view"
          onClose={() => setWorkTarget(null)}
        />
      )}
    </section>
  );
};

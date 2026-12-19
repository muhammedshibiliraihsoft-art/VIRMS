import React, { useEffect, useRef, useState } from 'react';
import type { LabourAbsencePreview, SalaryCreditChoice } from '../../api/garageApi';
import { parseStrictPaise } from '../../utils/money';

interface Props {
  preview: LabourAbsencePreview;
  busy: boolean;
  error: string | null;
  onCancel: () => void;
  onConfirm: (choices: Record<string, SalaryCreditChoice>) => void;
}

export function AbsenceReviewDialog({ preview, busy, error, onCancel, onConfirm }: Props) {
  const dialogRef = useRef<HTMLDivElement>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);
  const [choices, setChoices] = useState<Record<string, SalaryCreditChoice>>({});
  const affected = preview.results.filter(row => row.requires_review || row.vehicles.length > 0 || row.overtime.length > 0);
  const needsChoices = affected.filter(row => (parseStrictPaise(row.salary.additional_credit) ?? 0n) > 0n);

  useEffect(() => {
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    cancelRef.current?.focus();
    return () => previous?.focus();
  }, []);

  return (
    <div className="fixed inset-0 z-[70] flex items-center justify-center bg-black/45 p-3 backdrop-blur-[1px]">
      <div ref={dialogRef} role="dialog" aria-modal="true" aria-labelledby="absence-review-title" aria-describedby="absence-review-description" className="flex max-h-[90dvh] w-full max-w-lg flex-col rounded-2xl border border-[#e5ddd4] bg-white shadow-2xl dark:border-zinc-700 dark:bg-zinc-900" onKeyDown={event => {
        if (event.key === 'Escape' && !busy) { event.preventDefault(); onCancel(); }
        if (event.key !== 'Tab') return;
        const focusable = Array.from(dialogRef.current?.querySelectorAll<HTMLElement>('button:not([disabled]), [href], [tabindex]:not([tabindex="-1"])') ?? []);
        if (!focusable.length) return;
        if (event.shiftKey && document.activeElement === focusable[0]) { event.preventDefault(); focusable[focusable.length - 1].focus(); }
        else if (!event.shiftKey && document.activeElement === focusable[focusable.length - 1]) { event.preventDefault(); focusable[0].focus(); }
      }}>
        <header className="border-b border-[#e5ddd4] px-4 py-3 dark:border-zinc-700">
          <h2 id="absence-review-title" className="text-sm font-extrabold">Review attendance changes</h2>
        </header>
        <div className="space-y-3 overflow-y-auto px-4 py-3 text-xs text-gray-900 dark:text-gray-100">
          <p id="absence-review-description">Review salary changes and any work that will be removed before attendance is saved. History will be kept.</p>
          {affected.map(row => (
            <section key={row.person_id} className="rounded-lg border border-[#e5ddd4] p-3 dark:border-zinc-700">
              <h3 className="font-bold">{row.name}</h3>
              {row.vehicles.length > 0 && <div className="mt-2"><span className="font-semibold">Vehicle work</span><ul className="mt-1 space-y-1">{row.vehicles.map(vehicle => <li key={vehicle.vehicle_id}>{vehicle.registration} · {vehicle.branch}</li>)}</ul></div>}
              {row.overtime.length > 0 && <div className="mt-2"><span className="font-semibold">Overtime</span><ul className="mt-1 space-y-1">{row.overtime.map(entry => <li key={entry.id}>{entry.hours} hours · ₹{entry.earned_amount}</li>)}</ul></div>}
              {(parseStrictPaise(row.salary.paid_total) ?? 0n) > 0n && <div className="mt-2 space-y-1">
                <p>Paid so far: ₹{row.salary.paid_total}</p>
                <p>Balance after change: ₹{row.salary.after_balance}</p>
              </div>}
              {(parseStrictPaise(row.salary.additional_credit) ?? 0n) > 0n && <fieldset className="mt-2 space-y-1">
                <legend className="font-bold">Extra payment: ₹{row.salary.additional_credit}</legend>
                <label className="flex min-h-10 items-center gap-2"><input type="radio" name={`absence-credit-${row.person_id}`} checked={choices[row.person_id] === 'NEXT_SALARY'} onChange={() => setChoices(previous => ({ ...previous, [row.person_id]: 'NEXT_SALARY' }))} /> Credit the next salary</label>
                <label className="flex min-h-10 items-center gap-2"><input type="radio" name={`absence-credit-${row.person_id}`} checked={choices[row.person_id] === 'OPEN'} onChange={() => setChoices(previous => ({ ...previous, [row.person_id]: 'OPEN' }))} /> Keep as open credit</label>
              </fieldset>}
            </section>
          ))}
          {error && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 p-2 text-red-700 dark:border-red-900 dark:bg-red-950/30 dark:text-red-300">{error}</p>}
        </div>
        <footer className="flex flex-wrap justify-end gap-2 border-t border-[#e5ddd4] px-4 py-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] dark:border-zinc-700">
          <button ref={cancelRef} type="button" disabled={busy} onClick={onCancel} className="min-h-10 rounded-lg border border-gray-300 px-3 text-xs font-bold disabled:opacity-40 dark:border-zinc-700">Cancel</button>
          <button type="button" disabled={busy || needsChoices.some(row => !choices[row.person_id])} onClick={() => onConfirm(choices)} className="min-h-10 rounded-lg bg-[var(--theme-primary)] px-3 text-xs font-bold text-white disabled:opacity-40">{busy ? 'Saving…' : 'Confirm and save'}</button>
        </footer>
      </div>
    </div>
  );
}

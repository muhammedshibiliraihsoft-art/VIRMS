import React, { useEffect, useRef, useState } from 'react';
import type { OvertimeCreditPreview, SalaryCreditChoice } from '../../api/garageApi';
import { parseStrictPaise } from '../../utils/money';

interface Props {
  preview: OvertimeCreditPreview;
  canChoose: boolean;
  busy: boolean;
  error: string | null;
  onCancel: () => void;
  onConfirm: (choice?: SalaryCreditChoice) => void;
}

export function SalaryCreditReviewDialog({ preview, canChoose, busy, error, onCancel, onConfirm }: Props) {
  const [choice, setChoice] = useState<SalaryCreditChoice | ''>('');
  const dialogRef = useRef<HTMLDivElement>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);
  const needsChoice = (parseStrictPaise(preview.additional_credit) ?? 0n) > 0n;

  useEffect(() => {
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    cancelRef.current?.focus();
    return () => previous?.focus();
  }, []);

  return (
    <div className="fixed inset-0 z-[80] flex items-center justify-center bg-black/50 p-3">
      <div ref={dialogRef} role="dialog" aria-modal="true" aria-labelledby="salary-review-title" className="flex max-h-[90dvh] w-full max-w-md flex-col rounded-2xl border border-[#e5ddd4] bg-white shadow-2xl dark:border-zinc-700 dark:bg-zinc-900" onKeyDown={event => {
        if (event.key === 'Escape' && !busy) { event.preventDefault(); event.stopPropagation(); onCancel(); }
        if (event.key !== 'Tab') return;
        const focusable = Array.from(dialogRef.current?.querySelectorAll<HTMLElement>('button:not([disabled]), input:not([disabled]), [tabindex]:not([tabindex="-1"])') ?? []);
        if (!focusable.length) return;
        if (event.shiftKey && document.activeElement === focusable[0]) { event.preventDefault(); focusable[focusable.length - 1].focus(); }
        else if (!event.shiftKey && document.activeElement === focusable[focusable.length - 1]) { event.preventDefault(); focusable[0].focus(); }
      }}>
        <header className="border-b border-[#e5ddd4] px-4 py-3 dark:border-zinc-700">
          <h2 id="salary-review-title" className="text-sm font-extrabold">Review salary before saving</h2>
        </header>
        <div className="space-y-3 overflow-y-auto p-4 text-xs text-gray-900 dark:text-gray-100">
          <p>This change affects a worker's salary. Review the amounts before saving.</p>
          <dl className="space-y-1 rounded-lg bg-gray-50 p-3 dark:bg-zinc-800">
            <div className="flex justify-between gap-3"><dt>Paid so far</dt><dd>₹{preview.paid_total}</dd></div>
            <div className="flex justify-between gap-3"><dt>Current balance</dt><dd>₹{preview.before_balance}</dd></div>
            <div className="flex justify-between gap-3"><dt>Balance after change</dt><dd>₹{preview.after_balance}</dd></div>
            {needsChoice && <div className="flex justify-between gap-3 font-bold"><dt>Extra payment</dt><dd>₹{preview.additional_credit}</dd></div>}
          </dl>
          {needsChoice && canChoose && <fieldset className="space-y-2"><legend className="font-bold">What should happen to the extra payment?</legend>
            <label className="flex min-h-10 items-center gap-2"><input type="radio" name="salary-credit-choice" checked={choice === 'NEXT_SALARY'} onChange={() => setChoice('NEXT_SALARY')} /> Credit the next salary</label>
            <label className="flex min-h-10 items-center gap-2"><input type="radio" name="salary-credit-choice" checked={choice === 'OPEN'} onChange={() => setChoice('OPEN')} /> Keep as open credit</label>
          </fieldset>}
          {needsChoice && !canChoose && <p role="status" className="text-amber-700 dark:text-amber-300">Ask an accountant to choose what happens to the extra payment.</p>}
          {error && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 p-2 text-red-700 dark:border-red-900 dark:bg-red-950/30 dark:text-red-300">{error}</p>}
        </div>
        <footer className="flex justify-end gap-2 border-t border-[#e5ddd4] px-4 py-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] dark:border-zinc-700">
          <button ref={cancelRef} type="button" disabled={busy} onClick={onCancel} className="min-h-10 rounded-lg border border-gray-300 px-3 text-xs font-bold dark:border-zinc-700">Cancel</button>
          <button type="button" disabled={busy || (needsChoice && (!canChoose || !choice))} onClick={() => onConfirm(choice || undefined)} className="min-h-10 rounded-lg bg-[var(--theme-primary)] px-3 text-xs font-bold text-white disabled:opacity-40">{busy ? 'Saving…' : 'Confirm and save'}</button>
        </footer>
      </div>
    </div>
  );
}

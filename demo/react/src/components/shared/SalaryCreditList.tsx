import React, { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { garageApi, SalaryCreditApplicationPreview } from '../../api/garageApi';

interface Props {
  companyId: string;
  userId: string;
  personId: string;
  canApply: boolean;
}

export function SalaryCreditList({ companyId, userId, personId, canApply }: Props) {
  const client = useQueryClient();
  const [page, setPage] = useState(1);
  const [preview, setPreview] = useState<SalaryCreditApplicationPreview | null>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);
  const dialogRef = useRef<HTMLDivElement>(null);
  const credits = useQuery({
    queryKey: ['labour', userId, companyId, 'open-credits', personId, page],
    queryFn: ({ signal }) => garageApi.openSalaryCredits(companyId, personId, page, signal),
    retry: false,
  });
  const review = useMutation({
    mutationFn: (creditId: string) => garageApi.previewSalaryCreditApplication(companyId, personId, creditId),
    onSuccess: setPreview,
  });
  const apply = useMutation({
    mutationFn: (current: SalaryCreditApplicationPreview) => garageApi.applySalaryCredit(companyId, userId, personId, current.credit_id, current.token),
    onSuccess: async () => {
      setPreview(null);
      setPage(1);
      await Promise.all([
        client.invalidateQueries({ queryKey: ['labour', userId, companyId] }),
        client.invalidateQueries({ queryKey: ['garage', userId, companyId] }),
      ]);
    },
  });
  useEffect(() => {
    if (!preview) return;
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    cancelRef.current?.focus();
    return () => previous?.focus();
  }, [preview]);

  return (
    <section aria-label="Open salary credits" className="space-y-2 rounded-xl border border-[#e5ddd4] p-3 text-xs dark:border-zinc-700">
      <h3 className="font-bold">Open credits</h3>
      <p className="text-gray-500">These credits are kept separate until an accountant applies them.</p>
      {credits.isPending && <p role="status">Loading credits…</p>}
      {credits.isError && <p role="alert" className="text-red-600">Credits could not be loaded. <button type="button" className="underline" onClick={() => void credits.refetch()}>Try again</button></p>}
      {credits.data?.results.map(credit => <div key={credit.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-gray-200 p-2 dark:border-zinc-700">
        <span><strong>₹{credit.amount}</strong> · {credit.source === 'OVERTIME' ? 'Overtime' : 'Attendance'} · {new Date(credit.created_at).toLocaleDateString('en-IN')}</span>
        {canApply && <button type="button" disabled={review.isPending || apply.isPending} onClick={() => review.mutate(credit.id)} className="min-h-10 rounded-lg border px-3 font-bold disabled:opacity-40">Apply to salary</button>}
      </div>)}
      {credits.data?.results.length === 0 && <p>No open credits.</p>}
      {review.isError && <p role="alert" className="text-red-600">{review.error instanceof Error ? review.error.message : 'Could not review credit.'}</p>}
      {credits.data && <div className="flex gap-3"><button type="button" disabled={!credits.data.previous} onClick={() => setPage(previous => previous - 1)} className="min-h-10 disabled:opacity-40">Previous</button><span className="self-center">Page {page}</span><button type="button" disabled={!credits.data.next} onClick={() => setPage(previous => previous + 1)} className="min-h-10 disabled:opacity-40">Next</button></div>}
      {preview && <div className="fixed inset-0 z-[70] flex items-center justify-center bg-black/45 p-3">
        <div ref={dialogRef} role="dialog" aria-modal="true" aria-labelledby="apply-credit-title" className="w-full max-w-md rounded-2xl border border-[#e5ddd4] bg-white p-4 shadow-2xl dark:border-zinc-700 dark:bg-zinc-900" onKeyDown={event => {
          if (event.key === 'Escape' && !apply.isPending) { event.preventDefault(); event.stopPropagation(); setPreview(null); }
          if (event.key !== 'Tab') return;
          const focusable = Array.from(dialogRef.current?.querySelectorAll<HTMLElement>('button:not([disabled]), [href], [tabindex]:not([tabindex="-1"])') ?? []);
          if (!focusable.length) return;
          if (event.shiftKey && document.activeElement === focusable[0]) { event.preventDefault(); focusable[focusable.length - 1].focus(); }
          else if (!event.shiftKey && document.activeElement === focusable[focusable.length - 1]) { event.preventDefault(); focusable[0].focus(); }
        }}>
          <h2 id="apply-credit-title" className="text-sm font-extrabold">Apply open credit</h2>
          <p className="mt-2 text-xs">Apply ₹{preview.amount} to this worker's salary. This does not create a payment.</p>
          <dl className="mt-3 space-y-1 rounded-lg bg-gray-50 p-3 text-xs dark:bg-zinc-800">
            <div className="flex justify-between gap-3"><dt>Current balance</dt><dd>₹{preview.before_balance}</dd></div>
            <div className="flex justify-between gap-3"><dt>Balance after applying</dt><dd>₹{preview.after_balance}</dd></div>
          </dl>
          {apply.isError && <p role="alert" className="mt-2 text-xs text-red-600">{apply.error instanceof Error ? apply.error.message : 'Could not apply credit.'}</p>}
          <div className="mt-4 flex justify-end gap-2">
            <button ref={cancelRef} type="button" disabled={apply.isPending} onClick={() => { setPreview(null); apply.reset(); }} className="min-h-10 rounded-lg border px-3 text-xs font-bold">Cancel</button>
            <button type="button" disabled={apply.isPending} onClick={() => apply.mutate(preview)} className="min-h-10 rounded-lg bg-[var(--theme-primary)] px-3 text-xs font-bold text-white disabled:opacity-40">{apply.isPending ? 'Applying…' : 'Confirm'}</button>
          </div>
        </div>
      </div>}
    </section>
  );
}

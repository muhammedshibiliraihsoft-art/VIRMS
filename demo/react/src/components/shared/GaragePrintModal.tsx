import React, { useMemo, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { garageApi, type GaragePrintData } from '../../api/garageApi';
import { buildGarageDocument, PRINT_COPIES, PRINT_DOCUMENTS, PRINT_LAYOUTS, printHtml, selectReceipt, type GaragePrintCopy, type GaragePrintDocument, type GaragePrintLayout } from '../../utils/garagePrint';

interface Props {
  companyId?: string;
  userId?: string;
  jobId?: string;
  /** When provided the document is built from this payload instead of the Company API (prototype dataset). */
  data?: GaragePrintData;
  document: GaragePrintDocument;
  receiptId?: string | null;
  allowCopySelector?: boolean;
  defaultCopy?: GaragePrintCopy;
  canCompleteOnPrint?: boolean;
  onClose: () => void;
}

/**
 * Preview and print one Garage document. Printing itself never records money:
 * if the user explicitly confirms "Yes, work complete" when printing an OPEN
 * Job, the existing Garage Job status API marks the Job COMPLETED.
 */
export const GaragePrintModal: React.FC<Props> = ({ companyId = '', userId = '', jobId, data, document, receiptId = null, allowCopySelector = false, defaultCopy = 'customer', canCompleteOnPrint = true, onClose }) => {
  const [layout, setLayout] = useState<GaragePrintLayout>('A5');
  const [copy, setCopy] = useState<GaragePrintCopy>(defaultCopy);
  const [completePromptOpen, setCompletePromptOpen] = useState(false);
  const [completing, setCompleting] = useState(false);
  const [completeError, setCompleteError] = useState<string | null>(null);
  const previewFrameRef = useRef<HTMLIFrameElement | null>(null);
  const queryClient = useQueryClient();
  const print = useQuery({ queryKey: ['garage', userId, companyId, 'print', jobId], queryFn: ({ signal }) => garageApi.printJob(companyId, jobId!, signal), enabled: data === undefined && !!companyId && !!jobId, retry: false });
  const payload = data ?? print.data;
  const title = allowCopySelector
    ? (PRINT_COPIES.find(row => row.id === copy)?.label ?? 'Print')
    : (PRINT_DOCUMENTS.find(row => row.id === document)?.label ?? 'Print');
  const html = useMemo(() => payload ? buildGarageDocument(payload, document, { layout, receiptId, ...(allowCopySelector ? { copy } : {}) }) : '', [payload, document, layout, receiptId, allowCopySelector, copy]);
  const receiptMissing = !allowCopySelector && document === 'receipt' && !!payload && selectReceipt(payload, receiptId) === null;
  const outstandingNum = Number(payload?.outstanding ?? '0');
  const isUnpaid = payload?.outstanding !== null && payload?.outstanding !== undefined && Number.isFinite(outstandingNum) && outstandingNum > 0;
  const shouldAskComplete = canCompleteOnPrint && Boolean(companyId && userId && jobId) && payload?.status === 'OPEN';

  const triggerBrowserPrint = (overrideHtml?: string) => {
    if (!overrideHtml) {
      const previewWin = previewFrameRef.current?.contentWindow;
      if (previewWin && typeof previewWin.print === 'function') {
        previewWin.focus();
        previewWin.print();
        return;
      }
    }
    printHtml(overrideHtml ?? html);
  };

  const handleConfirmCompleteAndPrint = async () => {
    if (!payload || !companyId || !userId || !jobId || completing) return;
    setCompleting(true);
    setCompleteError(null);
    try {
      await garageApi.setStatus(companyId, userId, jobId, 'COMPLETED', payload.status_version);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['garage', userId, companyId] }),
        queryClient.invalidateQueries({ queryKey: ['phase5', userId, companyId] }),
      ]);
      setCompletePromptOpen(false);
      const updatedPayload: GaragePrintData = { ...payload, status: 'COMPLETED', status_version: payload.status_version + 1 };
      const updatedHtml = buildGarageDocument(updatedPayload, document, { layout, receiptId, ...(allowCopySelector ? { copy } : {}) });
      triggerBrowserPrint(updatedHtml);
    } catch (err) {
      setCompleteError(err instanceof Error ? err.message : 'Could not mark job complete.');
    } finally {
      setCompleting(false);
    }
  };

  return <div className="fixed inset-0 z-[60] flex items-start justify-center overflow-y-auto bg-black/50 p-3 pt-6 backdrop-blur-[1px] sm:items-center sm:p-6" role="presentation" onMouseDown={event => { if (event.target === event.currentTarget && !completing) onClose(); }}>
    <section role="dialog" aria-modal="true" aria-label={title} className="w-full max-w-5xl space-y-3 rounded-2xl border border-gray-200 bg-white p-5 shadow-2xl dark:border-zinc-800 dark:bg-zinc-900">
      <div className="flex items-start justify-between gap-3">
        <div><h2 className="text-sm font-bold">{title}</h2><p className="text-xs text-gray-500">Choose a paper size, check the preview, then print. Printing does not change any amount.</p></div>
        <button type="button" onClick={onClose} className="text-xs">Close</button>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex flex-wrap gap-2" role="group" aria-label="Paper size">
          {PRINT_LAYOUTS.map(option => <button key={option.id} type="button" aria-pressed={layout === option.id} title={option.description} onClick={() => setLayout(option.id)} className="rounded border border-gray-300 px-3 py-2 aria-pressed:border-[var(--theme-primary)] aria-pressed:font-bold">{option.label}</button>)}
        </div>
        {allowCopySelector && (
          <label className="flex items-center gap-2 font-semibold text-gray-700 dark:text-gray-200">
            <span>Copy</span>
            <select
              aria-label="Print copy"
              value={copy}
              onChange={event => setCopy(event.target.value as GaragePrintCopy)}
              className="rounded border border-gray-300 bg-white px-2.5 py-2 text-xs font-semibold text-gray-900 dark:border-zinc-700 dark:bg-zinc-800 dark:text-white"
            >
              {PRINT_COPIES.map(option => <option key={option.id} value={option.id}>{option.label}</option>)}
            </select>
          </label>
        )}
      </div>
      {data === undefined && print.isPending && <p role="status" className="text-xs">Loading the document…</p>}
      {data === undefined && print.isError && <p role="alert" className="text-xs text-red-600">{print.error instanceof Error ? print.error.message : 'The document could not be loaded.'}</p>}
      {receiptMissing && <p role="alert" className="text-xs text-amber-700 dark:text-amber-500">No recorded receipt can be printed for this job. Record the receipt first.</p>}
      {html && <iframe ref={previewFrameRef} title="Print preview" srcDoc={html} className="h-[500px] w-full rounded border border-gray-200 bg-white dark:border-zinc-800" />}
      <div className="flex flex-wrap gap-2 text-xs">
        <button
          type="button"
          disabled={!html || receiptMissing || completing}
          onClick={() => {
            if (shouldAskComplete) {
              setCompleteError(null);
              setCompletePromptOpen(true);
              return;
            }
            triggerBrowserPrint();
          }}
          className="rounded bg-[var(--theme-primary)] px-3 py-2 text-xs text-white disabled:opacity-40"
        >
          Print
        </button>
        <button type="button" disabled={completing} onClick={onClose} className="rounded border border-gray-300 px-3 py-2 text-xs">Cancel</button>
      </div>
    </section>
    {completePromptOpen && (
      <div className="fixed inset-0 z-[80] flex items-center justify-center bg-black/60 p-3" role="presentation" onMouseDown={event => { if (event.target === event.currentTarget && !completing) setCompletePromptOpen(false); }}>
        <section role="dialog" aria-modal="true" aria-label="Is this work complete?" className="w-full max-w-md space-y-3 rounded-2xl border border-gray-200 bg-white p-5 shadow-2xl dark:border-zinc-800 dark:bg-zinc-900">
          <h3 className="text-sm font-bold text-gray-950 dark:text-white">Is this work complete? (ഈ ജോലി പൂർത്തിയായോ?)</h3>
          <p className="text-xs text-gray-600 dark:text-gray-300">
            Yes തിരഞ്ഞെടുത്താൽ ഈ Job സ്റ്റാറ്റസ് <strong>COMPLETED</strong> ആയി update ചെയ്ത ശേഷം print ചെയ്യും.
          </p>
          {isUnpaid && (
            <div role="alert" className="rounded-lg border border-red-300 bg-red-50 px-3 py-2 text-xs font-semibold text-red-800 dark:border-red-900/70 dark:bg-red-950/40 dark:text-red-200">
              Warning: Unpaid bill — ₹{payload?.outstanding} due. Marking work complete does not record payment.
            </div>
          )}
          {completeError && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">{completeError}</p>}
          <div className="flex flex-wrap gap-2 pt-1 text-xs">
            <button
              type="button"
              disabled={completing}
              onClick={() => void handleConfirmCompleteAndPrint()}
              className="flex-1 rounded-lg bg-[var(--theme-primary)] px-3 py-2 font-bold text-white disabled:opacity-50 cursor-pointer"
            >
              {completing ? 'Updating…' : 'Yes, Complete & Print'}
            </button>
            <button
              type="button"
              disabled={completing}
              onClick={() => { setCompletePromptOpen(false); triggerBrowserPrint(); }}
              className="flex-1 rounded-lg border border-gray-300 px-3 py-2 font-bold text-gray-800 dark:border-zinc-700 dark:text-gray-200 cursor-pointer"
            >
              No, Just Print
            </button>
          </div>
          <button type="button" disabled={completing} onClick={() => setCompletePromptOpen(false)} className="w-full rounded-lg px-3 py-1.5 text-xs text-gray-500 hover:text-gray-800 cursor-pointer">
            Cancel
          </button>
        </section>
      </div>
    )}
  </div>;
};

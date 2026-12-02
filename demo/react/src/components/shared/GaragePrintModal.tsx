import React, { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { garageApi, type GaragePrintData } from '../../api/garageApi';
import { buildGarageDocument, PRINT_DOCUMENTS, PRINT_LAYOUTS, printHtml, selectReceipt, type GaragePrintDocument, type GaragePrintLayout } from '../../utils/garagePrint';

interface Props {
  companyId?: string;
  userId?: string;
  jobId?: string;
  /** When provided the document is built from this payload instead of the Company API (prototype dataset). */
  data?: GaragePrintData;
  document: GaragePrintDocument;
  receiptId?: string | null;
  onClose: () => void;
}

/**
 * Preview and print one Garage document. Printing never records money: the
 * receipt must already exist through the normal Record receipt flow.
 */
export const GaragePrintModal: React.FC<Props> = ({ companyId = '', userId = '', jobId, data, document, receiptId = null, onClose }) => {
  const [layout, setLayout] = useState<GaragePrintLayout>('A5');
  const print = useQuery({ queryKey: ['garage', userId, companyId, 'print', jobId], queryFn: ({ signal }) => garageApi.printJob(companyId, jobId!, signal), enabled: data === undefined && !!companyId && !!jobId, retry: false });
  const payload = data ?? print.data;
  const title = PRINT_DOCUMENTS.find(row => row.id === document)?.label ?? 'Print';
  const html = useMemo(() => payload ? buildGarageDocument(payload, document, { layout, receiptId }) : '', [payload, document, layout, receiptId]);
  const receiptMissing = document === 'receipt' && !!payload && selectReceipt(payload, receiptId) === null;
  return <div className="fixed inset-0 z-[60] flex items-start justify-center overflow-y-auto bg-black/50 p-3 pt-6 backdrop-blur-[1px] sm:items-center sm:p-6" role="presentation" onMouseDown={event => { if (event.target === event.currentTarget) onClose(); }}>
    <section role="dialog" aria-modal="true" aria-label={title} className="w-full max-w-3xl space-y-3 rounded-2xl border border-gray-200 bg-white p-5 shadow-2xl dark:border-zinc-800 dark:bg-zinc-900">
      <div className="flex items-start justify-between gap-3">
        <div><h2 className="text-sm font-bold">{title}</h2><p className="text-xs text-gray-500">Choose a paper size, check the preview, then print. Printing does not change any amount.</p></div>
        <button type="button" onClick={onClose} className="text-xs">Close</button>
      </div>
      <div className="flex flex-wrap gap-2 text-xs" role="group" aria-label="Paper size">
        {PRINT_LAYOUTS.map(option => <button key={option.id} type="button" aria-pressed={layout === option.id} title={option.description} onClick={() => setLayout(option.id)} className="rounded border border-gray-300 px-3 py-2 aria-pressed:border-[var(--theme-primary)] aria-pressed:font-bold">{option.label}</button>)}
      </div>
      {data === undefined && print.isPending && <p role="status" className="text-xs">Loading the document…</p>}
      {data === undefined && print.isError && <p role="alert" className="text-xs text-red-600">{print.error instanceof Error ? print.error.message : 'The document could not be loaded.'}</p>}
      {receiptMissing && <p role="alert" className="text-xs text-amber-700 dark:text-amber-500">No recorded receipt can be printed for this job. Record the receipt first.</p>}
      {html && <iframe title="Print preview" srcDoc={html} className="h-[420px] w-full rounded border border-gray-200 bg-white dark:border-zinc-800" />}
      <div className="flex flex-wrap gap-2 text-xs">
        <button type="button" disabled={!html || receiptMissing} onClick={() => printHtml(html)} className="rounded bg-[var(--theme-primary)] px-3 py-2 text-xs text-white disabled:opacity-40">Print</button>
        <button type="button" onClick={onClose} className="rounded border border-gray-300 px-3 py-2 text-xs">Cancel</button>
      </div>
    </section>
  </div>;
};

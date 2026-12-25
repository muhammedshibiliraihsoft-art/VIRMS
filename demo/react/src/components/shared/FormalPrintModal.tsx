import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Printer, Download, FileSpreadsheet, X } from 'lucide-react';
import {
  buildFormalDocumentHtml,
  downloadFormalCsv,
  type FormalDocumentSpec,
  type FormalPrintColorMode,
  type FormalPrintOrientation,
  type FormalPrintPaperSize,
} from '../../utils/formalPrint';
import { printHtml } from '../../utils/garagePrint';

interface FormalPrintCopyOption {
  id: string;
  label: string;
  spec: FormalDocumentSpec;
}

export interface FormalPrintConfirmOptions {
  hasOpenJob?: boolean;
  jobLabel?: string;
  hasHandoverPending?: boolean;
  handoverLabel?: string;
  unpaidWarning?: string | null;
  unsoldActionLabel?: string;
  onUnsoldAction?: () => void;
  onConfirm: (choices: { completeJob: boolean; markHandedOver: boolean }) => Promise<void>;
}

interface FormalPrintModalProps {
  spec: FormalDocumentSpec | null;
  copyOptions?: FormalPrintCopyOption[];
  defaultCopyId?: string;
  csvFilename?: string;
  onDownloadExcel?: () => Promise<void>;
  printConfirm?: FormalPrintConfirmOptions;
  isLoading?: boolean;
  error?: string | null;
  onClose: () => void;
}

export const FormalPrintModal: React.FC<FormalPrintModalProps> = ({
  spec,
  copyOptions,
  defaultCopyId,
  csvFilename,
  onDownloadExcel,
  printConfirm,
  isLoading = false,
  error = null,
  onClose,
}) => {
  const [excelDownloading, setExcelDownloading] = useState(false);
  const [excelError, setExcelError] = useState<string | null>(null);
  const [printError, setPrintError] = useState<string | null>(null);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [confirmBusy, setConfirmBusy] = useState(false);
  const [confirmError, setConfirmError] = useState<string | null>(null);
  const [completeJobChecked, setCompleteJobChecked] = useState(true);
  const [markHandedOverChecked, setMarkHandedOverChecked] = useState(true);
  const previewFrameRef = useRef<HTMLIFrameElement | null>(null);
  const [selectedCopyId, setSelectedCopyId] = useState<string>(
    () => defaultCopyId ?? copyOptions?.[0]?.id ?? '',
  );
  const activeSpec = useMemo(() => {
    if (copyOptions && copyOptions.length > 0) {
      return copyOptions.find((opt) => opt.id === selectedCopyId)?.spec ?? copyOptions[0].spec;
    }
    return spec;
  }, [copyOptions, selectedCopyId, spec]);

  const [orientation, setOrientation] = useState<FormalPrintOrientation>(
    activeSpec?.orientation ?? 'landscape',
  );
  const [paperSize, setPaperSize] = useState<FormalPrintPaperSize>('A5');
  const [colorMode, setColorMode] = useState<FormalPrintColorMode>('color');
  const specOrientation = activeSpec?.orientation ?? 'landscape';

  useEffect(() => {
    setOrientation(specOrientation);
  }, [specOrientation, selectedCopyId]);

  const html = useMemo(
    () => (activeSpec ? buildFormalDocumentHtml(activeSpec, orientation, colorMode, paperSize) : ''),
    [activeSpec, orientation, colorMode, paperSize],
  );

  return (
    <div
      className="fixed inset-0 z-[70] flex items-start justify-center overflow-y-auto bg-black/50 p-3 pt-6 backdrop-blur-[1px] sm:items-center sm:p-6"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <section
        role="dialog"
        aria-modal="true"
        aria-label={activeSpec?.title ?? 'Print / PDF Preview'}
        className="w-full max-w-5xl space-y-3 rounded-2xl border border-gray-200 bg-white p-5 shadow-2xl dark:border-zinc-800 dark:bg-zinc-900"
      >
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 className="text-sm font-bold text-gray-950 dark:text-white">
              {activeSpec?.title ?? 'Print / PDF Preview'}
            </h2>
            <p className="text-xs text-gray-500 dark:text-gray-400">
              Formal {paperSize} {orientation} layout (Outfit + Noto Sans Malayalam). Choose size, color mode and orientation, then Print / Save as PDF.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close print preview"
            className="rounded-lg p-1.5 text-gray-500 hover:bg-gray-100 dark:hover:bg-zinc-800 cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            {copyOptions && copyOptions.length > 0 && (
              <label className="flex items-center gap-1.5 font-semibold text-gray-700 dark:text-gray-200">
                <span>Copy</span>
                <select
                  aria-label="Print copy"
                  value={selectedCopyId}
                  onChange={(event) => setSelectedCopyId(event.target.value)}
                  className="rounded-lg border border-gray-300 bg-white px-2.5 py-1.5 text-xs font-semibold text-gray-900 dark:border-zinc-700 dark:bg-zinc-800 dark:text-white"
                >
                  {copyOptions.map((opt) => (
                    <option key={opt.id} value={opt.id}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Page orientation">
              {([
                { size: 'A5' as const, mode: 'landscape' as const, label: 'A5 Landscape' },
                { size: 'A4' as const, mode: 'landscape' as const, label: 'A4 Landscape' },
                { size: 'A4' as const, mode: 'portrait' as const, label: 'A4 Portrait' },
              ]).map((opt) => {
                const pressed = paperSize === opt.size && orientation === opt.mode;
                return (
                  <button
                    key={opt.label}
                    type="button"
                    aria-pressed={pressed}
                    onClick={() => {
                      setPaperSize(opt.size);
                      setOrientation(opt.mode);
                    }}
                    className={`rounded-lg border px-3 py-1.5 font-semibold cursor-pointer ${
                      pressed
                        ? 'border-[#18181b] bg-[#18181b] text-white'
                        : 'border-gray-300 bg-white text-gray-700 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-200'
                    }`}
                  >
                    {opt.label}
                  </button>
                );
              })}
            </div>
            <div className="flex items-center gap-1.5" role="group" aria-label="Color mode">
              {([
                { id: 'color', label: 'Color' },
                { id: 'bw', label: 'Black & White' },
              ] as const).map((cm) => (
                <button
                  key={cm.id}
                  type="button"
                  aria-pressed={colorMode === cm.id}
                  onClick={() => setColorMode(cm.id)}
                  className={`rounded-lg border px-3 py-1.5 font-semibold cursor-pointer ${
                    colorMode === cm.id
                      ? 'border-blue-600 bg-blue-600 text-white'
                      : 'border-gray-300 bg-white text-gray-700 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-200'
                  }`}
                >
                  {cm.label}
                </button>
              ))}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 text-xs">
            {onDownloadExcel && (
              <button
                type="button"
                disabled={excelDownloading || isLoading}
                onClick={async () => {
                  setExcelError(null);
                  setExcelDownloading(true);
                  try {
                    await onDownloadExcel();
                  } catch (err) {
                    setExcelError(err instanceof Error ? err.message : 'Excel export failed.');
                  } finally {
                    setExcelDownloading(false);
                  }
                }}
                className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-300 bg-emerald-50 px-3 py-1.5 font-semibold text-emerald-800 hover:bg-emerald-100 disabled:opacity-50 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-200 cursor-pointer"
              >
                <FileSpreadsheet className="w-3.5 h-3.5" />
                {excelDownloading ? 'Exporting…' : 'Download Excel (.xlsx)'}
              </button>
            )}
            {activeSpec && csvFilename && (
              <button
                type="button"
                onClick={() => downloadFormalCsv(csvFilename, activeSpec.sections)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-gray-300 bg-white px-3 py-1.5 font-semibold text-gray-800 hover:bg-gray-50 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-200 cursor-pointer"
              >
                <Download className="w-3.5 h-3.5" />
                Download CSV
              </button>
            )}
            <button
              type="button"
              disabled={!html || isLoading || confirmBusy}
              onClick={() => {
                setPrintError(null);
                if (printConfirm && (printConfirm.hasOpenJob || printConfirm.hasHandoverPending)) {
                  setCompleteJobChecked(Boolean(printConfirm.hasOpenJob));
                  setMarkHandedOverChecked(Boolean(printConfirm.hasHandoverPending));
                  setConfirmError(null);
                  setConfirmOpen(true);
                  return;
                }
                try {
                  const previewWin = previewFrameRef.current?.contentWindow;
                  if (previewWin && typeof previewWin.print === 'function') {
                    previewWin.focus();
                    previewWin.print();
                    return;
                  }
                  printHtml(html);
                } catch (err) {
                  setPrintError(err instanceof Error ? err.message : 'Unable to open Print / Save PDF dialog.');
                }
              }}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[#18181b] px-3.5 py-1.5 font-semibold text-white disabled:opacity-40 cursor-pointer"
            >
              <Printer className="w-3.5 h-3.5" />
              Print / Save PDF
            </button>
          </div>
        </div>

        {(error || excelError || printError) && (
          <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
            {printError || excelError || error}
          </p>
        )}
        {isLoading && (
          <p role="status" className="py-8 text-center text-xs text-gray-500">
            Preparing full statement for print…
          </p>
        )}
        {html && !isLoading && (
          <iframe
            ref={previewFrameRef}
            title="Formal Print Preview"
            srcDoc={html}
            className="h-[460px] w-full rounded-lg border border-gray-300 bg-white"
          />
        )}
      </section>
      {confirmOpen && printConfirm && (
        <div
          className="fixed inset-0 z-[80] flex items-center justify-center bg-black/60 p-3"
          role="presentation"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget && !confirmBusy) setConfirmOpen(false);
          }}
        >
          <section
            role="dialog"
            aria-modal="true"
            aria-label="Complete work before printing?"
            className="w-full max-w-md space-y-3 rounded-2xl border border-gray-200 bg-white p-5 shadow-2xl dark:border-zinc-800 dark:bg-zinc-900"
          >
            <h3 className="text-sm font-bold text-gray-950 dark:text-white">
              Is this work complete? (ഈ ജോലി പൂർത്തിയായോ?)
            </h3>
            <div className="space-y-2 text-xs">
              {printConfirm.hasOpenJob && (
                <label className="flex items-start gap-2 rounded-lg border border-gray-200 px-3 py-2 font-semibold text-gray-800 dark:border-zinc-700 dark:text-gray-200 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={completeJobChecked}
                    onChange={(event) => setCompleteJobChecked(event.target.checked)}
                    className="mt-0.5 h-4 w-4 accent-[var(--theme-primary)]"
                  />
                  <span>{printConfirm.jobLabel ?? 'Mark Stock garage job as Completed'}</span>
                </label>
              )}
              {printConfirm.hasHandoverPending && (
                <label className="flex items-start gap-2 rounded-lg border border-gray-200 px-3 py-2 font-semibold text-gray-800 dark:border-zinc-700 dark:text-gray-200 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={markHandedOverChecked}
                    onChange={(event) => setMarkHandedOverChecked(event.target.checked)}
                    className="mt-0.5 h-4 w-4 accent-[var(--theme-primary)]"
                  />
                  <span>{printConfirm.handoverLabel ?? 'Mark handed over?'}</span>
                </label>
              )}
            </div>
            {printConfirm.unpaidWarning && (
              <div role="alert" className="rounded-lg border border-red-300 bg-red-50 px-3 py-2 text-xs font-semibold text-red-800 dark:border-red-900/70 dark:bg-red-950/40 dark:text-red-200">
                {printConfirm.unpaidWarning}
              </div>
            )}
            {confirmError && (
              <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
                {confirmError}
              </p>
            )}
            <div className="flex flex-wrap gap-2 pt-1 text-xs">
              <button
                type="button"
                disabled={confirmBusy}
                onClick={async () => {
                  setConfirmBusy(true);
                  setConfirmError(null);
                  try {
                    if (completeJobChecked || markHandedOverChecked) {
                      await printConfirm.onConfirm({
                        completeJob: Boolean(printConfirm.hasOpenJob && completeJobChecked),
                        markHandedOver: Boolean(printConfirm.hasHandoverPending && markHandedOverChecked),
                      });
                    }
                    setConfirmOpen(false);
                    const previewWin = previewFrameRef.current?.contentWindow;
                    if (previewWin && typeof previewWin.print === 'function') {
                      previewWin.focus();
                      previewWin.print();
                    } else {
                      printHtml(html);
                    }
                  } catch (err) {
                    setConfirmError(err instanceof Error ? err.message : 'Could not update status.');
                  } finally {
                    setConfirmBusy(false);
                  }
                }}
                className="flex-1 rounded-lg bg-[#18181b] px-3 py-2 font-bold text-white disabled:opacity-50 cursor-pointer"
              >
                {confirmBusy ? 'Updating…' : 'Yes, Update & Print'}
              </button>
              <button
                type="button"
                disabled={confirmBusy}
                onClick={() => {
                  setConfirmOpen(false);
                  const previewWin = previewFrameRef.current?.contentWindow;
                  if (previewWin && typeof previewWin.print === 'function') {
                    previewWin.focus();
                    previewWin.print();
                  } else {
                    printHtml(html);
                  }
                }}
                className="flex-1 rounded-lg border border-gray-300 px-3 py-2 font-bold text-gray-800 dark:border-zinc-700 dark:text-gray-200 cursor-pointer"
              >
                No, Just Print
              </button>
            </div>
            {printConfirm.onUnsoldAction && (
              <button
                type="button"
                disabled={confirmBusy}
                onClick={() => {
                  setConfirmOpen(false);
                  onClose();
                  printConfirm.onUnsoldAction?.();
                }}
                className="w-full rounded-lg border border-[var(--theme-primary)]/40 bg-[var(--theme-primary)]/5 px-3 py-2 text-xs font-bold text-[var(--theme-primary)] cursor-pointer"
              >
                {printConfirm.unsoldActionLabel ?? 'Confirm Sale…'}
              </button>
            )}
            <button
              type="button"
              disabled={confirmBusy}
              onClick={() => setConfirmOpen(false)}
              className="w-full rounded-lg px-3 py-1.5 text-xs text-gray-500 hover:text-gray-800 cursor-pointer"
            >
              Cancel
            </button>
          </section>
        </div>
      )}
    </div>
  );
};

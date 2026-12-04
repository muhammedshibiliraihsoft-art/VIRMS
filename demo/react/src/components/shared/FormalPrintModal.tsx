import React, { useMemo, useState } from 'react';
import { Printer, Download, X } from 'lucide-react';
import {
  buildFormalDocumentHtml,
  downloadFormalCsv,
  type FormalDocumentSpec,
  type FormalPrintOrientation,
} from '../../utils/formalPrint';
import { printHtml } from '../../utils/garagePrint';

interface FormalPrintModalProps {
  spec: FormalDocumentSpec | null;
  csvFilename?: string;
  isLoading?: boolean;
  error?: string | null;
  onClose: () => void;
}

export const FormalPrintModal: React.FC<FormalPrintModalProps> = ({
  spec,
  csvFilename,
  isLoading = false,
  error = null,
  onClose,
}) => {
  const [orientation, setOrientation] = useState<FormalPrintOrientation>(
    spec?.orientation ?? 'portrait',
  );

  const html = useMemo(
    () => (spec ? buildFormalDocumentHtml(spec, orientation) : ''),
    [spec, orientation],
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
        aria-label={spec?.title ?? 'Print / PDF Preview'}
        className="w-full max-w-4xl space-y-3 rounded-2xl border border-gray-200 bg-white p-5 shadow-2xl dark:border-zinc-800 dark:bg-zinc-900"
      >
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 className="text-sm font-bold text-gray-950 dark:text-white">
              {spec?.title ?? 'Print / PDF Preview'}
            </h2>
            <p className="text-xs text-gray-500 dark:text-gray-400">
              Formal A4 white/black layout (Outfit + Noto Sans Malayalam). Choose orientation, then Print / Save as PDF.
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
          <div className="flex items-center gap-2 text-xs" role="group" aria-label="Page orientation">
            {(['portrait', 'landscape'] as const).map((mode) => (
              <button
                key={mode}
                type="button"
                aria-pressed={orientation === mode}
                onClick={() => setOrientation(mode)}
                className={`rounded-lg border px-3 py-1.5 font-semibold capitalize cursor-pointer ${
                  orientation === mode
                    ? 'border-[#18181b] bg-[#18181b] text-white'
                    : 'border-gray-300 bg-white text-gray-700 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-200'
                }`}
              >
                A4 {mode}
              </button>
            ))}
          </div>

          <div className="flex items-center gap-2 text-xs">
            {spec && csvFilename && (
              <button
                type="button"
                onClick={() => downloadFormalCsv(csvFilename, spec.sections)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-gray-300 bg-white px-3 py-1.5 font-semibold text-gray-800 hover:bg-gray-50 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-200 cursor-pointer"
              >
                <Download className="w-3.5 h-3.5" />
                Download CSV
              </button>
            )}
            <button
              type="button"
              disabled={!html || isLoading}
              onClick={() => printHtml(html)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[#18181b] px-3.5 py-1.5 font-semibold text-white disabled:opacity-40 cursor-pointer"
            >
              <Printer className="w-3.5 h-3.5" />
              Print / Save PDF
            </button>
          </div>
        </div>

        {isLoading && (
          <p role="status" className="py-8 text-center text-xs text-gray-500">
            Preparing full statement for print…
          </p>
        )}
        {error && (
          <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
            {error}
          </p>
        )}
        {html && !isLoading && (
          <iframe
            title="Formal Print Preview"
            srcDoc={html}
            className="h-[460px] w-full rounded-lg border border-gray-300 bg-white"
          />
        )}
      </section>
    </div>
  );
};

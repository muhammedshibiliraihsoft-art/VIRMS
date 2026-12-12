import React, { useEffect, useMemo, useState } from 'react';
import { Printer, Download, X } from 'lucide-react';
import {
  buildFormalDocumentHtml,
  downloadFormalCsv,
  type FormalDocumentSpec,
  type FormalPrintColorMode,
  type FormalPrintOrientation,
} from '../../utils/formalPrint';
import { printHtml } from '../../utils/garagePrint';

interface FormalPrintCopyOption {
  id: string;
  label: string;
  spec: FormalDocumentSpec;
}

interface FormalPrintModalProps {
  spec: FormalDocumentSpec | null;
  copyOptions?: FormalPrintCopyOption[];
  defaultCopyId?: string;
  csvFilename?: string;
  isLoading?: boolean;
  error?: string | null;
  onClose: () => void;
}

export const FormalPrintModal: React.FC<FormalPrintModalProps> = ({
  spec,
  copyOptions,
  defaultCopyId,
  csvFilename,
  isLoading = false,
  error = null,
  onClose,
}) => {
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
    activeSpec?.orientation ?? 'portrait',
  );
  const [colorMode, setColorMode] = useState<FormalPrintColorMode>('color');
  const specOrientation = activeSpec?.orientation ?? 'portrait';

  useEffect(() => {
    setOrientation(specOrientation);
  }, [specOrientation, selectedCopyId]);

  const html = useMemo(
    () => (activeSpec ? buildFormalDocumentHtml(activeSpec, orientation, colorMode) : ''),
    [activeSpec, orientation, colorMode],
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
        className="w-full max-w-4xl space-y-3 rounded-2xl border border-gray-200 bg-white p-5 shadow-2xl dark:border-zinc-800 dark:bg-zinc-900"
      >
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 className="text-sm font-bold text-gray-950 dark:text-white">
              {activeSpec?.title ?? 'Print / PDF Preview'}
            </h2>
            <p className="text-xs text-gray-500 dark:text-gray-400">
              Formal A4 layout (Outfit + Noto Sans Malayalam). Choose Color or Black &amp; White and orientation, then Print / Save as PDF.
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
            <div className="flex items-center gap-2" role="group" aria-label="Page orientation">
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

          <div className="flex items-center gap-2 text-xs">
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

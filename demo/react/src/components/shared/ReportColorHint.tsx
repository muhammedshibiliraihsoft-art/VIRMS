import React, { useEffect, useRef, useState } from 'react';
import { HelpCircle, X } from 'lucide-react';
import { REPORT_COLOR_TOKENS, type ReportColorKey } from './reportColorPalette';

interface ReportColorHintProps {
  activeKeys: ReportColorKey[];
}

/** Compact `?` button that opens a bilingual (EN + ML) color legend for the current page only. */
export const ReportColorHint: React.FC<ReportColorHintProps> = ({ activeKeys }) => {
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const handleOutside = (event: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    const handleEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', handleOutside);
    document.addEventListener('keydown', handleEscape);
    return () => {
      document.removeEventListener('mousedown', handleOutside);
      document.removeEventListener('keydown', handleEscape);
    };
  }, [open]);

  if (activeKeys.length === 0) return null;

  return (
    <div ref={containerRef} className="relative inline-flex">
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        aria-label="Color guide"
        aria-expanded={open}
        aria-haspopup="dialog"
        title="Color guide / നിറങ്ങളുടെ സൂചന"
        className={`h-8 w-8 rounded-full border flex items-center justify-center transition cursor-pointer ${
          open
            ? 'border-[#18181b] bg-[#18181b] text-white dark:border-white dark:bg-white dark:text-black'
            : 'border-[#e2d8ce] bg-white text-gray-600 hover:bg-gray-50 hover:text-gray-900 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-300 dark:hover:bg-zinc-700 dark:hover:text-white'
        }`}
      >
        <HelpCircle className="w-4 h-4" />
      </button>

      {open && (
        <div
          role="dialog"
          aria-label="Color guide"
          className="absolute right-0 top-10 z-50 w-72 sm:w-80 rounded-2xl border border-[#e2d8ce] bg-white p-3.5 shadow-xl dark:border-zinc-700 dark:bg-zinc-900"
        >
          <div className="flex items-center justify-between gap-2 pb-2 mb-2.5 border-b border-[#f0e7df] dark:border-zinc-800">
            <div>
              <div className="text-xs font-extrabold text-gray-950 dark:text-white leading-tight">
                Color Guide
              </div>
              <div className="text-[11px] font-medium text-gray-500 dark:text-gray-400 leading-tight mt-0.5">
                ഈ പേജിലെ നിറങ്ങളുടെ അർത്ഥം
              </div>
            </div>
            <button
              type="button"
              onClick={() => setOpen(false)}
              aria-label="Close color guide"
              className="h-6 w-6 rounded-full flex items-center justify-center text-gray-500 hover:bg-gray-100 hover:text-gray-800 dark:text-gray-400 dark:hover:bg-zinc-800 dark:hover:text-white cursor-pointer"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          </div>

          <ul className="space-y-2">
            {activeKeys.map((key) => {
              const token = REPORT_COLOR_TOKENS[key];
              return (
                <li key={key} className="flex items-start gap-2.5">
                  <span
                    className={`mt-1 h-2.5 w-2.5 rounded-full shrink-0 ${token.dotClass}`}
                    aria-hidden="true"
                  />
                  <div className="min-w-0">
                    <div className={`text-[11px] font-bold leading-snug ${token.textClass}`}>
                      {token.labelEn}
                    </div>
                    <div className="text-[11px] font-medium text-gray-700 dark:text-gray-300 leading-snug">
                      {token.labelMl}
                    </div>
                  </div>
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </div>
  );
};

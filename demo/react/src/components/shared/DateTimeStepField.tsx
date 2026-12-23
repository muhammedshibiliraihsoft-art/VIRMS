import React from 'react';
import { istDateTimeLocal, shiftIstDateTimeLocal } from '../../utils/istDate';

interface DateTimeStepFieldProps {
  id?: string;
  value: string;
  onChange: (next: string) => void;
  disabled?: boolean;
  required?: boolean;
  max?: string;
  className?: string;
  buttonClassName?: string;
  inputClassName?: string;
}

/**
 * Shared IST-safe datetime-local field with Prev / Next / Now quick-step buttons,
 * click-to-open native picker, and explicit dark/light calendar icon color-scheme.
 */
export const DateTimeStepField: React.FC<DateTimeStepFieldProps> = ({
  id,
  value,
  onChange,
  disabled = false,
  required = false,
  max,
  className = '',
  buttonClassName = 'h-9 shrink-0 rounded-lg border border-[#e2d8ce] bg-white px-2 text-xs font-bold text-gray-800 hover:bg-gray-50 disabled:opacity-40 dark:border-zinc-700 dark:bg-zinc-900 dark:text-gray-200 dark:hover:bg-zinc-800 cursor-pointer',
  inputClassName = 'h-9 min-w-[170px] flex-1 rounded-lg border border-[#e2d8ce] bg-white px-2 text-xs text-gray-900 dark:border-zinc-700 dark:bg-zinc-900 dark:text-white',
}) => {
  const effectiveNow = () => max ?? istDateTimeLocal();

  return (
    <div className={`flex flex-wrap items-center gap-1.5 ${className}`}>
      <button
        type="button"
        disabled={disabled}
        aria-label="Previous day"
        onClick={() => onChange(shiftIstDateTimeLocal(value || istDateTimeLocal(), -1))}
        className={buttonClassName}
      >
        ‹ Prev
      </button>
      <input
        id={id}
        type="datetime-local"
        required={required}
        disabled={disabled}
        max={max}
        value={value}
        onClick={(e) => {
          try {
            (e.currentTarget as HTMLInputElement & { showPicker?: () => void }).showPicker?.();
          } catch {}
        }}
        onChange={(e) => {
          if (e.target.value) onChange(e.target.value);
          else if (!required) onChange('');
        }}
        className={`${inputClassName} [color-scheme:light] dark:[color-scheme:dark]`}
      />
      <button
        type="button"
        disabled={disabled}
        aria-label="Next day"
        onClick={() => {
          const next = shiftIstDateTimeLocal(value || istDateTimeLocal(), 1);
          const cap = max;
          onChange(cap && next > cap ? cap : next);
        }}
        className={buttonClassName}
      >
        Next ›
      </button>
      <button
        type="button"
        disabled={disabled}
        onClick={() => onChange(effectiveNow())}
        className="h-9 shrink-0 rounded-lg border border-[var(--theme-primary)]/40 bg-[var(--theme-primary)]/10 px-2 text-xs font-bold text-[var(--theme-primary)] hover:bg-[var(--theme-primary)]/20 disabled:opacity-40 cursor-pointer"
      >
        Now
      </button>
    </div>
  );
};

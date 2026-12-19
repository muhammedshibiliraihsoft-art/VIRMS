import React, { useEffect, useRef, useState } from 'react';
import { Check, ChevronDown } from 'lucide-react';

export interface GlassSelectOption {
  value: string;
  label: string;
  sublabel?: string;
}

interface GlassSelectProps {
  id?: string;
  value: string;
  placeholder: string;
  options: GlassSelectOption[];
  disabled?: boolean;
  onChange: (value: string) => void;
  ariaLabel?: string;
  placement?: 'inline' | 'overlay';
  compact?: boolean;
}

export const GlassSelect: React.FC<GlassSelectProps> = ({
  id,
  value,
  placeholder,
  options,
  disabled = false,
  onChange,
  ariaLabel,
  placement = 'inline',
  compact = false,
}) => {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const selected = options.find((opt) => opt.value === value);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: MouseEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation();
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [open]);

  return (
    <div ref={rootRef} className="relative w-full min-w-0">
      <button
        id={id}
        type="button"
        role="combobox"
        disabled={disabled}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={ariaLabel}
        onClick={() => setOpen((prev) => !prev)}
        className={`flex w-full min-w-0 items-center justify-between gap-2 border border-white/85 bg-white/75 text-left text-xs font-semibold text-gray-900 shadow-[inset_0_1px_1.5px_rgba(255,255,255,0.95),0_4px_14px_rgba(15,23,42,0.07)] backdrop-blur-2xl transition hover:bg-white/90 focus:border-[var(--theme-primary)] focus:outline-none focus:ring-2 focus:ring-[var(--theme-primary)]/20 disabled:opacity-50 dark:border-white/15 dark:bg-zinc-800/80 dark:text-white cursor-pointer ${
          compact ? 'h-9 min-h-9 rounded-full px-3.5 py-0' : 'min-h-11 rounded-2xl px-3 py-2'
        }`}
      >
        <span className={`min-w-0 truncate ${selected ? 'text-gray-950 dark:text-white' : 'text-gray-500 dark:text-gray-400'}`}>
          {selected ? selected.label : placeholder}
        </span>
        <ChevronDown className={`h-4 w-4 shrink-0 text-gray-500 transition-transform ${open ? 'rotate-180 text-[var(--theme-primary)]' : ''}`} />
      </button>

      {open && (
        <ul
          role="listbox"
          className={`${placement === 'overlay' ? 'absolute inset-x-0 z-40 min-w-[180px]' : 'relative z-20'} mt-1.5 max-h-56 overflow-y-auto overscroll-contain rounded-2xl border border-white/90 bg-white/95 p-1.5 shadow-[inset_0_1px_1px_rgba(255,255,255,0.95),0_16px_40px_rgba(15,23,42,0.16)] backdrop-blur-2xl dark:border-white/15 dark:bg-zinc-900/95`}
        >
          <li>
            <button
              type="button"
              role="option"
              aria-selected={!value}
              onClick={() => {
                onChange('');
                setOpen(false);
              }}
              className={`flex min-h-10 w-full items-center justify-between gap-2 rounded-xl px-3 py-2 text-left text-xs transition cursor-pointer ${
                !value
                  ? 'bg-[var(--theme-primary-soft)] font-bold text-[var(--theme-primary)]'
                  : 'text-gray-600 hover:bg-gray-100/80 dark:text-gray-300 dark:hover:bg-zinc-800'
              }`}
            >
              <span className="min-w-0 break-words">{placeholder}</span>
              {!value && <Check className="h-3.5 w-3.5 shrink-0" />}
            </button>
          </li>
          {options.map((opt) => {
            const active = opt.value === value;
            return (
              <li key={opt.value}>
                <button
                  type="button"
                  role="option"
                  aria-selected={active}
                  onClick={() => {
                    onChange(opt.value);
                    setOpen(false);
                  }}
                  className={`flex min-h-10 w-full items-center justify-between gap-2 rounded-xl px-3 py-2 text-left text-xs transition cursor-pointer ${
                    active
                      ? 'bg-[var(--theme-primary-soft)] font-bold text-[var(--theme-primary)]'
                      : 'text-gray-900 hover:bg-gray-100/80 dark:text-gray-100 dark:hover:bg-zinc-800'
                  }`}
                >
                  <span className="min-w-0 flex-1">
                    <span className="block break-words font-semibold leading-snug">{opt.label}</span>
                    {opt.sublabel && (
                      <span className="block break-words text-[10px] font-normal text-gray-500 dark:text-gray-400">
                        {opt.sublabel}
                      </span>
                    )}
                  </span>
                  {active && <Check className="h-3.5 w-3.5 shrink-0 text-[var(--theme-primary)]" />}
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
};

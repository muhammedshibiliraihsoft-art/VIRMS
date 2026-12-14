import React, { useEffect, useMemo, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { Check, ChevronDown, Plus, Search, Sparkles, Trash2, X } from 'lucide-react';
import {
  AccountingCategory,
  AccountingCategoryKind,
  accountingMutation,
} from '../../api/accountingApi';
import { queryKeys } from '../../api/queryKeys';

export const DEFAULT_CATEGORY_PRESETS: Record<AccountingCategoryKind, readonly string[]> = {
  INCOME: ['Service Income', 'Vehicle Sale', 'Scrap Sale', 'Commission', 'Other Income'],
  EXPENSE: ['Rent', 'Salary', 'Electricity', 'Workshop Supplies', 'Maintenance', 'Other Expense'],
  VEHICLE_EXPENSE: [
    'Ownership transfer charges',
    'Maintenance costs',
    'Transportation costs',
    'Repair',
    'Denting',
    'Painting',
    'Spare Parts',
    'Labour',
    'Transport',
    'Fog lights',
    'Tire purchase',
    'Body work',
    'Insurance / Registration',
    'Other Vehicle Cost',
  ],
  GARAGE_COST: [
    'Repair',
    'Body Work',
    'Paint',
    'Mechanical',
    'Electrical',
    'Inspection',
    'Labour',
    'Direct purchase',
    'Other',
  ],
  INVENTORY_PRODUCT: [
    'Spares',
    'Fluids & Oils',
    'Tyres',
    'Body Parts',
    'Accessories',
    'Electrical',
    'General',
  ],
};

function normalizeCategoryLabel(label: string): string {
  return label.trim().replace(/\s+/g, ' ').toLowerCase();
}

export interface SmartCategorySelectProps {
  companyId: string;
  userId: string;
  kind: AccountingCategoryKind;
  value: string;
  onChange: (categoryId: string, categoryLabel?: string) => void;
  categories: AccountingCategory[];
  canManage?: boolean;
  disabled?: boolean;
  required?: boolean;
  label?: string;
  placeholder?: string;
  presets?: readonly string[];
  allowClear?: boolean;
}

export const SmartCategorySelect: React.FC<SmartCategorySelectProps> = ({
  companyId,
  userId,
  kind,
  value,
  onChange,
  categories,
  canManage = true,
  disabled = false,
  required = false,
  label,
  placeholder = 'Search or type new category...',
  presets,
  allowClear = true,
}) => {
  const queryClient = useQueryClient();
  const containerRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState('');
  const [busy, setBusy] = useState(false);
  const [optimisticLabel, setOptimisticLabel] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const activeForKind = useMemo(
    () => categories.filter((c) => c.kind === kind && c.is_active),
    [categories, kind]
  );

  const selectedCategory = useMemo(
    () => activeForKind.find((c) => c.id === value) ?? categories.find((c) => c.id === value) ?? null,
    [activeForKind, categories, value]
  );

  const presetList = useMemo(
    () => presets ?? DEFAULT_CATEGORY_PRESETS[kind] ?? [],
    [presets, kind]
  );

  const normalizedQuery = normalizeCategoryLabel(search);

  const filteredSaved = useMemo(() => {
    if (!normalizedQuery) return activeForKind;
    return activeForKind.filter((c) => normalizeCategoryLabel(c.label).includes(normalizedQuery));
  }, [activeForKind, normalizedQuery]);

  const savedNormalizedSet = useMemo(
    () => new Set(activeForKind.map((c) => normalizeCategoryLabel(c.label))),
    [activeForKind]
  );

  const filteredPresets = useMemo(() => {
    return presetList.filter((preset) => {
      const norm = normalizeCategoryLabel(preset);
      if (savedNormalizedSet.has(norm)) return false;
      if (!normalizedQuery) return true;
      return norm.includes(normalizedQuery);
    });
  }, [presetList, savedNormalizedSet, normalizedQuery]);

  const exactMatchExists = useMemo(
    () => Boolean(normalizedQuery && savedNormalizedSet.has(normalizedQuery)),
    [normalizedQuery, savedNormalizedSet]
  );

  useEffect(() => {
    if (!open) return;
    const onDocClick = (event: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setOpen(false);
        setSearch('');
      }
    };
    document.addEventListener('mousedown', onDocClick);
    return () => document.removeEventListener('mousedown', onDocClick);
  }, [open]);

  const invalidateCategoryCaches = () => {
    void Promise.all([
      queryClient.invalidateQueries({ queryKey: queryKeys.accountingCategories(userId, companyId) }),
      queryClient.invalidateQueries({ queryKey: queryKeys.accountingBase(userId, companyId) }),
      queryClient.invalidateQueries({ queryKey: queryKeys.phase5.categories(userId, companyId) }),
    ]);
  };

  const handleCreateCategory = async (rawLabel: string) => {
    const clean = rawLabel.trim().replace(/\s+/g, ' ');
    if (!clean || !companyId || !userId || busy) return;
    setActionError(null);
    const existing = activeForKind.find(
      (c) => normalizeCategoryLabel(c.label) === normalizeCategoryLabel(clean)
    );
    if (existing) {
      setOptimisticLabel(null);
      onChange(existing.id, existing.label);
      setSearch('');
      setOpen(false);
      return;
    }
    setOptimisticLabel(clean);
    setBusy(true);
    try {
      const created = await accountingMutation<AccountingCategory>(
        companyId,
        userId,
        'categories/',
        'POST',
        { kind, label: clean }
      );
      setOptimisticLabel(created.label);
      onChange(created.id, created.label);
      setSearch('');
      setOpen(false);
      invalidateCategoryCaches();
    } catch (err) {
      setOptimisticLabel(null);
      setActionError(err instanceof Error ? err.message : 'Could not add category.');
    } finally {
      setBusy(false);
    }
  };

  const handleRemoveCategory = async (
    event: React.MouseEvent,
    category: AccountingCategory
  ) => {
    event.stopPropagation();
    if (!companyId || !userId || busy) return;
    setActionError(null);
    setBusy(true);
    try {
      await accountingMutation(
        companyId,
        userId,
        `categories/${category.id}/`,
        'PATCH',
        { is_active: false }
      );
      if (value === category.id) {
        setOptimisticLabel(null);
        onChange('', '');
      }
      invalidateCategoryCaches();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Could not remove category.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div ref={containerRef} className="relative flex min-w-0 flex-col gap-1 text-[11px] font-bold text-gray-600 dark:text-gray-300">
      {label ? (
        <label className="flex items-center gap-0.5">
          <span>
            {label}
            {required ? ' *' : ''}
          </span>
          <select
            tabIndex={-1}
            aria-label={label}
            disabled={disabled}
            required={required}
            value={value}
            onChange={(e) => {
              const nextId = e.target.value;
              const matched = activeForKind.find((c) => c.id === nextId);
              onChange(nextId, matched?.label ?? '');
            }}
            className="sr-only"
          >
            <option value="">{placeholder}</option>
            {activeForKind.map((cat) => (
              <option key={cat.id} value={cat.id}>
                {cat.label}
              </option>
            ))}
          </select>
        </label>
      ) : null}
      <div className="relative flex items-center">
        <Search className="pointer-events-none absolute left-2.5 h-3.5 w-3.5 text-gray-400" />
        <input
          ref={inputRef}
          type="text"
          disabled={disabled}
          role="combobox"
          aria-expanded={open}
          aria-label={label ? undefined : placeholder}
          value={open ? search : (selectedCategory?.label ?? (value ? optimisticLabel ?? '' : ''))}
          placeholder={selectedCategory ? selectedCategory.label : placeholder}
          onFocus={() => {
            if (disabled) return;
            setOpen(true);
            setActionError(null);
          }}
          onClick={() => {
            if (disabled) return;
            setOpen(true);
            setActionError(null);
          }}
          onChange={(e) => {
            if (!open) setOpen(true);
            setSearch(e.target.value);
            setActionError(null);
          }}
          onKeyDown={(e) => {
            if (e.key === 'Enter') {
              e.preventDefault();
              const clean = search.trim();
              if (!clean) {
                if (filteredSaved.length === 1) {
                  setOptimisticLabel(null);
                  onChange(filteredSaved[0].id, filteredSaved[0].label);
                  setSearch('');
                  setOpen(false);
                }
                return;
              }
              const exact = activeForKind.find(
                (c) => normalizeCategoryLabel(c.label) === normalizeCategoryLabel(clean)
              );
              if (exact) {
                setOptimisticLabel(null);
                onChange(exact.id, exact.label);
                setSearch('');
                setOpen(false);
              } else if (canManage) {
                void handleCreateCategory(clean);
              } else if (filteredSaved.length === 1) {
                setOptimisticLabel(null);
                onChange(filteredSaved[0].id, filteredSaved[0].label);
                setSearch('');
                setOpen(false);
              }
            } else if (e.key === 'Escape') {
              setOpen(false);
              setSearch('');
            }
          }}
          className="h-9 w-full rounded-lg border border-[#e2d8ce] bg-white pl-8 pr-12 text-xs font-medium text-gray-900 outline-none transition placeholder:text-gray-400 focus:border-[var(--theme-primary)] disabled:cursor-not-allowed disabled:opacity-50 dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
        />
        <span className="absolute right-2 flex items-center gap-1">
          {allowClear && (selectedCategory || value) && !required && !disabled && (
            <button
              type="button"
              tabIndex={-1}
              aria-label="Clear category"
              onMouseDown={(e) => e.preventDefault()}
              onClick={(e) => {
                e.stopPropagation();
                setOptimisticLabel(null);
                setSearch('');
                onChange('', '');
                inputRef.current?.focus();
              }}
              className="rounded p-0.5 text-gray-400 hover:bg-gray-100 hover:text-gray-700 dark:hover:bg-zinc-800 dark:hover:text-gray-200"
            >
              <X className="h-3 w-3" />
            </button>
          )}
          <button
            type="button"
            tabIndex={-1}
            aria-label="Toggle category list"
            disabled={disabled}
            onMouseDown={(e) => e.preventDefault()}
            onClick={() => {
              if (disabled) return;
              setOpen((prev) => {
                const next = !prev;
                if (next) inputRef.current?.focus();
                else setSearch('');
                return next;
              });
            }}
            className="rounded p-0.5 text-gray-400 hover:text-gray-700 dark:hover:text-gray-200"
          >
            <ChevronDown className={`h-3.5 w-3.5 transition-transform ${open ? 'rotate-180' : ''}`} />
          </button>
        </span>
      </div>

      {open && (
        <div className="absolute left-0 right-0 top-full z-50 mt-1 overflow-hidden rounded-xl border border-[#e2d8ce] bg-white shadow-xl dark:border-zinc-700 dark:bg-zinc-900">
          {actionError && (
            <p className="border-b border-[#efe7df] bg-red-50 px-2.5 py-1.5 text-[10px] font-semibold text-red-600 dark:border-zinc-800 dark:bg-red-950/30 dark:text-red-400">
              {actionError}
            </p>
          )}

          <div className="max-h-56 overflow-y-auto p-1">
            {canManage && search.trim() && !exactMatchExists && (
              <button
                type="button"
                disabled={busy}
                onClick={() => void handleCreateCategory(search)}
                className="mb-1 flex w-full items-center justify-between gap-2 rounded-lg bg-sky-50 px-2.5 py-2 text-left text-xs font-bold text-sky-700 hover:bg-sky-100 disabled:opacity-50 dark:bg-sky-950/40 dark:text-sky-300 dark:hover:bg-sky-900/50 cursor-pointer"
              >
                <span className="flex items-center gap-1.5 truncate">
                  <Plus className="h-3.5 w-3.5 shrink-0" />
                  <span className="truncate">Add "{search.trim()}" to database</span>
                </span>
                <span className="shrink-0 rounded bg-sky-100 px-1.5 py-0.5 text-[9px] font-extrabold uppercase dark:bg-sky-900/60">
                  Enter
                </span>
              </button>
            )}

            {filteredSaved.map((cat) => {
              const isSelected = cat.id === value;
              return (
                <div
                  key={cat.id}
                  onClick={() => {
                    onChange(cat.id, cat.label);
                    setSearch('');
                    setOpen(false);
                  }}
                  role="option"
                  aria-selected={isSelected}
                  className={`group flex items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-xs transition cursor-pointer ${
                    isSelected
                      ? 'bg-[#18181b] font-bold text-white dark:bg-white dark:text-black'
                      : 'font-medium text-gray-800 hover:bg-[#fcfaf8] dark:text-gray-200 dark:hover:bg-zinc-800'
                  }`}
                >
                  <span className="flex min-w-0 items-center gap-1.5">
                    {isSelected && <Check className="h-3 w-3 shrink-0" />}
                    <span className="truncate">{cat.label}</span>
                  </span>
                  {canManage && (
                    <button
                      type="button"
                      disabled={busy}
                      title="Remove category"
                      aria-label={`Remove category ${cat.label}`}
                      onClick={(e) => void handleRemoveCategory(e, cat)}
                      className={`shrink-0 rounded p-1 transition ${
                        isSelected
                          ? 'text-white/70 hover:bg-white/20 hover:text-white dark:text-black/60 dark:hover:bg-black/10'
                          : 'text-gray-400 hover:bg-red-50 hover:text-red-600 dark:hover:bg-red-950/40 dark:hover:text-red-400'
                      }`}
                    >
                      <Trash2 className="h-3 w-3" />
                    </button>
                  )}
                </div>
              );
            })}

            {canManage && filteredPresets.length > 0 && (
              <div className="mt-1 border-t border-[#efe7df] pt-1 dark:border-zinc-800">
                <div className="flex items-center gap-1 px-2 py-1 text-[9px] font-extrabold uppercase tracking-wider text-gray-400">
                  <Sparkles className="h-2.5 w-2.5" />
                  <span>Suggested defaults (click to save)</span>
                </div>
                {filteredPresets.map((preset) => (
                  <button
                    key={preset}
                    type="button"
                    disabled={busy}
                    onClick={() => void handleCreateCategory(preset)}
                    className="flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs font-medium text-gray-600 hover:bg-[#fcfaf8] hover:text-gray-900 disabled:opacity-50 dark:text-gray-300 dark:hover:bg-zinc-800 dark:hover:text-white cursor-pointer"
                  >
                    <span className="truncate">{preset}</span>
                    <span className="shrink-0 text-[10px] font-bold text-sky-600 dark:text-sky-400">+ Add</span>
                  </button>
                ))}
              </div>
            )}

            {filteredSaved.length === 0 && (!canManage || filteredPresets.length === 0) && !search.trim() && (
              <div className="px-2.5 py-3 text-center text-[11px] font-medium text-gray-400">
                No categories yet. Type a name above and press Enter.
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};

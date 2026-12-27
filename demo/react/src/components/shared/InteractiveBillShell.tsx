import React, { useEffect, useState } from 'react';
import { Printer, X, Check, Pencil } from 'lucide-react';

export type BillCopyMode = 'customer' | 'office';
export type BillPaperSize = 'A5' | 'A4';

export interface BillMetaItem {
  label: string;
  value: string;
}

export interface BillPrintConfirmOptions {
  hasOpenJob?: boolean;
  jobLabel?: string;
  hasHandoverPending?: boolean;
  handoverLabel?: string;
  unpaidWarning?: string | null;
  unsoldActionLabel?: string;
  onUnsoldAction?: () => void;
  onConfirm: (choices: { completeJob: boolean; markHandedOver: boolean }) => Promise<void>;
}

export interface BillDiscountConfig {
  currentDiscount: string;
  currentReason?: string;
  disabled?: boolean;
  disabledHint?: string;
  /** Optional label for the base net amount shown beside live preview */
  netLabel?: string;
  /** Current authoritative net amount before any unsaved discount adjustment */
  currentNetAmount: string;
  onApply: (input: { discountAmount: string; discountReason: string; newNetAmount: string }) => Promise<void>;
}

export interface BillTotalItem {
  label: string;
  value: string;
  emphasize?: boolean;
  danger?: boolean;
}

export interface InteractiveBillRow {
  id: string;
  sn: number;
  description: string;
  badge?: string | null;
  subtext?: string | null;
  qty: string;
  rate: string;
  /** Additional office-only columns shown when copyMode === 'office' */
  officeCost?: string;
  officeProfit?: string;
  total: string;
  strikethrough?: boolean;
  canEdit?: boolean;
  editAmount?: string;
  onSaveEdit?: (input: { amount: string; reason: string }) => Promise<void>;
}

export interface InteractiveBillShellProps {
  title: string;
  documentCode: string;
  directionBadge?: 'IN' | 'OUT';
  statusLabel?: string;
  isUnpaid?: boolean;
  metaItems: BillMetaItem[];
  allowCopySwitch?: boolean;
  copyMode?: BillCopyMode;
  onCopyModeChange?: (mode: BillCopyMode) => void;
  paperSize: BillPaperSize;
  onPaperSizeChange: (size: BillPaperSize) => void;
  rows: InteractiveBillRow[];
  emptyText?: string;
  internalBanner?: string | null;
  paymentSummary?: string | null;
  discount?: BillDiscountConfig;
  totals: BillTotalItem[];
  error?: string | null;
  isLoading?: boolean;
  /** Called to execute browser print with the existing exact PDF/HTML layout */
  onQuickPrint: () => void | Promise<void>;
  printConfirm?: BillPrintConfirmOptions;
  /** Optional secondary compact action button in footer (e.g. Confirm Sale…) */
  extraFooterAction?: React.ReactNode;
  onClose: () => void;
}

function toNum(v: string | undefined | null): number {
  const n = Number(String(v ?? '').replace(/,/g, ''));
  return Number.isFinite(n) ? n : 0;
}

function fmtINR(value: number): string {
  return `₹${value.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

/**
 * Compact, viewport-fitted interactive bill view (IN & OUT bills).
 * Keeps header, meta strip, discount input, totals, and Quick Print pinned so
 * normal bills (1–8 rows) require zero scrolling. Only the items table scrolls
 * when row count exceeds available viewport height.
 */
export const InteractiveBillShell: React.FC<InteractiveBillShellProps> = ({
  title,
  documentCode,
  directionBadge,
  statusLabel,
  isUnpaid = false,
  metaItems,
  allowCopySwitch = false,
  copyMode = 'customer',
  onCopyModeChange,
  paperSize,
  onPaperSizeChange,
  rows,
  emptyText = 'No line items recorded yet.',
  internalBanner,
  paymentSummary,
  discount,
  totals,
  error,
  isLoading = false,
  onQuickPrint,
  printConfirm,
  extraFooterAction,
  onClose,
}) => {
  const [editingRowId, setEditingRowId] = useState<string | null>(null);
  const [editAmount, setEditAmount] = useState('');
  const [editReason, setEditReason] = useState('');
  const [editBusy, setEditBusy] = useState(false);
  const [editError, setEditError] = useState<string | null>(null);

  const [discountInput, setDiscountInput] = useState(discount?.currentDiscount ?? '0.00');
  const [discountReasonInput, setDiscountReasonInput] = useState(discount?.currentReason ?? '');
  const [discountBusy, setDiscountBusy] = useState(false);
  const [discountError, setDiscountError] = useState<string | null>(null);
  const [discountSuccess, setDiscountSuccess] = useState<string | null>(null);

  const [confirmOpen, setConfirmOpen] = useState(false);
  const [confirmBusy, setConfirmBusy] = useState(false);
  const [confirmError, setConfirmError] = useState<string | null>(null);
  const [completeJobChecked, setCompleteJobChecked] = useState(true);
  const [markHandedOverChecked, setMarkHandedOverChecked] = useState(true);

  useEffect(() => {
    setDiscountInput(discount?.currentDiscount ?? '0.00');
    setDiscountReasonInput(discount?.currentReason ?? '');
  }, [discount?.currentDiscount, discount?.currentReason]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !confirmBusy && !editBusy && !discountBusy) {
        if (confirmOpen) setConfirmOpen(false);
        else if (editingRowId) setEditingRowId(null);
        else onClose();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [confirmBusy, confirmOpen, discountBusy, editBusy, editingRowId, onClose]);

  const anyBusy = editBusy || discountBusy || confirmBusy;

  const baseGrossNum = discount
    ? toNum(discount.currentNetAmount) + toNum(discount.currentDiscount)
    : 0;
  const enteredDiscountNum = Math.max(0, toNum(discountInput));
  const previewNetNum = discount ? Math.max(0, baseGrossNum - enteredDiscountNum) : 0;
  const discountChanged = discount
    ? Math.abs(enteredDiscountNum - toNum(discount.currentDiscount)) >= 0.005 ||
      discountReasonInput.trim() !== (discount.currentReason ?? '').trim()
    : false;

  const handleApplyDiscount = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!discount || discount.disabled || discountBusy) return;
    setDiscountError(null);
    setDiscountSuccess(null);
    const parsedDisc = toNum(discountInput);
    if (!Number.isFinite(parsedDisc) || parsedDisc < 0) {
      setDiscountError('Discount cannot be negative.');
      return;
    }
    const nextNet = baseGrossNum - parsedDisc;
    if (nextNet < 0) {
      setDiscountError('Discount cannot exceed the gross bill amount.');
      return;
    }
    setDiscountBusy(true);
    try {
      await discount.onApply({
        discountAmount: parsedDisc.toFixed(2),
        discountReason: discountReasonInput.trim(),
        newNetAmount: nextNet.toFixed(2),
      });
      setDiscountSuccess('Discount updated.');
      window.setTimeout(() => setDiscountSuccess(null), 2200);
    } catch (err) {
      setDiscountError(err instanceof Error ? err.message : 'Could not update discount.');
    } finally {
      setDiscountBusy(false);
    }
  };

  const handleStartEdit = (row: InteractiveBillRow) => {
    setEditError(null);
    setEditingRowId(row.id);
    setEditAmount(row.editAmount ?? String(toNum(row.total).toFixed(2)));
    setEditReason('');
  };

  const handleSaveEdit = async (row: InteractiveBillRow) => {
    if (!row.onSaveEdit || editBusy) return;
    const parsed = toNum(editAmount);
    if (!Number.isFinite(parsed) || parsed <= 0) {
      setEditError('Enter a valid amount greater than zero.');
      return;
    }
    setEditBusy(true);
    setEditError(null);
    try {
      await row.onSaveEdit({
        amount: parsed.toFixed(2),
        reason: editReason.trim() || 'Bill item updated',
      });
      setEditingRowId(null);
      setEditReason('');
    } catch (err) {
      setEditError(err instanceof Error ? err.message : 'Could not update item.');
    } finally {
      setEditBusy(false);
    }
  };

  const handleQuickPrintClick = () => {
    if (printConfirm && (printConfirm.hasOpenJob || printConfirm.hasHandoverPending)) {
      setCompleteJobChecked(Boolean(printConfirm.hasOpenJob));
      setMarkHandedOverChecked(Boolean(printConfirm.hasHandoverPending));
      setConfirmError(null);
      setConfirmOpen(true);
      return;
    }
    void onQuickPrint();
  };

  const showOfficeCols = allowCopySwitch && copyMode === 'office';
  const totalColSpan = showOfficeCols ? 7 : 5;

  return (
    <div
      className="fixed inset-0 z-[70] flex items-center justify-center bg-black/55 p-2 sm:p-4 backdrop-blur-[1px]"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && !anyBusy) onClose();
      }}
    >
      <section
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className={`flex max-h-[92vh] w-full max-w-5xl flex-col overflow-hidden rounded-2xl border bg-white shadow-2xl dark:bg-zinc-900 ${
          isUnpaid
            ? 'border-red-300 dark:border-red-900/70'
            : 'border-[#e2d8ce] dark:border-zinc-800'
        }`}
      >
        {/* Pinned Compact Top Bar (~52px) */}
        <header
          className={`flex flex-wrap items-center justify-between gap-2 border-b px-4 py-2.5 ${
            isUnpaid
              ? 'border-red-200 bg-red-50/70 dark:border-red-900/60 dark:bg-red-950/25'
              : 'border-[#efe7df] bg-[#faf7f4] dark:border-zinc-800 dark:bg-zinc-950/60'
          }`}
        >
          <div className="flex min-w-0 items-center gap-2">
            <h2 className="truncate text-sm font-extrabold text-gray-950 dark:text-white">{title}</h2>
            <span className="shrink-0 rounded bg-white px-1.5 py-0.5 font-mono text-[10px] font-bold text-gray-600 ring-1 ring-gray-200 dark:bg-zinc-800 dark:text-gray-300 dark:ring-zinc-700">
              {documentCode}
            </span>
            {directionBadge && (
              <span
                className={`shrink-0 rounded-full px-2 py-0.5 text-[9px] font-extrabold ${
                  directionBadge === 'IN'
                    ? 'bg-sky-100 text-sky-800 dark:bg-sky-950/60 dark:text-sky-300'
                    : 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300'
                }`}
              >
                {directionBadge}
              </span>
            )}
            {statusLabel && (
              <span
                className={`shrink-0 rounded-full px-2 py-0.5 text-[9px] font-extrabold uppercase ${
                  isUnpaid
                    ? 'border border-red-300 bg-red-100 text-red-800 dark:border-red-800 dark:bg-red-950/60 dark:text-red-200'
                    : 'border border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300'
                }`}
              >
                {statusLabel}
              </span>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
            {allowCopySwitch && onCopyModeChange && (
              <div
                role="group"
                aria-label="Bill copy"
                className="inline-flex rounded-lg border border-gray-200 bg-white p-0.5 dark:border-zinc-700 dark:bg-zinc-800"
              >
                {(['customer', 'office'] as const).map((mode) => (
                  <button
                    key={mode}
                    type="button"
                    aria-pressed={copyMode === mode}
                    onClick={() => onCopyModeChange(mode)}
                    className={`rounded-md px-2 py-1 text-[10px] font-bold transition cursor-pointer ${
                      copyMode === mode
                        ? 'bg-[#18181b] text-white dark:bg-white dark:text-black'
                        : 'text-gray-600 dark:text-gray-300'
                    }`}
                  >
                    {mode === 'customer' ? 'Customer' : 'Office'}
                  </button>
                ))}
              </div>
            )}

            <div
              role="group"
              aria-label="Paper size"
              className="inline-flex rounded-lg border border-gray-200 bg-white p-0.5 dark:border-zinc-700 dark:bg-zinc-800"
            >
              {(['A5', 'A4'] as const).map((size) => (
                <button
                  key={size}
                  type="button"
                  aria-pressed={paperSize === size}
                  onClick={() => onPaperSizeChange(size)}
                  className={`rounded-md px-2 py-1 text-[10px] font-bold transition cursor-pointer ${
                    paperSize === size
                      ? 'bg-[var(--theme-primary)] text-white'
                      : 'text-gray-600 dark:text-gray-300'
                  }`}
                >
                  {size}
                </button>
              ))}
            </div>

            <button
              type="button"
              disabled={isLoading || anyBusy}
              onClick={handleQuickPrintClick}
              className="inline-flex h-7 items-center gap-1 rounded-lg bg-[#18181b] px-3 text-[11px] font-bold text-white hover:bg-black disabled:opacity-40 dark:bg-white dark:text-black cursor-pointer"
            >
              <Printer className="h-3.5 w-3.5" />
              Quick Print
            </button>
            <button
              type="button"
              aria-label="Close bill"
              disabled={anyBusy}
              onClick={onClose}
              className="rounded-lg p-1.5 text-gray-500 hover:bg-gray-200/70 dark:hover:bg-zinc-800 cursor-pointer"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </header>

        {/* Optional Internal Banner for Office Copy */}
        {showOfficeCols && internalBanner && (
          <div className="border-b border-amber-200 bg-amber-50 px-4 py-1 text-[10px] font-extrabold tracking-wide text-amber-900 dark:border-amber-900/60 dark:bg-amber-950/40 dark:text-amber-200">
            {internalBanner}
          </div>
        )}

        {/* Compact Meta Strip (~40px) */}
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b border-[#f0eae4] bg-white px-4 py-2 text-[11px] dark:border-zinc-800 dark:bg-zinc-900">
          {metaItems.map((item) => (
            <div key={item.label} className="flex items-center gap-1 min-w-0">
              <span className="font-semibold text-gray-400">{item.label}:</span>
              <span className="truncate font-bold text-gray-900 dark:text-gray-100">{item.value}</span>
            </div>
          ))}
        </div>

        {/* Inline error banner */}
        {error && (
          <div role="alert" className="mx-4 mt-2 rounded-lg border border-red-200 bg-red-50 px-3 py-1.5 text-xs font-medium text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
            {error}
          </div>
        )}

        {/* Scrollable Items Area (scrolls ONLY when rows exceed viewport) */}
        <div className="min-h-0 flex-1 overflow-y-auto px-4 py-2">
          {isLoading ? (
            <p role="status" className="py-8 text-center text-xs text-gray-500">Loading bill…</p>
          ) : (
            <div className="overflow-x-auto rounded-xl border border-[#ebe3da] dark:border-zinc-800">
              <table className="w-full border-collapse text-left text-xs">
                <thead className="sticky top-0 z-10 bg-[#faf7f4] text-[10px] font-bold uppercase tracking-wide text-gray-500 dark:bg-zinc-950 dark:text-gray-400">
                  <tr>
                    <th className="w-9 px-2.5 py-1.5 text-center">#</th>
                    <th className="px-2.5 py-1.5">Description</th>
                    <th className="w-16 px-2.5 py-1.5 text-right">Qty</th>
                    <th className="w-24 px-2.5 py-1.5 text-right">Rate</th>
                    {showOfficeCols && <th className="w-24 px-2.5 py-1.5 text-right">Cost</th>}
                    {showOfficeCols && <th className="w-24 px-2.5 py-1.5 text-right">Profit</th>}
                    <th className="w-28 px-2.5 py-1.5 text-right">Total</th>
                    {rows.some((r) => r.canEdit) && <th className="w-16 px-2.5 py-1.5 text-right">Edit</th>}
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#f2ebe4] dark:divide-zinc-800">
                  {rows.length === 0 ? (
                    <tr>
                      <td colSpan={totalColSpan + (rows.some((r) => r.canEdit) ? 1 : 0)} className="px-3 py-6 text-center text-xs text-gray-500">
                        {emptyText}
                      </td>
                    </tr>
                  ) : (
                    rows.map((row) => {
                      const isEditing = editingRowId === row.id;
                      const hasEditCol = rows.some((r) => r.canEdit);
                      return (
                        <React.Fragment key={row.id}>
                          <tr className={`hover:bg-[#faf8f5] dark:hover:bg-zinc-800/40 ${row.strikethrough ? 'opacity-50 line-through' : ''}`}>
                            <td className="px-2.5 py-1.5 text-center text-[11px] text-gray-400 tabular-nums">{row.sn}</td>
                            <td className="px-2.5 py-1.5">
                              <div className="flex flex-wrap items-center gap-1.5">
                                <span className="font-semibold text-gray-900 dark:text-gray-100">{row.description}</span>
                                {row.badge && (
                                  <span className="rounded-full border border-[#e2d8ce] bg-[#faf7f4] px-1.5 py-0.5 text-[9px] font-bold text-gray-600 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-300">
                                    {row.badge}
                                  </span>
                                )}
                              </div>
                              {row.subtext && <div className="text-[10px] text-gray-400">{row.subtext}</div>}
                            </td>
                            <td className="px-2.5 py-1.5 text-right tabular-nums text-gray-700 dark:text-gray-300">{row.qty}</td>
                            <td className="px-2.5 py-1.5 text-right tabular-nums text-gray-700 dark:text-gray-300">{row.rate}</td>
                            {showOfficeCols && <td className="px-2.5 py-1.5 text-right tabular-nums text-gray-600 dark:text-gray-400">{row.officeCost ?? '—'}</td>}
                            {showOfficeCols && <td className="px-2.5 py-1.5 text-right tabular-nums font-semibold text-emerald-700 dark:text-emerald-400">{row.officeProfit ?? '—'}</td>}
                            <td className="px-2.5 py-1.5 text-right font-bold tabular-nums text-gray-950 dark:text-white">{row.total}</td>
                            {hasEditCol && (
                              <td className="px-2.5 py-1.5 text-right">
                                {row.canEdit && row.onSaveEdit && !row.strikethrough && (
                                  <button
                                    type="button"
                                    aria-label={`Edit ${row.description}`}
                                    disabled={anyBusy}
                                    onClick={() => (isEditing ? setEditingRowId(null) : handleStartEdit(row))}
                                    className="inline-flex h-6 w-6 items-center justify-center rounded-md border border-[#e2d8ce] text-gray-600 hover:bg-gray-100 disabled:opacity-40 dark:border-zinc-700 dark:text-gray-300 dark:hover:bg-zinc-800 cursor-pointer"
                                  >
                                    <Pencil className="h-3 w-3" />
                                  </button>
                                )}
                              </td>
                            )}
                          </tr>
                          {isEditing && (
                            <tr className="bg-amber-50/60 dark:bg-amber-950/20">
                              <td colSpan={totalColSpan + (hasEditCol ? 1 : 0)} className="px-3 py-2">
                                <div className="flex flex-wrap items-center gap-2 text-xs">
                                  <label className="flex items-center gap-1 font-semibold text-gray-700 dark:text-gray-200">
                                    <span>Amount</span>
                                    <input
                                      type="number"
                                      min="0.01"
                                      step="0.01"
                                      value={editAmount}
                                      onChange={(e) => setEditAmount(e.target.value)}
                                      className="h-7 w-28 rounded border border-gray-300 bg-white px-2 text-xs font-mono dark:border-zinc-700 dark:bg-zinc-900"
                                    />
                                  </label>
                                  <label className="flex min-w-[140px] flex-1 items-center gap-1 font-semibold text-gray-700 dark:text-gray-200">
                                    <span>Reason</span>
                                    <input
                                      type="text"
                                      maxLength={500}
                                      placeholder="Optional reason"
                                      value={editReason}
                                      onChange={(e) => setEditReason(e.target.value)}
                                      className="h-7 w-full rounded border border-gray-300 bg-white px-2 text-xs dark:border-zinc-700 dark:bg-zinc-900"
                                    />
                                  </label>
                                  <button
                                    type="button"
                                    disabled={editBusy}
                                    onClick={() => void handleSaveEdit(row)}
                                    className="inline-flex h-7 items-center gap-1 rounded bg-[#18181b] px-2.5 text-[11px] font-bold text-white disabled:opacity-40 cursor-pointer"
                                  >
                                    <Check className="h-3 w-3" />
                                    {editBusy ? 'Saving…' : 'Save'}
                                  </button>
                                  <button
                                    type="button"
                                    disabled={editBusy}
                                    onClick={() => setEditingRowId(null)}
                                    className="h-7 rounded border border-gray-300 bg-white px-2.5 text-[11px] font-semibold text-gray-700 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-200 cursor-pointer"
                                  >
                                    Cancel
                                  </button>
                                </div>
                                {editError && <p role="alert" className="mt-1 text-[11px] font-semibold text-red-600">{editError}</p>}
                              </td>
                            </tr>
                          )}
                        </React.Fragment>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>
          )}
        </div>

        {/* Pinned Bottom Footer (~92px) */}
        <footer
          className={`flex flex-col gap-2 border-t px-4 py-2.5 sm:flex-row sm:items-end sm:justify-between ${
            isUnpaid
              ? 'border-red-200 bg-red-50/50 dark:border-red-900/60 dark:bg-red-950/20'
              : 'border-[#efe7df] bg-[#faf7f4] dark:border-zinc-800 dark:bg-zinc-950/60'
          }`}
        >
          {/* Left: Inline Discount Control + Payment Refs */}
          <div className="min-w-0 flex-1 space-y-1.5">
            {discount && (
              <form onSubmit={(e) => void handleApplyDiscount(e)} className="flex flex-wrap items-end gap-1.5 text-[11px]">
                <label className="flex flex-col gap-0.5 font-semibold text-gray-600 dark:text-gray-300">
                  <span>Discount (₹)</span>
                  <input
                    type="number"
                    min="0"
                    step="0.01"
                    disabled={discount.disabled || discountBusy}
                    value={discountInput}
                    onChange={(e) => { setDiscountInput(e.target.value); setDiscountError(null); setDiscountSuccess(null); }}
                    className="h-7 w-24 rounded-md border border-gray-300 bg-white px-2 text-xs font-mono disabled:opacity-50 dark:border-zinc-700 dark:bg-zinc-900"
                  />
                </label>
                <label className="flex min-w-[120px] flex-1 max-w-[200px] flex-col gap-0.5 font-semibold text-gray-600 dark:text-gray-300">
                  <span>Reason (optional)</span>
                  <input
                    type="text"
                    maxLength={500}
                    disabled={discount.disabled || discountBusy}
                    placeholder="Bill discount"
                    value={discountReasonInput}
                    onChange={(e) => setDiscountReasonInput(e.target.value)}
                    className="h-7 w-full rounded-md border border-gray-300 bg-white px-2 text-xs disabled:opacity-50 dark:border-zinc-700 dark:bg-zinc-900"
                  />
                </label>
                <button
                  type="submit"
                  disabled={discount.disabled || discountBusy || !discountChanged}
                  className="h-7 rounded-md bg-[var(--theme-primary)] px-2.5 text-[11px] font-bold text-white disabled:opacity-40 cursor-pointer"
                >
                  {discountBusy ? 'Saving…' : 'Apply Discount'}
                </button>
                {discountChanged && !discount.disabled && (
                  <span className="pb-1 text-[10px] font-semibold text-gray-500 tabular-nums">
                    → {discount.netLabel ?? 'Net'} {fmtINR(previewNetNum)}
                  </span>
                )}
              </form>
            )}
            {discountError && <p role="alert" className="text-[10px] font-semibold text-red-600">{discountError}</p>}
            {discountSuccess && <p role="status" className="text-[10px] font-semibold text-emerald-700 dark:text-emerald-400">{discountSuccess}</p>}
            {discount?.disabled && discount.disabledHint && (
              <p className="text-[10px] text-gray-500">{discount.disabledHint}</p>
            )}
            <div className="flex flex-wrap items-center gap-2">
              {paymentSummary && (
                <p className="truncate text-[10px] text-gray-500 dark:text-gray-400">{paymentSummary}</p>
              )}
              {extraFooterAction}
            </div>
          </div>

          {/* Right: Compact Totals Strip */}
          <div className="flex flex-wrap items-center justify-end gap-x-3 gap-y-1 text-right">
            {totals.map((item) => (
              <div
                key={item.label}
                className={`rounded-lg px-2 py-1 ${
                  item.danger
                    ? 'border border-red-300 bg-red-100/80 dark:border-red-800 dark:bg-red-950/50'
                    : item.emphasize
                      ? 'border border-[#dfd4c8] bg-white dark:border-zinc-700 dark:bg-zinc-900'
                      : ''
                }`}
              >
                <div className={`text-[9px] font-bold uppercase ${item.danger ? 'text-red-700 dark:text-red-300' : 'text-gray-400'}`}>
                  {item.label}
                </div>
                <div
                  className={`tabular-nums ${
                    item.danger
                      ? 'text-xs font-extrabold text-red-800 dark:text-red-200'
                      : item.emphasize
                        ? 'text-sm font-extrabold text-gray-950 dark:text-white'
                        : 'text-xs font-bold text-gray-800 dark:text-gray-200'
                  }`}
                >
                  {item.value}
                </div>
              </div>
            ))}
          </div>
        </footer>
      </section>

      {/* Shared Print Confirmation Prompt ("Is this work complete?" + default-ticked Handover) */}
      {confirmOpen && printConfirm && (
        <div
          className="fixed inset-0 z-[85] flex items-center justify-center bg-black/60 p-3"
          role="presentation"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget && !confirmBusy) setConfirmOpen(false);
          }}
        >
          <section
            role="dialog"
            aria-modal="true"
            aria-label="Is this work complete?"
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
                  <span>{printConfirm.jobLabel ?? 'Mark job as Completed'}</span>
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
                    await onQuickPrint();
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
                  void onQuickPrint();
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

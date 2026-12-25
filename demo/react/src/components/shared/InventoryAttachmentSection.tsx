import React, { useEffect, useMemo, useRef, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { ChevronDown, Package, Plus, Search, X } from 'lucide-react';
import {
  CreateInventoryProductInput,
  inventoryApi,
  InventoryPriceType,
  InventoryProduct,
  RecordStockInInput,
} from '../../api/inventoryApi';
import { useInventoryProducts } from '../../api/inventoryQueries';
import { queryKeys } from '../../api/queryKeys';

export interface InventoryAttachmentState {
  productId: string;
  quantity: string;
  priceType: InventoryPriceType;
  fittingCharge: string;
  selectedProduct?: InventoryProduct | null;
}

export const EMPTY_INVENTORY_ATTACHMENT: InventoryAttachmentState = {
  productId: '',
  quantity: '1',
  priceType: 'PURCHASE',
  fittingCharge: '0.00',
  selectedProduct: null,
};

function parseScaledDecimal(raw: string): { value: bigint; scale: number } | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;
  const match = /^([+-])?(?:(\d+)(?:\.(\d*))?|\.(\d+))$/.exec(trimmed);
  if (!match) return null;
  const sign = match[1] === '-' ? -1n : 1n;
  const whole = match[2] ?? '0';
  const frac = match[3] ?? match[4] ?? '';
  return {
    value: sign * BigInt(`${whole}${frac || ''}` || '0'),
    scale: frac.length,
  };
}

function pow10(exp: number): bigint {
  let result = 1n;
  for (let i = 0; i < exp; i += 1) result *= 10n;
  return result;
}

function roundHalfUpTo2Decimals(scaled: bigint, scale: number): bigint {
  if (scale <= 2) return scaled * pow10(2 - scale);
  const divisor = pow10(scale - 2);
  const half = divisor / 2n;
  return scaled >= 0n ? (scaled + half) / divisor : -((-scaled + half) / divisor);
}

function formatCents(cents: bigint): string {
  const negative = cents < 0n;
  const abs = negative ? -cents : cents;
  const whole = abs / 100n;
  const frac = String(abs % 100n).padStart(2, '0');
  return `${negative ? '-' : ''}${whole}.${frac}`;
}

export function computeInventoryTotal(
  product: InventoryProduct | undefined,
  quantity: string,
  priceType: InventoryPriceType,
  fittingCharge: string,
): {
  unitPrice: number;
  qtyNum: number;
  fittingNum: number;
  totalStr: string | null;
  stockError: string | null;
} {
  if (!product) {
    return { unitPrice: 0, qtyNum: 0, fittingNum: 0, totalStr: null, stockError: null };
  }
  const unitPriceRaw = priceType === 'RETAIL' ? product.retail_price : product.purchase_price;
  const unitPrice = Number(unitPriceRaw);
  const qtyNum = Number(quantity);
  const fittingRaw = fittingCharge.trim() === '' ? '0' : fittingCharge;
  const fittingNum = Number(fittingRaw);
  const parsedQty = parseScaledDecimal(quantity);
  const parsedUnit = parseScaledDecimal(unitPriceRaw);
  const parsedFitting = parseScaledDecimal(fittingRaw);
  const parsedAvail = parseScaledDecimal(product.stock_qty);

  let stockError: string | null = null;
  if (!parsedQty || !Number.isFinite(qtyNum) || parsedQty.value <= 0n) {
    stockError = 'Quantity must be greater than 0.';
  } else if (
    parsedAvail
      ? parsedQty.value * pow10(Math.max(parsedQty.scale, parsedAvail.scale) - parsedQty.scale) >
        parsedAvail.value * pow10(Math.max(parsedQty.scale, parsedAvail.scale) - parsedAvail.scale)
      : qtyNum > Number(product.stock_qty)
  ) {
    stockError = `Insufficient stock (available ${product.stock_qty} ${product.unit}).`;
  } else if (!parsedFitting || !Number.isFinite(fittingNum) || parsedFitting.value < 0n) {
    stockError = 'Fitting charge cannot be negative.';
  }

  if (stockError || !parsedQty || !parsedUnit || !parsedFitting) {
    return { unitPrice, qtyNum, fittingNum, totalStr: null, stockError };
  }
  const productScale = parsedQty.scale + parsedUnit.scale;
  const targetScale = Math.max(2, productScale, parsedFitting.scale);
  const scaledProduct = (parsedQty.value * parsedUnit.value) * pow10(targetScale - productScale);
  const scaledFitting = parsedFitting.value * pow10(targetScale - parsedFitting.scale);
  const totalCents = roundHalfUpTo2Decimals(scaledProduct + scaledFitting, targetScale);
  if (totalCents <= 0n) {
    return {
      unitPrice,
      qtyNum,
      fittingNum,
      totalStr: null,
      stockError: 'Computed total must be greater than ₹0.00.',
    };
  }
  return {
    unitPrice,
    qtyNum,
    fittingNum,
    totalStr: formatCents(totalCents),
    stockError: null,
  };
}

interface Props {
  companyId: string;
  userId: string;
  branchId: string;
  value: InventoryAttachmentState;
  onChange: (next: InventoryAttachmentState) => void;
  disabled?: boolean;
  idPrefix?: string;
}

export const InventoryAttachmentSection: React.FC<Props> = ({
  companyId,
  userId,
  branchId,
  value,
  onChange,
  disabled = false,
  idPrefix = 'inv-attach',
}) => {
  const [search, setSearch] = useState('');
  const [dropdownOpen, setDropdownOpen] = useState(false);
  const [cachedProduct, setCachedProduct] = useState<InventoryProduct | null>(
    value.selectedProduct ?? null,
  );
  const [quickAddOpen, setQuickAddOpen] = useState(false);
  const [newName, setNewName] = useState('');
  const [newUnit, setNewUnit] = useState('pcs');
  const [newPurchasePrice, setNewPurchasePrice] = useState('');
  const [newRetailPrice, setNewRetailPrice] = useState('');
  const [newOpeningStock, setNewOpeningStock] = useState('1');
  const [stockInOpen, setStockInOpen] = useState(false);
  const [stockInQty, setStockInQty] = useState('1');
  const queryClient = useQueryClient();
  const createProductMutation = useMutation({
    mutationFn: (input: CreateInventoryProductInput) => inventoryApi.createProduct(input),
    onSuccess: async () => {
      await queryClient.invalidateQueries({
        queryKey: queryKeys.inventory.base(userId, companyId),
      });
    },
  });
  const recordStockInMutation = useMutation({
    mutationFn: ({ productId, input }: { productId: string; input: RecordStockInInput }) =>
      inventoryApi.recordStockIn(productId, input),
    onSuccess: async () => {
      await queryClient.invalidateQueries({
        queryKey: queryKeys.inventory.base(userId, companyId),
      });
    },
  });
  const containerRef = useRef<HTMLDivElement>(null);

  const productsQuery = useInventoryProducts(
    userId,
    {
      companyId,
      branchId,
      search: search.trim() || undefined,
      isActive: true,
      page: 1,
    },
    { enabled: Boolean(companyId && userId && branchId) },
  );

  const products = useMemo(
    () => productsQuery.data?.results ?? [],
    [productsQuery.data?.results],
  );

  const selectedProduct = useMemo(
    () =>
      products.find((item) => item.id === value.productId) ??
      (cachedProduct?.id === value.productId ? cachedProduct : undefined) ??
      (value.selectedProduct?.id === value.productId ? value.selectedProduct : undefined),
    [products, value.productId, cachedProduct, value.selectedProduct],
  );

  const calc = useMemo(
    () =>
      computeInventoryTotal(
        selectedProduct,
        value.quantity,
        value.priceType,
        value.fittingCharge,
      ),
    [selectedProduct, value.quantity, value.priceType, value.fittingCharge],
  );

  useEffect(() => {
    const onPointerDown = (event: MouseEvent) => {
      if (
        containerRef.current &&
        !containerRef.current.contains(event.target as Node)
      ) {
        setDropdownOpen(false);
      }
    };
    document.addEventListener('mousedown', onPointerDown);
    return () => document.removeEventListener('mousedown', onPointerDown);
  }, []);

  const handleSelectProduct = (product: InventoryProduct) => {
    setDropdownOpen(false);
    setSearch('');
    setCachedProduct(product);
    onChange({
      productId: product.id,
      quantity: '1',
      priceType: 'PURCHASE',
      fittingCharge: product.default_fitting_charge ?? '0.00',
      selectedProduct: product,
    });
  };

  return (
    <div
      ref={containerRef}
      className="rounded-2xl border-[1.5px] border-white/85 bg-white/70 p-3.5 shadow-[inset_0_1px_1.5px_rgba(255,255,255,0.95),0_6px_20px_rgba(15,23,42,0.06)] backdrop-blur-xl dark:border-white/15 dark:bg-zinc-900/70"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="inline-flex items-center gap-1.5 text-[11px] font-extrabold uppercase tracking-wider text-gray-800 dark:text-gray-100">
          <span className="flex h-6 w-6 items-center justify-center rounded-lg bg-[var(--theme-primary-soft)] text-[var(--theme-primary)]">
            <Package className="h-3.5 w-3.5" />
          </span>
          Attach Product (Optional)
        </span>
        {selectedProduct && (
          <button
            type="button"
            disabled={disabled}
            onClick={() => {
              setSearch('');
              setCachedProduct(null);
              onChange(EMPTY_INVENTORY_ATTACHMENT);
            }}
            className="inline-flex items-center gap-1 rounded-lg border border-[#e2d8ce] px-2 py-1 text-[11px] font-bold text-gray-700 hover:bg-gray-50 disabled:opacity-40 dark:border-zinc-700 dark:text-gray-200 dark:hover:bg-zinc-900"
          >
            <X className="h-3 w-3" />
            Detach / Manual
          </button>
        )}
      </div>

      {!selectedProduct ? (
        <div className="relative mt-2">
          <div className="relative flex items-center">
            <Search className="pointer-events-none absolute left-2.5 h-3.5 w-3.5 text-gray-400" />
            <input
              id={`${idPrefix}-product`}
              type="text"
              role="combobox"
              aria-label="Inventory product"
              aria-expanded={dropdownOpen}
              aria-autocomplete="list"
              disabled={disabled}
              value={search}
              onFocus={() => setDropdownOpen(true)}
              onChange={(e) => {
                setSearch(e.target.value);
                setDropdownOpen(true);
              }}
              placeholder={
                productsQuery.isPending
                  ? 'Loading branch products…'
                  : 'Search & select branch product (leave empty for manual)…'
              }
              className="h-10 w-full rounded-xl border border-white/85 bg-white/90 pl-8 pr-8 text-xs font-medium text-gray-900 shadow-[inset_0_1px_1px_rgba(255,255,255,0.9)] outline-none focus:border-[var(--theme-primary)] focus:ring-2 focus:ring-[var(--theme-primary)]/15 dark:border-white/15 dark:bg-zinc-950/80 dark:text-white"
            />
            <button
              type="button"
              tabIndex={-1}
              aria-label="Toggle product list"
              disabled={disabled}
              onClick={() => setDropdownOpen((open) => !open)}
              className="absolute right-2 text-gray-400 hover:text-gray-600"
            >
              <ChevronDown className="h-3.5 w-3.5" />
            </button>
          </div>

          {dropdownOpen && (
            <div
              role="listbox"
              aria-label="Branch inventory products"
              className="relative z-20 mt-1.5 max-h-52 overflow-y-auto overscroll-contain rounded-2xl border border-white/90 bg-white/95 p-1.5 shadow-[inset_0_1px_1px_rgba(255,255,255,0.95),0_12px_28px_rgba(15,23,42,0.14)] backdrop-blur-2xl dark:border-white/15 dark:bg-zinc-900/95"
            >
              {productsQuery.isPending && (
                <div className="px-3 py-2 text-xs text-gray-500">
                  Searching branch products…
                </div>
              )}
              {!productsQuery.isPending && products.length === 0 && (
                <div className="px-3 py-2 text-xs text-gray-500">
                  No matching active products in this branch.
                </div>
              )}
              {products.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  role="option"
                  aria-selected={value.productId === item.id}
                  onClick={() => handleSelectProduct(item)}
                  className="flex min-h-10 w-full flex-col gap-0.5 rounded-xl px-3 py-2 text-left text-xs hover:bg-[var(--theme-primary-subtle)] sm:flex-row sm:items-center sm:justify-between sm:gap-2"
                >
                  <span className="min-w-0 break-words font-semibold text-gray-900 dark:text-white">
                    {item.name}
                    {item.sku ? ` (${item.sku})` : ''}
                  </span>
                  <span className="shrink-0 text-[11px] text-gray-500 dark:text-gray-400">
                    Stock: {item.stock_qty} {item.unit} · ₹{item.purchase_price}
                  </span>
                </button>
              ))}
              {!disabled && branchId && (
                <div className="mt-1 border-t border-[#efe7df] pt-1 dark:border-zinc-800">
                  <button
                    type="button"
                    onClick={() => {
                      createProductMutation.reset();
                      setNewName(search.trim());
                      setDropdownOpen(false);
                      setQuickAddOpen(true);
                    }}
                    className="flex w-full items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-left text-[11px] font-bold text-[var(--theme-primary)] hover:bg-[var(--theme-primary-subtle)] cursor-pointer"
                  >
                    <Plus className="h-3.5 w-3.5" /> Add new product to branch{search.trim() ? ` (“${search.trim()}”)` : ''}
                  </button>
                </div>
              )}
            </div>
          )}
          {quickAddOpen && !disabled && branchId && (
            <div className="mt-2 space-y-2 rounded-lg border border-[var(--theme-primary)]/40 bg-white p-2.5 dark:bg-zinc-900">
              <div className="flex items-center justify-between text-[11px] font-bold text-gray-900 dark:text-white">
                <span>Quick Add Branch Inventory Product</span>
                <button type="button" onClick={() => setQuickAddOpen(false)} className="text-[10px] text-gray-500 hover:text-gray-800 cursor-pointer">Cancel</button>
              </div>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <input
                  type="text"
                  aria-label="New product name"
                  placeholder="Product name *"
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  className="h-8 rounded-lg border border-[#e2d8ce] bg-white px-2 text-xs dark:border-zinc-700 dark:bg-zinc-950"
                />
                <select
                  aria-label="Product unit"
                  value={newUnit}
                  onChange={(e) => setNewUnit(e.target.value)}
                  className="h-8 rounded-lg border border-[#e2d8ce] bg-white px-2 text-xs dark:border-zinc-700 dark:bg-zinc-950"
                >
                  {['pcs', 'ltr', 'set', 'box', 'kg', 'mtr', 'pair', 'pack'].map((u) => (
                    <option key={u} value={u}>
                      {u}
                    </option>
                  ))}
                </select>
                <input
                  type="number"
                  min="0.01"
                  step="0.01"
                  aria-label="Purchase price"
                  placeholder="Purchase price (₹) *"
                  value={newPurchasePrice}
                  onChange={(e) => setNewPurchasePrice(e.target.value)}
                  className="h-8 rounded-lg border border-[#e2d8ce] bg-white px-2 text-xs dark:border-zinc-700 dark:bg-zinc-950"
                />
                <input
                  type="number"
                  min="0.01"
                  step="0.01"
                  aria-label="Retail price"
                  placeholder="Retail price (₹) *"
                  value={newRetailPrice}
                  onChange={(e) => setNewRetailPrice(e.target.value)}
                  className="h-8 rounded-lg border border-[#e2d8ce] bg-white px-2 text-xs dark:border-zinc-700 dark:bg-zinc-950"
                />
                <input
                  type="number"
                  min="0"
                  step="0.01"
                  aria-label="Opening stock"
                  placeholder="Opening stock qty"
                  value={newOpeningStock}
                  onChange={(e) => setNewOpeningStock(e.target.value)}
                  className="h-8 rounded-lg border border-[#e2d8ce] bg-white px-2 text-xs dark:border-zinc-700 dark:bg-zinc-950"
                />
                <button
                  type="button"
                  disabled={createProductMutation.isPending || !newName.trim() || !newPurchasePrice || !newRetailPrice}
                  onClick={async () => {
                    try {
                      const created = await createProductMutation.mutateAsync({
                        company_id: companyId,
                        branch_id: branchId,
                        name: newName.trim(),
                        unit: newUnit.trim() || 'pcs',
                        purchase_price: newPurchasePrice,
                        retail_price: newRetailPrice,
                        ...(newOpeningStock.trim() ? { opening_stock: newOpeningStock.trim() } : {}),
                      });
                      setQuickAddOpen(false);
                      setNewName('');
                      setNewPurchasePrice('');
                      setNewRetailPrice('');
                      handleSelectProduct(created);
                    } catch {
                      // error shown below
                    }
                  }}
                  className="h-8 rounded-lg bg-[#18181b] px-3 text-xs font-bold text-white disabled:opacity-50 dark:bg-white dark:text-black cursor-pointer"
                >
                  {createProductMutation.isPending ? 'Creating…' : 'Create & Select'}
                </button>
              </div>
              {createProductMutation.isError && (
                <p role="alert" className="text-[11px] font-semibold text-red-600">
                  {createProductMutation.error instanceof Error ? createProductMutation.error.message : 'Could not create product.'}
                </p>
              )}
            </div>
          )}
        </div>
      ) : (
        <div className="mt-2.5 space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-[var(--theme-primary-subtle)] px-2.5 py-2 text-xs">
            <span className="font-bold text-gray-950 dark:text-white">
              {selectedProduct.name}
              {selectedProduct.sku ? ` (${selectedProduct.sku})` : ''}
            </span>
            <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[10px] font-bold text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300">
              Available: {selectedProduct.stock_qty} {selectedProduct.unit}
            </span>
          </div>

          {/* Price Tier Segmented Toggle */}
          <div className="grid grid-cols-2 gap-2">
            <button
              type="button"
              disabled={disabled}
              aria-pressed={value.priceType === 'PURCHASE'}
              onClick={() => onChange({ ...value, priceType: 'PURCHASE' })}
              className={`rounded-lg border px-2.5 py-2 text-left text-xs transition ${
                value.priceType === 'PURCHASE'
                  ? 'border-[var(--theme-primary)] bg-[var(--theme-primary-soft)] font-bold text-gray-950 dark:text-white'
                  : 'border-[#e2d8ce] bg-white text-gray-600 dark:border-zinc-700 dark:bg-zinc-900 dark:text-gray-300'
              }`}
            >
              <div className="text-[10px] uppercase tracking-wider">Purchase Price</div>
              <div className="mt-0.5 font-extrabold tabular-nums">
                ₹{selectedProduct.purchase_price}
              </div>
            </button>
            <button
              type="button"
              disabled={disabled}
              aria-pressed={value.priceType === 'RETAIL'}
              onClick={() => onChange({ ...value, priceType: 'RETAIL' })}
              className={`rounded-lg border px-2.5 py-2 text-left text-xs transition ${
                value.priceType === 'RETAIL'
                  ? 'border-[var(--theme-primary)] bg-[var(--theme-primary-soft)] font-bold text-gray-950 dark:text-white'
                  : 'border-[#e2d8ce] bg-white text-gray-600 dark:border-zinc-700 dark:bg-zinc-900 dark:text-gray-300'
              }`}
            >
              <div className="text-[10px] uppercase tracking-wider">Retail Price</div>
              <div className="mt-0.5 font-extrabold tabular-nums">
                ₹{selectedProduct.retail_price}
              </div>
            </button>
          </div>

          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            <label className="flex flex-col gap-1 text-[11px] font-bold text-gray-600 dark:text-gray-300">
              <span>Quantity ({selectedProduct.unit}) *</span>
              <input
                id={`${idPrefix}-qty`}
                type="number"
                min="0.01"
                step="0.01"
                required
                disabled={disabled}
                value={value.quantity}
                onChange={(e) => onChange({ ...value, quantity: e.target.value })}
                className="h-9 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-xs font-medium text-gray-900 dark:border-zinc-700 dark:bg-zinc-900 dark:text-white"
              />
            </label>
            <label className="flex flex-col gap-1 text-[11px] font-bold text-gray-600 dark:text-gray-300">
              <span>Fitting Charge (Optional, ₹)</span>
              <input
                id={`${idPrefix}-fitting`}
                type="number"
                min="0"
                step="0.01"
                disabled={disabled}
                value={value.fittingCharge}
                onChange={(e) => onChange({ ...value, fittingCharge: e.target.value })}
                className="h-9 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-xs font-medium text-gray-900 dark:border-zinc-700 dark:bg-zinc-900 dark:text-white"
              />
            </label>
          </div>

          {calc.stockError && (
            <div className="space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p role="alert" className="text-[11px] font-bold text-red-600">
                  {calc.stockError}
                </p>
                {!disabled && selectedProduct && (
                  <button
                    type="button"
                    onClick={() => {
                      recordStockInMutation.reset();
                      setStockInOpen((prev) => !prev);
                    }}
                    className="inline-flex h-7 items-center gap-1 rounded-md border border-[#e2d8ce] bg-white px-2 text-[10px] font-bold text-gray-800 hover:bg-gray-50 dark:border-zinc-700 dark:bg-zinc-950 dark:text-gray-200 cursor-pointer"
                  >
                    <Plus className="h-3 w-3" /> {stockInOpen ? 'Hide Stock-In' : 'Quick Stock-In'}
                  </button>
                )}
              </div>
              {stockInOpen && selectedProduct && (
                <div className="flex flex-wrap items-end gap-2 rounded-lg border border-[#e2d8ce] bg-white p-2 dark:border-zinc-700 dark:bg-zinc-950">
                  <label className="flex flex-col gap-0.5 text-[10px] font-bold text-gray-600 dark:text-gray-300">
                    <span>Add stock ({selectedProduct.unit}) *</span>
                    <input
                      type="number"
                      min="0.01"
                      step="0.01"
                      aria-label="Stock-in quantity"
                      value={stockInQty}
                      onChange={(e) => setStockInQty(e.target.value)}
                      className="h-8 w-28 rounded-lg border border-[#e2d8ce] bg-white px-2 text-xs dark:border-zinc-700 dark:bg-zinc-900"
                    />
                  </label>
                  <button
                    type="button"
                    disabled={recordStockInMutation.isPending || !stockInQty || Number(stockInQty) <= 0}
                    onClick={async () => {
                      try {
                        await recordStockInMutation.mutateAsync({
                          productId: selectedProduct.id,
                          input: { company_id: companyId, quantity: stockInQty },
                        });
                        const nextStock = (Number(selectedProduct.stock_qty) + Number(stockInQty)).toFixed(2);
                        const updated = { ...selectedProduct, stock_qty: nextStock };
                        setCachedProduct(updated);
                        onChange({ ...value, selectedProduct: updated });
                        setStockInOpen(false);
                      } catch {
                        // error shown below
                      }
                    }}
                    className="h-8 rounded-lg bg-[#18181b] px-3 text-xs font-bold text-white disabled:opacity-50 dark:bg-white dark:text-black cursor-pointer"
                  >
                    {recordStockInMutation.isPending ? 'Adding…' : 'Record Stock-In'}
                  </button>
                  {recordStockInMutation.isError && (
                    <p role="alert" className="w-full text-[11px] font-semibold text-red-600">
                      {recordStockInMutation.error instanceof Error ? recordStockInMutation.error.message : 'Stock-In failed.'}
                    </p>
                  )}
                </div>
              )}
            </div>
          )}

          {/* Live Auto-Total Preview Card */}
          <div className="rounded-lg border border-[#ede7e1] bg-white px-3 py-2 text-xs dark:border-zinc-800 dark:bg-zinc-900">
            <div className="text-[10px] font-extrabold uppercase tracking-wider text-gray-500">
              Auto-Calculated Total
            </div>
            <div className="mt-1 flex flex-wrap items-center justify-between gap-2">
              <span className="text-gray-600 dark:text-gray-300">
                {selectedProduct.name} &times; {value.quantity || '0'} @ ₹
                {calc.unitPrice.toFixed(2)} + ₹{calc.fittingNum.toFixed(2)} fitting
              </span>
              <span className="text-sm font-extrabold tabular-nums text-[var(--theme-primary)]">
                ₹{calc.totalStr ?? '0.00'}
              </span>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export function formatInventoryRowSummary(row: {
  inventory_product_id?: string | null;
  inventory_product_name?: string | null;
  inventory_product_unit?: string | null;
  inventory_quantity?: string | null;
  inventory_price_type?: 'PURCHASE' | 'RETAIL' | null;
  fitting_charge?: string;
}): string | null {
  if (!row.inventory_product_id) return null;
  const name = row.inventory_product_name || 'Inventory product';
  const qty = row.inventory_quantity || '0.00';
  const unit = row.inventory_product_unit ? ` ${row.inventory_product_unit}` : '';
  const tier = row.inventory_price_type === 'RETAIL' ? 'Retail' : 'Purchase';
  const fitting =
    row.fitting_charge && Number(row.fitting_charge) > 0
      ? ` · +₹${row.fitting_charge} fitting`
      : '';
  return `${name} × ${qty}${unit} · ${tier}${fitting}`;
}

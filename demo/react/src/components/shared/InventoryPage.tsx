import React, { useEffect, useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  History,
  Package,
  Pencil,
  Plus,
  RotateCcw,
  RotateCw,
  Search,
  Trash2,
  X,
} from 'lucide-react';
import { useAuth } from '../../auth/AuthContext';
import { useCanPresentBusinessWriteActions } from '../../auth/RolePresentationContext';
import { authApi } from '../../api/authApi';
import { queryKeys } from '../../api/queryKeys';
import {
  InventoryMovementType,
  InventoryProduct,
} from '../../api/inventoryApi';
import {
  useCreateInventoryProduct,
  useDeleteInventoryProduct,
  useInventoryMovements,
  useInventoryProducts,
  useRecordStockIn,
  useReverseStockMovement,
  useSuppliers,
  useUpdateInventoryProduct,
} from '../../api/inventoryQueries';
import { ApiError } from '../../api/apiError';
import { PageKpiRow } from './PageKpiRow';
import { EntityViewToggle, EntityViewMode } from './EntityViewToggle';
import { LockedTableShell, LOCKED_TABLE_THEAD_CLASS, LOCKED_TABLE_TBODY_CLASS, ENTITY_CARD_GRID_CLASS } from './LockedTableShell';
import { useAccountingCategories } from '../../api/accountingQueries';
import { SmartCategorySelect } from './SmartCategorySelect';
import { SupplierCreditPanel } from './SupplierCreditPanel';
import { SupplierSelectField } from './SupplierSelectField';

const ErrorBanner: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <p
    role="alert"
    className="rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs font-semibold text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300"
  >
    {children}
  </p>
);

const LOW_STOCK_THRESHOLD = '5.00';

const INVENTORY_UNITS = ['pcs', 'ltr', 'set', 'box', 'kg', 'mtr', 'pair', 'pack'] as const;

const MOVEMENT_LABEL: Record<InventoryMovementType, string> = {
  OPENING: 'Opening Stock',
  PURCHASE_IN: 'Stock In',
  VEHICLE_OUT: 'Vehicle Out',
  GARAGE_OUT: 'Garage Out',
  RETURN_IN: 'Return In',
  ADJUSTMENT: 'Adjustment',
};

const MOVEMENT_BADGE_CLASS: Record<InventoryMovementType, string> = {
  OPENING:
    'border border-sky-200 bg-sky-50 text-sky-700 dark:border-sky-900 dark:bg-sky-950/40 dark:text-sky-300',
  PURCHASE_IN:
    'border border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300',
  VEHICLE_OUT:
    'border border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-300',
  GARAGE_OUT:
    'border border-orange-200 bg-orange-50 text-orange-800 dark:border-orange-900 dark:bg-orange-950/40 dark:text-orange-300',
  RETURN_IN:
    'border border-violet-200 bg-violet-50 text-violet-700 dark:border-violet-900 dark:bg-violet-950/40 dark:text-violet-300',
  ADJUSTMENT:
    'border border-gray-200 bg-gray-100 text-gray-700 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-300',
};

function formatCurrency(value: string | number): string {
  const num = typeof value === 'number' ? value : Number(value || 0);
  if (!Number.isFinite(num)) return '₹0.00';
  return `₹${num.toLocaleString('en-IN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return 'Request failed. Please try again.';
}

function stockStatusBadge(qtyStr: string): { label: string; cls: string } {
  const qty = Number(qtyStr);
  if (qty <= 0) {
    return {
      label: 'Out of stock',
      cls: 'border border-red-200 bg-red-50 text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300',
    };
  }
  if (qty <= 5) {
    return {
      label: 'Low stock',
      cls: 'border border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-300',
    };
  }
  return {
    label: 'In stock',
    cls: 'border border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300',
  };
}

interface ModalFrameProps {
  title: string;
  subtitle?: string;
  onClose: () => void;
  busy?: boolean;
  maxWidthClass?: string;
  children: React.ReactNode;
}

const ModalFrame: React.FC<ModalFrameProps> = ({
  title,
  subtitle,
  onClose,
  busy = false,
  maxWidthClass = 'max-w-xl',
  children,
}) => {
  useEffect(() => {
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !busy) {
        onClose();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => {
      document.body.style.overflow = previousOverflow;
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [busy, onClose]);

  return (
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-black/50 p-3"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && !busy) {
          onClose();
        }
      }}
    >
      <section
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className={`w-full ${maxWidthClass} max-h-[90vh] overflow-y-auto rounded-2xl border border-[#f0eae3] bg-[var(--theme-card-bg,#FFFCFA)] p-5 shadow-2xl dark:border-zinc-800 dark:bg-zinc-900`}
      >
        <div className="mb-4 flex items-start justify-between gap-3 border-b border-[#f2ebe5] pb-3 dark:border-zinc-800">
          <div>
            <h2 className="text-base font-extrabold text-gray-950 dark:text-white">
              {title}
            </h2>
            {subtitle && (
              <p className="mt-0.5 text-xs text-gray-500 dark:text-gray-400">
                {subtitle}
              </p>
            )}
          </div>
          <button
            type="button"
            aria-label={`Close ${title}`}
            disabled={busy}
            onClick={onClose}
            className="rounded-full p-1.5 text-gray-500 hover:bg-gray-100 disabled:opacity-40 dark:hover:bg-zinc-800"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
        {children}
      </section>
    </div>
  );
};

export const InventoryPage: React.FC = () => {
  const { user, currentCompany } = useAuth();
  const canWrite = useCanPresentBusinessWriteActions();
  const userId = user?.id ?? '';
  const companyId = currentCompany?.id ?? '';
  const branchesQuery = useQuery({
    queryKey: queryKeys.phase5.branches(userId, companyId),
    queryFn: async ({ signal }) => {
      const all: Array<{ id: string; name: string }> = [];
      let p = 1;
      while (true) {
        const res = await authApi.phase5Branches(companyId, p, signal);
        all.push(...res.results);
        if (!res.next) break;
        p += 1;
      }
      return all;
    },
    enabled: Boolean(userId && companyId) && typeof authApi.phase5Branches === 'function',
    retry: false,
  });
  const branches = useMemo(
    () => branchesQuery.data ?? currentCompany?.branches ?? [],
    [branchesQuery.data, currentCompany?.branches],
  );

  const [activeTab, setActiveTab] = useState<'products' | 'suppliers'>('products');
  const [search, setSearch] = useState('');
  const [branchFilter, setBranchFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState<'all' | 'active' | 'inactive'>('active');
  const [lowStockOnly, setLowStockOnly] = useState(false);
  const [page, setPage] = useState(1);
  const [viewMode, setViewMode] = useState<EntityViewMode>('rows');
  const reactivateMutation = useUpdateInventoryProduct(userId, companyId);

  const suppliersBadgeQuery = useSuppliers(userId, companyId, { enabled: Boolean(userId && companyId) });
  const totalSupplierDue = Number(suppliersBadgeQuery.data?.summary.total_balance_due ?? 0);

  const [addOpen, setAddOpen] = useState(false);
  const [editProduct, setEditProduct] = useState<InventoryProduct | null>(null);
  const [deleteTargetProduct, setDeleteTargetProduct] = useState<InventoryProduct | null>(null);
  const [actionNotice, setActionNotice] = useState<string | null>(null);
  const [stockInProduct, setStockInProduct] = useState<InventoryProduct | null>(null);
  const [historyState, setHistoryState] = useState<{
    product?: InventoryProduct | null;
  } | null>(null);

  const productsQuery = useInventoryProducts(userId, {
    companyId,
    branchId: branchFilter || undefined,
    search: search.trim() || undefined,
    isActive:
      statusFilter === 'all' ? undefined : statusFilter === 'active',
    lowStockLte: lowStockOnly ? LOW_STOCK_THRESHOLD : undefined,
    page,
  });

  const products = useMemo(
    () => productsQuery.data?.results ?? [],
    [productsQuery.data?.results],
  );
  const branchNameById = useMemo(
    () => new Map(branches.map((branch) => [branch.id, branch.name])),
    [branches],
  );

  const kpis = useMemo(() => {
    const summary = productsQuery.data?.summary;
    if (summary) {
      return {
        total: summary.total_products,
        low: summary.low_stock_count,
        out: summary.out_of_stock_count,
        value: Number(summary.total_stock_value),
      };
    }
    let low = 0;
    let out = 0;
    let value = 0;
    for (const item of products) {
      const qty = Number(item.stock_qty);
      const purchase = Number(item.purchase_price);
      if (qty <= 0) out += 1;
      else if (qty <= 5) low += 1;
      value += qty * purchase;
    }
    return {
      total: productsQuery.data?.count ?? products.length,
      low,
      out,
      value,
    };
  }, [products, productsQuery.data?.count, productsQuery.data?.summary]);

  return (
    <div className="space-y-2.5 sm:space-y-3 animate-in fade-in duration-150">
      {/* Header */}
      <div className="flex flex-col justify-between gap-2 border-b border-[#f2ebe5] pb-2 dark:border-zinc-800 md:flex-row md:items-center">
        <div>
          <h1 className="text-lg font-extrabold tracking-tight text-gray-950 dark:text-white sm:text-xl">
            Inventory
          </h1>
          <p className="mt-0.5 text-[11px] font-medium text-gray-500 dark:text-gray-400">
            Manage branch stock, dual purchase &amp; retail pricing, default fitting charges, and stock movements.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="inline-flex rounded-full border border-[#e2d8ce] bg-gray-100/80 p-0.5 text-xs font-bold dark:border-zinc-700 dark:bg-zinc-800">
            <button
              type="button"
              onClick={() => setActiveTab('products')}
              className={`rounded-full px-3 py-1 transition cursor-pointer ${
                activeTab === 'products'
                  ? 'bg-white text-gray-950 shadow-xs dark:bg-zinc-900 dark:text-white'
                  : 'text-gray-600 hover:text-gray-900 dark:text-gray-400 dark:hover:text-white'
              }`}
            >
              Products &amp; Stock
            </button>
            <button
              type="button"
              onClick={() => setActiveTab('suppliers')}
              className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 transition cursor-pointer ${
                activeTab === 'suppliers'
                  ? 'bg-white text-gray-950 shadow-xs dark:bg-zinc-900 dark:text-white'
                  : 'text-gray-600 hover:text-gray-900 dark:text-gray-400 dark:hover:text-white'
              }`}
            >
              <span>Suppliers &amp; Credit</span>
              {totalSupplierDue > 0 && (
                <span className="rounded-full bg-red-600 px-1.5 py-0 text-[10px] font-extrabold text-white">
                  {formatCurrency(totalSupplierDue)}
                </span>
              )}
            </button>
          </div>
          {activeTab === 'products' && (
            <>
              <button
                type="button"
                onClick={() => setHistoryState({ product: null })}
                className="inline-flex h-8 items-center gap-1.5 rounded-full border border-[#e2d8ce] bg-white px-3 text-xs font-bold text-gray-800 transition hover:bg-gray-50 dark:border-zinc-700 dark:bg-zinc-900 dark:text-gray-100 dark:hover:bg-zinc-800 cursor-pointer"
              >
                <History className="h-3.5 w-3.5" />
                <span>All Movements</span>
              </button>
              {canWrite && (
                <button
                  type="button"
                  onClick={() => setAddOpen(true)}
                  className="inline-flex h-8 items-center gap-1.5 rounded-full bg-[#18181b] px-3.5 text-xs font-bold text-white shadow-xs transition hover:bg-black active:scale-95 dark:bg-white dark:text-black cursor-pointer"
                >
                  <Plus className="h-3.5 w-3.5 text-[var(--theme-primary)]" />
                  <span>Add Product</span>
                </button>
              )}
            </>
          )}
        </div>
      </div>

      {activeTab === 'suppliers' ? (
        <SupplierCreditPanel
          companyId={companyId}
          companyName={currentCompany?.name ?? 'VIRMS'}
          userId={userId}
          canWrite={canWrite}
          defaultBranchId={branchFilter || branches[0]?.id || null}
        />
      ) : (
        <>

      {actionNotice && (
        <div
          role="status"
          className="flex items-center justify-between gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-semibold text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300"
        >
          <span>{actionNotice}</span>
          <button
            type="button"
            onClick={() => setActionNotice(null)}
            aria-label="Dismiss notice"
            className="rounded p-0.5 hover:bg-emerald-100 dark:hover:bg-emerald-900/40 cursor-pointer"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {/* Compact KPI Summary Strip */}
      <PageKpiRow
        status={productsQuery.isPending ? 'loading' : productsQuery.isError ? 'unavailable' : 'ready'}
        items={[
          { label: 'Total Products', value: String(kpis.total) },
          { label: 'Low Stock (≤ 5)', value: String(kpis.low) },
          { label: 'Out of Stock', value: String(kpis.out) },
          { label: 'Total Stock Value', value: formatCurrency(kpis.value) },
        ]}
      />

      {/* Toolbar */}
      <div className="flex flex-col gap-2 lg:flex-row lg:items-center lg:justify-between">
          <div className="relative flex-1 max-w-md">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-gray-400" />
            <input
              type="search"
              value={search}
              onChange={(event) => {
                setSearch(event.target.value);
                setPage(1);
              }}
              placeholder="Search by product name or SKU…"
              aria-label="Search inventory products"
              className="h-10 w-full rounded-xl border border-[#e2d8ce] bg-white pl-9 pr-3 text-xs font-medium text-gray-900 outline-none focus:border-[var(--theme-primary)] dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
            />
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {branches.length > 0 && (
              <select
                aria-label="Filter by branch"
                value={branchFilter}
                onChange={(event) => {
                  setBranchFilter(event.target.value);
                  setPage(1);
                }}
                className="h-10 rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs font-semibold text-gray-800 outline-none focus:border-[var(--theme-primary)] dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
              >
                <option value="">All Branches</option>
                {branches.map((branch) => (
                  <option key={branch.id} value={branch.id}>
                    {branch.name}
                  </option>
                ))}
              </select>
            )}

            <select
              aria-label="Filter by active status"
              value={statusFilter}
              onChange={(event) => {
                setStatusFilter(event.target.value as 'all' | 'active' | 'inactive');
                setPage(1);
              }}
              className="h-10 rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs font-semibold text-gray-800 outline-none focus:border-[var(--theme-primary)] dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
            >
              <option value="all">All Status</option>
              <option value="active">Active Only</option>
              <option value="inactive">Inactive Only</option>
            </select>

            <button
              type="button"
              aria-pressed={lowStockOnly}
              onClick={() => {
                setLowStockOnly((prev) => !prev);
                setPage(1);
              }}
              className={`h-10 rounded-xl border px-3 text-xs font-bold transition ${
                lowStockOnly
                  ? 'border-[var(--theme-primary)] bg-[var(--theme-primary-soft)] text-[var(--theme-primary)]'
                  : 'border-[#e2d8ce] bg-white text-gray-700 hover:bg-gray-50 dark:border-zinc-700 dark:bg-zinc-950 dark:text-gray-300'
              }`}
            >
              Low Stock (&le; 5)
            </button>

            <EntityViewToggle value={viewMode} onChange={setViewMode} />
          </div>
        </div>

        {productsQuery.isPending && (
          <p role="status" className="py-8 text-center text-xs text-gray-500">
            Loading inventory products…
          </p>
        )}

        {productsQuery.isError && (
          <ErrorBanner>{errorMessage(productsQuery.error)}</ErrorBanner>
        )}

        {productsQuery.isSuccess && products.length === 0 && (
          <div className="rounded-2xl border border-dashed border-[#e2d8ce] py-10 text-center dark:border-zinc-800">
            <Package className="mx-auto h-8 w-8 text-gray-400" />
            <p className="mt-2 text-sm font-bold text-gray-800 dark:text-gray-200">
              No inventory products found
            </p>
            <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
              Adjust your filters or add your first product to track stock and dual pricing.
            </p>
          </div>
        )}

        {productsQuery.isSuccess && products.length > 0 && (
          <>
            {viewMode === 'rows' ? (
              <>
                {/* Desktop Full-Width Locked Table */}
                <div className="hidden md:block">
                  <LockedTableShell
                    footer={
                      <div className="flex items-center justify-between text-xs">
                        <span className="text-gray-500 dark:text-gray-400">
                          Showing page {page} ({productsQuery.data.count} total)
                        </span>
                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            disabled={!productsQuery.data.previous}
                            onClick={() => setPage((p) => Math.max(1, p - 1))}
                            className="rounded-md border border-[#e2d8ce] px-2.5 py-1 font-bold disabled:opacity-40 dark:border-zinc-700 cursor-pointer"
                          >
                            Previous
                          </button>
                          <button
                            type="button"
                            disabled={!productsQuery.data.next}
                            onClick={() => setPage((p) => p + 1)}
                            className="rounded-md border border-[#e2d8ce] px-2.5 py-1 font-bold disabled:opacity-40 dark:border-zinc-700 cursor-pointer"
                          >
                            Next
                          </button>
                        </div>
                      </div>
                    }
                  >
                    <table className="w-full border-collapse text-left text-xs">
                      <thead className={LOCKED_TABLE_THEAD_CLASS}>
                        <tr>
                          <th className="px-3.5 py-2">Product / SKU</th>
                          <th className="px-3 py-2">Unit</th>
                          <th className="px-3 py-2">Available Stock</th>
                          <th className="px-3 py-2 text-right">Purchase</th>
                          <th className="px-3 py-2 text-right">Retail</th>
                          <th className="px-3 py-2 text-right">Margin</th>
                          <th className="px-3 py-2 text-right">Default Fitting</th>
                          <th className="px-3 py-2">Status</th>
                          <th className="px-3.5 py-2 text-right">Actions</th>
                        </tr>
                      </thead>
                      <tbody className={LOCKED_TABLE_TBODY_CLASS}>
                        {products.map((product) => {
                          const badge = stockStatusBadge(product.stock_qty);
                          const branchName = branchNameById.get(product.branch_id);
                          return (
                            <tr
                              key={product.id}
                              className="hover:bg-[var(--theme-primary-subtle)]"
                            >
                              <td className="px-3.5 py-2.5">
                                <div className="flex flex-wrap items-center gap-1.5 font-bold text-gray-950 dark:text-white">
                                  <span>{product.name}</span>
                                  {product.category_name && (
                                    <span className="rounded-full border border-sky-200 bg-sky-50 px-2 py-0.5 text-[9px] font-extrabold uppercase text-sky-700 dark:border-sky-900 dark:bg-sky-950/40 dark:text-sky-300">
                                      {product.category_name}
                                    </span>
                                  )}
                                </div>
                                <div className="mt-0.5 text-[11px] text-gray-500 dark:text-gray-400">
                                  {product.sku ? `SKU: ${product.sku}` : 'No SKU'}
                                  {branchName ? ` · ${branchName}` : ''}
                                  {product.default_supplier_name ? ` · Supplier: ${product.default_supplier_name}` : ''}
                                  {product.updated_at ? ` · Updated ${new Date(product.updated_at).toLocaleDateString('en-IN')}` : ''}
                                </div>
                              </td>
                              <td className="px-3 py-2.5 font-medium text-gray-700 dark:text-gray-300">
                                {product.unit}
                              </td>
                              <td className="px-3 py-2.5">
                                <div className="flex items-center gap-2">
                                  <span className="font-bold tabular-nums text-gray-950 dark:text-white">
                                    {product.stock_qty}
                                  </span>
                                  <span
                                    className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${badge.cls}`}
                                  >
                                    {badge.label}
                                  </span>
                                </div>
                              </td>
                              <td className="px-3 py-2.5 text-right font-semibold tabular-nums text-gray-800 dark:text-gray-200">
                                {formatCurrency(product.purchase_price)}
                              </td>
                              <td className="px-3 py-2.5 text-right font-semibold tabular-nums text-gray-800 dark:text-gray-200">
                                {formatCurrency(product.retail_price)}
                              </td>
                              <td className="px-3 py-2.5 text-right font-bold tabular-nums text-emerald-700 dark:text-emerald-400">
                                {formatCurrency(product.margin)}
                              </td>
                              <td className="px-3 py-2.5 text-right font-medium tabular-nums text-gray-700 dark:text-gray-300">
                                {formatCurrency(product.default_fitting_charge)}
                              </td>
                              <td className="px-3 py-2.5">
                                <span
                                  className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                                    product.is_active
                                      ? 'border border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300'
                                      : 'border border-gray-200 bg-gray-100 text-gray-600 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-400'
                                  }`}
                                >
                                  {product.is_active ? 'Active' : 'Inactive'}
                                </span>
                              </td>
                              <td className="px-3.5 py-2.5 text-right">
                                <div className="inline-flex items-center gap-1.5">
                                  {canWrite && (
                                    <button
                                      type="button"
                                      disabled={!product.is_active}
                                      onClick={() => setStockInProduct(product)}
                                      className="rounded-md bg-[#18181b] px-2.5 py-1 text-[11px] font-bold text-white transition hover:bg-black disabled:opacity-40 dark:bg-white dark:text-black cursor-pointer"
                                    >
                                      + Stock
                                    </button>
                                  )}
                                  {canWrite && (
                                    <button
                                      type="button"
                                      onClick={() => setEditProduct(product)}
                                      aria-label={`Edit ${product.name}`}
                                      className="inline-flex items-center gap-1 rounded-md border border-[#e2d8ce] px-2.5 py-1 text-[11px] font-bold text-gray-700 hover:bg-gray-50 dark:border-zinc-700 dark:text-gray-200 dark:hover:bg-zinc-800 cursor-pointer"
                                    >
                                      <Pencil className="h-3 w-3" />
                                      Edit
                                    </button>
                                  )}
                                  <button
                                    type="button"
                                    onClick={() => setHistoryState({ product })}
                                    aria-label={`History for ${product.name}`}
                                    className="inline-flex items-center gap-1 rounded-md border border-[#e2d8ce] px-2.5 py-1 text-[11px] font-bold text-gray-700 hover:bg-gray-50 dark:border-zinc-700 dark:text-gray-200 dark:hover:bg-zinc-800 cursor-pointer"
                                  >
                                    <History className="h-3 w-3" />
                                    History
                                  </button>
                                  {canWrite && product.is_active && (
                                    <button
                                      type="button"
                                      onClick={() => setDeleteTargetProduct(product)}
                                      aria-label={`Delete ${product.name}`}
                                      className="inline-flex items-center gap-1 rounded-md border border-red-200 px-2.5 py-1 text-[11px] font-bold text-red-600 hover:bg-red-50 dark:border-red-900 dark:text-red-400 dark:hover:bg-red-950/40 cursor-pointer"
                                    >
                                      <Trash2 className="h-3 w-3" />
                                      Delete
                                    </button>
                                  )}
                                  {canWrite && !product.is_active && (
                                    <button
                                      type="button"
                                      disabled={reactivateMutation.isPending}
                                      onClick={async () => {
                                        setActionNotice(null);
                                        try {
                                          await reactivateMutation.mutateAsync({
                                            productId: product.id,
                                            input: { is_active: true },
                                          });
                                          setActionNotice(`${product.name} reactivated.`);
                                        } catch (err) {
                                          setActionNotice(errorMessage(err));
                                        }
                                      }}
                                      aria-label={`Reactivate ${product.name}`}
                                      className="inline-flex items-center gap-1 rounded-md border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-[11px] font-bold text-emerald-700 hover:bg-emerald-100 disabled:opacity-40 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300 cursor-pointer"
                                    >
                                      <RotateCw className="h-3 w-3" />
                                      Reactivate
                                    </button>
                                  )}
                                </div>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </LockedTableShell>
                </div>

                {/* Mobile Full-Width Row Fallback */}
                <div className="space-y-2 md:hidden">
                  {products.map((product) => {
                    const badge = stockStatusBadge(product.stock_qty);
                    return (
                      <div
                        key={product.id}
                        className="rounded-xl border border-[#eee6de] bg-white p-3 dark:border-zinc-800 dark:bg-zinc-900"
                      >
                        <div className="flex items-start justify-between gap-2">
                          <div>
                            <div className="text-sm font-bold text-gray-950 dark:text-white">
                              {product.name}
                            </div>
                            <div className="text-[11px] text-gray-500">
                              {product.sku ? `SKU: ${product.sku}` : 'No SKU'} · {product.unit}
                              {product.default_supplier_name ? ` · ${product.default_supplier_name}` : ''}
                            </div>
                          </div>
                          <span
                            className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${badge.cls}`}
                          >
                            {product.stock_qty} {product.unit} · {badge.label}
                          </span>
                        </div>
                        <div className="mt-2 grid grid-cols-2 gap-2 text-xs tabular-nums">
                          <div>
                            <span className="text-gray-500">Purchase:</span>{' '}
                            <span className="font-bold">
                              {formatCurrency(product.purchase_price)}
                            </span>
                          </div>
                          <div>
                            <span className="text-gray-500">Retail:</span>{' '}
                            <span className="font-bold">
                              {formatCurrency(product.retail_price)}
                            </span>
                          </div>
                          <div>
                            <span className="text-gray-500">Margin:</span>{' '}
                            <span className="font-bold text-emerald-700 dark:text-emerald-400">
                              {formatCurrency(product.margin)}
                            </span>
                          </div>
                          <div>
                            <span className="text-gray-500">Fitting:</span>{' '}
                            <span className="font-bold">
                              {formatCurrency(product.default_fitting_charge)}
                            </span>
                          </div>
                        </div>
                        <div className="mt-2.5 flex flex-wrap gap-1.5">
                          {canWrite && (
                            <button
                              type="button"
                              disabled={!product.is_active}
                              onClick={() => setStockInProduct(product)}
                              className="rounded-lg bg-[#18181b] px-2.5 py-1.5 text-xs font-bold text-white disabled:opacity-40 dark:bg-white dark:text-black"
                            >
                              + Stock
                            </button>
                          )}
                          {canWrite && (
                            <button
                              type="button"
                              onClick={() => setEditProduct(product)}
                              className="rounded-lg border border-[#e2d8ce] px-2.5 py-1.5 text-xs font-bold dark:border-zinc-700"
                            >
                              Edit
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() => setHistoryState({ product })}
                            className="rounded-lg border border-[#e2d8ce] px-2.5 py-1.5 text-xs font-bold dark:border-zinc-700"
                          >
                            History
                          </button>
                          {canWrite && product.is_active && (
                            <button
                              type="button"
                              onClick={() => setDeleteTargetProduct(product)}
                              aria-label={`Delete ${product.name}`}
                              className="inline-flex items-center gap-1 rounded-lg border border-red-200 px-2.5 py-1.5 text-xs font-bold text-red-600 hover:bg-red-50 dark:border-red-900 dark:text-red-400"
                            >
                              <Trash2 className="h-3 w-3" />
                              Delete
                            </button>
                          )}
                          {canWrite && !product.is_active && (
                            <button
                              type="button"
                              disabled={reactivateMutation.isPending}
                              onClick={async () => {
                                setActionNotice(null);
                                try {
                                  await reactivateMutation.mutateAsync({
                                    productId: product.id,
                                    input: { is_active: true },
                                  });
                                  setActionNotice(`${product.name} reactivated.`);
                                } catch (err) {
                                  setActionNotice(errorMessage(err));
                                }
                              }}
                              className="inline-flex items-center gap-1 rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1.5 text-xs font-bold text-emerald-700 disabled:opacity-40 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300"
                            >
                              <RotateCw className="h-3 w-3" />
                              Reactivate
                            </button>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </>
            ) : (
              /* Compact No-Image Cards Grid */
              <div className={ENTITY_CARD_GRID_CLASS}>
                {products.map((product) => {
                  const badge = stockStatusBadge(product.stock_qty);
                  const branchName = branchNameById.get(product.branch_id);
                  return (
                    <div
                      key={product.id}
                      className="flex flex-col justify-between rounded-lg border border-[#e5ddd4] bg-white p-2.5 dark:border-zinc-800 dark:bg-zinc-900"
                    >
                      <div>
                        <div className="flex items-start justify-between gap-2">
                          <div className="min-w-0">
                            <div className="truncate text-xs font-extrabold text-gray-950 dark:text-white">
                              {product.name}
                            </div>
                            <div className="mt-0.5 truncate text-[10px] text-gray-500">
                              {product.sku ? `SKU: ${product.sku}` : 'No SKU'} · {product.unit}
                              {branchName ? ` · ${branchName}` : ''}
                              {product.default_supplier_name ? ` · ${product.default_supplier_name}` : ''}
                            </div>
                          </div>
                          <span className={`shrink-0 rounded-full px-2 py-0.5 text-[9px] font-bold ${badge.cls}`}>
                            {product.stock_qty} {product.unit}
                          </span>
                        </div>
                        <div className="mt-2.5 grid grid-cols-2 gap-1.5 border-t border-[#f0eae4] pt-2 text-[11px] tabular-nums dark:border-zinc-800">
                          <div>
                            <div className="text-[9px] text-gray-400">Purchase</div>
                            <div className="font-bold text-gray-900 dark:text-gray-100">{formatCurrency(product.purchase_price)}</div>
                          </div>
                          <div>
                            <div className="text-[9px] text-gray-400">Retail</div>
                            <div className="font-bold text-gray-900 dark:text-gray-100">{formatCurrency(product.retail_price)}</div>
                          </div>
                          <div>
                            <div className="text-[9px] text-gray-400">Margin</div>
                            <div className="font-bold text-emerald-700 dark:text-emerald-400">{formatCurrency(product.margin)}</div>
                          </div>
                          <div>
                            <div className="text-[9px] text-gray-400">Fitting</div>
                            <div className="font-bold text-gray-900 dark:text-gray-100">{formatCurrency(product.default_fitting_charge)}</div>
                          </div>
                        </div>
                      </div>

                      <div className="mt-2.5 flex flex-wrap gap-1.5 border-t border-[#f0eae4] pt-2 dark:border-zinc-800">
                        {canWrite && (
                          <button
                            type="button"
                            disabled={!product.is_active}
                            onClick={() => setStockInProduct(product)}
                            className="h-7 flex-1 rounded-lg bg-[#18181b] px-2 text-[10px] font-bold text-white disabled:opacity-40 dark:bg-white dark:text-black cursor-pointer"
                          >
                            + Stock
                          </button>
                        )}
                        {canWrite && (
                          <button
                            type="button"
                            onClick={() => setEditProduct(product)}
                            aria-label={`Edit ${product.name}`}
                            className="h-7 rounded-lg border border-[#e2d8ce] px-2 text-[10px] font-bold text-gray-700 hover:bg-gray-50 dark:border-zinc-700 dark:text-gray-200 dark:hover:bg-zinc-800 cursor-pointer"
                          >
                            Edit
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => setHistoryState({ product })}
                          aria-label={`History for ${product.name}`}
                          className="h-7 rounded-lg border border-[#e2d8ce] px-2 text-[10px] font-bold text-gray-700 hover:bg-gray-50 dark:border-zinc-700 dark:text-gray-200 dark:hover:bg-zinc-800 cursor-pointer"
                        >
                          History
                        </button>
                        {canWrite && product.is_active && (
                          <button
                            type="button"
                            onClick={() => setDeleteTargetProduct(product)}
                            aria-label={`Delete ${product.name}`}
                            className="h-7 rounded-lg border border-red-200 px-2 text-[10px] font-bold text-red-600 hover:bg-red-50 dark:border-red-900 dark:text-red-400 dark:hover:bg-red-950/40 cursor-pointer"
                          >
                            Delete
                          </button>
                        )}
                        {canWrite && !product.is_active && (
                          <button
                            type="button"
                            disabled={reactivateMutation.isPending}
                            onClick={async () => {
                              setActionNotice(null);
                              try {
                                await reactivateMutation.mutateAsync({
                                  productId: product.id,
                                  input: { is_active: true },
                                });
                                setActionNotice(`${product.name} reactivated.`);
                              } catch (err) {
                                setActionNotice(errorMessage(err));
                              }
                            }}
                            className="h-7 rounded-lg border border-emerald-200 bg-emerald-50 px-2 text-[10px] font-bold text-emerald-700 disabled:opacity-40 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300 cursor-pointer"
                          >
                            Reactivate
                          </button>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}

            {/* Pagination (mobile rows & cards) */}
            <div className={`mt-3 flex items-center justify-between border-t border-[#f2ebe5] pt-2.5 text-xs dark:border-zinc-800 ${viewMode === 'rows' ? 'md:hidden' : ''}`}>
              <span className="text-gray-500 dark:text-gray-400">
                Showing page {page} ({productsQuery.data.count} total)
              </span>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={!productsQuery.data.previous}
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                  className="rounded-lg border border-[#e2d8ce] px-3 py-1.5 font-bold disabled:opacity-40 dark:border-zinc-700 cursor-pointer"
                >
                  Previous
                </button>
                <button
                  type="button"
                  disabled={!productsQuery.data.next}
                  onClick={() => setPage((p) => p + 1)}
                  className="rounded-lg border border-[#e2d8ce] px-3 py-1.5 font-bold disabled:opacity-40 dark:border-zinc-700 cursor-pointer"
                >
                  Next
                </button>
              </div>
            </div>
          </>
        )}

      {/* 1. Add Product Modal */}
      {addOpen && (
        <AddProductModal
          userId={userId}
          companyId={companyId}
          branches={branches}
          defaultBranchId={branchFilter || branches[0]?.id || ''}
          onClose={() => setAddOpen(false)}
        />
      )}

      {/* 2. Edit Product Modal */}
      {editProduct && (
        <EditProductModal
          userId={userId}
          companyId={companyId}
          product={editProduct}
          onOpenStockIn={() => {
            const target = editProduct;
            setEditProduct(null);
            setStockInProduct(target);
          }}
          onClose={() => setEditProduct(null)}
        />
      )}

      {/* 3. Stock-In Modal */}
      {stockInProduct && (
        <StockInModal
          userId={userId}
          companyId={companyId}
          product={stockInProduct}
          onClose={() => setStockInProduct(null)}
        />
      )}

      {/* 4. Stock Movement History Modal */}
      {historyState && (
        <MovementHistoryModal
          userId={userId}
          companyId={companyId}
          branchId={branchFilter || undefined}
          product={historyState.product ?? null}
          canWrite={canWrite}
          onClose={() => setHistoryState(null)}
        />
      )}

      {/* 5. Delete / Deactivate Product Modal */}
      {deleteTargetProduct && (
        <DeleteProductModal
          userId={userId}
          companyId={companyId}
          product={deleteTargetProduct}
          onDeleted={(msg) => {
            setActionNotice(msg);
            setDeleteTargetProduct(null);
          }}
          onClose={() => setDeleteTargetProduct(null)}
        />
      )}
        </>
      )}
    </div>
  );
};

/* ---------------- Modals ---------------- */

const AddProductModal: React.FC<{
  userId: string;
  companyId: string;
  branches: Array<{ id: string; name: string }>;
  defaultBranchId: string;
  onClose: () => void;
}> = ({ userId, companyId, branches, defaultBranchId, onClose }) => {
  const mutation = useCreateInventoryProduct(userId, companyId);
  const categoriesQuery = useAccountingCategories();
  const suppliersQuery = useSuppliers(userId, companyId, { isActive: true });
  const [branchId, setBranchId] = useState(defaultBranchId);
  const [name, setName] = useState('');
  const [sku, setSku] = useState('');
  const [categoryId, setCategoryId] = useState('');
  const [defaultSupplierId, setDefaultSupplierId] = useState('');
  const [moreOpen, setMoreOpen] = useState(false);
  const [unit, setUnit] = useState('pcs');
  const [purchasePrice, setPurchasePrice] = useState('');
  const [retailPrice, setRetailPrice] = useState('');
  const [defaultFittingCharge, setDefaultFittingCharge] = useState('0.00');
  const [openingStock, setOpeningStock] = useState('0.00');
  const [addOpeningToCredit, setAddOpeningToCredit] = useState(true);
  const [reference, setReference] = useState('');
  const [note, setNote] = useState('');
  const [nameError, setNameError] = useState<string | null>(null);

  const openingCreditTotal = useMemo(() => {
    const qty = Number(openingStock || 0);
    const price = Number(purchasePrice || 0);
    if (!Number.isFinite(qty) || !Number.isFinite(price) || qty <= 0 || price <= 0) return 0;
    return qty * price;
  }, [openingStock, purchasePrice]);

  const selectedDefaultSupplier = useMemo(
    () => (suppliersQuery.data?.results ?? []).find((s) => s.id === defaultSupplierId) ?? null,
    [defaultSupplierId, suppliersQuery.data?.results],
  );

  const submitProduct = async () => {
    try {
      await mutation.mutateAsync({
        company_id: companyId,
        branch_id: branchId,
        name: name.trim(),
        sku: sku.trim(),
        ...(categoryId ? { category_id: categoryId } : {}),
        ...(defaultSupplierId ? { default_supplier_id: defaultSupplierId } : {}),
        unit: unit.trim() || 'pcs',
        purchase_price: purchasePrice,
        retail_price: retailPrice,
        default_fitting_charge: defaultFittingCharge || '0.00',
        opening_stock: openingStock || '0.00',
        ...(defaultSupplierId && openingCreditTotal > 0 && addOpeningToCredit
          ? { add_opening_to_supplier_credit: true }
          : {}),
        reference: reference.trim(),
        note: note.trim(),
      });
      onClose();
    } catch {
      // ErrorBanner displays mutation.error
    }
  };

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (mutation.isPending) return;
    if (!name.trim()) {
      setNameError('Product name is required.');
      return;
    }
    setNameError(null);
    await submitProduct();
  };

  return (
    <ModalFrame
      title="Add Inventory Product"
      subtitle="Create a branch-scoped product with dual pricing and optional opening stock."
      onClose={onClose}
      busy={mutation.isPending}
    >
      <form onSubmit={handleSubmit} className="space-y-3">
        {nameError && <ErrorBanner>{nameError}</ErrorBanner>}
        {mutation.isError && <ErrorBanner>{errorMessage(mutation.error)}</ErrorBanner>}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <label className="flex flex-col gap-1 text-xs font-bold text-gray-700 dark:text-gray-300">
            <span>Branch *</span>
            <select
              required
              value={branchId}
              onChange={(e) => setBranchId(e.target.value)}
              className="h-10 rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs font-medium dark:border-zinc-700 dark:bg-zinc-950"
            >
              <option value="">Select branch…</option>
              {branches.map((branch) => (
                <option key={branch.id} value={branch.id}>
                  {branch.name}
                </option>
              ))}
            </select>
          </label>

          <label className="flex flex-col gap-1 text-xs font-bold text-gray-700 dark:text-gray-300">
            <span>Product Name *</span>
            <input
              required
              maxLength={160}
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g. Power Steering Pump"
              className="h-10 rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs font-medium dark:border-zinc-700 dark:bg-zinc-950"
            />
          </label>

          <label className="flex flex-col gap-1 text-xs font-bold text-gray-700 dark:text-gray-300">
            <span>Unit</span>
            <select
              required
              value={unit}
              onChange={(e) => setUnit(e.target.value)}
              className="h-10 rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs font-medium dark:border-zinc-700 dark:bg-zinc-950"
            >
              {INVENTORY_UNITS.map((u) => (
                <option key={u} value={u}>
                  {u}
                </option>
              ))}
            </select>
          </label>

          <label className="flex flex-col gap-1 text-xs font-bold text-gray-700 dark:text-gray-300">
            <span>Opening Stock</span>
            <input
              type="number"
              min="0"
              step="0.01"
              value={openingStock}
              onChange={(e) => setOpeningStock(e.target.value)}
              className="h-10 rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs font-medium dark:border-zinc-700 dark:bg-zinc-950"
            />
          </label>

          <label className="flex flex-col gap-1 text-xs font-bold text-gray-700 dark:text-gray-300">
            <span>Purchase Price (₹) *</span>
            <input
              required
              type="number"
              min="0"
              step="0.01"
              value={purchasePrice}
              onChange={(e) => setPurchasePrice(e.target.value)}
              className="h-10 rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs font-medium dark:border-zinc-700 dark:bg-zinc-950"
            />
          </label>

          <label className="flex flex-col gap-1 text-xs font-bold text-gray-700 dark:text-gray-300">
            <span>Retail Price (₹) *</span>
            <input
              required
              type="number"
              min="0"
              step="0.01"
              value={retailPrice}
              onChange={(e) => setRetailPrice(e.target.value)}
              className="h-10 rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs font-medium dark:border-zinc-700 dark:bg-zinc-950"
            />
          </label>
        </div>

        {Number(openingStock || 0) > 0 && (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <label className="flex flex-col gap-1 text-xs font-bold text-gray-700 dark:text-gray-300">
              <span>Reference (Optional)</span>
              <input
                maxLength={120}
                value={reference}
                onChange={(e) => setReference(e.target.value)}
                placeholder="e.g. OPEN-001"
                className="h-10 rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs font-medium dark:border-zinc-700 dark:bg-zinc-950"
              />
            </label>
            <label className="flex flex-col gap-1 text-xs font-bold text-gray-700 dark:text-gray-300">
              <span>Note (Optional)</span>
              <input
                value={note}
                onChange={(e) => setNote(e.target.value)}
                className="h-10 rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs font-medium dark:border-zinc-700 dark:bg-zinc-950"
              />
            </label>
          </div>
        )}

        <div className="rounded-xl border border-[#efe7df] bg-[#faf7f4]/60 p-3 dark:border-zinc-800 dark:bg-zinc-950/40">
          <button
            type="button"
            onClick={() => setMoreOpen((prev) => !prev)}
            className="flex w-full items-center justify-between text-xs font-bold text-gray-700 dark:text-gray-200 cursor-pointer"
          >
            <span>More details (SKU, category, fitting, supplier)</span>
            <span className="text-[11px] font-bold text-[var(--theme-primary)]">
              {moreOpen ? 'Hide' : 'Show'}
            </span>
          </button>
          {moreOpen && (
            <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
              <label className="flex flex-col gap-1 text-xs font-bold text-gray-700 dark:text-gray-300">
                <span>SKU (Auto-generated if left blank)</span>
                <input
                  maxLength={64}
                  value={sku}
                  onChange={(e) => setSku(e.target.value)}
                  placeholder="Auto-generated if left blank"
                  className="h-10 rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs font-medium dark:border-zinc-700 dark:bg-zinc-950"
                />
              </label>

              <SmartCategorySelect
                companyId={companyId}
                userId={userId}
                kind="INVENTORY_PRODUCT"
                label="Product Category (optional)"
                categories={categoriesQuery.data ?? []}
                canManage={true}
                disabled={mutation.isPending}
                value={categoryId}
                onChange={(id) => setCategoryId(id)}
                placeholder="Search or add product category..."
              />

              <label className="flex flex-col gap-1 text-xs font-bold text-gray-700 dark:text-gray-300">
                <span>Default Fitting Charge (₹)</span>
                <input
                  type="number"
                  min="0"
                  step="0.01"
                  value={defaultFittingCharge}
                  onChange={(e) => setDefaultFittingCharge(e.target.value)}
                  className="h-10 rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs font-medium dark:border-zinc-700 dark:bg-zinc-950"
                />
              </label>

              <div className="sm:col-span-2">
                <SupplierSelectField
                  userId={userId}
                  companyId={companyId}
                  branchId={branchId || null}
                  value={defaultSupplierId}
                  onChange={setDefaultSupplierId}
                  disabled={mutation.isPending}
                  label="Default Supplier / Shop (Optional)"
                />
              </div>
            </div>
          )}
        </div>

        {!defaultSupplierId && (
          <p className="text-[11px] text-gray-500 dark:text-gray-400">
            No default supplier selected — you can add or change it anytime from Edit Product or during Stock In.
          </p>
        )}

        {defaultSupplierId && openingCreditTotal > 0 && (
          <label className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50/70 px-3 py-2 text-xs text-amber-900 dark:border-amber-900/60 dark:bg-amber-950/30 dark:text-amber-200 cursor-pointer">
            <input
              type="checkbox"
              checked={addOpeningToCredit}
              onChange={(e) => setAddOpeningToCredit(e.target.checked)}
              className="mt-0.5 h-4 w-4 rounded border-amber-400 accent-[var(--theme-primary)]"
            />
            <span>
              Add opening stock (<strong>{formatCurrency(openingCreditTotal)}</strong>) to{' '}
              <strong>{selectedDefaultSupplier?.name ?? 'selected shop'}</strong> credit balance.
            </span>
          </label>
        )}

        <div className="flex items-center justify-end gap-2 pt-2">
          <button
            type="button"
            disabled={mutation.isPending}
            onClick={onClose}
            className="h-9 rounded-xl border border-[#e2d8ce] px-3.5 text-xs font-bold dark:border-zinc-700"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={mutation.isPending}
            className="h-9 rounded-xl bg-[#18181b] px-4 text-xs font-bold text-white disabled:opacity-50 dark:bg-white dark:text-black"
          >
            {mutation.isPending ? 'Saving…' : 'Create Product'}
          </button>
        </div>
      </form>
    </ModalFrame>
  );
};

const EditProductModal: React.FC<{
  userId: string;
  companyId: string;
  product: InventoryProduct;
  onOpenStockIn?: () => void;
  onClose: () => void;
}> = ({ userId, companyId, product, onOpenStockIn, onClose }) => {
  const mutation = useUpdateInventoryProduct(userId, companyId);
  const categoriesQuery = useAccountingCategories();
  const [name, setName] = useState(product.name);
  const [sku, setSku] = useState(product.sku);
  const [categoryId, setCategoryId] = useState(product.category_id ?? '');
  const [defaultSupplierId, setDefaultSupplierId] = useState(product.default_supplier_id ?? '');
  const [unit, setUnit] = useState(product.unit);
  const [purchasePrice, setPurchasePrice] = useState(product.purchase_price);
  const [retailPrice, setRetailPrice] = useState(product.retail_price);
  const [defaultFittingCharge, setDefaultFittingCharge] = useState(
    product.default_fitting_charge,
  );
  const hasActiveStock = Number(product.stock_qty) > 0;
  const [isActive, setIsActive] = useState(product.is_active);
  const [nameError, setNameError] = useState<string | null>(null);

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (mutation.isPending) return;
    if (!name.trim()) {
      setNameError('Product name is required.');
      return;
    }
    setNameError(null);
    try {
      await mutation.mutateAsync({
        productId: product.id,
        input: {
          name: name.trim(),
          sku: sku.trim(),
          category_id: categoryId || null,
          default_supplier_id: defaultSupplierId || null,
          unit: unit.trim() || 'pcs',
          purchase_price: purchasePrice,
          retail_price: retailPrice,
          default_fitting_charge: defaultFittingCharge || '0.00',
          is_active: isActive,
        },
      });
      onClose();
    } catch {
      // ErrorBanner displays mutation.error
    }
  };

  return (
    <ModalFrame
      title={`Edit ${product.name}`}
      subtitle="Update catalog details and pricing. Stock quantity changes via Stock In or Supplier Return."
      onClose={onClose}
      busy={mutation.isPending}
    >
      <form onSubmit={handleSubmit} className="space-y-3">
        {nameError && <ErrorBanner>{nameError}</ErrorBanner>}
        {mutation.isError && <ErrorBanner>{errorMessage(mutation.error)}</ErrorBanner>}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <label className="flex flex-col gap-1 text-xs font-bold text-gray-700 dark:text-gray-300">
            <span>Product Name *</span>
            <input
              required
              maxLength={160}
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="h-10 rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs font-medium dark:border-zinc-700 dark:bg-zinc-950"
            />
          </label>

          <label className="flex flex-col gap-1 text-xs font-bold text-gray-700 dark:text-gray-300">
            <span>SKU</span>
            <input
              maxLength={64}
              value={sku}
              onChange={(e) => setSku(e.target.value)}
              className="h-10 rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs font-medium dark:border-zinc-700 dark:bg-zinc-950"
            />
          </label>

          <SmartCategorySelect
            companyId={companyId}
            userId={userId}
            kind="INVENTORY_PRODUCT"
            label="Product Category (optional)"
            categories={categoriesQuery.data ?? []}
            canManage={true}
            disabled={mutation.isPending}
            value={categoryId}
            onChange={(id) => setCategoryId(id)}
            placeholder="Search or add product category..."
          />

          <label className="flex flex-col gap-1 text-xs font-bold text-gray-700 dark:text-gray-300">
            <span>Unit</span>
            <select
              required
              value={unit}
              onChange={(e) => setUnit(e.target.value)}
              className="h-10 rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs font-medium dark:border-zinc-700 dark:bg-zinc-950"
            >
              {!INVENTORY_UNITS.includes(unit as (typeof INVENTORY_UNITS)[number]) && unit && (
                <option value={unit}>{unit}</option>
              )}
              {INVENTORY_UNITS.map((u) => (
                <option key={u} value={u}>
                  {u}
                </option>
              ))}
            </select>
          </label>

          <label className="flex flex-col gap-1 text-xs font-bold text-gray-700 dark:text-gray-300">
            <span>Default Fitting Charge (₹)</span>
            <input
              type="number"
              min="0"
              step="0.01"
              value={defaultFittingCharge}
              onChange={(e) => setDefaultFittingCharge(e.target.value)}
              className="h-10 rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs font-medium dark:border-zinc-700 dark:bg-zinc-950"
            />
          </label>

          <label className="flex flex-col gap-1 text-xs font-bold text-gray-700 dark:text-gray-300">
            <span>Purchase Price (₹) *</span>
            <input
              required
              disabled={hasActiveStock}
              type="number"
              min="0"
              step="0.01"
              value={purchasePrice}
              onChange={(e) => setPurchasePrice(e.target.value)}
              className="h-10 rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs font-medium disabled:cursor-not-allowed disabled:bg-gray-100 disabled:text-gray-500 dark:border-zinc-700 dark:bg-zinc-950 dark:disabled:bg-zinc-900"
            />
            {hasActiveStock && (
              <span className="flex flex-wrap items-center gap-1.5 text-[11px] font-normal text-gray-500 dark:text-gray-400">
                <span>Controlled by active FIFO stock batches while stock &gt; 0; update rate via Stock In.</span>
                {onOpenStockIn && (
                  <button
                    type="button"
                    onClick={onOpenStockIn}
                    className="font-bold text-[var(--theme-primary)] hover:underline cursor-pointer"
                  >
                    Open Stock In
                  </button>
                )}
              </span>
            )}
          </label>

          <label className="flex flex-col gap-1 text-xs font-bold text-gray-700 dark:text-gray-300">
            <span>Retail Price (₹) *</span>
            <input
              required
              type="number"
              min="0"
              step="0.01"
              value={retailPrice}
              onChange={(e) => setRetailPrice(e.target.value)}
              className="h-10 rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs font-medium dark:border-zinc-700 dark:bg-zinc-950"
            />
          </label>

          <div className="sm:col-span-2">
            <SupplierSelectField
              userId={userId}
              companyId={companyId}
              branchId={product.branch_id}
              value={defaultSupplierId}
              onChange={setDefaultSupplierId}
              disabled={mutation.isPending}
              label="Default Supplier / Shop (Optional)"
            />
          </div>
        </div>

        <label className="flex items-center gap-2 pt-1 text-xs font-bold text-gray-700 dark:text-gray-300">
          <input
            type="checkbox"
            checked={isActive}
            onChange={(e) => setIsActive(e.target.checked)}
            className="h-4 w-4 rounded border-gray-300 accent-[var(--theme-primary)]"
          />
          <span>Product is Active</span>
        </label>

        <div className="flex items-center justify-end gap-2 pt-2">
          <button
            type="button"
            disabled={mutation.isPending}
            onClick={onClose}
            className="h-9 rounded-xl border border-[#e2d8ce] px-3.5 text-xs font-bold dark:border-zinc-700"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={mutation.isPending}
            className="h-9 rounded-xl bg-[#18181b] px-4 text-xs font-bold text-white disabled:opacity-50 dark:bg-white dark:text-black"
          >
            {mutation.isPending ? 'Saving…' : 'Save Changes'}
          </button>
        </div>
      </form>
    </ModalFrame>
  );
};

const StockInModal: React.FC<{
  userId: string;
  companyId: string;
  product: InventoryProduct;
  onClose: () => void;
}> = ({ userId, companyId, product, onClose }) => {
  const mutation = useRecordStockIn(userId, companyId);
  const suppliersQuery = useSuppliers(userId, companyId, { isActive: true });
  const [quantity, setQuantity] = useState('');
  const [purchasePrice, setPurchasePrice] = useState('');
  const [retailPrice, setRetailPrice] = useState('');
  const [supplierId, setSupplierId] = useState(product.default_supplier_id ?? '');
  const [supplierTouched, setSupplierTouched] = useState(false);
  const [reference, setReference] = useState('');
  const [note, setNote] = useState('');

  useEffect(() => {
    if (
      !supplierTouched &&
      suppliersQuery.isSuccess &&
      product.default_supplier_id &&
      !suppliersQuery.data.results.some((sup) => sup.id === product.default_supplier_id)
    ) {
      setSupplierId('');
    }
  }, [product.default_supplier_id, supplierTouched, suppliersQuery.data?.results, suppliersQuery.isSuccess]);

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (mutation.isPending) return;
    try {
      await mutation.mutateAsync({
        productId: product.id,
        input: {
          company_id: companyId,
          quantity,
          ...(purchasePrice !== '' ? { purchase_price: purchasePrice } : {}),
          ...(retailPrice !== '' ? { retail_price: retailPrice } : {}),
          ...(supplierId ? { supplier_id: supplierId } : {}),
          reference: reference.trim(),
          note: note.trim(),
        },
      });
      onClose();
    } catch {
      // ErrorBanner displays mutation.error
    }
  };

  return (
    <ModalFrame
      title={`+ Add Stock — ${product.name}`}
      subtitle="Record purchased stock inflow and optionally update unit prices."
      onClose={onClose}
      busy={mutation.isPending}
      maxWidthClass="max-w-md"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#ede7e1] bg-[var(--theme-card-nested-bg,#fff)] px-3 py-2 text-xs dark:border-zinc-800 dark:bg-zinc-950">
        <span>
          Current Stock:{' '}
          <strong className="font-extrabold">
            {product.stock_qty} {product.unit}
          </strong>
        </span>
        <span className="text-gray-500 dark:text-gray-400">
          Purchase {formatCurrency(product.purchase_price)} · Retail{' '}
          {formatCurrency(product.retail_price)}
        </span>
      </div>

      <form onSubmit={handleSubmit} className="space-y-3">
        {mutation.isError && <ErrorBanner>{errorMessage(mutation.error)}</ErrorBanner>}
        <label className="flex flex-col gap-1 text-xs font-bold text-gray-700 dark:text-gray-300">
          <span>Quantity to Add ({product.unit}) *</span>
          <input
            required
            type="number"
            min="0.01"
            step="0.01"
            value={quantity}
            onChange={(e) => setQuantity(e.target.value)}
            className="h-10 rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs font-medium dark:border-zinc-700 dark:bg-zinc-950"
          />
        </label>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <label className="flex flex-col gap-1 text-xs font-bold text-gray-700 dark:text-gray-300">
            <span>New Purchase Price (Optional)</span>
            <input
              type="number"
              min="0"
              step="0.01"
              placeholder={product.purchase_price}
              value={purchasePrice}
              onChange={(e) => setPurchasePrice(e.target.value)}
              className="h-10 rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs font-medium dark:border-zinc-700 dark:bg-zinc-950"
            />
          </label>
          <label className="flex flex-col gap-1 text-xs font-bold text-gray-700 dark:text-gray-300">
            <span>New Retail Price (Optional)</span>
            <input
              type="number"
              min="0"
              step="0.01"
              placeholder={product.retail_price}
              value={retailPrice}
              onChange={(e) => setRetailPrice(e.target.value)}
              className="h-10 rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs font-medium dark:border-zinc-700 dark:bg-zinc-950"
            />
          </label>
        </div>

        <div className="flex flex-col gap-1">
          <SupplierSelectField
            userId={userId}
            companyId={companyId}
            branchId={product.branch_id}
            value={supplierId}
            onChange={(nextId) => {
              setSupplierTouched(true);
              setSupplierId(nextId);
            }}
            disabled={mutation.isPending}
            label="Credit Supplier / Shop (Optional)"
          />
          {supplierId && (
            <span className="text-[11px] font-medium text-amber-700 dark:text-amber-300">
              {(() => {
                const selectedSup = (suppliersQuery.data?.results ?? []).find((s) => s.id === supplierId);
                const qty = Number(quantity || 0);
                const unitCost = purchasePrice !== '' ? Number(purchasePrice) : Number(product.purchase_price);
                const preview = Number.isFinite(qty) && Number.isFinite(unitCost) && qty > 0 && unitCost > 0 ? qty * unitCost : 0;
                const prefix =
                  preview > 0
                    ? `${formatCurrency(preview)} will be added to ${selectedSup?.name ?? 'selected shop'} credit balance. `
                    : '';
                return supplierId === product.default_supplier_id
                  ? `${prefix}Default supplier selected — change here if bought from another shop.`
                  : `${prefix}Adds this stock-in purchase total to the selected shop's credit balance.`;
              })()}
            </span>
          )}
        </div>

        <label className="flex flex-col gap-1 text-xs font-bold text-gray-700 dark:text-gray-300">
          <span>Reference (Optional)</span>
          <input
            maxLength={120}
            value={reference}
            onChange={(e) => setReference(e.target.value)}
            placeholder="e.g. PO-1042"
            className="h-10 rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs font-medium dark:border-zinc-700 dark:bg-zinc-950"
          />
        </label>

        <label className="flex flex-col gap-1 text-xs font-bold text-gray-700 dark:text-gray-300">
          <span>Note (Optional)</span>
          <input
            value={note}
            onChange={(e) => setNote(e.target.value)}
            className="h-10 rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs font-medium dark:border-zinc-700 dark:bg-zinc-950"
          />
        </label>

        <div className="flex items-center justify-end gap-2 pt-2">
          <button
            type="button"
            disabled={mutation.isPending}
            onClick={onClose}
            className="h-9 rounded-xl border border-[#e2d8ce] px-3.5 text-xs font-bold dark:border-zinc-700"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={mutation.isPending}
            className="h-9 rounded-xl bg-[#18181b] px-4 text-xs font-bold text-white disabled:opacity-50 dark:bg-white dark:text-black"
          >
            {mutation.isPending ? 'Recording…' : 'Confirm Stock-In'}
          </button>
        </div>
      </form>
    </ModalFrame>
  );
};

const DeleteProductModal: React.FC<{
  userId: string;
  companyId: string;
  product: InventoryProduct;
  onDeleted: (message: string) => void;
  onClose: () => void;
}> = ({ userId, companyId, product, onDeleted, onClose }) => {
  const deleteMutation = useDeleteInventoryProduct(userId, companyId);
  return (
    <ModalFrame
      title={`Delete ${product.name}?`}
      subtitle="Safe removal respects stock and transaction history."
      onClose={onClose}
      busy={deleteMutation.isPending}
      maxWidthClass="max-w-md"
    >
      <div className="space-y-3 text-xs text-gray-700 dark:text-gray-300">
        {deleteMutation.isError && (
          <ErrorBanner>{errorMessage(deleteMutation.error)}</ErrorBanner>
        )}
        <p>
          If this product has no stock movements or vehicle/garage links, it will be{' '}
          <strong>permanently deleted</strong>.
        </p>
        <p>
          If it has history, it will be safely <strong>deactivated</strong> so past reports and stock logs remain intact.
        </p>
        <div className="flex items-center justify-end gap-2 pt-2">
          <button
            type="button"
            disabled={deleteMutation.isPending}
            onClick={onClose}
            className="h-9 rounded-xl border border-[#e2d8ce] px-3.5 font-bold dark:border-zinc-700 cursor-pointer"
          >
            Cancel
          </button>
          <button
            type="button"
            disabled={deleteMutation.isPending}
            onClick={async () => {
              try {
                const res = await deleteMutation.mutateAsync(product.id);
                onDeleted(res.message);
              } catch {
                // ErrorBanner displays deleteMutation.error
              }
            }}
            className="h-9 rounded-xl bg-red-600 px-4 font-bold text-white hover:bg-red-700 disabled:opacity-50 cursor-pointer"
          >
            {deleteMutation.isPending ? 'Removing…' : 'Confirm Delete'}
          </button>
        </div>
      </div>
    </ModalFrame>
  );
};

const MovementHistoryModal: React.FC<{
  userId: string;
  companyId: string;
  branchId?: string;
  product: InventoryProduct | null;
  canWrite: boolean;
  onClose: () => void;
}> = ({ userId, companyId, branchId, product, canWrite, onClose }) => {
  const [movementType, setMovementType] = useState<InventoryMovementType | ''>('');
  const [page, setPage] = useState(1);
  const [reverseTargetId, setReverseTargetId] = useState<string | null>(null);
  const [reverseReason, setReverseReason] = useState('');
  const [reverseError, setReverseError] = useState<string | null>(null);
  const [reverseNotice, setReverseNotice] = useState<string | null>(null);
  const reverseMutation = useReverseStockMovement(userId, companyId);

  const movementsQuery = useInventoryMovements(userId, {
    companyId,
    branchId,
    productId: product?.id,
    movementType: movementType || undefined,
    page,
  });

  const rows = movementsQuery.data?.results ?? [];

  return (
    <ModalFrame
      title={product ? `Stock History — ${product.name}` : 'All Stock Movements'}
      subtitle={
        product
          ? `Current balance: ${product.stock_qty} ${product.unit}`
          : 'Chronological stock ledger across all inventory products.'
      }
      onClose={onClose}
      maxWidthClass="max-w-4xl"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <select
          aria-label="Filter movement type"
          value={movementType}
          onChange={(e) => {
            setMovementType(e.target.value as InventoryMovementType | '');
            setPage(1);
          }}
          className="h-9 rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs font-semibold dark:border-zinc-700 dark:bg-zinc-950"
        >
          <option value="">All Movement Types</option>
          <option value="OPENING">Opening Stock</option>
          <option value="PURCHASE_IN">Stock In</option>
          <option value="VEHICLE_OUT">Vehicle Out</option>
          <option value="GARAGE_OUT">Garage Out</option>
          <option value="RETURN_IN">Return In</option>
          <option value="ADJUSTMENT">Adjustment</option>
        </select>
      </div>

      {movementsQuery.isPending && (
        <p role="status" className="py-6 text-center text-xs text-gray-500">
          Loading movements…
        </p>
      )}
      {movementsQuery.isError && (
        <ErrorBanner>{errorMessage(movementsQuery.error)}</ErrorBanner>
      )}
      {reverseError && <div className="mb-3"><ErrorBanner>{reverseError}</ErrorBanner></div>}
      {reverseNotice && (
        <p
          role="status"
          className="mb-3 rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-semibold text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300"
        >
          {reverseNotice}
        </p>
      )}
      {reverseTargetId && (
        <div className="mb-3 rounded-xl border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-200">
          <p className="font-bold">Reverse unused stock entry</p>
          <p className="mt-0.5 text-[11px]">
            Removes this batch from stock, refreshes FIFO purchase price, and reverses any linked unpaid supplier credit bill.
          </p>
          <div className="mt-2 flex flex-col gap-2 sm:flex-row sm:flex-wrap sm:items-center">
            <input
              type="text"
              maxLength={500}
              value={reverseReason}
              onChange={(e) => setReverseReason(e.target.value)}
              placeholder="Reason (min 3 characters, e.g. Wrong purchase price)"
              className="h-9 min-w-[200px] flex-1 rounded-lg border border-amber-300 bg-white px-3 text-xs text-gray-900 dark:border-amber-700 dark:bg-zinc-950 dark:text-white"
            />
            <div className="flex shrink-0 items-center gap-1.5">
              <button
                type="button"
                disabled={reverseMutation.isPending}
                onClick={async () => {
                  const clean = reverseReason.trim();
                  if (clean.length < 3) {
                    setReverseError('Please enter a reason of at least 3 characters.');
                    return;
                  }
                  setReverseError(null);
                  setReverseNotice(null);
                  try {
                    const res = await reverseMutation.mutateAsync({
                      movementId: reverseTargetId,
                      reason: clean,
                    });
                    setReverseTargetId(null);
                    setReverseReason('');
                    setReverseNotice(
                      res.linked_supplier_entry_reversed
                        ? 'Stock entry reversed and linked supplier credit entry reversed.'
                        : 'Stock entry reversed.',
                    );
                  } catch (err) {
                    setReverseError(errorMessage(err));
                  }
                }}
                className="h-9 whitespace-nowrap rounded-lg bg-red-600 px-3 font-bold text-white hover:bg-red-700 disabled:opacity-50 cursor-pointer"
              >
                {reverseMutation.isPending ? 'Reversing…' : 'Confirm Reverse'}
              </button>
              <button
                type="button"
                disabled={reverseMutation.isPending}
                onClick={() => {
                  setReverseTargetId(null);
                  setReverseReason('');
                  setReverseError(null);
                }}
                className="h-9 whitespace-nowrap rounded-lg border border-amber-400 px-3 font-bold hover:bg-amber-100 dark:border-amber-700 dark:hover:bg-amber-900/40 cursor-pointer"
              >
                Cancel
              </button>
            </div>
          </div>
        </div>
      )}
      {movementsQuery.isSuccess && rows.length === 0 && (
        <p className="py-6 text-center text-xs text-gray-500">
          No stock movements recorded yet.
        </p>
      )}
      {movementsQuery.isSuccess && rows.length > 0 && (
        <>
          {/* Mobile movement cards */}
          <div className="space-y-2 md:hidden">
            {rows.map((row) => (
              <div
                key={row.id}
                className="space-y-1.5 rounded-xl border border-[#efe7df] bg-white p-3 text-xs dark:border-zinc-800 dark:bg-zinc-950"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${MOVEMENT_BADGE_CLASS[row.movement_type]}`}>
                    {MOVEMENT_LABEL[row.movement_type]}
                  </span>
                  <span className="text-[11px] text-gray-500">
                    {new Date(row.created_at).toLocaleDateString('en-IN')}
                  </span>
                </div>
                {!product && <div className="font-bold text-gray-900 dark:text-white">{row.product_name}</div>}
                <div className="flex items-center justify-between gap-2 tabular-nums">
                  <span className="font-bold">{row.quantity} {row.product_unit}</span>
                  <span className="text-gray-600 dark:text-gray-300">Bal: <strong>{row.balance_after}</strong></span>
                </div>
                <div className="text-[11px] text-gray-500 tabular-nums">
                  {formatCurrency(row.unit_purchase_price)} / {formatCurrency(row.unit_retail_price)}
                  {row.reference ? ` · ${row.reference}` : ''}
                </div>
                {canWrite && row.can_reverse && (
                  <div className="flex justify-end pt-0.5">
                    <button
                      type="button"
                      disabled={reverseMutation.isPending}
                      onClick={() => {
                        setReverseError(null);
                        setReverseNotice(null);
                        setReverseReason('');
                        setReverseTargetId(row.id);
                      }}
                      className="inline-flex h-7 items-center gap-1 rounded-full border border-red-200 px-2.5 text-[10px] font-bold text-red-600 dark:border-red-900 dark:text-red-400 cursor-pointer"
                    >
                      <RotateCcw className="h-2.5 w-2.5" />
                      Reverse
                    </button>
                  </div>
                )}
              </div>
            ))}
          </div>

          <div className="hidden overflow-x-auto md:block">
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-[#efe7df] text-[10px] font-extrabold uppercase tracking-wider text-gray-500 dark:border-zinc-800">
                  <th className="py-2 pr-3">Type</th>
                  {!product && <th className="py-2 pr-3">Product</th>}
                  <th className="py-2 pr-3 text-right">Qty</th>
                  <th className="py-2 pr-3 text-right">Balance</th>
                  <th className="py-2 pr-3 text-right">Purchase / Retail</th>
                  <th className="py-2 pr-3">Reference</th>
                  <th className="py-2 pr-3">Date</th>
                  {canWrite && <th className="py-2 text-right">Action</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-[#f2ebe5] dark:divide-zinc-800">
                {rows.map((row) => (
                  <tr key={row.id}>
                    <td className="py-2.5 pr-3">
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                          MOVEMENT_BADGE_CLASS[row.movement_type]
                        }`}
                      >
                        {MOVEMENT_LABEL[row.movement_type]}
                      </span>
                    </td>
                    {!product && (
                      <td className="py-2.5 pr-3 font-semibold">{row.product_name}</td>
                    )}
                    <td className="py-2.5 pr-3 text-right font-bold tabular-nums">
                      {row.quantity} {row.product_unit}
                    </td>
                    <td className="py-2.5 pr-3 text-right font-semibold tabular-nums">
                      {row.balance_after}
                    </td>
                    <td className="py-2.5 pr-3 text-right tabular-nums text-gray-600 dark:text-gray-300">
                      {formatCurrency(row.unit_purchase_price)} /{' '}
                      {formatCurrency(row.unit_retail_price)}
                    </td>
                    <td className="py-2.5 pr-3 text-gray-600 dark:text-gray-300">
                      {row.reference || '—'}
                    </td>
                    <td className="py-2.5 pr-3 text-[11px] text-gray-500">
                      {new Date(row.created_at).toLocaleString()}
                    </td>
                    {canWrite && (
                      <td className="py-2.5 pl-2 text-right whitespace-nowrap">
                        {row.can_reverse && (
                          <button
                            type="button"
                            disabled={reverseMutation.isPending}
                            onClick={() => {
                              setReverseError(null);
                              setReverseNotice(null);
                              setReverseReason('');
                              setReverseTargetId(row.id);
                            }}
                            className="inline-flex h-6 items-center gap-1 whitespace-nowrap rounded-full border border-red-200 px-2.5 text-[10px] font-bold text-red-600 hover:bg-red-50 disabled:opacity-40 dark:border-red-900 dark:text-red-400 dark:hover:bg-red-950/40 cursor-pointer"
                          >
                            <RotateCcw className="h-2.5 w-2.5" />
                            Reverse
                          </button>
                        )}
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="mt-3 flex items-center justify-between border-t border-[#f2ebe5] pt-3 text-xs dark:border-zinc-800">
            <span className="text-gray-500">
              Page {page} ({movementsQuery.data.count} total)
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={!movementsQuery.data.previous}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                className="rounded-lg border border-[#e2d8ce] px-3 py-1 font-bold disabled:opacity-40 dark:border-zinc-700"
              >
                Previous
              </button>
              <button
                type="button"
                disabled={!movementsQuery.data.next}
                onClick={() => setPage((p) => p + 1)}
                className="rounded-lg border border-[#e2d8ce] px-3 py-1 font-bold disabled:opacity-40 dark:border-zinc-700"
              >
                Next
              </button>
            </div>
          </div>
        </>
      )}
    </ModalFrame>
  );
};

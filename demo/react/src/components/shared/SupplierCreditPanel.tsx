import React, { useMemo, useState } from 'react';
import {
  FileText,
  IndianRupee,
  Plus,
  Printer,
  RotateCcw,
  RotateCw,
  Search,
  Store,
  Trash2,
  X,
} from 'lucide-react';
import {
  InventorySupplier,
  SupplierEntryType,
  SupplierPaymentMode,
} from '../../api/inventoryApi';
import {
  useCreateSupplier,
  useCreateSupplierEntry,
  useDeleteSupplier,
  useInventoryProducts,
  useReturnSupplierProduct,
  useReverseSupplierEntry,
  useSupplierEntries,
  useSuppliers,
  useUpdateSupplier,
} from '../../api/inventoryQueries';
import { ApiError } from '../../api/apiError';
import { buildFormalDocumentHtml } from '../../utils/formalPrint';
import { printHtml } from '../../utils/garagePrint';
import { istDateTimeLocal, istLocalToIso } from '../../utils/istDate';
import { PageKpiRow } from './PageKpiRow';
import {
  LockedTableShell,
  LOCKED_TABLE_TBODY_CLASS,
  LOCKED_TABLE_THEAD_CLASS,
} from './LockedTableShell';

interface Props {
  companyId: string;
  companyName: string;
  userId: string;
  canWrite: boolean;
  defaultBranchId?: string | null;
}

function fmtINR(value: string | number): string {
  const num = typeof value === 'number' ? value : Number(value || 0);
  if (!Number.isFinite(num)) return '₹0.00';
  return `₹${num.toLocaleString('en-IN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

function errMsg(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return 'Request failed. Please try again.';
}

const ENTRY_TYPE_BADGE: Record<SupplierEntryType, { label: string; cls: string }> = {
  PURCHASE: {
    label: 'Credit Bill',
    cls: 'border border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-300',
  },
  PAYMENT: {
    label: 'Payment',
    cls: 'border border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300',
  },
  RETURN: {
    label: 'Return',
    cls: 'border border-sky-200 bg-sky-50 text-sky-700 dark:border-sky-900 dark:bg-sky-950/40 dark:text-sky-300',
  },
};

const ModalBackdrop: React.FC<{
  title: string;
  subtitle?: string;
  onClose: () => void;
  busy?: boolean;
  maxWidth?: string;
  children: React.ReactNode;
}> = ({ title, subtitle, onClose, busy = false, maxWidth = 'max-w-lg', children }) => (
  <div
    className="fixed inset-0 z-[70] flex items-center justify-center bg-black/50 p-3"
    role="presentation"
    onMouseDown={(e) => {
      if (e.target === e.currentTarget && !busy) onClose();
    }}
  >
    <section
      role="dialog"
      aria-modal="true"
      aria-label={title}
      className={`w-full ${maxWidth} max-h-[90vh] overflow-y-auto rounded-2xl border border-[#f0eae3] bg-[var(--theme-card-bg,#FFFCFA)] p-5 shadow-2xl dark:border-zinc-800 dark:bg-zinc-900`}
    >
      <div className="mb-4 flex items-start justify-between gap-3 border-b border-[#f2ebe5] pb-3 dark:border-zinc-800">
        <div>
          <h2 className="text-base font-extrabold text-gray-950 dark:text-white">{title}</h2>
          {subtitle && (
            <p className="mt-0.5 text-xs text-gray-500 dark:text-gray-400">{subtitle}</p>
          )}
        </div>
        <button
          type="button"
          aria-label={`Close ${title}`}
          disabled={busy}
          onClick={onClose}
          className="rounded-full p-1.5 text-gray-500 hover:bg-gray-100 disabled:opacity-40 dark:hover:bg-zinc-800 cursor-pointer"
        >
          <X className="h-4 w-4" />
        </button>
      </div>
      {children}
    </section>
  </div>
);

export const SupplierCreditPanel: React.FC<Props> = ({
  companyId,
  companyName,
  userId,
  canWrite,
  defaultBranchId = null,
}) => {
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState<'active' | 'all' | 'inactive'>('active');
  const [addOpen, setAddOpen] = useState(false);
  const [newName, setNewName] = useState('');
  const [newPhone, setNewPhone] = useState('');
  const [newNotes, setNewNotes] = useState('');
  const [addError, setAddError] = useState<string | null>(null);

  const [billSupplier, setBillSupplier] = useState<InventorySupplier | null>(null);
  const [billType, setBillType] = useState<SupplierEntryType>('PAYMENT');
  const [billAmount, setBillAmount] = useState('');
  const [billPaidNow, setBillPaidNow] = useState('');
  const [billMode, setBillMode] = useState<SupplierPaymentMode>('CASH');
  const [billRef, setBillRef] = useState('');
  const [billDesc, setBillDesc] = useState('');
  const [billDate, setBillDate] = useState(istDateTimeLocal);
  const [billError, setBillError] = useState<string | null>(null);
  const [returnMode, setReturnMode] = useState<'product' | 'amount'>('product');
  const [returnProductId, setReturnProductId] = useState('');
  const [returnQty, setReturnQty] = useState('');
  const [returnUnitPrice, setReturnUnitPrice] = useState('');

  const [statementSupplier, setStatementSupplier] = useState<InventorySupplier | null>(null);
  const [reverseError, setReverseError] = useState<string | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<InventorySupplier | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [actionNotice, setActionNotice] = useState<string | null>(null);

  const suppliersQuery = useSuppliers(userId, companyId, {
    search,
    isActive: statusFilter === 'all' ? undefined : statusFilter === 'active',
  });
  const createSupplier = useCreateSupplier(userId, companyId);
  const updateSupplier = useUpdateSupplier(userId, companyId);
  const deleteSupplier = useDeleteSupplier(userId, companyId);
  const createEntry = useCreateSupplierEntry(userId, companyId);
  const returnProduct = useReturnSupplierProduct(userId, companyId);
  const reverseEntry = useReverseSupplierEntry(userId, companyId);
  const entriesQuery = useSupplierEntries(userId, companyId, statementSupplier?.id);
  const productsQuery = useInventoryProducts(
    userId,
    { companyId, isActive: true, page: 1 },
    { enabled: Boolean(userId && companyId && billSupplier && billType === 'RETURN') },
  );

  const availableProducts = useMemo(() => {
    const list = (productsQuery.data?.results ?? []).filter((p) => Number(p.stock_qty) > 0);
    if (!billSupplier) return list;
    return [...list].sort((a, b) => {
      const aMatch = a.default_supplier_id === billSupplier.id ? 0 : 1;
      const bMatch = b.default_supplier_id === billSupplier.id ? 0 : 1;
      return aMatch - bMatch;
    });
  }, [billSupplier, productsQuery.data?.results]);

  const selectedReturnProduct = useMemo(
    () => availableProducts.find((p) => p.id === returnProductId) ?? null,
    [availableProducts, returnProductId],
  );

  const computedReturnAmount = useMemo(() => {
    if (!selectedReturnProduct) return 0;
    const qty = Number(returnQty || 0);
    const price = returnUnitPrice !== '' ? Number(returnUnitPrice) : Number(selectedReturnProduct.purchase_price);
    if (!Number.isFinite(qty) || !Number.isFinite(price) || qty <= 0 || price <= 0) return 0;
    return qty * price;
  }, [returnQty, returnUnitPrice, selectedReturnProduct]);

  const suppliers = suppliersQuery.data?.results ?? [];
  const summary = suppliersQuery.data?.summary;

  const addedToCredit = useMemo(() => {
    const a = Number(billAmount || 0);
    const p = Number(billPaidNow || 0);
    if (!Number.isFinite(a) || a <= 0) return 0;
    const paid = Number.isFinite(p) && p > 0 ? p : 0;
    return Math.max(0, a - paid);
  }, [billAmount, billPaidNow]);

  const openEntryModal = (supplier: InventorySupplier, type: SupplierEntryType) => {
    setBillSupplier(supplier);
    setBillType(type);
    setBillAmount('');
    setBillPaidNow('');
    setBillMode('CASH');
    setBillRef('');
    setBillDesc('');
    setBillDate(istDateTimeLocal());
    setBillError(null);
    setReturnMode(type === 'RETURN' ? 'product' : 'amount');
    setReturnProductId('');
    setReturnQty('');
    setReturnUnitPrice('');
  };

  const handleAddSupplier = async (e: React.FormEvent) => {
    e.preventDefault();
    setAddError(null);
    if (!newName.trim()) {
      setAddError('Shop / Supplier name is required.');
      return;
    }
    try {
      await createSupplier.mutateAsync({
        company_id: companyId,
        branch_id: defaultBranchId || null,
        name: newName.trim(),
        phone: newPhone.trim(),
        notes: newNotes.trim(),
      });
      setAddOpen(false);
      setNewName('');
      setNewPhone('');
      setNewNotes('');
    } catch (err) {
      setAddError(errMsg(err));
    }
  };

  const handleSaveEntry = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!billSupplier) return;
    setBillError(null);
    if (billType === 'RETURN' && returnMode === 'product') {
      if (!selectedReturnProduct) {
        setBillError('Select a product to return (or switch to Amount Return).');
        return;
      }
      const qty = Number(returnQty);
      if (!Number.isFinite(qty) || qty <= 0) {
        setBillError('Enter a valid return quantity greater than 0.');
        return;
      }
      if (qty > Number(selectedReturnProduct.stock_qty)) {
        setBillError(`Only ${selectedReturnProduct.stock_qty} ${selectedReturnProduct.unit} available in stock.`);
        return;
      }
      try {
        const res = await returnProduct.mutateAsync({
          supplierId: billSupplier.id,
          input: {
            company_id: companyId,
            product_id: selectedReturnProduct.id,
            quantity: qty.toFixed(2),
            ...(returnUnitPrice !== '' ? { unit_price: Number(returnUnitPrice).toFixed(2) } : {}),
            reference: billRef.trim(),
            description: billDesc.trim(),
            effective_at: istLocalToIso(billDate),
          },
        });
        setActionNotice(
          `Returned ${qty} ${selectedReturnProduct.unit} ${selectedReturnProduct.name} (${fmtINR(res.entry.amount)}). Stock & balance updated.`,
        );
        setBillSupplier(null);
      } catch (err) {
        setBillError(errMsg(err));
      }
      return;
    }
    const amt = Number(billAmount);
    if (!Number.isFinite(amt) || amt <= 0) {
      setBillError('Enter a valid amount greater than 0.');
      return;
    }
    try {
      await createEntry.mutateAsync({
        supplierId: billSupplier.id,
        input: {
          company_id: companyId,
          branch_id: defaultBranchId || billSupplier.branch_id || null,
          entry_type: billType,
          amount: amt.toFixed(2),
          ...(billType === 'PURCHASE' && Number(billPaidNow || 0) > 0
            ? {
                paid_now_amount: Number(billPaidNow).toFixed(2),
                payment_mode: billMode || 'CASH',
              }
            : {}),
          ...(billType === 'PAYMENT' ? { payment_mode: billMode || 'CASH' } : {}),
          reference: billRef.trim(),
          description: billDesc.trim(),
          effective_at: istLocalToIso(billDate),
        },
      });
      setBillSupplier(null);
    } catch (err) {
      setBillError(errMsg(err));
    }
  };

  const handleReverse = async (entryId: string) => {
    if (!statementSupplier) return;
    const reason = window.prompt('Reason for reversing this entry (min 3 characters):');
    if (reason === null) return;
    if (reason.trim().length < 3) {
      setReverseError('Please enter a reason of at least 3 characters.');
      return;
    }
    setReverseError(null);
    try {
      await reverseEntry.mutateAsync({
        supplierId: statementSupplier.id,
        entryId,
        reason: reason.trim(),
      });
    } catch (err) {
      setReverseError(errMsg(err));
    }
  };

  const handlePrintStatement = () => {
    if (!entriesQuery.data) return;
    const { supplier, results } = entriesQuery.data;
    const html = buildFormalDocumentHtml(
      {
        companyName: companyName || 'VIRMS',
        title: `Supplier Statement — ${supplier.name}`,
        subtitle: supplier.phone ? `Phone: ${supplier.phone}` : 'Shop Credit Account',
        documentCode: 'SUPPLIER-STATEMENT',
        orientation: 'portrait',
        kpis: [
          { label: 'Total Purchased', value: fmtINR(supplier.total_purchased) },
          { label: 'Total Paid', value: fmtINR(supplier.total_paid) },
          { label: 'Returns', value: fmtINR(supplier.total_returned) },
          { label: 'Balance Due', value: fmtINR(supplier.balance_due) },
        ],
        sections: [
          {
            title: 'Ledger Entries',
            columns: [
              { key: 'date', label: 'Date', align: 'center', format: 'text' },
              { key: 'type', label: 'Type', align: 'center', format: 'text' },
              { key: 'details', label: 'Details / Ref', align: 'left', format: 'text' },
              { key: 'amount', label: 'Amount', align: 'right', format: 'currency' },
              { key: 'running', label: 'Balance', align: 'right', format: 'currency' },
            ],
            rows: results.map((r) => ({
              date: new Date(r.effective_at).toLocaleDateString('en-IN'),
              type: r.is_reversed
                ? `${ENTRY_TYPE_BADGE[r.entry_type].label} (Rev)`
                : ENTRY_TYPE_BADGE[r.entry_type].label,
              details: [r.description, r.reference, r.payment_mode].filter(Boolean).join(' · ') || '—',
              amount: r.amount,
              running: r.running_balance ?? '0.00',
            })),
            totals: {
              date: 'Due',
              type: '',
              details: '',
              amount: '',
              running: supplier.balance_due,
            },
          },
        ],
      },
      'portrait',
      'color',
      'A4',
    );
    printHtml(html);
  };

  return (
    <div className="space-y-3">
      <PageKpiRow
        status={
          suppliersQuery.isPending
            ? 'loading'
            : suppliersQuery.isError
            ? 'unavailable'
            : 'ready'
        }
        items={[
          {
            label: 'Total Shops',
            value: String(summary?.active_suppliers ?? suppliers.length),
          },
          {
            label: 'Total Credit Purchased',
            value: fmtINR(summary?.total_purchased ?? '0.00'),
          },
          {
            label: 'Total Paid',
            value: fmtINR(summary?.total_paid ?? '0.00'),
          },
          {
            label: 'Total Balance Due',
            value: fmtINR(summary?.total_balance_due ?? '0.00'),
          },
        ]}
      />

      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex flex-1 flex-wrap items-center gap-2">
          <div className="relative w-full sm:max-w-xs">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-gray-400" />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search shop name or phone…"
              className="h-9 w-full rounded-full border border-[#e2d8ce] bg-white pl-9 pr-3 text-xs text-gray-900 outline-none focus:border-[var(--theme-primary)] dark:border-zinc-700 dark:bg-zinc-900 dark:text-white"
            />
          </div>
          <select
            aria-label="Filter shop status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value as 'active' | 'all' | 'inactive')}
            className="h-9 rounded-full border border-[#e2d8ce] bg-white px-3 text-xs font-semibold text-gray-800 outline-none focus:border-[var(--theme-primary)] dark:border-zinc-700 dark:bg-zinc-900 dark:text-white"
          >
            <option value="active">Active Only</option>
            <option value="all">All Status</option>
            <option value="inactive">Inactive Only</option>
          </select>
        </div>
        {canWrite && (
          <button
            type="button"
            onClick={() => {
              setAddError(null);
              setAddOpen(true);
            }}
            className="inline-flex h-9 items-center justify-center gap-1.5 rounded-full bg-[var(--theme-primary)] px-4 text-xs font-bold text-white shadow-sm transition hover:opacity-90 cursor-pointer"
          >
            <Plus className="h-3.5 w-3.5" />
            <span>Add Shop / Supplier</span>
          </button>
        )}
      </div>

      {suppliersQuery.isError && (
        <p
          role="alert"
          className="rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs font-semibold text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300"
        >
          {errMsg(suppliersQuery.error)}
        </p>
      )}

      <p className="text-[11px] text-gray-500 dark:text-gray-400">
        Credit purchases are recorded directly from <strong>Vehicle Expenses</strong>, <strong>Garage Costs</strong>, or <strong>Inventory → + Stock</strong>. Use this page for payments, returns, statements, and managing shops.
      </p>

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

      <LockedTableShell>
        <table className="w-full min-w-[680px] border-collapse text-left text-xs">
          <thead className={LOCKED_TABLE_THEAD_CLASS}>
            <tr>
              <th className="px-4 py-3">Shop / Supplier</th>
              <th className="px-4 py-3">Phone</th>
              <th className="px-4 py-3 text-right">Purchased</th>
              <th className="px-4 py-3 text-right">Paid</th>
              <th className="px-4 py-3 text-right">Balance Due</th>
              <th className="px-4 py-3 text-right">Actions</th>
            </tr>
          </thead>
          <tbody className={LOCKED_TABLE_TBODY_CLASS}>
            {suppliersQuery.isPending ? (
              <tr>
                <td colSpan={6} className="px-4 py-8 text-center text-gray-500">
                  Loading shops &amp; credit balances…
                </td>
              </tr>
            ) : suppliers.length === 0 ? (
              <tr>
                <td colSpan={6} className="px-4 py-10 text-center text-gray-500">
                  <Store className="mx-auto mb-2 h-6 w-6 opacity-40" />
                  <p className="font-semibold">No shops / suppliers added yet.</p>
                  <p className="mt-0.5 text-[11px]">
                    Add shops like &ldquo;Excellent&rdquo; or &ldquo;Favourite&rdquo; to track credit purchases and balances.
                  </p>
                </td>
              </tr>
            ) : (
              suppliers.map((sup) => {
                const due = Number(sup.balance_due);
                return (
                  <tr
                    key={sup.id}
                    className="hover:bg-gray-50/70 dark:hover:bg-zinc-800/40 transition-colors"
                  >
                    <td className="px-4 py-3">
                      <div className="flex flex-wrap items-center gap-1.5 font-bold text-gray-950 dark:text-white">
                        <span>{sup.name}</span>
                        {!sup.is_active && (
                          <span className="rounded-full border border-gray-200 bg-gray-100 px-1.5 py-0.5 text-[9px] font-bold uppercase text-gray-600 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-400">
                            Inactive
                          </span>
                        )}
                      </div>
                      {sup.notes && (
                        <div className="text-[11px] text-gray-500 dark:text-gray-400">
                          {sup.notes}
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-3 text-gray-600 dark:text-gray-300">
                      {sup.phone || '—'}
                    </td>
                    <td className="px-4 py-3 text-right font-mono font-semibold text-gray-900 dark:text-gray-100">
                      {fmtINR(sup.total_purchased)}
                    </td>
                    <td className="px-4 py-3 text-right font-mono font-semibold text-emerald-700 dark:text-emerald-400">
                      {fmtINR(sup.total_paid)}
                    </td>
                    <td className="px-4 py-3 text-right font-mono font-extrabold">
                      {due > 0 ? (
                        <span className="text-red-600 dark:text-red-400">
                          {fmtINR(sup.balance_due)}
                        </span>
                      ) : (
                        <span className="inline-flex items-center rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[10px] font-bold text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300">
                          Settled
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <div className="inline-flex flex-wrap justify-end gap-1.5">
                        {canWrite && sup.is_active && (
                          <>
                            <button
                              type="button"
                              disabled={due <= 0}
                              onClick={() => openEntryModal(sup, 'PAYMENT')}
                              className="inline-flex h-7 items-center gap-1 rounded-full bg-emerald-600 px-2.5 text-[11px] font-bold text-white hover:bg-emerald-700 disabled:opacity-40 cursor-pointer"
                            >
                              <IndianRupee className="h-3 w-3" />
                              Pay
                            </button>
                            <button
                              type="button"
                              disabled={due <= 0}
                              onClick={() => openEntryModal(sup, 'RETURN')}
                              className="inline-flex h-7 items-center gap-1 rounded-full border border-sky-200 bg-sky-50 px-2.5 text-[11px] font-bold text-sky-700 hover:bg-sky-100 disabled:opacity-40 dark:border-sky-900 dark:bg-sky-950/40 dark:text-sky-300 cursor-pointer"
                            >
                              <RotateCcw className="h-3 w-3" />
                              Return
                            </button>
                          </>
                        )}
                        <button
                          type="button"
                          onClick={() => {
                            setReverseError(null);
                            setStatementSupplier(sup);
                          }}
                          className="inline-flex h-7 items-center gap-1 rounded-full border border-[#e2d8ce] bg-white px-2.5 text-[11px] font-bold text-gray-800 hover:bg-gray-50 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-200 cursor-pointer"
                        >
                          <FileText className="h-3 w-3" />
                          Statement
                        </button>
                        {canWrite && sup.is_active && (
                          <button
                            type="button"
                            aria-label={`Delete ${sup.name}`}
                            onClick={() => {
                              setDeleteError(null);
                              setDeleteTarget(sup);
                            }}
                            className="inline-flex h-7 items-center gap-1 rounded-full border border-red-200 bg-white px-2.5 text-[11px] font-bold text-red-600 hover:bg-red-50 dark:border-red-900 dark:bg-zinc-800 dark:text-red-400 dark:hover:bg-red-950/40 cursor-pointer"
                          >
                            <Trash2 className="h-3 w-3" />
                            Delete
                          </button>
                        )}
                        {canWrite && !sup.is_active && (
                          <button
                            type="button"
                            disabled={updateSupplier.isPending}
                            onClick={async () => {
                              setActionNotice(null);
                              try {
                                await updateSupplier.mutateAsync({
                                  supplierId: sup.id,
                                  input: { is_active: true },
                                });
                                setActionNotice(`${sup.name} reactivated.`);
                              } catch (err) {
                                setActionNotice(errMsg(err));
                              }
                            }}
                            className="inline-flex h-7 items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 text-[11px] font-bold text-emerald-700 hover:bg-emerald-100 disabled:opacity-40 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300 cursor-pointer"
                          >
                            <RotateCw className="h-3 w-3" />
                            Reactivate
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </LockedTableShell>

      {/* Add Shop Modal */}
      {addOpen && (
        <ModalBackdrop
          title="Add Shop / Supplier"
          subtitle="Create a shop profile to track credit purchases and balance due."
          onClose={() => setAddOpen(false)}
          busy={createSupplier.isPending}
        >
          <form onSubmit={handleAddSupplier} className="space-y-3">
            <div>
              <label className="mb-1 block text-xs font-bold text-gray-700 dark:text-gray-300">
                Shop / Supplier Name *
              </label>
              <input
                required
                maxLength={160}
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                placeholder="e.g. Excellent Auto Parts"
                className="h-10 w-full rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-bold text-gray-700 dark:text-gray-300">
                Phone (optional)
              </label>
              <input
                maxLength={40}
                value={newPhone}
                onChange={(e) => setNewPhone(e.target.value)}
                placeholder="Optional"
                className="h-10 w-full rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-bold text-gray-700 dark:text-gray-300">
                Notes (optional)
              </label>
              <input
                maxLength={500}
                value={newNotes}
                onChange={(e) => setNewNotes(e.target.value)}
                placeholder="e.g. Spares / Paint / Electrical"
                className="h-10 w-full rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
              />
            </div>
            {addError && (
              <p role="alert" className="text-xs font-semibold text-red-600 dark:text-red-400">
                {addError}
              </p>
            )}
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setAddOpen(false)}
                className="h-9 rounded-full border border-[#e2d8ce] px-4 text-xs font-bold dark:border-zinc-700 cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={createSupplier.isPending}
                className="h-9 rounded-full bg-[var(--theme-primary)] px-4 text-xs font-bold text-white disabled:opacity-50 cursor-pointer"
              >
                {createSupplier.isPending ? 'Saving…' : 'Save Shop'}
              </button>
            </div>
          </form>
        </ModalBackdrop>
      )}

      {/* Credit Bill / Pay Balance Modal */}
      {billSupplier && (
        <ModalBackdrop
          title={
            billType === 'PURCHASE'
              ? `Credit Purchase — ${billSupplier.name}`
              : billType === 'PAYMENT'
              ? `Pay Balance — ${billSupplier.name}`
              : `Return / Credit Note — ${billSupplier.name}`
          }
          subtitle={`Current Balance Due: ${fmtINR(billSupplier.balance_due)}`}
          onClose={() => setBillSupplier(null)}
          busy={createEntry.isPending || returnProduct.isPending}
        >
          <form onSubmit={handleSaveEntry} className="space-y-3">
            <div className="flex gap-1.5 rounded-full bg-gray-100 p-1 text-xs font-bold dark:bg-zinc-800">
              {(['PAYMENT', 'RETURN'] as SupplierEntryType[]).map((t) => (
                <button
                  key={t}
                  type="button"
                  onClick={() => {
                    setBillType(t);
                    setBillError(null);
                  }}
                  className={`flex-1 rounded-full py-1.5 text-[11px] transition cursor-pointer ${
                    billType === t
                      ? 'bg-white text-gray-950 shadow-sm dark:bg-zinc-900 dark:text-white'
                      : 'text-gray-500 hover:text-gray-800 dark:text-gray-400'
                  }`}
                >
                  {ENTRY_TYPE_BADGE[t].label}
                </button>
              ))}
            </div>

            {billType !== 'PURCHASE' && (
              <div className="flex items-center justify-between rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs dark:border-red-900/50 dark:bg-red-950/40">
                <span className="font-semibold text-red-700 dark:text-red-300">
                  Current Due: <strong>{fmtINR(billSupplier.balance_due)}</strong>
                </span>
                {Number(billSupplier.balance_due) > 0 && (billType === 'PAYMENT' || returnMode === 'amount') && (
                  <button
                    type="button"
                    onClick={() => setBillAmount(billSupplier.balance_due)}
                    className="rounded-full bg-red-600 px-2.5 py-1 text-[10px] font-bold text-white cursor-pointer"
                  >
                    {billType === 'RETURN' ? 'Return Full Balance' : 'Pay Full Balance'}
                  </button>
                )}
              </div>
            )}

            {billType === 'RETURN' && (
              <div className="flex gap-1.5 rounded-full bg-sky-50 p-1 text-[11px] font-bold dark:bg-sky-950/30">
                <button
                  type="button"
                  onClick={() => {
                    setReturnMode('product');
                    setBillError(null);
                  }}
                  className={`flex-1 rounded-full py-1 transition cursor-pointer ${
                    returnMode === 'product'
                      ? 'bg-white text-sky-900 shadow-sm dark:bg-zinc-900 dark:text-sky-200'
                      : 'text-sky-700/80 hover:text-sky-900 dark:text-sky-300/70'
                  }`}
                >
                  Product Qty Return
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setReturnMode('amount');
                    setBillError(null);
                  }}
                  className={`flex-1 rounded-full py-1 transition cursor-pointer ${
                    returnMode === 'amount'
                      ? 'bg-white text-sky-900 shadow-sm dark:bg-zinc-900 dark:text-sky-200'
                      : 'text-sky-700/80 hover:text-sky-900 dark:text-sky-300/70'
                  }`}
                >
                  Amount Return (₹)
                </button>
              </div>
            )}

            {billType === 'RETURN' && returnMode === 'product' ? (
              <div className="space-y-3">
                <div>
                  <label className="mb-1 block text-xs font-bold text-gray-700 dark:text-gray-300">
                    Select Product to Return *
                  </label>
                  <select
                    required
                    value={returnProductId}
                    onChange={(e) => {
                      const nextId = e.target.value;
                      setReturnProductId(nextId);
                      const match = availableProducts.find((p) => p.id === nextId);
                      setReturnUnitPrice(match ? match.purchase_price : '');
                    }}
                    className="h-10 w-full rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
                  >
                    <option value="">
                      {productsQuery.isPending
                        ? 'Loading products…'
                        : availableProducts.length === 0
                          ? 'No stocked products — use Amount Return'
                          : 'Choose product…'}
                    </option>
                    {availableProducts.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.default_supplier_id === billSupplier.id ? '★ ' : ''}
                        {p.name} — {p.stock_qty} {p.unit} in stock @ {fmtINR(p.purchase_price)}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div>
                    <label className="mb-1 block text-xs font-bold text-gray-700 dark:text-gray-300">
                      Return Qty {selectedReturnProduct ? `(${selectedReturnProduct.unit}, max ${selectedReturnProduct.stock_qty})` : ''} *
                    </label>
                    <input
                      required
                      type="number"
                      min="0.01"
                      max={selectedReturnProduct ? selectedReturnProduct.stock_qty : undefined}
                      step="0.01"
                      value={returnQty}
                      onChange={(e) => setReturnQty(e.target.value)}
                      placeholder="e.g. 2"
                      className="h-10 w-full rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs font-mono dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-bold text-gray-700 dark:text-gray-300">
                      Unit Price (₹, auto)
                    </label>
                    <input
                      type="number"
                      min="0.01"
                      step="0.01"
                      value={returnUnitPrice}
                      onChange={(e) => setReturnUnitPrice(e.target.value)}
                      placeholder={selectedReturnProduct?.purchase_price ?? 'Auto'}
                      className="h-10 w-full rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs font-mono dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
                    />
                  </div>
                </div>

                {computedReturnAmount > 0 && (
                  <div className="rounded-xl border border-sky-200 bg-sky-50 px-3 py-2 text-xs text-sky-900 dark:border-sky-900/50 dark:bg-sky-950/30 dark:text-sky-200">
                    Auto-calculated Return: <strong>{fmtINR(computedReturnAmount)}</strong> — deducts{' '}
                    <strong>{returnQty} {selectedReturnProduct?.unit}</strong> from stock &amp; lowers shop balance due.
                  </div>
                )}
              </div>
            ) : (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label className="mb-1 block text-xs font-bold text-gray-700 dark:text-gray-300">
                  {billType === 'PURCHASE' ? 'Bill Amount (₹) *' : 'Amount (₹) *'}
                </label>
                <input
                  required
                  type="number"
                  min="0.01"
                  step="0.01"
                  value={billAmount}
                  onChange={(e) => setBillAmount(e.target.value)}
                  className="h-10 w-full rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs font-mono dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
                />
              </div>

              {billType === 'PURCHASE' ? (
                <div>
                  <label className="mb-1 block text-xs font-bold text-gray-700 dark:text-gray-300">
                    Paid Now (₹, optional)
                  </label>
                  <input
                    type="number"
                    min="0"
                    step="0.01"
                    value={billPaidNow}
                    onChange={(e) => setBillPaidNow(e.target.value)}
                    placeholder="0.00 (Full credit)"
                    className="h-10 w-full rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs font-mono dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
                  />
                </div>
              ) : billType === 'PAYMENT' ? (
                <div>
                  <label className="mb-1 block text-xs font-bold text-gray-700 dark:text-gray-300">
                    Payment Mode
                  </label>
                  <select
                    value={billMode || 'CASH'}
                    onChange={(e) => setBillMode(e.target.value as SupplierPaymentMode)}
                    className="h-10 w-full rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
                  >
                    <option value="CASH">Cash</option>
                    <option value="BANK">Bank</option>
                    <option value="UPI">UPI</option>
                  </select>
                </div>
              ) : null}
            </div>
            )}

            {billType === 'PURCHASE' && Number(billAmount || 0) > 0 && (
              <div className="rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900 dark:border-amber-900/50 dark:bg-amber-950/30 dark:text-amber-200">
                Added to Credit Balance: <strong>{fmtINR(addedToCredit)}</strong>
              </div>
            )}

            {billType === 'PURCHASE' && Number(billPaidNow || 0) > 0 && (
              <div>
                <label className="mb-1 block text-xs font-bold text-gray-700 dark:text-gray-300">
                  Payment Mode (for Paid Now)
                </label>
                <select
                  value={billMode || 'CASH'}
                  onChange={(e) => setBillMode(e.target.value as SupplierPaymentMode)}
                  className="h-10 w-full rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
                >
                  <option value="CASH">Cash</option>
                  <option value="BANK">Bank</option>
                  <option value="UPI">UPI</option>
                </select>
              </div>
            )}

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label className="mb-1 block text-xs font-bold text-gray-700 dark:text-gray-300">
                  Bill / Ref No. (optional)
                </label>
                <input
                  maxLength={200}
                  value={billRef}
                  onChange={(e) => setBillRef(e.target.value)}
                  placeholder="Optional"
                  className="h-10 w-full rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-bold text-gray-700 dark:text-gray-300">
                  Date &amp; Time
                </label>
                <input
                  type="datetime-local"
                  value={billDate}
                  onChange={(e) => setBillDate(e.target.value)}
                  className="h-10 w-full rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
                />
              </div>
            </div>

            <div>
              <label className="mb-1 block text-xs font-bold text-gray-700 dark:text-gray-300">
                Items / Description (optional)
              </label>
              <input
                maxLength={500}
                value={billDesc}
                onChange={(e) => setBillDesc(e.target.value)}
                placeholder="e.g. Brake pad, Oil filter"
                className="h-10 w-full rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
              />
            </div>

            {billError && (
              <p role="alert" className="text-xs font-semibold text-red-600 dark:text-red-400">
                {billError}
              </p>
            )}

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setBillSupplier(null)}
                className="h-9 rounded-full border border-[#e2d8ce] px-4 text-xs font-bold dark:border-zinc-700 cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={createEntry.isPending || returnProduct.isPending}
                className="h-9 rounded-full bg-[var(--theme-primary)] px-4 text-xs font-bold text-white disabled:opacity-50 cursor-pointer"
              >
                {createEntry.isPending || returnProduct.isPending ? 'Saving…' : 'Save Entry'}
              </button>
            </div>
          </form>
        </ModalBackdrop>
      )}

      {/* Statement Modal */}
      {statementSupplier && (
        <ModalBackdrop
          title={`Statement — ${entriesQuery.data?.supplier.name ?? statementSupplier.name}`}
          subtitle={
            (entriesQuery.data?.supplier.phone ?? statementSupplier.phone) ||
            'Shop credit ledger & running balance'
          }
          onClose={() => setStatementSupplier(null)}
          maxWidth="max-w-3xl"
        >
          <div className="space-y-3">
            {entriesQuery.data && (
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                <div className="rounded-xl border border-[#f0e7df] bg-white p-2.5 dark:border-zinc-800 dark:bg-zinc-950">
                  <div className="text-[10px] font-bold uppercase text-gray-500">Purchased</div>
                  <div className="font-mono text-xs font-extrabold text-gray-950 dark:text-white">
                    {fmtINR(entriesQuery.data.supplier.total_purchased)}
                  </div>
                </div>
                <div className="rounded-xl border border-[#f0e7df] bg-white p-2.5 dark:border-zinc-800 dark:bg-zinc-950">
                  <div className="text-[10px] font-bold uppercase text-gray-500">Paid</div>
                  <div className="font-mono text-xs font-extrabold text-emerald-700 dark:text-emerald-400">
                    {fmtINR(entriesQuery.data.supplier.total_paid)}
                  </div>
                </div>
                <div className="rounded-xl border border-[#f0e7df] bg-white p-2.5 dark:border-zinc-800 dark:bg-zinc-950">
                  <div className="text-[10px] font-bold uppercase text-gray-500">Returns</div>
                  <div className="font-mono text-xs font-extrabold text-sky-700 dark:text-sky-400">
                    {fmtINR(entriesQuery.data.supplier.total_returned)}
                  </div>
                </div>
                <div className="rounded-xl border border-red-200 bg-red-50 p-2.5 dark:border-red-900/50 dark:bg-red-950/30">
                  <div className="text-[10px] font-bold uppercase text-red-600 dark:text-red-400">
                    Balance Due
                  </div>
                  <div className="font-mono text-xs font-extrabold text-red-700 dark:text-red-300">
                    {fmtINR(entriesQuery.data.supplier.balance_due)}
                  </div>
                </div>
              </div>
            )}

            <div className="flex justify-end gap-2">
              <button
                type="button"
                disabled={!entriesQuery.data}
                onClick={handlePrintStatement}
                className="inline-flex h-8 items-center gap-1.5 rounded-full border border-[#e2d8ce] bg-white px-3 text-xs font-bold text-gray-800 hover:bg-gray-50 disabled:opacity-40 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-200 cursor-pointer"
              >
                <Printer className="h-3.5 w-3.5" />
                Print / Save PDF
              </button>
            </div>

            {reverseError && (
              <p role="alert" className="text-xs font-semibold text-red-600 dark:text-red-400">
                {reverseError}
              </p>
            )}

            <div className="overflow-x-auto rounded-xl border border-[#f0e7df] dark:border-zinc-800">
              <table className="w-full min-w-[560px] border-collapse text-left text-xs">
                <thead className={LOCKED_TABLE_THEAD_CLASS}>
                  <tr>
                    <th className="px-3 py-2">Date</th>
                    <th className="px-3 py-2">Type</th>
                    <th className="px-3 py-2">Details / Ref</th>
                    <th className="px-3 py-2 text-right">Amount</th>
                    <th className="px-3 py-2 text-right">Balance</th>
                    {canWrite && <th className="px-3 py-2 text-right">Action</th>}
                  </tr>
                </thead>
                <tbody className={LOCKED_TABLE_TBODY_CLASS}>
                  {entriesQuery.isPending ? (
                    <tr>
                      <td colSpan={6} className="px-3 py-6 text-center text-gray-500">
                        Loading statement…
                      </td>
                    </tr>
                  ) : (entriesQuery.data?.results.length ?? 0) === 0 ? (
                    <tr>
                      <td colSpan={6} className="px-3 py-6 text-center text-gray-500">
                        No entries recorded yet.
                      </td>
                    </tr>
                  ) : (
                    entriesQuery.data!.results.map((entry) => {
                      const badge = ENTRY_TYPE_BADGE[entry.entry_type];
                      return (
                        <tr
                          key={entry.id}
                          className={entry.is_reversed ? 'opacity-50 line-through' : ''}
                        >
                          <td className="px-3 py-2 whitespace-nowrap text-gray-600 dark:text-gray-300">
                            {new Date(entry.effective_at).toLocaleDateString('en-IN')}
                          </td>
                          <td className="px-3 py-2">
                            <span
                              className={`inline-block rounded-full px-2 py-0.5 text-[10px] font-bold ${badge.cls}`}
                            >
                              {badge.label}
                            </span>
                            {entry.is_reversed && (
                              <span className="ml-1 text-[10px] font-bold text-red-600 no-underline">
                                Reversed
                              </span>
                            )}
                          </td>
                          <td className="px-3 py-2 text-gray-800 dark:text-gray-200">
                            <div>{entry.description || '—'}</div>
                            {(entry.reference || entry.payment_mode) && (
                              <div className="text-[10px] text-gray-500">
                                {[entry.reference, entry.payment_mode].filter(Boolean).join(' · ')}
                              </div>
                            )}
                          </td>
                          <td className="px-3 py-2 text-right font-mono font-semibold">
                            {fmtINR(entry.amount)}
                          </td>
                          <td className="px-3 py-2 text-right font-mono font-bold text-gray-900 dark:text-white">
                            {fmtINR(entry.running_balance ?? '0.00')}
                          </td>
                          {canWrite && (
                            <td className="px-3 py-2 text-right">
                              {!entry.is_reversed &&
                                (entry.stock_movement_id ||
                                entry.vehicle_expense_id ||
                                entry.garage_cost_id ? (
                                  <span
                                    title="Edit, cancel, or reverse this from the linked Vehicle Expense, Garage Cost, or Stock History."
                                    className="inline-block rounded-full border border-[#e2d8ce] bg-gray-50 px-2 py-0.5 text-[10px] font-bold text-gray-500 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-400"
                                  >
                                    Linked
                                  </span>
                                ) : (
                                  <button
                                    type="button"
                                    disabled={reverseEntry.isPending}
                                    onClick={() => handleReverse(entry.id)}
                                    className="inline-flex h-6 items-center gap-1 rounded-full border border-red-200 px-2 text-[10px] font-bold text-red-600 hover:bg-red-50 disabled:opacity-40 dark:border-red-900 dark:hover:bg-red-950/40 cursor-pointer"
                                  >
                                    <RotateCcw className="h-2.5 w-2.5" />
                                    Reverse
                                  </button>
                                ))}
                            </td>
                          )}
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </ModalBackdrop>
      )}

      {/* Delete / Deactivate Shop Modal */}
      {deleteTarget && (
        <ModalBackdrop
          title={`Remove ${deleteTarget.name}?`}
          subtitle="Safe deletion respects credit ledger and product history."
          onClose={() => setDeleteTarget(null)}
          busy={deleteSupplier.isPending}
          maxWidth="max-w-md"
        >
          <div className="space-y-3 text-xs text-gray-700 dark:text-gray-300">
            {deleteError && (
              <p
                role="alert"
                className="rounded-xl border border-red-200 bg-red-50 px-3 py-2 font-semibold text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300"
              >
                {deleteError}
              </p>
            )}
            <p>
              If this shop has no credit entries or linked products, it will be{' '}
              <strong>permanently deleted</strong>.
            </p>
            <p>
              If it has ledger history or linked products, it will be safely{' '}
              <strong>deactivated</strong> so your balances and history stay intact.
            </p>
            {Number(deleteTarget.balance_due) > 0 && (
              <p className="rounded-xl border border-amber-300 bg-amber-50 px-3 py-2 font-semibold text-amber-900 dark:border-amber-800 dark:bg-amber-950/50 dark:text-amber-200">
                Current balance due: {fmtINR(deleteTarget.balance_due)}
              </p>
            )}
            <div className="flex items-center justify-end gap-2 pt-2">
              <button
                type="button"
                disabled={deleteSupplier.isPending}
                onClick={() => setDeleteTarget(null)}
                className="h-9 rounded-xl border border-[#e2d8ce] px-3.5 font-bold dark:border-zinc-700 cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={deleteSupplier.isPending}
                onClick={async () => {
                  setDeleteError(null);
                  try {
                    const res = await deleteSupplier.mutateAsync(deleteTarget.id);
                    setActionNotice(res.message);
                    setDeleteTarget(null);
                  } catch (err) {
                    setDeleteError(errMsg(err));
                  }
                }}
                className="h-9 rounded-xl bg-red-600 px-4 font-bold text-white hover:bg-red-700 disabled:opacity-50 cursor-pointer"
              >
                {deleteSupplier.isPending ? 'Removing…' : 'Confirm Delete'}
              </button>
            </div>
          </div>
        </ModalBackdrop>
      )}
    </div>
  );
};

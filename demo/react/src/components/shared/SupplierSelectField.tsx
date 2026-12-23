import React, { useState } from 'react';
import { Plus, Store, X } from 'lucide-react';
import { useCreateSupplier, useSuppliers } from '../../api/inventoryQueries';
import { ApiError } from '../../api/apiError';

interface SupplierSelectFieldProps {
  userId: string;
  companyId: string;
  branchId?: string | null;
  value: string;
  onChange: (supplierId: string) => void;
  disabled?: boolean;
  label?: string;
}

function errMsg(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return 'Could not add shop. Please try again.';
}

export const SupplierSelectField: React.FC<SupplierSelectFieldProps> = ({
  userId,
  companyId,
  branchId = null,
  value,
  onChange,
  disabled = false,
  label = 'Credit Shop / Supplier (Optional)',
}) => {
  const suppliersQuery = useSuppliers(userId, companyId, {
    isActive: true,
    enabled: Boolean(userId && companyId),
  });
  const createSupplier = useCreateSupplier(userId, companyId);
  const [adding, setAdding] = useState(false);
  const [newName, setNewName] = useState('');
  const [newPhone, setNewPhone] = useState('');
  const [addError, setAddError] = useState<string | null>(null);

  const suppliers = suppliersQuery.data?.results ?? [];

  const handleSaveShop = async () => {
    const clean = newName.trim();
    if (!clean) {
      setAddError('Shop name is required.');
      return;
    }
    setAddError(null);
    try {
      const created = await createSupplier.mutateAsync({
        company_id: companyId,
        branch_id: branchId || null,
        name: clean,
        phone: newPhone.trim(),
      });
      onChange(created.id);
      setAdding(false);
      setNewName('');
      setNewPhone('');
    } catch (err) {
      setAddError(errMsg(err));
    }
  };

  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between gap-2">
        <label className="inline-flex items-center gap-1.5 text-xs font-bold text-gray-700 dark:text-gray-300">
          <Store className="h-3.5 w-3.5 text-amber-600 dark:text-amber-400" />
          <span>{label}</span>
        </label>
        {!adding && !disabled && (
          <button
            type="button"
            onClick={() => {
              setAddError(null);
              setAdding(true);
            }}
            className="inline-flex items-center gap-1 rounded-full border border-amber-300 bg-amber-50 px-2 py-0.5 text-[10px] font-bold text-amber-800 hover:bg-amber-100 dark:border-amber-800 dark:bg-amber-950/50 dark:text-amber-300 cursor-pointer"
          >
            <Plus className="h-2.5 w-2.5" />
            Add Shop
          </button>
        )}
      </div>

      <select
        aria-label={label}
        disabled={disabled || createSupplier.isPending}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="h-10 w-full rounded-xl border border-[#e2d8ce] bg-white px-3 text-xs font-medium text-gray-900 outline-none focus:border-[var(--theme-primary)] disabled:opacity-50 dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
      >
        <option value="">Paid / No credit shop</option>
        {suppliers.map((sup) => (
          <option key={sup.id} value={sup.id}>
            {sup.name}
            {Number(sup.balance_due) > 0 ? ` (Due: ₹${Number(sup.balance_due).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })})` : ''}
          </option>
        ))}
      </select>

      {value && !adding && (
        <p className="text-[11px] font-medium text-amber-700 dark:text-amber-300">
          This amount will be added to the selected shop&apos;s credit balance automatically.
        </p>
      )}

      {adding && (
        <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-2.5 dark:border-amber-900/60 dark:bg-amber-950/30">
          <div className="mb-1.5 flex items-center justify-between">
            <span className="text-[11px] font-bold text-amber-900 dark:text-amber-200">
              New Shop / Supplier
            </span>
            <button
              type="button"
              aria-label="Cancel add shop"
              onClick={() => {
                setAdding(false);
                setAddError(null);
              }}
              className="rounded p-0.5 text-amber-800 hover:bg-amber-100 dark:text-amber-300 cursor-pointer"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
          {addError && (
            <p role="alert" className="mb-1.5 text-[11px] font-semibold text-red-600 dark:text-red-400">
              {addError}
            </p>
          )}
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            <input
              type="text"
              maxLength={160}
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              placeholder="Shop name *"
              className="h-9 rounded-lg border border-amber-300 bg-white px-2.5 text-xs text-gray-900 dark:border-amber-800 dark:bg-zinc-950 dark:text-white"
            />
            <input
              type="text"
              maxLength={40}
              value={newPhone}
              onChange={(e) => setNewPhone(e.target.value)}
              placeholder="Phone (optional)"
              className="h-9 rounded-lg border border-amber-300 bg-white px-2.5 text-xs text-gray-900 dark:border-amber-800 dark:bg-zinc-950 dark:text-white"
            />
          </div>
          <div className="mt-2 flex justify-end gap-1.5">
            <button
              type="button"
              disabled={createSupplier.isPending}
              onClick={() => {
                setAdding(false);
                setAddError(null);
              }}
              className="h-7 rounded-lg border border-amber-300 px-2.5 text-[11px] font-bold text-amber-900 dark:border-amber-800 dark:text-amber-200 cursor-pointer"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={createSupplier.isPending}
              onClick={handleSaveShop}
              className="h-7 rounded-lg bg-[var(--theme-primary)] px-3 text-[11px] font-bold text-white disabled:opacity-50 cursor-pointer"
            >
              {createSupplier.isPending ? 'Saving…' : 'Save Shop'}
            </button>
          </div>
        </div>
      )}
    </div>
  );
};

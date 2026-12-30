import React, { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowRightLeft, X } from 'lucide-react';
import { authApi } from '../../api/authApi';
import { phase5Mutation } from '../../api/phase5Api';

interface Props {
  companyId: string;
  userId: string;
  vehicle: {
    id: string;
    registration: string;
    model: string;
    branch_id: string;
    branch_name: string;
  };
  hasOpenJob?: boolean;
  onMoved?: (toBranchId: string, toBranchName: string) => void;
  onClose: () => void;
}

/**
 * Reusable modal to move any active Stock or Customer Vehicle to another Branch
 * via the existing audited `vehicles/<id>/branch-movements/` endpoint.
 */
export const MoveVehicleBranchModal: React.FC<Props> = ({
  companyId,
  userId,
  vehicle,
  hasOpenJob = false,
  onMoved,
  onClose,
}) => {
  const queryClient = useQueryClient();
  const [toBranchId, setToBranchId] = useState('');
  const [reason, setReason] = useState('');
  const [error, setError] = useState<string | null>(null);

  const branchesQuery = useQuery({
    queryKey: ['companies', userId, companyId, 'branches', 'move-vehicle'],
    queryFn: async ({ signal }) => {
      const all: Array<{ id: string; name: string; is_active?: boolean }> = [];
      let page = 1;
      while (true) {
        const res =
          typeof authApi.phase5Branches === 'function'
            ? await authApi.phase5Branches(companyId, page, signal)
            : await authApi.branches(companyId, page, signal);
        all.push(...res.results);
        if (!res.next) break;
        page += 1;
      }
      return all;
    },
    enabled: Boolean(companyId),
    retry: false,
  });

  const targetBranches = useMemo(
    () =>
      (branchesQuery.data ?? []).filter(
        (b) => b.id !== vehicle.branch_id && b.is_active !== false,
      ),
    [branchesQuery.data, vehicle.branch_id],
  );

  const moveMutation = useMutation({
    mutationFn: async () => {
      if (!toBranchId) throw new Error('Select a destination branch.');
      return phase5Mutation<unknown>(
        companyId,
        userId,
        'vehicle-management',
        `vehicles/${encodeURIComponent(vehicle.id)}/branch-movements/`,
        {
          to_branch_id: toBranchId,
          reason: reason.trim() || 'Branch transfer',
        },
        'POST',
      );
    },
    onSuccess: async () => {
      const destName = targetBranches.find((b) => b.id === toBranchId)?.name ?? '';
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['phase5', userId, companyId] }),
        queryClient.invalidateQueries({ queryKey: ['garage', userId, companyId] }),
        queryClient.invalidateQueries({ queryKey: ['companies', userId, companyId] }),
      ]);
      onMoved?.(toBranchId, destName);
      onClose();
    },
    onError: (err) => {
      setError(err instanceof Error ? err.message : 'Could not move vehicle.');
    },
  });

  return (
    <div
      className="fixed inset-0 z-[80] flex items-center justify-center bg-black/55 p-3 backdrop-blur-[1px]"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && !moveMutation.isPending) onClose();
      }}
    >
      <section
        role="dialog"
        aria-modal="true"
        aria-label="Move Branch"
        className="w-full max-w-md space-y-3 rounded-2xl border border-[#e2d8ce] bg-white p-5 shadow-2xl dark:border-zinc-800 dark:bg-zinc-900"
      >
        <div className="flex items-start justify-between gap-2">
          <div>
            <h2 className="flex items-center gap-1.5 text-sm font-extrabold text-gray-950 dark:text-white">
              <ArrowRightLeft className="h-4 w-4 text-[var(--theme-primary)]" />
              Move Branch
            </h2>
            <p className="mt-0.5 text-xs text-gray-500 dark:text-gray-400">
              {vehicle.registration} · {vehicle.model}
            </p>
          </div>
          <button
            type="button"
            aria-label="Close move branch dialog"
            disabled={moveMutation.isPending}
            onClick={onClose}
            className="rounded-lg p-1 text-gray-500 hover:bg-gray-100 dark:hover:bg-zinc-800 cursor-pointer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="rounded-lg border border-[#efe7df] bg-[#faf7f4] px-3 py-2 text-xs dark:border-zinc-800 dark:bg-zinc-950/50">
          <span className="text-gray-500">Current Branch: </span>
          <span className="font-bold text-gray-900 dark:text-white">{vehicle.branch_name}</span>
        </div>

        {hasOpenJob && (
          <div role="status" className="rounded-lg border border-sky-200 bg-sky-50 px-3 py-2 text-xs text-sky-900 dark:border-sky-800 dark:bg-sky-950/40 dark:text-sky-200">
            This vehicle has an open Customer Garage Job. Moving updates the vehicle&apos;s current branch while keeping the single customer bill active.
          </div>
        )}

        <form
          onSubmit={(event) => {
            event.preventDefault();
            setError(null);
            moveMutation.mutate();
          }}
          className="space-y-3 text-xs"
        >
          <label className="flex flex-col gap-1 font-semibold text-gray-700 dark:text-gray-200">
            <span>Destination Branch *</span>
            <select
              required
              disabled={branchesQuery.isPending || moveMutation.isPending}
              value={toBranchId}
              onChange={(event) => { setToBranchId(event.target.value); setError(null); }}
              className="h-9 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-xs dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
            >
              <option value="">
                {branchesQuery.isPending ? 'Loading branches…' : 'Select branch'}
              </option>
              {targetBranches.map((branch) => (
                <option key={branch.id} value={branch.id}>
                  {branch.name}
                </option>
              ))}
            </select>
          </label>

          {!branchesQuery.isPending && targetBranches.length === 0 && (
            <p className="text-[11px] text-gray-500">
              No other active branch available in this Company.
            </p>
          )}

          <label className="flex flex-col gap-1 font-semibold text-gray-700 dark:text-gray-200">
            <span>Reason (optional)</span>
            <input
              type="text"
              maxLength={500}
              placeholder="Branch transfer"
              disabled={moveMutation.isPending}
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              className="h-9 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-xs dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
            />
          </label>

          {error && (
            <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
              {error}
            </p>
          )}

          <div className="flex justify-end gap-2 pt-1">
            <button
              type="button"
              disabled={moveMutation.isPending}
              onClick={onClose}
              className="h-8 rounded-lg border border-[#e2d8ce] px-3 font-semibold text-gray-700 dark:border-zinc-700 dark:text-gray-200 cursor-pointer"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={!toBranchId || moveMutation.isPending}
              className="h-8 rounded-lg bg-[#18181b] px-3.5 font-bold text-white disabled:opacity-40 dark:bg-white dark:text-black cursor-pointer"
            >
              {moveMutation.isPending ? 'Moving…' : 'Move Branch'}
            </button>
          </div>
        </form>
      </section>
    </div>
  );
};

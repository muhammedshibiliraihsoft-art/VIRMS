import React, { useMemo, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useAuth } from '../../auth/AuthContext';
import { authApi } from '../../api/authApi';
import { garageApi, type GaragePrintData } from '../../api/garageApi';
import { buildGarageDocument, printHtml } from '../../utils/garagePrint';
import {
  InteractiveBillShell,
  type BillCopyMode,
  type BillPaperSize,
  type InteractiveBillRow,
} from './InteractiveBillShell';

interface Props {
  companyId: string;
  userId: string;
  jobId: string;
  canWrite: boolean;
  defaultCopy?: BillCopyMode;
  onClose: () => void;
}

function fmtMoney(v: string | number | null | undefined): string {
  const n = Number(v ?? '0');
  if (!Number.isFinite(n)) return '₹0.00';
  return `₹${n.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export const CustomerVehicleBillModal: React.FC<Props> = ({
  companyId,
  userId,
  jobId,
  canWrite,
  defaultCopy = 'customer',
  onClose,
}) => {
  const queryClient = useQueryClient();
  const { currentCompany } = useAuth();
  const isCompanyWide = Boolean(
    currentCompany?.company_wide_roles.includes('owner') ||
      currentCompany?.company_wide_roles.includes('accountant'),
  );
  const [copyMode, setCopyMode] = useState<BillCopyMode>(defaultCopy);
  const [paperSize, setPaperSize] = useState<BillPaperSize>('A5');
  const [billBranchId, setBillBranchId] = useState<string>('');

  const branchesQuery = useQuery({
    queryKey: ['companies', userId, companyId, 'branches', 'bill-header'],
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
      return all.filter((b) => b.is_active !== false);
    },
    enabled: Boolean(companyId) && isCompanyWide,
    retry: false,
  });
  const branchOptions = branchesQuery.data ?? currentCompany?.branches ?? [];
  const selectedBillBranchName = useMemo(() => {
    if (!billBranchId) return '';
    return branchOptions.find((b) => b.id === billBranchId)?.name ?? '';
  }, [billBranchId, branchOptions]);

  const resolveLockedBranchName = (branchId?: string | null, branchName?: string | null) => {
    if (branchId) {
      const matched = currentCompany?.branches?.find((b) => b.id === branchId)?.name;
      if (matched) return matched;
    }
    return branchName || currentCompany?.branches?.[0]?.name || '';
  };

  const printQuery = useQuery({
    queryKey: ['garage', userId, companyId, 'print', jobId],
    queryFn: ({ signal }) => garageApi.printJob(companyId, jobId, signal),
    enabled: Boolean(companyId && jobId),
    retry: false,
  });
  const payload = printQuery.data;

  const refreshAll = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['garage', userId, companyId] }),
      queryClient.invalidateQueries({ queryKey: ['phase5', userId, companyId] }),
    ]);
  };

  const rows: InteractiveBillRow[] = useMemo(() => {
    if (!payload) return [];
    const activeCosts = payload.costs.filter((c) => !c.is_cancelled && !c.stock_returned);
    return activeCosts.map((cost, idx) => {
      const qtyNum = Number(cost.inventory_quantity ?? '1');
      const safeQty = Number.isFinite(qtyNum) ? qtyNum : 1;
      const isInv = Boolean(cost.inventory_product_id || cost.inventory_product_name);
      const retailUnit = cost.inventory_retail_unit_price ?? (cost.inventory_price_type === 'RETAIL' ? cost.inventory_unit_price : null);
      const purchaseUnit = cost.inventory_purchase_unit_price ?? (cost.inventory_price_type === 'PURCHASE' ? cost.inventory_unit_price : null);
      const fittingNum = Number(cost.fitting_charge ?? '0');
      const safeFit = Number.isFinite(fittingNum) ? fittingNum : 0;

      const displayRate = isInv && retailUnit ? Number(retailUnit) : Number(cost.amount) / safeQty;
      const displayTotal = isInv && retailUnit ? Number(retailUnit) * safeQty + safeFit : Number(cost.amount);
      const costVal = isInv && purchaseUnit ? Number(purchaseUnit) * safeQty : Number(cost.amount);
      const profitVal = displayTotal - costVal;

      return {
        id: cost.id,
        sn: idx + 1,
        description: cost.inventory_product_name || cost.description || cost.category_name || 'Service / Part',
        badge: cost.category_name || (cost.supplier_name ? `Credit: ${cost.supplier_name}` : null),
        subtext: [
          cost.reference ? `Ref ${cost.reference}` : '',
          safeFit > 0 ? `Fitting ${fmtMoney(safeFit)}` : '',
        ].filter(Boolean).join(' · ') || null,
        qty: safeQty.toFixed(2),
        rate: fmtMoney(displayRate),
        officeCost: fmtMoney(costVal),
        officeProfit: fmtMoney(profitVal),
        total: fmtMoney(copyMode === 'office' ? costVal : displayTotal),
        canEdit: canWrite && payload.status === 'OPEN' && !cost.is_cancelled && !cost.stock_returned,
        editAmount: cost.amount,
        onSaveEdit: async ({ amount, reason }) => {
          await garageApi.correctCustomerCost(companyId, userId, jobId, cost.id, {
            amount,
            expected_version: cost.version,
            reason: reason || 'Bill item updated',
          });
          await refreshAll();
        },
      };
    });
  }, [canWrite, companyId, copyMode, jobId, payload, userId]);

  const currentCharge = payload?.customer_charge ?? null;
  const currentDiscount = payload?.customer_charge_discount ?? '0.00';
  const currentDiscountReason = payload?.customer_charge_discount_reason ?? '';
  const receivedNum = Number(payload?.received ?? '0');
  const outstandingNum = Number(payload?.outstanding ?? '0');
  const isUnpaid = currentCharge !== null && Number.isFinite(outstandingNum) && outstandingNum > 0;
  const grossNum = currentCharge !== null
    ? Number(currentCharge) + Number(currentDiscount)
    : Number(payload?.customer_cost_total ?? '0');

  const paymentSummary = useMemo(() => {
    const live = (payload?.receipts ?? []).filter((r) => !r.is_void);
    if (live.length === 0) return 'No receipts recorded yet.';
    return `Payments: ${live.map((r) => `${r.reference} (${fmtMoney(r.amount)})`).join(' · ')}`;
  }, [payload?.receipts]);

  const executePrint = (override?: GaragePrintData) => {
    const target = override ?? payload;
    if (!target) return;
    const lockedPrintBranch = resolveLockedBranchName(target.branch_id, target.branch_name);
    const html = buildGarageDocument(target, 'charge', {
      layout: paperSize,
      copy: copyMode,
      branchHeader: isCompanyWide
        ? (selectedBillBranchName || null)
        : lockedPrintBranch,
    });
    printHtml(html);
  };

  return (
    <InteractiveBillShell
      title={copyMode === 'office' ? 'Customer Job Bill (Office Copy)' : 'Customer Bill'}
      documentCode={payload ? `JOB-${payload.id.slice(0, 8).toUpperCase()}` : 'BILL'}
      directionBadge="OUT"
      statusLabel={payload ? (isUnpaid ? 'UNPAID' : payload.status) : undefined}
      isUnpaid={isUnpaid}
      metaItems={
        payload
          ? [
              { label: 'Vehicle', value: `${payload.vehicle_registration} · ${payload.vehicle_model}` },
              { label: 'Customer', value: `${payload.contact_name}${payload.contact_phone ? ` (${payload.contact_phone})` : ''}` },
              {
                label: 'Bill Header',
                value: isCompanyWide
                  ? (selectedBillBranchName || 'Overall (Company)')
                  : resolveLockedBranchName(payload.branch_id, payload.branch_name),
              },
              { label: 'Job', value: payload.status },
            ]
          : []
      }
      allowCopySwitch
      copyMode={copyMode}
      onCopyModeChange={setCopyMode}
      paperSize={paperSize}
      onPaperSizeChange={setPaperSize}
      rows={rows}
      emptyText="No customer job expenses recorded yet."
      internalBanner="INTERNAL OFFICE COPY — INCLUDES WHOLESALE COST & PROFIT"
      paymentSummary={paymentSummary}
      isLoading={printQuery.isPending}
      error={printQuery.isError ? (printQuery.error instanceof Error ? printQuery.error.message : 'Could not load bill.') : null}
      discount={
        payload
          ? {
              currentDiscount,
              currentReason: currentDiscountReason,
              currentNetAmount: currentCharge ?? '0.00',
              disabled: !canWrite || payload.status !== 'OPEN' || currentCharge === null,
              disabledHint:
                currentCharge === null
                  ? 'Set a customer charge first to apply a bill discount.'
                  : payload.status !== 'OPEN'
                    ? 'Reopen this job to modify discount or expenses.'
                    : !canWrite
                      ? 'Read-only access.'
                      : undefined,
              onApply: async ({ discountAmount, discountReason, newNetAmount }) => {
                if (Number(newNetAmount) < receivedNum) {
                  throw new Error(`Net bill cannot be less than already received (${fmtMoney(receivedNum)}).`);
                }
                await garageApi.charge(companyId, userId, jobId, {
                  amount: newNetAmount,
                  discount_amount: discountAmount,
                  discount_reason: discountReason,
                  expected_version: payload.charge_version,
                  reason: discountReason || 'Bill discount applied',
                });
                await refreshAll();
              },
            }
          : undefined
      }
      totals={[
        ...(Number(currentDiscount) > 0 ? [{ label: 'Gross', value: fmtMoney(grossNum) }] : []),
        { label: 'Discount', value: fmtMoney(currentDiscount) },
        { label: 'Net Bill', value: currentCharge !== null ? fmtMoney(currentCharge) : '—', emphasize: true },
        { label: 'Paid', value: fmtMoney(receivedNum) },
        { label: 'Due', value: payload?.outstanding !== null && payload?.outstanding !== undefined ? fmtMoney(payload.outstanding) : '—', danger: isUnpaid },
      ]}
      onQuickPrint={() => executePrint()}
      extraFooterAction={
        isCompanyWide && branchOptions.length > 0 ? (
          <label className="flex items-center gap-1.5 text-[11px] font-semibold text-gray-600 dark:text-gray-300">
            <span>Bill Header</span>
            <select
              aria-label="Bill header branch"
              value={billBranchId}
              onChange={(e) => setBillBranchId(e.target.value)}
              className="h-8 rounded-lg border border-[#e2d8ce] bg-white px-2 text-xs font-semibold text-gray-800 dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
            >
              <option value="">Overall (Company Bill)</option>
              {branchOptions.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.name}
                </option>
              ))}
            </select>
          </label>
        ) : undefined
      }
      printConfirm={
        canWrite && payload?.status === 'OPEN'
          ? (() => {
              const activeCostTotal = payload.costs
                .filter((c) => !c.is_cancelled && !c.stock_returned)
                .reduce((sum, c) => sum + (Number(c.amount) || 0), 0);
              const unbilledWithCosts = currentCharge === null && activeCostTotal > 0;
              const completionBlocked = isUnpaid || unbilledWithCosts;
              return {
                hasOpenJob: !completionBlocked,
                jobLabel: `Mark customer job (${payload.vehicle_registration}) as Completed`,
                unpaidWarning: isUnpaid
                  ? `Unpaid bill — ${fmtMoney(payload.outstanding)} due. Job stays Open until full payment is received (you can still print the bill).`
                  : unbilledWithCosts
                    ? `Bill charge not set (${fmtMoney(activeCostTotal)} in costs). Set the Bill Charge and collect full payment before marking Completed (you can still print).`
                    : null,
                onConfirm: async ({ completeJob }) => {
                  if (completeJob && !completionBlocked) {
                    await garageApi.setStatus(companyId, userId, jobId, 'COMPLETED', payload.status_version);
                    await refreshAll();
                  }
                },
              };
            })()
          : undefined
      }
      onClose={onClose}
    />
  );
};

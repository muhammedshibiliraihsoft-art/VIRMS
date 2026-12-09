import React, { useState } from 'react';
import {
  Plus,
  Send,
  ArrowUpRight,
  Search,
} from 'lucide-react';
import { Data, ActivityItem } from '../../types';
import { formatCurrency } from '../../utils/formatters';
import { useCanPresentBusinessWriteActions } from '../../auth/RolePresentationContext';
import { getFormDataSourceStatus } from '../../data/navigationRegistry';
import { DemoBadge } from '../shared/DemoBadge';
import { TwoPoolSplitSection } from './DashboardOverviewView';

interface DashboardFinancialViewProps {
  data: Data;
  activities: ActivityItem[];
  selectedGarage: string;
  onOpenFormModal: (type: any, context?: any) => void;
  onSelectRoute: (routeKey: string) => void;
  onSelectActivity: (item: ActivityItem) => void;
}

export const DashboardFinancialView: React.FC<DashboardFinancialViewProps> = ({
  activities,
  onOpenFormModal,
  onSelectRoute,
  onSelectActivity,
}) => {
  const canPresentWriteActions = useCanPresentBusinessWriteActions();
  const [dealSearch, setDealSearch] = useState('');

  const filteredActivities = activities.filter(
    (act) =>
      act.title.toLowerCase().includes(dealSearch.toLowerCase()) ||
      act.code.toLowerCase().includes(dealSearch.toLowerCase())
  );

  return (
    <div className="space-y-4 animate-in fade-in duration-200">
      {/* 1. Live Quick Actions & Ledger Navigation */}
      <div className="dashboard-card-solid rounded-[22px] p-4 flex flex-wrap items-center justify-between gap-2.5">
        <div className="flex flex-wrap items-center gap-2">
          {canPresentWriteActions && (
            <>
              <button
                onClick={() => onOpenFormModal('customerReceipt')}
                className="flex items-center justify-center gap-1.5 px-3.5 py-2 rounded-xl bg-[var(--theme-primary)] hover:brightness-105 text-white font-bold text-xs shadow-2xs transition cursor-pointer"
              >
                <Plus className="w-3.5 h-3.5" />
                <span>Record Receipt</span>
                {getFormDataSourceStatus('customerReceipt') === 'demo' && <DemoBadge size="compact" />}
              </button>
              <button
                onClick={() => onOpenFormModal('sale')}
                className="flex items-center justify-center gap-1.5 px-3.5 py-2 rounded-xl bg-black/5 dark:bg-white/10 hover:bg-black/10 dark:hover:bg-white/20 text-gray-900 dark:text-white font-bold text-xs transition cursor-pointer"
              >
                <Send className="w-3.5 h-3.5" />
                <span>New Vehicle Sale</span>
                {getFormDataSourceStatus('sale') === 'demo' && <DemoBadge size="compact" />}
              </button>
            </>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-3 text-[11px] font-bold">
          <button
            onClick={() => onSelectRoute('Investor Fund Report')}
            className="text-[var(--theme-primary)] hover:underline cursor-pointer inline-flex items-center gap-1"
          >
            <span>Investor Fund Report</span>
            <ArrowUpRight className="w-3 h-3" />
          </button>
          <button
            onClick={() => onSelectRoute('Garage Revenue')}
            className="text-[var(--theme-primary)] hover:underline cursor-pointer inline-flex items-center gap-1"
          >
            <span>Garage Revenue</span>
            <ArrowUpRight className="w-3 h-3" />
          </button>
          <button
            onClick={() => onSelectRoute('Audit & Corrections')}
            className="text-gray-600 dark:text-gray-300 hover:underline cursor-pointer"
          >
            Audit Log
          </button>
          <button
            onClick={() => onSelectRoute('Reconciliation & Settlement')}
            className="text-amber-600 dark:text-amber-400 hover:underline cursor-pointer"
          >
            Settlement Rules
          </button>
        </div>
      </div>

      {/* 2. Live Two-Pool Split: Strictly separated Investor Pool vs Company & Garage Pool */}
      <TwoPoolSplitSection />

      {/* 3. Bottom Row: Commercial Deals & Transaction Register (Reference 3 Bottom Table) */}
      <div className="dashboard-card-solid rounded-[24px] p-5 space-y-3">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5">
          <div>
            <span className="text-sm font-bold text-gray-950 dark:text-white tracking-tight">
              Recent Commercial Transactions & Deal Register
            </span>
            <p className="text-[11px] text-gray-400">
              Live ledger receipts, vehicle sales contracts, and job invoices
            </p>
          </div>

          <div className="flex items-center gap-2">
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-gray-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={dealSearch}
                onChange={(e) => setDealSearch(e.target.value)}
                placeholder="Search transactions..."
                className="pl-8 pr-3 py-1.5 rounded-xl bg-black/5 dark:bg-white/5 text-xs text-gray-900 dark:text-white placeholder-gray-400 outline-none w-48"
              />
            </div>
          </div>
        </div>

        {/* Commercial Table */}
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-gray-100 dark:border-zinc-800 text-gray-400 font-semibold text-[10px] uppercase tracking-wider">
                <th className="pb-2.5">Transaction ID</th>
                <th className="pb-2.5">Vehicle / Item</th>
                <th className="pb-2.5">Value</th>
                <th className="pb-2.5">Channel</th>
                <th className="pb-2.5">Date</th>
                <th className="pb-2.5 text-right">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100 dark:divide-zinc-800/80 font-medium">
              {filteredActivities.slice(0, 6).map((item) => (
                <tr
                  key={item.id}
                  onClick={() => onSelectActivity(item)}
                  className="hover:bg-black/5 dark:hover:bg-white/5 transition cursor-pointer"
                >
                  <td className="py-2.5 font-bold text-gray-900 dark:text-white font-mono text-[11px]">
                    {item.code}
                  </td>
                  <td className="py-2.5 text-gray-700 dark:text-gray-300">
                    {item.title}
                  </td>
                  <td className="py-2.5 font-extrabold text-gray-950 dark:text-white">
                    {formatCurrency(item.amount)}
                  </td>
                  <td className="py-2.5 text-gray-500">
                    {item.type === 'sale' ? 'Direct Deal' : 'Workshop Bay'}
                  </td>
                  <td className="py-2.5 text-gray-400 text-[11px]">
                    {item.date}
                  </td>
                  <td className="py-2.5 text-right">
                    <span
                      className={`inline-block px-2 py-0.5 rounded-full text-[10px] font-bold ${
                        item.status === 'Completed' || item.status === 'Sold'
                          ? 'bg-emerald-500/10 text-emerald-600 dark:text-emerald-400'
                          : item.status === 'In work'
                          ? 'bg-amber-500/10 text-amber-600 dark:text-amber-400'
                          : 'bg-blue-500/10 text-blue-600 dark:text-blue-400'
                      }`}
                    >
                      {item.status}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};

export default DashboardFinancialView;

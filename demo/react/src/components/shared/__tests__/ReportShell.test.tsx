import React from 'react';
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import {
  getActivityBadgeClass,
  getAmountTextClass,
  getSummaryCardValueClass,
  resolveActiveColorHints,
} from '../reportColorPalette';
import { ReportColorHint } from '../ReportColorHint';
import { ReportShell } from '../ReportShell';

let mockCompanyWideRoles: string[] = ['accountant'];
let mockReportParams: Record<string, unknown> = {};
let mockReportData: Record<string, unknown> = {
  report_key: 'investor-fund-utilization',
  name: 'Investor Fund Utilization (Detailed)',
  description: 'Per-Investor detailed breakdown',
  filters: { branch_name: 'All Authorized Branches', investor_label: 'MARVAN' },
  summary: [
    { label: 'Total Invested', value: '₹10,00,000.00' },
    { label: 'Used on Vehicles', value: '₹16,36,700.00' },
    { label: 'Capital Recovered', value: '₹8,56,700.00' },
    { label: 'Net Available', value: '-₹1,18,287.00' },
  ],
  columns: [
    { key: 'investor_name', label: 'Investor', align: 'left', format: 'text' },
    { key: 'entry_type', label: 'Activity', align: 'center', format: 'text' },
    { key: 'invested_amount', label: 'In / Recovered', align: 'right', format: 'currency' },
    { key: 'used_amount', label: 'Used / Returned', align: 'right', format: 'currency' },
  ],
  rows: [
    { investor_name: 'MARVAN', entry_type: 'Fund Credit', invested_amount: '400000.00', used_amount: '' },
    { investor_name: 'MARVAN', entry_type: 'Vehicle Purchase', invested_amount: '', used_amount: '222500.00' },
    { investor_name: 'MARVAN', entry_type: 'Sale Recovery', invested_amount: '223500.00', used_amount: '' },
    { investor_name: 'MARVAN', entry_type: 'Fund Adjustment', invested_amount: '', used_amount: '-25800.00' },
  ],
  totals: {
    investor_name: 'Total',
    entry_type: '',
    invested_amount: '623500.00',
    used_amount: '196700.00',
  },
  pagination: { page: 1, total_pages: 1, total_count: 4 },
};

vi.mock('@tanstack/react-query', () => ({
  useQuery: () => ({ data: { results: [] }, isPending: false, isError: false }),
}));

vi.mock('../../../auth/AuthContext', () => ({
  useAuth: () => ({
    user: { id: 'u1' },
    currentCompany: {
      id: 'c1',
      name: 'Mullas Garage',
      company_wide_roles: mockCompanyWideRoles,
    },
  }),
}));

vi.mock('../../../api/accountingQueries', () => ({
  useAccountingBranches: () => ({ data: [{ id: 'b1', name: 'Main Branch' }] }),
}));

vi.mock('../../../api/reportsApi', () => ({
  downloadTenantReportXlsx: vi.fn(),
  fetchTenantReport: vi.fn(),
  useReportQuery: (params: Record<string, unknown>) => {
    mockReportParams = params;
    return { data: mockReportData, isPending: false, isError: false, error: null };
  },
}));

describe('reportColorPalette', () => {
  it('assigns green/emerald for income/recovery, red/rose for expense/used, and complementary activity colors', () => {
    expect(getActivityBadgeClass('Fund Credit')).toContain('indigo');
    expect(getActivityBadgeClass('Sale Recovery')).toContain('emerald');
    expect(getActivityBadgeClass('Vehicle Purchase')).toContain('amber');
    expect(getActivityBadgeClass('Vehicle Expense')).toContain('rose');
    expect(getActivityBadgeClass('Fund Adjustment')).toContain('slate');

    expect(getAmountTextClass('invested_amount', '1000.00', { entry_type: 'Sale Recovery' })).toContain('emerald');
    expect(getAmountTextClass('invested_amount', '1000.00', { entry_type: 'Fund Credit' })).toContain('indigo');
    expect(getAmountTextClass('used_amount', '500.00')).toContain('rose');
    expect(getAmountTextClass('from_running_capital', '2500.00')).toContain('violet');
    expect(getAmountTextClass('purchase_cost', '150000.00')).toContain('amber');
    expect(getAmountTextClass('available', '-118287.00')).toContain('rose');

    expect(getSummaryCardValueClass('Net Available', '-₹1,18,287.00')).toContain('rose');
    expect(getSummaryCardValueClass('Capital Recovered', '₹8,56,700.00')).toContain('emerald');
    expect(getSummaryCardValueClass('Used on Vehicles', '₹16,36,700.00')).toContain('rose');
  });

  it('resolves only the active color keys present on the page', () => {
    const keys = resolveActiveColorHints(
      [
        { key: 'stage', label: 'Stage', align: 'left', format: 'text' },
        { key: 'from_running_capital', label: 'From Running Capital', align: 'right', format: 'currency' },
      ],
      [
        { stage: 'Purchase', from_running_capital: '1000.00' },
        { stage: 'Expense', from_running_capital: '0.00' },
        { stage: 'Sale', from_running_capital: '0.00' },
      ],
    );
    expect(keys).toEqual(['income', 'expense', 'purchase', 'running_capital']);
    expect(keys).not.toContain('credit');
    expect(keys).not.toContain('adjustment');
  });
});

describe('ReportColorHint', () => {
  it('stays closed by default, opens bilingual legend on click, and closes on Escape or outside click', () => {
    render(
      <div>
        <button type="button">Outside</button>
        <ReportColorHint activeKeys={['income', 'expense', 'credit']} />
      </div>,
    );
    expect(screen.queryByRole('dialog', { name: 'Color guide' })).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Color guide' }));
    const dialog = screen.getByRole('dialog', { name: 'Color guide' });
    expect(dialog.textContent).toContain('Income / Recovery / Positive');
    expect(dialog.textContent).toContain('വരവ് / തിരികെ വന്ന തുക');
    expect(dialog.textContent).toContain('Expense / Used / Outflow');
    expect(dialog.textContent).toContain('ചെലവ് / ഉപയോഗിച്ച തുക');
    expect(dialog.textContent).toContain('Fund Credit');
    expect(dialog.textContent).not.toContain('Running Capital');

    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.queryByRole('dialog', { name: 'Color guide' })).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Color guide' }));
    expect(screen.getByRole('dialog', { name: 'Color guide' })).toBeTruthy();
    fireEvent.mouseDown(screen.getByRole('button', { name: 'Outside' }));
    expect(screen.queryByRole('dialog', { name: 'Color guide' })).toBeNull();
  });
});

describe('ReportShell', () => {
  it('shows Investor Fund Utilization for company-wide accountant and hides it for branch-only accountant', () => {
    mockCompanyWideRoles = ['accountant'];
    const { rerender } = render(
      <ReportShell activeRoute="All Reports" selectedGarage="all" onSelectGarage={vi.fn()} />,
    );
    expect(screen.getByRole('button', { name: 'Investor Fund Utilization' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Owner Distribution' })).toBeTruthy();

    mockCompanyWideRoles = [];
    rerender(
      <ReportShell activeRoute="All Reports" selectedGarage="b1" onSelectGarage={vi.fn()} />,
    );
    expect(screen.queryByRole('button', { name: 'Investor Fund Utilization' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Owner Distribution' })).toBeNull();
  });

  it('defaults Investor Fund Utilization to detailed mode and renders color-coded cells and ? hint', () => {
    mockCompanyWideRoles = ['accountant'];
    render(
      <ReportShell
        activeRoute="Investor Fund Utilization"
        selectedGarage="all"
        onSelectGarage={vi.fn()}
      />,
    );
    expect(mockReportParams.detailMode).toBe('detailed');

    // Negative Net Available KPI card highlighted in rose
    expect(screen.getByText('-₹1,18,287.00').className).toContain('rose');
    // Activity badges colored accurately
    expect(screen.getByText('Fund Credit').className).toContain('indigo');
    expect(screen.getByText('Vehicle Purchase').className).toContain('amber');
    expect(screen.getByText('Sale Recovery').className).toContain('emerald');
    expect(screen.getByText('Fund Adjustment').className).toContain('slate');

    // Compact ? button opens bilingual hint
    fireEvent.click(screen.getByRole('button', { name: 'Color guide' }));
    const dialog = screen.getByRole('dialog', { name: 'Color guide' });
    expect(dialog.textContent).toContain('ഈ പേജിലെ നിറങ്ങളുടെ അർത്ഥം');
    expect(dialog.textContent).toContain('Fund Credit');
    expect(dialog.textContent).toContain('Fund Adjustment');
  });
});

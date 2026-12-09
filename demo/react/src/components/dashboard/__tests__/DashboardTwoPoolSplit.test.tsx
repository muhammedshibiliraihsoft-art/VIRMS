import React from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { DashboardOverviewView } from '../DashboardOverviewView';
import { DashboardFinancialView } from '../DashboardFinancialView';
import { LanguageProvider } from '../../../i18n/LanguageContext';
import type { Data } from '../../../types';

const ids = {
  user: '11111111-1111-4111-8111-111111111111',
  company: '22222222-2222-4222-8222-222222222222',
  branch: '33333333-3333-4333-8333-333333333333',
};

const mocks = vi.hoisted(() => ({
  useAuth: vi.fn(),
  useCompanyModuleStates: vi.fn(),
  investorPoolSummary: vi.fn(),
  companyPoolSummary: vi.fn(),
  operationalSummary: vi.fn(),
  fundSummary: vi.fn(),
  jobSummary: vi.fn(),
  accountingAccounts: vi.fn(),
  useAccountingEvents: vi.fn(),
  useAccountingMonthlyTrend: vi.fn(),
}));

vi.mock('../../../auth/AuthContext', () => ({ useAuth: mocks.useAuth }));
vi.mock('../../../auth/RolePresentationContext', () => ({
  useCanPresentBusinessWriteActions: () => true,
}));
vi.mock('../../../api/queries', () => ({
  hasCompanyBranchReadRole: () => true,
  useCompanyModuleStates: mocks.useCompanyModuleStates,
}));
vi.mock('../../../api/phase5Api', () => ({
  phase5Api: {
    investorPoolSummary: mocks.investorPoolSummary,
    operationalSummary: mocks.operationalSummary,
    fundSummary: mocks.fundSummary,
  },
}));
vi.mock('../../../api/garageApi', () => ({
  garageApi: {
    companyPoolSummary: mocks.companyPoolSummary,
    jobSummary: mocks.jobSummary,
  },
}));
vi.mock('../../../api/accountingApi', () => ({
  accountingAccounts: mocks.accountingAccounts,
}));
vi.mock('../../../api/accountingQueries', () => ({
  useAccountingEvents: mocks.useAccountingEvents,
  useAccountingMonthlyTrend: mocks.useAccountingMonthlyTrend,
}));

function renderWithProviders(ui: React.ReactElement) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  return render(
    <QueryClientProvider client={queryClient}>
      <LanguageProvider>{ui}</LanguageProvider>
    </QueryClientProvider>,
  );
}

const investorPoolData = {
  company_id: ids.company,
  branch_id: null,
  credit_total: '500000.00',
  principal_return_total: '50000.00',
  used_total: '300000.00',
  reserved_amount: '25000.00',
  available_amount: '125000.00',
  investor_share_total: '45000.00',
  investor_profit_payable: '12000.00',
  active_investor_count: 3,
  stock_vehicle_count: 8,
  unsold_stock_count: 5,
  sold_stock_count: 3,
  stock_buyer_receivable: '75000.00',
  stock_refund_obligation: '0.00',
  interim_due_count: 1,
  interim_due_total: '5000.00',
};

const companyPoolData = {
  company_id: ids.company,
  branch_id: null,
  running_capital_contributed: '40000.00',
  running_capital_recovered: '15000.00',
  running_capital_outstanding: '25000.00',
  customer_vehicle_count: 6,
  open_customer_jobs: 4,
  completed_customer_jobs: 2,
  garage_billed_total: '60000.00',
  garage_received_total: '42000.00',
  garage_outstanding_total: '18000.00',
  garage_direct_costs_total: '12000.00',
  labour_paid_total: '8000.00',
  company_expenses_total: '5000.00',
  recognized_income: '60000.00',
  recognized_expense: '25000.00',
  net_accounting_result: '35000.00',
  inventory_fifo_value: '22000.00',
  cash_bank_balance: '140000.00',
};

beforeEach(() => {
  vi.clearAllMocks();
  mocks.useAuth.mockReturnValue({
    status: 'authenticated',
    user: { id: ids.user },
    currentCompany: {
      id: ids.company,
      company_wide_roles: ['owner'],
      branches_truncated: false,
      branches: [{ id: ids.branch, name: 'Central' }],
    },
  });
  mocks.useCompanyModuleStates.mockReturnValue({
    isLoading: false,
    isSuccess: true,
    data: {
      modules: [
        { code: 'investment', state: 'enabled' },
        { code: 'garage', state: 'enabled' },
        { code: 'vehicle_management', state: 'enabled' },
      ],
    },
  });
  mocks.investorPoolSummary.mockResolvedValue(investorPoolData);
  mocks.companyPoolSummary.mockResolvedValue(companyPoolData);
  mocks.operationalSummary.mockResolvedValue({
    company_id: ids.company,
    branch_id: null,
    vehicle_count: 8,
    unsold_vehicle_count: 5,
    sold_vehicle_count: 3,
    sale_count: 3,
    current_sale_price_total: '400000.00',
    corrected_sale_count: 0,
    sale_correction_count: 0,
    buyer_receipt_count: 2,
    buyer_receipts_received: '325000.00',
    buyer_refunds_paid: '0.00',
    buyer_net_receipts: '325000.00',
    buyer_receivable: '75000.00',
    refund_obligation: '0.00',
    running_capital_contributed: '40000.00',
    running_capital_recovered: '15000.00',
    running_capital_outstanding: '25000.00',
  });
  mocks.fundSummary.mockResolvedValue({
    company_id: ids.company,
    investor_id: null,
    branch_id: null,
    credit_total: '500000.00',
    principal_return_total: '50000.00',
    used_total: '300000.00',
    reserved_amount: '25000.00',
    available_amount: '125000.00',
  });
  mocks.jobSummary.mockResolvedValue({
    company_id: ids.company,
    branch_id: null,
    total_jobs: 6,
    open_jobs: 4,
    completed_jobs: 2,
    external_customer_jobs: 6,
  });
  mocks.accountingAccounts.mockResolvedValue([]);
  mocks.useAccountingEvents.mockReturnValue({ isLoading: false, isError: false, data: { count: 0, results: [] } });
  mocks.useAccountingMonthlyTrend.mockReturnValue({ isLoading: false, isError: false, data: { monthly_trend: [] } });
});

describe('Owner Dashboard Two-Pool Split', () => {
  it('renders separate Investor Pool and Company & Garage Pool cards on DashboardOverviewView for Owner', async () => {
    renderWithProviders(
      <DashboardOverviewView
        onRecordReceipt={vi.fn()}
        onNewSale={vi.fn()}
        onSelectActivity={vi.fn()}
      />,
    );

    const split = await screen.findByLabelText('Two-Pool Split');
    expect(within(split).getByText('Investor Pool (Stock & Capital)')).toBeInTheDocument();
    expect(within(split).getByText('Company & Garage Pool (Workshop, Running Capital & P&L)')).toBeInTheDocument();
    expect(await within(split).findByText('₹5,00,000')).toBeInTheDocument();
    expect(within(split).getByText('5 Unsold / 3 Sold')).toBeInTheDocument();
    const buyerReceivable = within(split).getByText('₹75,000');
    expect(buyerReceivable).toHaveClass('text-red-600');

    expect(await within(split).findByText('₹40,000')).toBeInTheDocument();
    expect(within(split).getByText('4 Open / 2 Done')).toBeInTheDocument();
    const garageDue = within(split).getByText('₹18,000');
    expect(garageDue).toHaveClass('text-red-600');
    expect(within(split).getByText('₹20,000')).toBeInTheDocument(); // Garage Costs + Labour (12k + 8k)
    expect(within(split).getByText('₹35,000')).toBeInTheDocument(); // Net Result
    expect(within(split).getByText('₹22,000')).toBeInTheDocument(); // Inventory FIFO
  });

  it('replaces hardcoded demo cards with live two-pool queries on DashboardFinancialView', async () => {
    renderWithProviders(
      <DashboardFinancialView
        data={{ vehicles: [], investors: [], expenses: [], sales: [], jobs: [] } as unknown as Data}
        activities={[]}
        selectedGarage="All"
        onOpenFormModal={vi.fn()}
        onSelectRoute={vi.fn()}
        onSelectActivity={vi.fn()}
      />,
    );

    const split = await screen.findByLabelText('Two-Pool Split');
    expect(within(split).getByText('Investor Pool (Stock & Capital)')).toBeInTheDocument();
    expect(within(split).getByText('Company & Garage Pool (Workshop, Running Capital & P&L)')).toBeInTheDocument();
    expect(screen.queryByText('₹50,74,000')).not.toBeInTheDocument();
    expect(screen.queryByText(/50\.6% Active Capital Deployment/)).not.toBeInTheDocument();
    expect(screen.queryByText('0 Discrepancies')).not.toBeInTheDocument();
  });
});

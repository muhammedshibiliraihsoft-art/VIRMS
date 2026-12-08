import React from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { OwnerPortalView } from '../OwnerPortalView';

const ids = {
  user: '11111111-1111-4111-8111-111111111111',
  company: '22222222-2222-4222-8222-222222222222',
  branch: '33333333-3333-4333-8333-333333333333',
  account: '44444444-4444-4444-8444-444444444444',
  vehicle: '55555555-5555-4555-8555-555555555555',
  period: '66666666-6666-4666-8666-666666666666',
};

const mocks = vi.hoisted(() => ({
  useAuth: vi.fn(),
  useAccountingAccounts: vi.fn(),
  accountingResult: vi.fn(),
  accountingMonthlyTrend: vi.fn(),
  accountingEvents: vi.fn(),
  companyPeriodConfirmations: vi.fn(),
  fundSummary: vi.fn(),
  operationalSummary: vi.fn(),
  vehicleRegister: vi.fn(),
  investors: vi.fn(),
  interimOverview: vi.fn(),
  companyExitRequests: vi.fn(),
  jobSummary: vi.fn(),
  revenueSummary: vi.fn(),
  jobs: vi.fn(),
  people: vi.fn(),
  listProducts: vi.fn(),
}));

vi.mock('../../../auth/AuthContext', () => ({ useAuth: mocks.useAuth }));
vi.mock('../../../api/accountingQueries', () => ({
  useAccountingAccounts: mocks.useAccountingAccounts,
}));
vi.mock('../../../api/accountingApi', () => ({
  accountingResult: mocks.accountingResult,
  accountingMonthlyTrend: mocks.accountingMonthlyTrend,
  accountingEvents: mocks.accountingEvents,
  companyPeriodConfirmations: mocks.companyPeriodConfirmations,
}));
vi.mock('../../../api/phase5Api', () => ({
  phase5Api: {
    fundSummary: mocks.fundSummary,
    operationalSummary: mocks.operationalSummary,
    vehicleRegister: mocks.vehicleRegister,
    investors: mocks.investors,
    interimOverview: mocks.interimOverview,
    companyExitRequests: mocks.companyExitRequests,
  },
}));
vi.mock('../../../api/garageApi', () => ({
  garageApi: {
    jobSummary: mocks.jobSummary,
    revenueSummary: mocks.revenueSummary,
    jobs: mocks.jobs,
    people: mocks.people,
  },
}));
vi.mock('../../../api/inventoryApi', () => ({
  inventoryApi: {
    listProducts: mocks.listProducts,
  },
}));

function renderOwnerView(routeKey = 'Dashboard', onNavigateRoute = vi.fn()) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <OwnerPortalView
        routeKey={routeKey}
        selectedGarage="all"
        onNavigateRoute={onNavigateRoute}
      />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  mocks.useAuth.mockReturnValue({
    status: 'authenticated',
    user: { id: ids.user, login_id: 'owner@example.com' },
    currentCompany: { id: ids.company, name: 'Mullas Motors' },
  });
  mocks.useAccountingAccounts.mockReturnValue({
    data: [
      { id: ids.account, account_type: 'BANK', label: 'HDFC Main', is_active: true, current_balance: '250000.00' },
    ],
    refetch: vi.fn(),
  });
  mocks.accountingResult.mockResolvedValue({
    company_id: ids.company,
    branch_id: null,
    income_amount: '450000.00',
    expense_amount: '150000.00',
    accounting_result_amount: '300000.00',
    income_event_count: 10,
    expense_event_count: 5,
    actual_receipts_amount: '400000.00',
    actual_payments_amount: '120000.00',
    transaction_event_count: 15,
    cash_inflow_amount: '400000.00',
  });
  mocks.accountingMonthlyTrend.mockResolvedValue({
    company_id: ids.company,
    branch_id: null,
    timezone: 'Asia/Kolkata',
    monthly_trend: [
      { period: '2026-11', label: 'Nov 2026', income_amount: '120000.00', expense_amount: '40000.00' },
    ],
  });
  mocks.accountingEvents.mockResolvedValue({
    count: 1,
    next: null,
    previous: null,
    results: [
      {
        id: 'ev-1',
        company_id: ids.company,
        branch_id: ids.branch,
        branch_name: 'Central',
        event_type: 'INCOME',
        amount: '50000.00',
        currency: 'INR',
        category_id: null,
        category_name: 'Service',
        description: 'Service settlement',
        source_reference: 'REF-1',
        effective_at: '2026-12-01T10:00:00Z',
        recorded_at: '2026-12-01T10:00:00Z',
        actor_id: ids.user,
        effect_sign: 1,
        reversal_of_id: null,
        replaces_event_id: null,
      },
    ],
  });
  mocks.companyPeriodConfirmations.mockResolvedValue({
    confirmations: [
      {
        id: ids.period,
        period_type: 'h1',
        period_start: '2026-04-01',
        period_end: '2026-09-30',
        version: 1,
        previous_id: null,
        source_version: 'v1',
        accounting_result: '300000.00',
        prior_loss_carried_forward: '0.00',
        loss_carried_forward: '0.00',
        positive_after_loss: '300000.00',
        distributable_amount: '200000.00',
        liabilities_reviewed: true,
        liability_review_reason: 'Checked',
        owner_split_configuration_id: null,
        owner_allocation_snapshot: [
          {
            recipient_id: ids.user,
            recipient_label: 'Owner A',
            percentage: '100',
            amount: '200000.00',
            paid_amount: '120000.00',
            outstanding_amount: '80000.00',
          },
        ],
        reason: 'Half yearly close',
        confirmed_at: '2026-10-05T10:00:00Z',
        confirmed_by_id: ids.user,
      },
    ],
    history: [],
  });
  mocks.fundSummary.mockResolvedValue({
    company_id: ids.company,
    investor_id: null,
    branch_id: null,
    credit_total: '1000000.00',
    principal_return_total: '100000.00',
    used_total: '600000.00',
    reserved_amount: '50000.00',
    available_amount: '275000.00',
  });
  mocks.operationalSummary.mockResolvedValue({
    company_id: ids.company,
    branch_id: null,
    vehicle_count: 12,
    unsold_vehicle_count: 5,
    sold_vehicle_count: 7,
    sale_count: 7,
    current_sale_price_total: '950000.00',
    corrected_sale_count: 0,
    sale_correction_count: 0,
    buyer_receipt_count: 8,
    buyer_receipts_received: '800000.00',
    buyer_refunds_paid: '0.00',
    buyer_net_receipts: '800000.00',
    buyer_receivable: '150000.00',
    refund_obligation: '0.00',
    running_capital_contributed: null,
    running_capital_recovered: null,
    running_capital_outstanding: null,
  });
  mocks.vehicleRegister.mockResolvedValue({
    company_id: ids.company,
    branch_id: null,
    count: 1,
    next: null,
    previous: null,
    summary: {
      total: 1,
      stock_count: 1,
      customer_count: 0,
      stock_total_cost: '420000.00',
      in_work: 1,
      sold: 0,
      purchased: 1,
      customer_jobs: 0,
      open_customer_jobs: 0,
      completed_customer_jobs: 0,
      stock_in_work: 1,
      stock_purchased: 1,
      stock_sold: 0,
    },
    results: [
      {
        id: ids.vehicle,
        company_id: ids.company,
        branch_id: ids.branch,
        branch_name: 'Central',
        registration: 'KL 11 AB 1234',
        model: 'Swift VXI',
        contexts: ['STOCK'],
        type: 'Stock / Investor',
        person: 'Investor One',
        person_label: 'Investor',
        status: 'IN_WORK',
        purchase_cost: '400000.00',
        total_cost: '420000.00',
        financial_available: true,
        customer_job_count: 0,
        customer_contact: null,
        customer_phone: null,
        customer_status: null,
        customer_cost_total: null,
        customer_charge_total: null,
      },
    ],
  });
  mocks.investors.mockResolvedValue({
    count: 1,
    next: null,
    previous: null,
    results: [{ id: 'inv-1', company_id: ids.company, name: 'Investor One', is_active: true }],
  });
  mocks.interimOverview.mockResolvedValue({
    company_id: ids.company,
    current_month: '2026-12',
    due_count: 1,
    due_total: '15000.00',
    due_items: [
      {
        investor_id: 'inv-1',
        investor_name: 'Investor One',
        period_month: '2026-12',
        period_label: 'Dec 2026',
        configured_amount: '15000.00',
      },
    ],
    configurations: [],
    payments: [],
  });
  mocks.companyExitRequests.mockResolvedValue({ count: 0, next: null, previous: null, results: [] });
  mocks.jobSummary.mockResolvedValue({
    company_id: ids.company,
    branch_id: null,
    total_jobs: 9,
    open_jobs: 3,
    completed_jobs: 6,
    external_customer_jobs: 4,
  });
  mocks.revenueSummary.mockResolvedValue({
    company_id: ids.company,
    branch_id: null,
    actual_receipts_total: '95000.00',
    billed_charges_total: '110000.00',
    outstanding_total: '15000.00',
    receipt_event_count: 5,
  });
  mocks.jobs.mockResolvedValue({ count: 0, next: null, previous: null, results: [] });
  mocks.people.mockResolvedValue({ count: 0, next: null, previous: null, results: [] });
  mocks.listProducts.mockResolvedValue({
    count: 0,
    next: null,
    previous: null,
    results: [],
    summary: { total_products: 0, low_stock_count: 2, out_of_stock_count: 0, total_stock_value: '50000.00' },
  });
});

describe('OwnerPortalView', () => {
  it('renders read-only overview with shrunk-by-default collapsible cards that expand on click', async () => {
    const user = userEvent.setup();
    renderOwnerView('Dashboard');

    expect(await screen.findByText('Mullas Motors')).toBeInTheDocument();
    expect(screen.getByText('Read-Only')).toBeInTheDocument();
    expect(screen.getByText('₹2,50,000.00')).toBeInTheDocument();
    expect(screen.getByText('₹3,00,000.00')).toBeInTheDocument();

    // Shrunk by default: HDFC Main account breakdown is collapsed until tapped
    expect(screen.queryByText('HDFC Main')).not.toBeInTheDocument();
    const accountsBtn = screen.getByRole('button', { name: /Cash & Bank Accounts/i });
    expect(accountsBtn).toHaveAttribute('aria-expanded', 'false');

    await user.click(accountsBtn);
    expect(accountsBtn).toHaveAttribute('aria-expanded', 'true');
    expect(await screen.findByText('HDFC Main')).toBeInTheDocument();

    // Strictly read-only: no Add/Edit/Confirm/Pay mutation buttons
    expect(screen.queryByRole('button', { name: /add|create|edit|confirm|pay|delete/i })).not.toBeInTheDocument();
  });

  it('shows internal purchase & total cost on Stock / Investor tab when vehicle card is expanded', async () => {
    const user = userEvent.setup();
    renderOwnerView('Stock / Investor');

    expect(await screen.findByText('KL 11 AB 1234')).toBeInTheDocument();
    expect(screen.queryByText('Purchase Cost')).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /KL 11 AB 1234/i }));
    await waitFor(() => {
      expect(screen.getByText('Purchase Cost')).toBeInTheDocument();
      expect(screen.getByText('₹4,00,000.00')).toBeInTheDocument();
    });
  });

  it('renders Owner Distribution Schedule on Company Result tab and expands allocation split', async () => {
    const user = userEvent.setup();
    renderOwnerView('Company Result');

    expect(await screen.findByText(/H1 ·/i)).toBeInTheDocument();
    expect(screen.queryByText('Owner A')).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /H1 ·/i }));
    expect(await screen.findByText('Owner A')).toBeInTheDocument();
    expect(screen.getByText('100%')).toBeInTheDocument();
  });
});

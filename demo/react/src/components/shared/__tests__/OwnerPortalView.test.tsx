import React from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor, within } from '@testing-library/react';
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
  investorAlpha: '77777777-7777-4777-8777-777777777777',
  investorBeta: '88888888-8888-4888-8888-888888888888',
};

const mocks = vi.hoisted(() => ({
  useAuth: vi.fn(),
  useAccountingAccounts: vi.fn(),
  accountingResult: vi.fn(),
  accountingMonthlyTrend: vi.fn(),
  accountingEvents: vi.fn(),
  companyPeriodConfirmations: vi.fn(),
  fundSummary: vi.fn(),
  investorPoolSummary: vi.fn(),
  investorPoolBreakdown: vi.fn(),
  investorPortalForOwner: vi.fn(),
  vehicleFinancialPosition: vi.fn(),
  operationalSummary: vi.fn(),
  vehicleRegister: vi.fn(),
  investors: vi.fn(),
  interimOverview: vi.fn(),
  companyExitRequests: vi.fn(),
  companyPoolSummary: vi.fn(),
  jobSummary: vi.fn(),
  revenueSummary: vi.fn(),
  jobs: vi.fn(),
  job: vi.fn(),
  work: vi.fn(),
  customerCosts: vi.fn(),
  receipts: vi.fn(),
  people: vi.fn(),
  listProducts: vi.fn(),
  companyModuleStates: vi.fn(),
  fetchTenantReport: vi.fn(),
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
    investorPoolSummary: mocks.investorPoolSummary,
    investorPoolBreakdown: mocks.investorPoolBreakdown,
    investorPortalForOwner: mocks.investorPortalForOwner,
    vehicleFinancialPosition: mocks.vehicleFinancialPosition,
    operationalSummary: mocks.operationalSummary,
    vehicleRegister: mocks.vehicleRegister,
    investors: mocks.investors,
    interimOverview: mocks.interimOverview,
    companyExitRequests: mocks.companyExitRequests,
  },
}));
vi.mock('../../../api/garageApi', () => ({
  garageApi: {
    companyPoolSummary: mocks.companyPoolSummary,
    jobSummary: mocks.jobSummary,
    revenueSummary: mocks.revenueSummary,
    jobs: mocks.jobs,
    job: mocks.job,
    work: mocks.work,
    customerCosts: mocks.customerCosts,
    receipts: mocks.receipts,
    people: mocks.people,
  },
}));
vi.mock('../../../api/inventoryApi', () => ({
  inventoryApi: {
    listProducts: mocks.listProducts,
  },
}));
vi.mock('../../../api/moduleApi', () => ({
  companyModuleStates: mocks.companyModuleStates,
}));
vi.mock('../../../api/reportsApi', () => ({
  fetchTenantReport: mocks.fetchTenantReport,
  downloadTenantReportXlsx: vi.fn(),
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
    currentCompany: {
      id: ids.company,
      name: 'Mullas Motors',
      branches: [{ id: ids.branch, name: 'Central' }],
    },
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
    corrected_event_count: 2,
    reversal_event_count: 1,
    reallocation_event_count: 0,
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
  mocks.investorPoolSummary.mockResolvedValue({
    company_id: ids.company,
    branch_id: null,
    credit_total: '1000000.00',
    principal_return_total: '100000.00',
    used_total: '600000.00',
    reserved_amount: '50000.00',
    available_amount: '275000.00',
    investor_share_total: '120000.00',
    investor_profit_payable: '35000.00',
    active_investor_count: 2,
    stock_vehicle_count: 12,
    unsold_stock_count: 5,
    sold_stock_count: 7,
    stock_buyer_receivable: '150000.00',
    stock_refund_obligation: '0.00',
    interim_due_count: 1,
    interim_due_total: '15000.00',
  });
  mocks.investorPoolBreakdown.mockResolvedValue({
    company_id: ids.company,
    branch_id: null,
    investors: [
      {
        investor_id: ids.investorAlpha,
        name: 'Alpha Investor',
        is_active: true,
        cycle_number: 1,
        default_fund_account_label: 'HDFC Main',
        manual_review_required: false,
        credit_total: '700000.00',
        principal_return_total: '100000.00',
        used_total: '450000.00',
        reserved_amount: '50000.00',
        available_amount: '150000.00',
        investor_share_total: '90000.00',
        investor_profit_payable: '25000.00',
        interim_due_amount: '15000.00',
        vehicle_count: 8,
        unsold_stock_count: 3,
        sold_stock_count: 5,
        company_running_capital_on_vehicles: '40000.00',
        exit_status: 'NONE',
      },
      {
        investor_id: ids.investorBeta,
        name: 'Beta Investor',
        is_active: true,
        cycle_number: 1,
        default_fund_account_label: 'HDFC Main',
        manual_review_required: false,
        credit_total: '300000.00',
        principal_return_total: '0.00',
        used_total: '150000.00',
        reserved_amount: '0.00',
        available_amount: '125000.00',
        investor_share_total: '30000.00',
        investor_profit_payable: '10000.00',
        interim_due_amount: '0.00',
        vehicle_count: 4,
        unsold_stock_count: 2,
        sold_stock_count: 2,
        company_running_capital_on_vehicles: '0.00',
        exit_status: 'NONE',
      },
    ],
  });
  mocks.investorPortalForOwner.mockResolvedValue({
    investor_id: ids.investorAlpha,
    name: 'Alpha Investor',
    binding_id: null,
    fund_position: {
      credit_total: '700000.00',
      principal_return_total: '100000.00',
      committed_vehicle_total: '450000.00',
      use_adjustment_total: '0.00',
      ledger_available_amount: '150000.00',
      company_running_capital_on_vehicles: '40000.00',
      company_capital_overdraft: '0.00',
      withdrawal_eligible: true,
      status: 'ACTIVE',
    },
    expense_breakdown: [
      { category: 'Body Work', source_kind: 'EXPENSE', amount: '22000.00', entry_count: 2 },
    ],
    vehicles: [
      {
        vehicle_id: ids.vehicle,
        registration: 'KL 11 AB 1234',
        model: 'Swift VXI',
        branch_name: 'Central',
        sale_status: 'NOT_SOLD',
        display_status: 'IN_STOCK',
        confirmed_result_status: 'NOT_CONFIRMED',
        investor_fund_used: '422000.00',
        company_running_capital_used: '20000.00',
        acquisition_cost: '400000.00',
        expenses_total: '22000.00',
        net_profit: null,
        fund_entries: [
          {
            id: 'fe-1',
            effective_at: '2026-11-10T10:00:00Z',
            amount: '-22000.00',
            activity_type: 'VEHICLE_COMMITMENT',
            source_kind: 'EXPENSE',
            category_label: 'Body Work',
            branch_name: 'Central',
          },
        ],
      },
    ],
    interim: {
      status: 'CONFIGURED',
      monthly_amount: '15000.00',
      effective_date: '2026-01-01',
      payout_status: 'DUE',
      due_count: 1,
      due_total: '15000.00',
    },
    profit_calendar: {
      status: 'DEFAULT_FROM_FIRST_FUND_CREDIT',
      start_date: '2026-01-01',
      duration_months: 6,
      source: 'DEFAULT_SIX_MONTHS',
    },
    profit_period_status: 'CALCULATED_NOT_RECONCILED',
    profit_summary: {
      total_profit: '180000.00',
      investor_profit: '90000.00',
      company_profit: '90000.00',
      confirmed_profit_vehicle_count: 5,
      net: { total_profit: '180000.00', investor_profit: '90000.00', company_profit: '90000.00' },
      gross: { total_profit: '210000.00', investor_profit: '105000.00', company_profit: '105000.00' },
    },
    unassigned_result_count: 0,
    profit_periods: [],
    vehicle_results: [],
    exit_requests: [],
  });
  mocks.companyPoolSummary.mockResolvedValue({
    company_id: ids.company,
    branch_id: null,
    running_capital_contributed: '60000.00',
    running_capital_recovered: '20000.00',
    running_capital_outstanding: '40000.00',
    investor_overdraft_outstanding: '0.00',
    total_company_capital_deployed: '40000.00',
    customer_vehicle_count: 4,
    open_customer_jobs: 3,
    completed_customer_jobs: 6,
    garage_billed_total: '110000.00',
    garage_received_total: '95000.00',
    garage_outstanding_total: '15000.00',
    garage_direct_costs_total: '18000.00',
    labour_paid_total: '12000.00',
    company_expenses_total: '25000.00',
    recognized_income: '450000.00',
    recognized_expense: '150000.00',
    net_accounting_result: '300000.00',
    inventory_fifo_value: '50000.00',
    cash_bank_balance: '250000.00',
  });
  mocks.fetchTenantReport.mockResolvedValue({
    report_key: 'investor-income-expense',
    name: 'Income & Expense',
    description: 'Ledger',
    generated_at: '2026-12-14T10:00:00Z',
    filters: { branch_id: null, branch_name: 'All', from_date: null, to_date: null, search: '' },
    summary: [],
    columns: [],
    rows: [
      {
        recorded_at: '2026-12-10 11:00',
        branch_name: 'Central',
        investor_name: 'Company',
        entry_type: 'Expense',
        category: 'Shop Rent',
        reference: 'RENT-DEC',
        description: 'Monthly rent',
        income: '0.00',
        expense: '25000.00',
      },
      {
        recorded_at: '2026-12-11 12:00',
        branch_name: 'Central',
        investor_name: 'Alpha Investor',
        entry_type: 'Expense',
        category: 'Body Work',
        reference: 'KL 11 AB 1234',
        description: 'Painting',
        income: '0.00',
        expense: '22000.00',
      },
    ],
    pagination: { page: 1, page_size: 20, total_count: 2, total_pages: 1 },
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
  mocks.job.mockResolvedValue({
    id: 'job-1',
    vehicle_registration: 'KL 11 ZZ 0001',
    vehicle_model: 'Polo',
    context: 'EXTERNAL_CUSTOMER',
    status: 'OPEN',
    branch_name: 'Central',
    contact_name: 'Rafi',
    customer_charge: '15000.00',
    received: '5000.00',
    outstanding: '10000.00',
  });
  mocks.work.mockResolvedValue({ count: 0, next: null, previous: null, results: [] });
  mocks.customerCosts.mockResolvedValue({ count: 0, next: null, previous: null, results: [] });
  mocks.receipts.mockResolvedValue({ count: 0, next: null, previous: null, results: [] });
  mocks.people.mockResolvedValue({ count: 0, next: null, previous: null, results: [] });
  mocks.vehicleFinancialPosition.mockResolvedValue({
    source_version: 'a'.repeat(64),
    vehicle_id: ids.vehicle,
    company_id: ids.company,
    branch_id: ids.branch,
    purchase_id: ids.period,
    sale_id: null,
    investor_id: ids.investorAlpha,
    investor_share_agreement_id: null,
    investor_share_percentage_snapshot: '33.0000',
    profit_share_status: 'AVAILABLE',
    purchase_cost: '400000.00',
    vehicle_expense_cost: '20000.00',
    total_vehicle_cost: '420000.00',
    investor_fund_cost: '400000.00',
    running_capital_cost: '20000.00',
    sale_price: null,
    actual_net_collection: '0.00',
    buyer_receivable: null,
    buyer_refund_payable: null,
    status: 'IN_WORK',
  });
  mocks.companyModuleStates.mockResolvedValue({
    modules: [
      { code: 'investment', state: 'enabled' },
      { code: 'garage', state: 'enabled' },
      { code: 'vehicle_management', state: 'enabled' },
    ],
  });
  mocks.listProducts.mockResolvedValue({
    count: 0,
    next: null,
    previous: null,
    results: [],
    summary: { total_products: 0, low_stock_count: 2, out_of_stock_count: 0, total_stock_value: '50000.00' },
  });
});

describe('OwnerPortalView', () => {
  it('renders Company Dashboard by default with Pool Switcher, Overall Investor Pool summary, and collapsible cards', async () => {
    const user = userEvent.setup();
    renderOwnerView('Dashboard');

    expect(await screen.findByText('Mullas Motors')).toBeInTheDocument();
    expect(screen.getByText('Read-Only')).toBeInTheDocument();

    // Switcher defaults to Company Dashboard
    const switcher = screen.getByRole('tablist', { name: /Owner dashboard pool switcher/i });
    expect(within(switcher).getByRole('tab', { name: /Company Dashboard/i })).toHaveAttribute('aria-selected', 'true');
    expect(within(switcher).getByRole('tab', { name: /Investor Pool/i })).toHaveAttribute('aria-selected', 'false');

    // Company Dashboard separates Company metrics from Investor Pool metrics
    const companyDash = screen.getByLabelText('Company Dashboard');
    expect(within(companyDash).getByText('₹2,50,000.00')).toBeInTheDocument();
    expect(within(companyDash).getByText('₹3,00,000.00')).toBeInTheDocument();
    expect(within(companyDash).getByText(/Includes Pool Available ₹2,75,000.00/i)).toBeInTheDocument();
    const kpiGrid = within(companyDash).getByLabelText('Company overview metrics');
    expect(within(kpiGrid).getByText('₹40,000.00')).toBeInTheDocument(); // Running Capital Due

    // Overall Investor Pool Status Summary Card is present on Company Dashboard
    const poolOverview = within(companyDash).getByLabelText('Overall Investor Pool Status');
    expect(within(poolOverview).getByText('Investor Pool Status (Overall)')).toBeInTheDocument();
    expect(within(poolOverview).getByText('₹10,00,000.00')).toBeInTheDocument();
    expect(within(poolOverview).getByText('₹2,75,000.00')).toBeInTheDocument();

    // Shrunk by default: HDFC Main account breakdown is collapsed until tapped
    expect(screen.queryByText('HDFC Main')).not.toBeInTheDocument();
    const accountsBtn = screen.getByRole('button', { name: /Cash & Bank Accounts/i });
    expect(accountsBtn).toHaveAttribute('aria-expanded', 'false');

    await user.click(accountsBtn);
    expect(accountsBtn).toHaveAttribute('aria-expanded', 'true');
    expect(await screen.findByText('HDFC Main')).toBeInTheDocument();

    // Strictly read-only: no Add/Edit/Confirm/Pay mutation buttons
    expect(screen.queryByRole('button', { name: /\b(add|create|edit|confirm|pay|delete)\b/i })).not.toBeInTheDocument();
  });

  it('switches to Investor Pool Dashboard, shows per-investor accounts, and opens read-only Investor Portfolio drill-down', async () => {
    const user = userEvent.setup();
    renderOwnerView('Dashboard');

    const openPoolBtn = await screen.findByRole('button', { name: /Open Investor Pool/i });
    await user.click(openPoolBtn);

    const investorDash = await screen.findByLabelText('Investor Pool Dashboard');
    expect(within(investorDash).getByText('Alpha Investor')).toBeInTheDocument();
    expect(within(investorDash).getByText('Beta Investor')).toBeInTheDocument();
    expect(within(investorDash).getByText('₹2,75,000.00')).toBeInTheDocument();

    // Drill down into Alpha Investor's read-only portfolio
    const viewButtons = within(investorDash).getAllByRole('button', { name: /View Portfolio/i });
    await user.click(viewButtons[0]);

    const dialog = await screen.findByRole('dialog', { name: /Investor Portfolio · Alpha Investor/i });
    expect(within(dialog).getByText('Body Work')).toBeInTheDocument();
    expect(within(dialog).getByText('₹22,000.00')).toBeInTheDocument();
    expect(within(dialog).getByText(/KL 11 AB 1234 · Swift VXI/i)).toBeInTheDocument();

    // Expand vehicle to inspect purchase & expense entries
    await user.click(within(dialog).getByRole('button', { name: /KL 11 AB 1234/i }));
    expect(await within(dialog).findByText(/Purchase & Expense Entries/i)).toBeInTheDocument();

    // Still strictly read-only
    expect(within(dialog).queryByRole('button', { name: /request exit|edit|pay|confirm/i })).not.toBeInTheDocument();
  });

  it('defaults to Investor Vehicles page with 1-per-row mobile image card grid and opens Financial Position modal', async () => {
    const user = userEvent.setup();
    renderOwnerView('Stock / Investor');

    const categorySelect = await screen.findByLabelText('Vehicle category');
    const options = within(categorySelect).getAllByRole('option').map((opt) => opt.textContent);
    expect(options).toEqual(['Investor Vehicles', 'Customer Vehicles']);
    expect((categorySelect as HTMLSelectElement).value).toBe('stock');

    const grid = await screen.findByTestId('investor-vehicles-grid');
    expect(grid.className).toContain('grid-cols-1');
    expect(within(grid).getByText('KL 11 AB 1234')).toBeInTheDocument();
    expect(within(grid).getByText('Purchase Cost')).toBeInTheDocument();
    expect(within(grid).getByText('₹4,00,000.00')).toBeInTheDocument();

    await user.click(within(grid).getByRole('button', { name: /KL 11 AB 1234/i }));
    const vehDialog = await screen.findByRole('dialog', { name: /Vehicle Financial Position/i });
    expect(within(vehDialog).getByText('₹4,20,000.00')).toBeInTheDocument();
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

  it('renders Company Attention Radar and progressive-disclosure Company cards without mixing Investor Stock data', async () => {
    const user = userEvent.setup();
    renderOwnerView('Dashboard');

    const radar = await screen.findByLabelText('Company Attention');
    expect(within(radar).getByText('Garage Customer Due')).toBeInTheDocument();
    expect(within(radar).getByText('Running Capital Out')).toBeInTheDocument();
    expect(within(radar).getByText('Corrections / Reversals')).toBeInTheDocument();

    const branchesCard = screen.getByRole('button', { name: /Branches & Active Modules/i });
    expect(branchesCard).toHaveAttribute('aria-expanded', 'false');
    await user.click(branchesCard);
    expect(await screen.findByText('Central')).toBeInTheDocument();
    expect(await screen.findByText(/investment · enabled/i)).toBeInTheDocument();
  });

  it('renders Investor Pool Attention Radar, Stock Watchlist, and Vehicle Financial Position drill-down', async () => {
    const user = userEvent.setup();
    renderOwnerView('Dashboard');

    await user.click(await screen.findByRole('button', { name: /Open Investor Pool/i }));
    const poolRadar = await screen.findByLabelText('Pool Attention');
    expect(within(poolRadar).getByText('Buyer Receivables')).toBeInTheDocument();
    expect(within(poolRadar).getByText('Interim Due')).toBeInTheDocument();

    const stockBtn = screen.getByRole('button', { name: /Stock Vehicles Watchlist/i });
    expect(stockBtn).toHaveAttribute('aria-expanded', 'false');
    await user.click(stockBtn);

    const vehRowBtn = await screen.findByRole('button', { name: /KL 11 AB 1234/i });
    await user.click(vehRowBtn);

    const vehDialog = await screen.findByRole('dialog', { name: /Vehicle Financial Position/i });
    expect(within(vehDialog).getByText('₹4,20,000.00')).toBeInTheDocument();
    expect(within(vehDialog).getByText(/Investor Share Rule: 33%/i)).toBeInTheDocument();
  });

  it('switches to separate Customer Vehicles page with 2-per-row compact mobile cards and opens Read-Only detail & Reports', async () => {
    const user = userEvent.setup();
    mocks.vehicleRegister.mockImplementation(async (_companyId: string, opts?: { context?: string }) => {
      if (opts?.context === 'customer') {
        return {
          count: 1,
          next: null,
          previous: null,
          company_id: ids.company,
          branch_id: null,
          summary: {
            total: 1,
            stock_count: 0,
            customer_count: 1,
            stock_total_cost: '0.00',
            in_work: 1,
            sold: 0,
            purchased: 0,
            customer_jobs: 2,
            open_customer_jobs: 1,
            completed_customer_jobs: 1,
            stock_in_work: 0,
            stock_purchased: 0,
            stock_sold: 0,
          },
          results: [
            {
              id: 'veh-cust-1',
              company_id: ids.company,
              branch_id: ids.branch,
              branch_name: 'Central',
              registration: 'KL 07 CD 5678',
              model: 'i20 Sportz',
              contexts: ['EXTERNAL_CUSTOMER'],
              type: 'Customer',
              person: 'Customer One',
              person_label: 'Customer',
              status: 'IN_SERVICE',
              purchase_cost: null,
              total_cost: null,
              financial_available: false,
              customer_job_count: 2,
              customer_contact: 'Customer One',
              customer_phone: '9876543210',
              customer_status: 'IN_SERVICE',
              customer_cost_total: '12000.00',
              customer_charge_total: '18500.00',
              customer_received_total: '10000.00',
              customer_outstanding_total: '8500.00',
            },
          ],
        };
      }
      return {
        count: 1,
        next: null,
        previous: null,
        company_id: ids.company,
        branch_id: null,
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
      };
    });

    renderOwnerView('Stock / Investor');
    expect(await screen.findByText('KL 11 AB 1234')).toBeInTheDocument();

    const categorySelect = screen.getByLabelText('Vehicle category');
    await user.selectOptions(categorySelect, 'customer');

    await waitFor(() => {
      expect(mocks.vehicleRegister).toHaveBeenCalledWith(
        ids.company,
        expect.objectContaining({ context: 'customer' }),
        expect.anything(),
      );
    });

    const customerPage = await screen.findByLabelText('Customer Vehicles Page');
    expect(within(customerPage).queryByText('Buyer Receivable')).not.toBeInTheDocument();
    expect(within(customerPage).getByText('Total Jobs')).toBeInTheDocument();

    const customerGrid = await within(customerPage).findByTestId('customer-vehicles-grid');
    expect(customerGrid.className).toContain('grid-cols-2');
    await user.click(within(customerGrid).getByRole('button', { name: /KL 07 CD 5678/i }));

    const customerModal = await screen.findByRole('dialog', { name: /Customer Vehicle · KL 07 CD 5678/i });
    expect(within(customerModal).getByText('9876543210')).toBeInTheDocument();
    expect(within(customerModal).getByText('₹18,500.00')).toBeInTheDocument();
    expect(within(customerModal).getByText('₹8,500.00')).toBeInTheDocument();

    await user.click(within(customerModal).getByRole('button', { name: /Close customer vehicle detail/i }));

    await user.click(screen.getByRole('button', { name: /Open Reports Directory/i }));
    const reportsDialog = await screen.findByRole('dialog', { name: /Owner Read-Only Reports/i });
    expect(within(reportsDialog).getByRole('button', { name: /Company Reports/i })).toBeInTheDocument();
    expect(within(reportsDialog).getByRole('button', { name: /Investor Pool Reports/i })).toBeInTheDocument();
  });
});

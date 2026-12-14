import React from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { InvestorPortalView } from '../InvestorPortalView';

const ids = {
  user: '11111111-1111-4111-8111-111111111111',
  company: '22222222-2222-4222-8222-222222222222',
  investor: '33333333-3333-4333-8333-333333333333',
  binding: '44444444-4444-4444-8444-444444444444',
  vehicle: '55555555-5555-4555-8555-555555555555',
  exit: '66666666-6666-4666-8666-666666666666',
};

const mocks = vi.hoisted(() => ({
  useAuth: vi.fn(),
  investorPortalSelf: vi.fn(),
  investorPortalFundHistory: vi.fn(),
  investorPortalInterimPaymentHistory: vi.fn(),
  requestInvestorExit: vi.fn(),
  requestInvestorExitCancellation: vi.fn(),
}));

vi.mock('../../../auth/AuthContext', () => ({ useAuth: mocks.useAuth }));
vi.mock('../../../api/phase5Api', () => ({
  phase5Api: {
    investorPortalSelf: mocks.investorPortalSelf,
    investorPortalFundHistory: mocks.investorPortalFundHistory,
    investorPortalInterimPaymentHistory: mocks.investorPortalInterimPaymentHistory,
    requestInvestorExit: mocks.requestInvestorExit,
    requestInvestorExitCancellation: mocks.requestInvestorExitCancellation,
  },
}));

const snapshot = () => ({
  investor_id: ids.investor,
  name: 'Private Investor',
  binding_id: ids.binding,
  fund_position: {
    credit_total: '50000.00', principal_return_total: '0.00', committed_vehicle_total: '30000.00',
    use_adjustment_total: '0.00', ledger_available_amount: '20000.00', withdrawal_eligible: false,
    status: 'PHASE8_RECONCILIATION_REQUIRED',
  },
  vehicles: [{
    vehicle_id: ids.vehicle, registration: 'KL 11 P 5050', model: 'Hatchback', branch_name: 'Central',
    sale_status: 'NOT_SOLD', confirmed_result_status: 'NOT_CONFIRMED',
  }],
  interim: { status: 'CONFIGURED', monthly_amount: '1000.00', effective_date: '2026-01-01', payout_status: 'NOT_RECONCILED' },
  profit_calendar: { status: 'DEFAULT_FROM_FIRST_FUND_CREDIT', start_date: '2026-01-15', duration_months: 6, source: 'DEFAULT_SIX_MONTHS' },
  profit_period_status: 'CALCULATED_NOT_RECONCILED',
  unassigned_result_count: 0,
    profit_periods: [{ period_start: '2026-01-15', period_end: '2026-07-14', duration_months: 6, gross_investor_profit: '1000.00', investor_loss_share: '250.00', deal_profit_paid: '300.00', interim_paid: '200.00', loss_offset_applied: '100.00', result_count: 2, status: 'CALCULATED_NOT_RECONCILED', paid_status: 'NOT_RECONCILED', reconciliation_status: 'NOT_RECONCILED', confirmed_snapshot: null }],
  vehicle_results: [],
  exit_requests: [],
});

function renderView(routeKey = 'Investor Fund') {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  const view = render(<QueryClientProvider client={queryClient}><InvestorPortalView routeKey={routeKey} /></QueryClientProvider>);
  return Object.assign(queryClient, { unmount: view.unmount });
}

beforeEach(() => {
  vi.clearAllMocks();
  mocks.useAuth.mockReturnValue({
    status: 'authenticated', user: { id: ids.user }, currentCompany: { id: ids.company },
  });
  mocks.investorPortalSelf.mockImplementation(async () => snapshot());
  mocks.investorPortalFundHistory.mockResolvedValue({
    count: 0, next: null, previous: null, results: [],
  });
  mocks.investorPortalInterimPaymentHistory.mockResolvedValue({ count: 0, next: null, previous: null, results: [] });
  mocks.requestInvestorExit.mockResolvedValue({ id: ids.exit, status: 'REQUESTED' });
  mocks.requestInvestorExitCancellation.mockResolvedValue({ id: ids.exit, status: 'CANCELLATION_PENDING' });
});

describe('Investor portal', () => {
  it('shows only the bound profile and never labels the ledger balance withdrawable', async () => {
    renderView('Investor Fund');
    expect(await screen.findByText(/Private Investor/)).toBeInTheDocument();
    expect(screen.queryByText(/withdrawable/i)).not.toBeInTheDocument();
    expect(screen.getByText('₹20,000.00')).toBeInTheDocument();
    expect(screen.queryByText(/Company share/i)).not.toBeInTheDocument();
    expect(mocks.investorPortalSelf).toHaveBeenCalledWith(ids.company, expect.any(AbortSignal));
  });

  it('shows paginated own Fund activity without displaying payment references', async () => {
    mocks.investorPortalFundHistory.mockResolvedValue({
      count: 2, next: null, previous: null,
      results: [
        { id: ids.exit, effective_at: '2026-05-03T09:00:00Z', amount: '30000.00', activity_type: 'FUND_CREDIT', branch_name: 'Central', vehicle_registration: null },
        { id: ids.vehicle, effective_at: '2026-05-04T09:00:00Z', amount: '-30000.00', activity_type: 'VEHICLE_COMMITMENT', branch_name: 'Central', vehicle_registration: 'KL 11 P 5050' },
      ],
    });
    renderView('Investor Fund');
    expect((await screen.findAllByText('Fund activity history')).length).toBeGreaterThan(0);
    expect((await screen.findAllByText('Fund credited')).length).toBeGreaterThan(0);
    expect((await screen.findAllByText(/Committed to Vehicle · KL 11 P 5050/)).length).toBeGreaterThan(0);
    expect((await screen.findAllByText('-₹30,000.00')).length).toBeGreaterThan(0);
    expect(mocks.investorPortalFundHistory).toHaveBeenCalledWith(ids.company, 1, expect.any(AbortSignal));
  });

  it('hides unreconciled fund totals when a corrected credit needs manual review', async () => {
    mocks.investorPortalSelf.mockResolvedValue({
      ...snapshot(),
      fund_position: {
        credit_total: null, principal_return_total: null, committed_vehicle_total: null,
        use_adjustment_total: null, ledger_available_amount: null, withdrawal_eligible: false,
        status: 'MANUAL_REVIEW_REQUIRED',
      },
    });
    renderView('Investor Fund');
    expect(await screen.findByText(/Manual review required/i)).toBeInTheDocument();
    expect(screen.queryByText('₹50,000.00')).not.toBeInTheDocument();
    expect(screen.queryByText('₹20,000.00')).not.toBeInTheDocument();
  });

  it('shows Sale-date period gross totals without turning them into a payable', async () => {
    renderView('Investor Profit & Interim');
    expect(await screen.findByText('Profit periods')).toBeInTheDocument();
    expect(screen.getByText(/6M Calendar · calculated not reconciled/i)).toBeInTheDocument();
    expect(screen.getAllByText('₹1,000.00').length).toBeGreaterThan(0);
    expect(screen.getAllByText('₹300.00').length).toBeGreaterThan(0);
    expect(screen.getAllByText('₹200.00').length).toBeGreaterThan(0);
    expect(screen.queryByText(/remaining payable|balance due/i)).not.toBeInTheDocument();
    expect(mocks.investorPortalInterimPaymentHistory).toHaveBeenCalledWith(ids.company, 1, expect.any(AbortSignal));
  });

  it('shows recorded Deal Profit payments for its own Vehicles without exposing a period payable', async () => {
    mocks.investorPortalSelf.mockResolvedValue({
      ...snapshot(),
      vehicles: [{
        ...snapshot().vehicles[0], confirmed_result_status: 'CURRENT',
        confirmed_result: { result_kind: 'PROFIT', investor_share_amount: '1000.00', deal_profit_paid: '300.00', loss_offset_applied: '100.00', confirmed_at: '2026-06-01T10:00:00Z', current: true },
      }],
      vehicle_results: [{ vehicle_id: ids.vehicle, sale_id: ids.exit, effective_sale_date: '2026-06-01', status: 'CURRENT', result_kind: 'PROFIT', investor_share_amount: '1000.00', deal_profit_paid: '300.00', loss_offset_applied: '100.00', confirmed_at: '2026-06-01T10:00:00Z', current: true }],
    });
    renderView('Investor Profit & Interim');
    expect(await screen.findByText(/Investor share ₹1,000\.00 · offset ₹100\.00 · paid ₹300\.00/)).toBeInTheDocument();
    expect(screen.getAllByText('₹300.00').length).toBeGreaterThan(0);
    expect(screen.queryByText(/remaining payable|balance due/i)).not.toBeInTheDocument();
  });

  it('shows paginated actual Interim payments as history, not as a final payable', async () => {
    mocks.investorPortalInterimPaymentHistory.mockResolvedValue({
      count: 1, next: null, previous: null,
      results: [{ id: ids.exit, period_month: '2026-05-01', effective_at: '2026-05-20T09:00:00Z', amount: '400.00' }],
    });
    renderView('Investor Profit & Interim');
    expect(await screen.findByText('Interim payment history')).toBeInTheDocument();
    expect(await screen.findByText(/Interim payment · 1 May 2026/i)).toBeInTheDocument();
    expect(screen.getByText('₹400.00')).toBeInTheDocument();
    expect(screen.queryByText(/remaining payable|balance due/i)).not.toBeInTheDocument();
  });

  it('does not display internal vehicle costs, protected agreement values, or buyer balances', async () => {
    const privateFields = {
      ...snapshot(),
      vehicles: [{
        ...snapshot().vehicles[0], purchase_cost: '30000.00', vehicle_expense_cost: '1000.00',
        total_vehicle_cost: '31000.00', investor_share_percentage_snapshot: '33.0000',
        sale_price: '40000.00', actual_net_collection: '20000.00', buyer_receivable: '20000.00',
      }],
    };
    mocks.investorPortalSelf.mockResolvedValue(privateFields);
    renderView('Stock / Investor');
    const tile = await screen.findByRole('group', { name: 'KL 11 P 5050 · Hatchback' });
    expect(within(tile).getByText('Not Sold')).toBeInTheDocument();
    expect(screen.queryByText(/Sale\/collection status/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/40,000\.00/)).not.toBeInTheDocument();
    expect(screen.queryByText('₹30,000.00')).not.toBeInTheDocument();
    expect(screen.queryByText('₹31,000.00')).not.toBeInTheDocument();
    expect(screen.queryByText('33.0000%')).not.toBeInTheDocument();
    expect(screen.queryByText(/Buyer due/i)).not.toBeInTheDocument();
  });

  it('formats large Investor balances without JavaScript floating-point rounding', async () => {
    mocks.investorPortalSelf.mockImplementation(async () => ({
      ...snapshot(),
      fund_position: { ...snapshot().fund_position, credit_total: '9007199254740993.01' },
    }));
    renderView('Investor Fund');
    expect(await screen.findByText('₹9,00,71,99,25,47,40,993.01')).toBeInTheDocument();
  });

  it('requires terms acceptance and refreshes the canonical profile after Exit request', async () => {
    const user = userEvent.setup();
    let requested = false;
    mocks.investorPortalSelf.mockImplementation(async () => ({
      ...snapshot(),
      exit_requests: requested ? [{
        id: ids.exit, status: 'REQUESTED', terms_version: 'investor-exit-request-v1',
        terms_accepted_at: '2026-11-19T00:00:00Z', requested_at: '2026-11-19T00:00:00Z', history: [],
        initial_notice_deadline: '2027-02-19T00:00:00Z', notice_deadline: '2027-04-19T00:00:00Z',
        notice_extensions: [{ id: ids.exit, version: 1, previous_deadline: '2027-02-19T00:00:00Z', deadline: '2027-04-19T00:00:00Z', reason: 'Reviewed', recorded_at: '2026-11-20T00:00:00Z' }],
      }] : [],
    }));
    mocks.requestInvestorExit.mockImplementation(async () => { requested = true; return { id: ids.exit, status: 'REQUESTED' }; });
    renderView('Reconciliation & Settlement');
    expect(await screen.findByText(/normal Exit notice is three months/i)).toBeInTheDocument();
    expect(screen.getByText(/new Fund credits and new Vehicle purchases using this Fund are blocked/i)).toBeInTheDocument();
    const submit = await screen.findByRole('button', { name: /submit exit request/i });
    expect(submit).toBeDisabled();
    await user.click(screen.getByRole('checkbox'));
    await user.click(submit);
    await waitFor(() => expect(mocks.requestInvestorExit).toHaveBeenCalledWith(ids.company, ids.user));
    expect(await screen.findByText(/REQUESTED/)).toBeInTheDocument();
    expect(screen.getByText(/extended by Company Accountant/)).toBeInTheDocument();
    expect(mocks.investorPortalSelf.mock.calls.length).toBeGreaterThan(1);
  });

  it('shows the last confirmed calculation with a restatement warning without calling it payable', async () => {
    mocks.investorPortalSelf.mockResolvedValue({
      ...snapshot(),
      profit_period_status: 'RESTATEMENT_REQUIRED',
      profit_periods: [{
        ...snapshot().profit_periods[0],
        reconciliation_status: 'RESTATEMENT_REQUIRED',
        confirmed_snapshot: {
          version: 2, confirmed_at: '2026-07-15T10:00:00Z',
          gross_investor_profit: '1000.00', investor_loss_share: '250.00',
          deal_profit_paid: '350.00', interim_paid: '200.00', loss_offset_applied: '100.00',
          net_position: '350.00', restatement_adjustment: '-50.00',
          pending_restatement_adjustment: '-50.00',
          notice: 'Confirmed calculation snapshot only; not a payable, payment, or final settlement.',
        },
      }],
    });
    renderView('Investor Profit & Interim');
    expect(await screen.findByText(/Restatement pending: -₹50\.00/i)).toBeInTheDocument();
    expect(screen.getByText('₹350.00')).toBeInTheDocument();
    expect(screen.queryByText(/remaining payable|balance due/i)).not.toBeInTheDocument();
  });

  it('keeps a failed Exit request visible without a success state', async () => {
    const user = userEvent.setup();
    mocks.requestInvestorExit.mockRejectedValue(new Error('Server rejected request'));
    renderView('Reconciliation & Settlement');
    await screen.findByRole('button', { name: /submit exit request/i });
    await user.click(screen.getByRole('checkbox'));
    await user.click(screen.getByRole('button', { name: /submit exit request/i }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Server rejected request');
    expect(screen.queryByText(/submitted successfully/i)).not.toBeInTheDocument();
  });

  it('renders a SETTLED Exit request without crashing', async () => {
    mocks.investorPortalSelf.mockResolvedValue({
      ...snapshot(),
      exit_requests: [{
        id: ids.exit,
        status: 'SETTLED',
        terms_version: 'investor-exit-request-v1',
        terms_accepted_at: '2026-11-19T00:00:00Z',
        requested_at: '2026-11-19T00:00:00Z',
        closure: { closed_at: '2026-11-20T00:00:00Z', is_early_closure: true },
        history: [{
          version: 2,
          action: 'SETTLEMENT_CLOSED',
          previous_status: 'REQUESTED',
          new_status: 'SETTLED',
          reason: 'All balances settled',
          recorded_at: '2026-11-20T00:00:00Z',
        }],
      }],
      exit_settlement: {
        exit_request_id: ids.exit,
        status: 'SETTLED',
        principal_available: '0.00',
        residual_confirmed_loss: '0.00',
        closure: { closed_at: '2026-11-20T00:00:00Z', is_early_closure: true },
        overpayment_dispositions: [{
          id: ids.binding,
          disposition: 'KEEP_OPEN',
          original_amount: '500.00',
          repaid_total: '200.00',
          remaining_balance: '300.00',
          excess_amount: '0.00',
          excess_choice: null,
          refunded_total: '0.00',
          due_back_remaining: '0.00',
        }],
      },
    });
    renderView('Reconciliation & Settlement');
    expect(await screen.findByText(/SETTLED · requested/i)).toBeInTheDocument();
    expect(screen.getByText(/Early closure approved/i)).toBeInTheDocument();
    expect(screen.getByText(/All balances settled/i)).toBeInTheDocument();
    expect(screen.getByText(/Restatement overpayment \(keep open\)/i)).toBeInTheDocument();
  });

  it('shows Interim due breakdown and recovery activity types cleanly', async () => {
    const user = userEvent.setup();
    mocks.investorPortalSelf.mockResolvedValue({
      ...snapshot(),
      fund_position: { ...snapshot().fund_position, use_adjustment_total: '750.00' },
      interim: {
        status: 'CONFIGURED', monthly_amount: '1000.00', effective_date: '2026-01-01',
        payout_status: 'DUE', due_count: 1, due_total: '1000.00',
        due_items: [{ period_month: '2026-02-01', period_label: 'Feb 2026', configured_amount: '1000.00', paid_amount: '0.00', remaining_amount: '1000.00' }],
      },
    });
    mocks.investorPortalFundHistory.mockResolvedValue({
      count: 2, next: null, previous: null,
      results: [
        { id: ids.vehicle, effective_at: '2026-05-05T09:00:00Z', amount: '2500.00', activity_type: 'CAPITAL_RECOVERY', branch_name: 'Central', vehicle_registration: 'KL 11 P 5050' },
        { id: ids.exit, effective_at: '2026-05-06T09:00:00Z', amount: '-500.00', activity_type: 'CREDIT_ATTRIBUTION_OUT', branch_name: 'Central', vehicle_registration: null },
      ],
    });
    renderView('Dashboard');
    expect((await screen.findAllByText('₹20,000.00')).length).toBeGreaterThan(0);
    expect(screen.queryByText(/Submit Exit request/i)).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Recent activity/i }));
    const recentDialog = await screen.findByRole('dialog', { name: /Recent activity/i });
    expect(within(recentDialog).getByText(/Capital recovered from sale · KL 11 P 5050/i)).toBeInTheDocument();
    expect(within(recentDialog).getByText(/Fund credit transferred out/i)).toBeInTheDocument();

    renderView('Investor Fund');
    expect(await screen.findByText('Usage adjustments')).toBeInTheDocument();
    expect(screen.getByText('₹750.00')).toBeInTheDocument();

    renderView('Investor Profit & Interim');
    expect(await screen.findByText(/Payout: due · Due ₹1,000\.00/i)).toBeInTheDocument();
    expect(screen.getByText('Feb 2026')).toBeInTheDocument();
  });

  it('shows Reversed badge on reversed Interim payment history items', async () => {
    mocks.investorPortalInterimPaymentHistory.mockResolvedValue({
      count: 1, next: null, previous: null,
      results: [
        { id: ids.vehicle, period_month: '2026-04-01', effective_at: '2026-04-05T10:00:00Z', amount: '1500.00', is_reversed: true },
      ],
    });
    renderView('Investor Profit & Interim');
    expect(await screen.findByText('Reversed')).toBeInTheDocument();
  });

  it('hides Submit Exit request after settled Exit and calculates exact BigInt utilization percentage without NaN', async () => {
    mocks.investorPortalSelf.mockResolvedValue({
      ...snapshot(),
      fund_position: {
        credit_total: '50000.00', principal_return_total: '10000.00', committed_vehicle_total: '30000.00',
        use_adjustment_total: '2000.00', ledger_available_amount: '10000.00', withdrawal_eligible: true,
        status: 'ACTIVE',
      },
      exit_requests: [{
        id: ids.exit,
        status: 'SETTLED',
        terms_version: 'investor-exit-request-v1',
        terms_accepted_at: '2026-11-19T00:00:00Z',
        requested_at: '2026-11-19T00:00:00Z',
      }],
    });
    renderView('Dashboard');
    expect((await screen.findAllByText('60%')).length).toBeGreaterThan(0);
    expect(screen.queryByText(/NaN/)).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Submit Exit request' })).not.toBeInTheDocument();
  });

  it('renders both tablet/desktop segmented section nav and mobile floating nav when navigation handler is provided', async () => {
    const user = userEvent.setup();
    const onNavigateRoute = vi.fn();
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
    render(
      <QueryClientProvider client={queryClient}>
        <InvestorPortalView routeKey="Dashboard" onNavigateRoute={onNavigateRoute} />
      </QueryClientProvider>,
    );
    expect(await screen.findByRole('navigation', { name: 'Investor portal sections' })).toBeInTheDocument();
    const mobileNav = screen.getByRole('navigation', { name: 'Mobile floating navigation' });
    await user.click(mobileNav.querySelector('button:nth-child(3)')!);
    expect(onNavigateRoute).toHaveBeenCalledWith('Investor Fund');
  });

  it('displays Company Pool (Running Capital) Used strictly distinct from Investor Fund when > 0', async () => {
    mocks.investorPortalSelf.mockResolvedValue({
      ...snapshot(),
      summary: { company_running_capital_on_vehicles: '7500.00' },
      vehicles: [
        {
          vehicle_id: ids.vehicle,
          registration: 'KL 11 P 5050',
          model: 'Hatchback',
          branch_name: 'Central',
          sale_status: 'NOT_SOLD',
          confirmed_result_status: 'NOT_CONFIRMED',
          investor_fund_used: '30000.00',
          company_running_capital_used: '7500.00',
        },
      ],
    });
    renderView('Investor Fund');
    const summaryBanner = await screen.findByLabelText('Company Pool Running Capital Summary');
    expect(within(summaryBanner).getByText('Company Pool (Running Capital) Used')).toBeInTheDocument();
    expect(within(summaryBanner).getByText('₹7,500.00')).toBeInTheDocument();
    expect(screen.getByText(/Company Pool \(Running Capital\) Used: ₹7,500\.00/)).toBeInTheDocument();
  });

  it('displays Current Profit main card on Dashboard with Total, Investor, and Company profit', async () => {
    mocks.investorPortalSelf.mockResolvedValue({
      ...snapshot(),
      profit_summary: {
        total_profit: '15000.00',
        investor_profit: '5000.00',
        company_profit: '10000.00',
        confirmed_profit_vehicle_count: 2,
      },
    });
    renderView('Dashboard');
    const profitCard = await screen.findByRole('region', { name: 'Current Profit' });
    expect(within(profitCard).getByText('Total Profit')).toBeInTheDocument();
    expect(within(profitCard).getByText('₹15,000.00')).toBeInTheDocument();
    expect(within(profitCard).getByText('Investor Profit')).toBeInTheDocument();
    expect(within(profitCard).getByText('₹5,000.00')).toBeInTheDocument();
    expect(within(profitCard).getByText('Company Profit')).toBeInTheDocument();
    expect(within(profitCard).getByText('₹10,000.00')).toBeInTheDocument();
    expect(within(profitCard).getByText('2 Profit Deals')).toBeInTheDocument();
  });

  it('renders uniform fixed-frame vehicle cards across statuses and reveals extra details only on click', async () => {
    const user = userEvent.setup();
    mocks.investorPortalSelf.mockResolvedValue({
      ...snapshot(),
      vehicles: [
        {
          vehicle_id: ids.vehicle,
          registration: 'KL 11 P 5050',
          model: 'Hatchback',
          branch_name: 'Central',
          sale_status: 'NOT_SOLD',
          confirmed_result_status: 'NOT_CONFIRMED',
          acquisition_cost: '200000.00',
          expenses_total: '1000.00',
          company_running_capital_used: '7500.00',
        },
        {
          vehicle_id: ids.exit,
          registration: 'KL 11 S 9090',
          model: 'Sedan',
          branch_name: 'West',
          sale_status: 'FULLY_RECEIVED',
          confirmed_result_status: 'CURRENT',
          acquisition_cost: '300000.00',
          expenses_total: '12000.00',
          sale_price: '330000.00',
          gross_profit: '30000.00',
          net_profit: '18000.00',
          days_to_handover: 18,
        },
      ],
    });
    renderView('Stock / Investor');
    const firstTile = await screen.findByRole('group', { name: 'KL 11 P 5050 · Hatchback' });
    const secondTile = screen.getByRole('group', { name: 'KL 11 S 9090 · Sedan' });

    // First-frame cards show identical compact summary across Not Sold and Sold
    expect(within(firstTile).getByText('KL 11 P 5050')).toBeInTheDocument();
    expect(within(firstTile).getByText('Hatchback')).toBeInTheDocument();
    expect(within(firstTile).getByText('Not Sold')).toBeInTheDocument();
    expect(within(firstTile).getByText('Acquisition')).toBeInTheDocument();
    expect(within(firstTile).getByText('Expenses')).toBeInTheDocument();
    expect(within(firstTile).getByText('₹2,00,000.00')).toBeInTheDocument();
    expect(within(firstTile).queryByText(/Running Capital/i)).not.toBeInTheDocument();

    expect(within(secondTile).getByText('Sold')).toBeInTheDocument();
    expect(within(secondTile).getByText('Acquisition')).toBeInTheDocument();
    expect(within(secondTile).getByText('Expenses')).toBeInTheDocument();
    expect(within(secondTile).queryByText(/Profit/i)).not.toBeInTheDocument();
    expect(within(secondTile).queryByText(/Handover/i)).not.toBeInTheDocument();
    expect(within(secondTile).queryByText(/Collection/i)).not.toBeInTheDocument();

    // Clicking a card reveals the full detail modal inside a fixed container
    expect(screen.queryByText('Overview & Capital')).not.toBeInTheDocument();
    await user.click(within(secondTile).getByRole('button', { name: 'Inspect KL 11 S 9090' }));
    const dialog = await screen.findByRole('dialog', { name: /KL 11 S 9090/i });
    expect(within(dialog).getByText('Overview & Capital')).toBeInTheDocument();
    expect(within(dialog).getByText('18 days')).toBeInTheDocument();
  });

  it('opens a large photo popup only when the vehicle has a photo', async () => {
    const user = userEvent.setup();
    mocks.investorPortalSelf.mockResolvedValue({
      ...snapshot(),
      vehicles: [
        {
          vehicle_id: ids.vehicle,
          registration: 'KL 11 P 5050',
          model: 'Hatchback',
          branch_name: 'Central',
          sale_status: 'NOT_SOLD',
          confirmed_result_status: 'NOT_CONFIRMED',
          image_url: 'https://example.test/car.jpg',
        },
      ],
    });
    renderView('Stock / Investor');
    await user.click(await screen.findByRole('button', { name: 'View photo of KL 11 P 5050' }));
    const dialog = await screen.findByRole('dialog', { name: 'KL 11 P 5050 photo' });
    expect(within(dialog).getByRole('img')).toHaveAttribute('src', 'https://example.test/car.jpg');
    expect(screen.queryByText('Overview & Capital')).not.toBeInTheDocument();
    await user.click(within(dialog).getByRole('button', { name: 'Close photo' }));
    expect(screen.queryByRole('dialog', { name: 'KL 11 P 5050 photo' })).not.toBeInTheDocument();
  });

  it('toggles amount privacy masking on Dashboard and filters Vehicle gallery by status and registration', async () => {
    const user = userEvent.setup();
    mocks.investorPortalSelf.mockResolvedValue({
      ...snapshot(),
      profit_summary: {
        total_profit: '15000.00',
        investor_profit: '5000.00',
        company_profit: '10000.00',
        confirmed_profit_vehicle_count: 2,
      },
      vehicles: [
        {
          vehicle_id: ids.vehicle,
          registration: 'KL 11 P 5050',
          model: 'Hatchback',
          branch_name: 'Central',
          sale_status: 'NOT_SOLD',
          confirmed_result_status: 'NOT_CONFIRMED',
        },
        {
          vehicle_id: ids.exit,
          registration: 'KL 11 S 9090',
          model: 'Sedan',
          branch_name: 'West',
          sale_status: 'FULLY_RECEIVED',
          confirmed_result_status: 'CURRENT',
        },
      ],
    });
    const dashView = renderView('Dashboard');
    expect(await screen.findByText('₹15,000.00')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Hide amounts' }));
    expect(screen.queryByText('₹15,000.00')).not.toBeInTheDocument();
    expect(screen.getAllByText('••••••').length).toBeGreaterThan(0);

    await user.click(screen.getByRole('button', { name: 'Show amounts' }));
    expect(screen.getByText('₹15,000.00')).toBeInTheDocument();
    dashView.unmount();

    renderView('Stock / Investor');
    const filterGroup = await screen.findByRole('group', { name: 'Filter vehicles by sale status' });
    await user.click(within(filterGroup).getByRole('button', { name: /^Sold 1$/i }));
    expect(screen.getByRole('group', { name: 'KL 11 S 9090 · Sedan' })).toBeInTheDocument();
    expect(screen.queryByRole('group', { name: 'KL 11 P 5050 · Hatchback' })).not.toBeInTheDocument();

    await user.click(within(filterGroup).getByRole('button', { name: /^All 2$/i }));
    await user.type(screen.getByPlaceholderText('Search vehicle number…'), '5050');
    expect(screen.getByRole('group', { name: 'KL 11 P 5050 · Hatchback' })).toBeInTheDocument();
    expect(screen.queryByRole('group', { name: 'KL 11 S 9090 · Sedan' })).not.toBeInTheDocument();
  });

  it('shows exact category_label and vehicle registration in Recent Activity, Fund History, and non-paginated Vehicle Popup Modal', async () => {
    const user = userEvent.setup();
    mocks.investorPortalSelf.mockResolvedValue({
      ...snapshot(),
      vehicles: [
        {
          vehicle_id: ids.vehicle,
          registration: 'KL10B0649',
          model: 'Swift',
          branch_name: 'Central',
          sale_status: 'NOT_SOLD',
          confirmed_result_status: 'NOT_CONFIRMED',
          investor_fund_used: '25000.00',
          fund_entry_count: 2,
          net_committed_amount: '25000.00',
          fund_entries: [
            {
              id: ids.binding,
              effective_at: '2026-05-05T09:00:00Z',
              amount: '-5000.00',
              activity_type: 'VEHICLE_COMMITMENT',
              source_kind: 'EXPENSE',
              category_label: 'Tire purchase',
              branch_name: 'Central',
            },
            {
              id: ids.user,
              effective_at: '2026-05-03T09:00:00Z',
              amount: '-20000.00',
              activity_type: 'VEHICLE_COMMITMENT',
              source_kind: 'PURCHASE',
              category_label: 'Vehicle Purchase',
              branch_name: 'Central',
            },
          ],
        },
      ],
    });
    // Simulate page 1 of fundHistory NOT containing KL10B0649 entries (e.g. they are on page 2)
    // while another entry has COMMITMENT_ADJUSTMENT with category_label.
    mocks.investorPortalFundHistory.mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      results: [
        {
          id: ids.exit,
          effective_at: '2026-05-06T09:00:00Z',
          amount: '1500.00',
          activity_type: 'COMMITMENT_ADJUSTMENT',
          branch_name: 'Central',
          vehicle_registration: 'KL02K8779',
          source_kind: 'EXPENSE',
          category_label: 'Painting',
        },
      ],
    });

    renderView('Dashboard');
    expect((await screen.findAllByText(/Vehicle commitment corrected · Painting · KL02K8779/)).length).toBeGreaterThan(0);

    // Open Recent Activity Modal
    await user.click(screen.getByRole('button', { name: /Recent Activity/i }));
    const recentDialog = await screen.findByRole('dialog', { name: /Recent Activity/i });
    expect(within(recentDialog).getByText('Vehicle commitment corrected · Painting · KL02K8779')).toBeInTheDocument();
    await user.click(within(recentDialog).getByRole('button', { name: 'Close' }));

    // Switch to Investor Fund view: vehicle card must use non-paginated fund_entry_count and net_committed_amount
    cleanup();
    renderView('Investor Fund');
    expect(await screen.findByText('2 txns')).toBeInTheDocument();
    expect(screen.getByText('₹25,000.00')).toBeInTheDocument();

    // Click vehicle card to open popup modal and verify both categorized entries appear
    await user.click(screen.getByRole('button', { name: /KL10B0649/i }));
    const vehicleDialog = await screen.findByRole('dialog', { name: 'KL10B0649 Expenses' });
    expect(within(vehicleDialog).getByText('Tire purchase · KL10B0649')).toBeInTheDocument();
    expect(within(vehicleDialog).getByText('Vehicle Purchase · KL10B0649')).toBeInTheDocument();
  });

  it('renders negative ledger_available_amount cleanly in rose styling without breaking ring math', async () => {
    const base = snapshot();
    mocks.investorPortalSelf.mockResolvedValue({
      ...base,
      fund_position: {
        ...base.fund_position,
        credit_total: '500000.00',
        committed_vehicle_total: '538300.00',
        ledger_available_amount: '-38300.00',
        company_capital_overdraft: '38300.00',
      },
    });
    renderView('Dashboard');
    const negValues = await screen.findAllByText('-₹38,300.00');
    expect(negValues.length).toBeGreaterThan(0);
    expect(screen.getByText(/Company Capital Overdraft:/)).toBeInTheDocument();
    expect(screen.queryByText(/NaN/)).not.toBeInTheDocument();

    cleanup();
    renderView('Investor Fund');
    const fundNeg = await screen.findByText('-₹38,300.00');
    expect(fundNeg.className).toContain('text-rose-');
    const overdraftBanner = screen.getByLabelText('Company Capital Overdraft Notice');
    expect(within(overdraftBanner).getByText('₹38,300.00')).toBeInTheDocument();
  });

  it('toggles Gross vs Net Profit, displays 1Y tracker, Returns Performance windows, Company Profit deals, and Granular Expense Breakdown', async () => {
    const user = userEvent.setup();
    const base = snapshot();
    mocks.investorPortalSelf.mockResolvedValue({
      ...base,
      expense_breakdown: [
        { category: 'Advance paid for acquisition', source_kind: 'PURCHASE', amount: '20000.00', entry_count: 1 },
        { category: 'Ownership transfer charges', source_kind: 'EXPENSE', amount: '1500.00', entry_count: 1 },
      ],
      profit_summary: {
        total_profit: '12000.00',
        investor_profit: '4800.00',
        company_profit: '7200.00',
        confirmed_profit_vehicle_count: 1,
        gross: { total_profit: '15000.00', investor_profit: '6000.00', company_profit: '9000.00' },
        net: { total_profit: '12000.00', investor_profit: '4800.00', company_profit: '7200.00' },
        company_profit_deals: [
          {
            vehicle_id: ids.vehicle,
            registration: 'KL 11 P 5050',
            model: 'Hatchback',
            sold_at: '2026-11-10',
            gross_profit: '15000.00',
            net_profit: '12000.00',
            investor_share_amount: '4800.00',
            company_share_amount: '7200.00',
          },
        ],
        provisional_advanced_count: 1,
        provisional_collected_total: '35000.00',
        provisional_pending_total: '5000.00',
      },
      monthly_performance_12m: [
        { key: '2026-11', label: 'NOV', year: 2026, sold_count: 1, advanced_count: 0, net_profit: '4800.00', company_profit: '7200.00', total_net_profit: '12000.00' },
      ],
      returns_performance: [
        { period: '3M', months: 3, committed_capital: '30000.00', absolute_net_profit: '4800.00', actual_return_pct: '16.00', interim_paid_total: '1000.00', vehicle_count: 1, sold_count: 1 },
        { period: '1Y', months: 12, committed_capital: '60000.00', absolute_net_profit: '12000.00', actual_return_pct: '20.00', interim_paid_total: '3000.00', vehicle_count: 2, sold_count: 2 },
      ],
    });

    renderView('Dashboard');
    const profitCard = await screen.findByRole('region', { name: 'Current Profit' });
    expect(within(profitCard).getByText('₹12,000.00')).toBeInTheDocument();
    expect(within(profitCard).getByText('₹4,800.00')).toBeInTheDocument();
    expect(within(profitCard).getByText('₹7,200.00')).toBeInTheDocument();
    expect(within(profitCard).getByText(/Received: ₹35,000\.00/)).toBeInTheDocument();
    expect(within(profitCard).getByText(/Pending: ₹5,000\.00/)).toBeInTheDocument();

    await user.click(within(profitCard).getByRole('button', { name: 'Gross Profit' }));
    expect(within(profitCard).getByText('₹15,000.00')).toBeInTheDocument();
    expect(within(profitCard).getByText('₹6,000.00')).toBeInTheDocument();
    expect(within(profitCard).getByText('₹9,000.00')).toBeInTheDocument();

    expect(screen.getByText('1-Year Vehicles Sold & Net Profit')).toBeInTheDocument();
    expect(screen.getAllByText('₹12.0k').length).toBeGreaterThan(0);

    cleanup();
    renderView('Investor Fund');
    expect(await screen.findByText('Advance paid for acquisition')).toBeInTheDocument();
    expect(screen.getByText('Ownership transfer charges')).toBeInTheDocument();

    cleanup();
    renderView('Investor Profit & Interim');
    const returnsCard = await screen.findByRole('region', { name: 'Returns Performance Analytics' });
    expect(within(returnsCard).getByText('20.00%')).toBeInTheDocument();
    await user.click(within(returnsCard).getByRole('button', { name: '3M' }));
    expect(within(returnsCard).getByText('16.00%')).toBeInTheDocument();

    const compSection = screen.getByRole('region', { name: 'Company Share From Your Investments' });
    expect(within(compSection).getByText(/KL 11 P 5050/)).toBeInTheDocument();
    expect(within(compSection).getAllByText('₹7,200.00').length).toBeGreaterThanOrEqual(2);
  });

  it('shows compact vehicle thumbnail only when image_url is set on Stock / Investor tiles', async () => {
    mocks.investorPortalSelf.mockResolvedValue({
      ...snapshot(),
      vehicles: [
        {
          vehicle_id: ids.vehicle,
          registration: 'KL 11 P 5050',
          model: 'Hatchback',
          branch_name: 'Central',
          sale_status: 'NOT_SOLD',
          confirmed_result_status: 'NOT_CONFIRMED',
          image_url: null,
        },
        {
          vehicle_id: ids.exit,
          registration: 'KL 11 S 9090',
          model: 'Sedan',
          branch_name: 'West',
          sale_status: 'FULLY_RECEIVED',
          confirmed_result_status: 'CURRENT',
          image_url: 'https://cdn.example.com/sedan.jpg',
        },
      ],
    });
    renderView('Stock / Investor');
    const noPhotoTile = await screen.findByRole('button', { name: 'KL 11 P 5050 · Hatchback' });
    const withPhotoTile = screen.getByRole('button', { name: 'KL 11 S 9090 · Sedan' });
    expect(within(noPhotoTile).queryByRole('img')).not.toBeInTheDocument();
    const img = within(withPhotoTile).getByRole('img', { name: 'KL 11 S 9090 · Sedan' });
    expect(img).toHaveAttribute('src', 'https://cdn.example.com/sedan.jpg');
  });
});

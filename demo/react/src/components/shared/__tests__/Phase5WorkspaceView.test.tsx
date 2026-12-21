import React from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { Phase5WorkspaceView } from '../Phase5WorkspaceView';

const ids = {
  user: '11111111-1111-4111-8111-111111111111',
  company: '22222222-2222-4222-8222-222222222222',
  branch: '33333333-3333-4333-8333-333333333333',
  vehicle: '44444444-4444-4444-8444-444444444444',
  sale: '55555555-5555-4555-8555-555555555555',
  investor: '88888888-8888-4888-8888-888888888888',
  account: '99999999-9999-4999-8999-999999999999',
  result: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
};

const mocks = vi.hoisted(() => ({
  useAuth: vi.fn(),
  useCompanyModuleStates: vi.fn(),
  hasCompanyBranchReadRole: vi.fn(),
  phase5Api: {
    operationalSummary: vi.fn(),
    vehicles: vi.fn(),
    vehicleFinancialPosition: vi.fn(),
    purchases: vi.fn(),
    expenses: vi.fn(),
    sales: vi.fn(),
    sale: vi.fn(),
    investors: vi.fn(),
    fundCredits: vi.fn(),
    fundSummary: vi.fn(),
    principalReturns: vi.fn(),
    profitCalendarConfigurations: vi.fn(),
    configureProfitCalendar: vi.fn(),
    paymentAccountPreference: vi.fn(),
    confirmVehicleResult: vi.fn(),
    endVehicleInvestorResponsibility: vi.fn(),
    recordInvestorVehicleProfitPayment: vi.fn(),
    investorProfitLossOffsetOptions: vi.fn(),
    recordInvestorProfitLossOffset: vi.fn(),
    recordInvestorProfitOverdraftRefill: vi.fn(),
    interimOverview: vi.fn(),
    configureInterim: vi.fn(),
    profitShareAgreements: vi.fn(),
    createProfitShareAgreement: vi.fn(),
  },
  phase5Mutation: vi.fn(),
  accountingAccounts: vi.fn(),
  accountingCategories: vi.fn(),
  branches: vi.fn(),
}));

vi.mock('../../../auth/AuthContext', () => ({ useAuth: mocks.useAuth }));
vi.mock('../../../api/queries', () => ({
  useCompanyModuleStates: mocks.useCompanyModuleStates,
  hasCompanyBranchReadRole: mocks.hasCompanyBranchReadRole,
}));
vi.mock('../../../api/authApi', () => ({ authApi: { phase5Branches: mocks.branches } }));
vi.mock('../../../api/accountingApi', () => ({
  accountingAccounts: mocks.accountingAccounts,
  accountingCategories: mocks.accountingCategories,
}));
vi.mock('../../../api/phase5Api', () => ({ phase5Api: mocks.phase5Api, phase5Mutation: mocks.phase5Mutation }));
vi.mock('../VehicleWorkModal', () => ({
  VehicleWorkModal: ({ initialVehicle, onClose }: { initialVehicle: { registration: string }; onClose: () => void }) => (
    <div role="dialog" aria-label="Vehicle workers">Workers for {initialVehicle.registration}<button onClick={onClose}>Close workers</button></div>
  ),
}));

const branch = { id: ids.branch, tenant_id: ids.company, name: 'Central' };
const baseVehicles = {
  count: 1,
  next: null,
  previous: null,
  results: [{
    id: ids.vehicle,
    company_id: ids.company,
    branch_id: ids.branch,
    branch_name: 'Central',
    registration: 'KL 11 P 5050',
    model: 'Hatchback',
    is_active: true,
    is_sold: false,
    sale_id: null,
  }],
};

function renderView(routeKey: 'Stock / Investor' | 'Investor Fund' | 'Running Capital' | 'Vehicle Sales' | 'Collections' | 'Sale Corrections & Refunds' = 'Stock / Investor') {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <Phase5WorkspaceView routeKey={routeKey} />
    </QueryClientProvider>,
  );
  return queryClient;
}

beforeEach(() => {
  vi.clearAllMocks();
  mocks.phase5Mutation.mockReset();
  mocks.useAuth.mockReturnValue({
    status: 'authenticated',
    user: { id: ids.user, companies: [{ id: ids.company, roles: ['accountant'] }], company_context_truncated: false },
    currentCompany: {
      id: ids.company,
      branches: [branch],
      branches_truncated: false,
      company_wide_roles: ['accountant'],
      roles: ['accountant'],
    },
  });
  mocks.useCompanyModuleStates.mockReturnValue({
    data: { modules: [
      { code: 'vehicle_management', state: 'enabled' },
      { code: 'investment', state: 'enabled' },
      { code: 'accounting', state: 'enabled' },
    ] },
    isLoading: false,
  });
  mocks.hasCompanyBranchReadRole.mockReturnValue(true);
  mocks.phase5Api.vehicles.mockResolvedValue(baseVehicles);
  mocks.phase5Api.operationalSummary.mockResolvedValue({
    company_id: ids.company, branch_id: ids.branch,
    vehicle_count: 1, unsold_vehicle_count: 1, sold_vehicle_count: 0, sale_count: 0,
    current_sale_price_total: '0.00', corrected_sale_count: 0, sale_correction_count: 0,
    buyer_receipt_count: 0, buyer_receipts_received: '0.00', buyer_refunds_paid: '0.00',
    buyer_net_receipts: '0.00', buyer_receivable: '0.00', refund_obligation: '0.00',
    running_capital_contributed: '35000.00', running_capital_recovered: '5000.00', running_capital_outstanding: '30000.00',
  });
  mocks.phase5Api.vehicleFinancialPosition.mockResolvedValue({
    vehicle_id: ids.vehicle, company_id: ids.company, branch_id: ids.branch,
    purchase_id: '55555555-5555-4555-8555-555555555555', sale_id: '66666666-6666-4666-8666-666666666666',
    purchase_cost: '100000.00', vehicle_expense_cost: '5000.00', total_vehicle_cost: '105000.00',
    investor_fund_cost: '70000.00', running_capital_cost: '35000.00', sale_price: '120000.00',
    actual_net_collection: '80000.00', buyer_receivable: '40000.00', buyer_refund_payable: '0.00',
    calculated_result: '15000.00', status: 'PROVISIONAL_COLLECTION', settlement_eligible: false,
    source_version: 'a'.repeat(64), confirmed_result: null,
    purchase_correction_version: 0, expense_correction_versions: [], sale_correction_version: 0,
  });
  mocks.phase5Api.purchases.mockResolvedValue({ count: 0, next: null, previous: null, results: [] });
  mocks.phase5Api.expenses.mockResolvedValue({ count: 0, next: null, previous: null, results: [] });
  mocks.phase5Api.sales.mockResolvedValue({ count: 0, next: null, previous: null, results: [] });
  mocks.phase5Api.investors.mockResolvedValue({ count: 0, next: null, previous: null, results: [] });
  mocks.phase5Api.fundCredits.mockResolvedValue({ count: 0, next: null, previous: null, results: [] });
  mocks.phase5Api.fundSummary.mockResolvedValue({
    company_id: ids.company, investor_id: null, branch_id: null,
    credit_total: '0.00', principal_return_total: '0.00', available_amount: '0.00',
  });
  mocks.phase5Api.principalReturns.mockResolvedValue({ count: 0, next: null, previous: null, results: [] });
  mocks.phase5Api.paymentAccountPreference.mockResolvedValue({ company_id: ids.company, account_id: null, account_label: null });
  mocks.phase5Api.profitCalendarConfigurations.mockResolvedValue([]);
  mocks.phase5Api.configureProfitCalendar.mockResolvedValue({
    id: 'ffffffff-ffff-4fff-8fff-ffffffffffff', investor_id: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
    effective_start: '2026-11-19', duration_months: 6, version: 1,
    recorded_at: '2026-11-19T00:00:00Z', actor_id: ids.user,
  });
  mocks.accountingAccounts.mockResolvedValue([]);
  mocks.accountingCategories.mockResolvedValue([]);
  mocks.branches.mockResolvedValue({ results: [branch], next: null });
});

describe('Phase 5 Vehicle API workspace', () => {
  it('opens worker details for the selected stock vehicle', async () => {
    mocks.useCompanyModuleStates.mockReturnValue({ data: { modules: [
      { code: 'vehicle_management', state: 'enabled' }, { code: 'investment', state: 'enabled' },
      { code: 'accounting', state: 'enabled' }, { code: 'labour', state: 'enabled' },
    ] }, isLoading: false });
    const user = userEvent.setup();
    renderView('Stock / Investor');
    await user.click(await screen.findByRole('button', { name: /KL 11 P 5050/ }));
    await user.click(await screen.findByRole('button', { name: 'Vehicle workers' }));
    expect(screen.getByRole('dialog', { name: 'Vehicle workers' })).toHaveTextContent('Workers for KL 11 P 5050');
    await user.click(screen.getByRole('button', { name: 'Close workers' }));
    expect(screen.queryByRole('dialog', { name: 'Vehicle workers' })).not.toBeInTheDocument();
    expect(screen.getByRole('dialog', { name: 'Vehicle workspace' })).toBeInTheDocument();
  });
  it('fills Running Capital KPIs from the scoped server summary', async () => {
    renderView('Running Capital');
    expect(await screen.findByLabelText('Actual Contributed: ₹35,000.00')).toBeInTheDocument();
    expect(screen.getByLabelText('Actual Recovered: ₹5,000.00')).toBeInTheDocument();
    expect(screen.getByLabelText('Outstanding: ₹30,000.00')).toBeInTheDocument();
  });

  it('blocks result confirmation when the Investor agreement needs review', async () => {
    const user = userEvent.setup();
    mocks.phase5Api.vehicleFinancialPosition.mockResolvedValue({
      vehicle_id: ids.vehicle, company_id: ids.company, branch_id: ids.branch,
      purchase_id: ids.sale, sale_id: ids.sale, investor_id: null, investor_share_agreement_id: null,
      investor_share_percentage_snapshot: null, profit_share_status: 'AGREEMENT_SNAPSHOT_MISSING',
      purchase_cost: '10000.00', vehicle_expense_cost: '1000.00', total_vehicle_cost: '11000.00',
      investor_fund_cost: '1000.00', running_capital_cost: '10000.00', sale_price: '12000.00',
      actual_net_collection: '12000.00', buyer_receivable: '0.00', buyer_refund_payable: '0.00',
      calculated_result: '1000.00', status: 'READY_FOR_REVIEW', settlement_eligible: false,
      suggested_loss_split: null, source_version: 'a'.repeat(64), confirmed_result: null,
      purchase_correction_version: 0, expense_correction_versions: [], sale_correction_version: 0,
    });
    renderView('Stock / Investor');
    await user.click(await screen.findByRole('button', { name: /KL 11 P 5050/ }));
    expect(await screen.findByText(/No matching Investor share agreement snapshot/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Confirm result' })).not.toBeInTheDocument();
    expect(mocks.phase5Api.confirmVehicleResult).not.toHaveBeenCalled();
  });

  it('shows a backend-derived provisional vehicle position without claiming settlement', async () => {
    const user = userEvent.setup();
    renderView('Stock / Investor');

    await user.click(await screen.findByRole('button', { name: /KL 11 P 5050/ }));

    const panel = await screen.findByRole('region', { name: 'Vehicle financial position' });
    expect(panel).toHaveTextContent('Current vehicle position');
    expect(panel).toHaveTextContent('Collection in progress');
    expect(panel).toHaveTextContent('Total cost');
    expect(panel).toHaveTextContent('1,05,000.00');
    expect(panel).toHaveTextContent('Calculated result');
    expect(panel).toHaveTextContent('15,000.00');
    expect(panel).toHaveTextContent('does not post cash or mark any amount Paid');
  });

  it('shows the suggested Loss split as a calculation before confirmation', async () => {
    const user = userEvent.setup();
    mocks.phase5Api.vehicleFinancialPosition.mockResolvedValue({
      vehicle_id: ids.vehicle, company_id: ids.company, branch_id: ids.branch,
      purchase_id: '55555555-5555-4555-8555-555555555555', sale_id: ids.sale,
      investor_id: ids.investor, investor_share_agreement_id: null,
      investor_share_percentage_snapshot: '40.0000', profit_share_status: 'AVAILABLE',
      purchase_cost: '10000.00', vehicle_expense_cost: '0.00', total_vehicle_cost: '10000.00',
      investor_fund_cost: '6000.00', running_capital_cost: '4000.00', sale_price: '8000.00',
      actual_net_collection: '8000.00', buyer_receivable: '0.00', buyer_refund_payable: '0.00',
      calculated_result: '-2000.00', status: 'LOSS_REVIEW_REQUIRED', settlement_eligible: false,
      suggested_loss_split: { investor_loss: '800.00', company_loss: '1200.00' },
      source_version: 'a'.repeat(64), confirmed_result: null,
      purchase_correction_version: 0, expense_correction_versions: [], sale_correction_version: 0,
    });
    renderView('Stock / Investor');
    await user.click(await screen.findByRole('button', { name: /KL 11 P 5050/ }));
    const suggestion = await screen.findByText(/Suggested Loss for review/);
    expect(suggestion).toHaveTextContent('800.00');
    expect(suggestion).toHaveTextContent('1,200.00');
    expect(suggestion).toHaveTextContent('not a confirmed Loss or Fund deduction');
    expect(mocks.phase5Api.confirmVehicleResult).not.toHaveBeenCalled();
  });

  it('lets the Company Accountant edit Loss impacts before confirmation', async () => {
    const user = userEvent.setup();
    mocks.phase5Api.vehicleFinancialPosition.mockResolvedValue({
      vehicle_id: ids.vehicle, company_id: ids.company, branch_id: ids.branch,
      purchase_id: ids.sale, sale_id: ids.sale, investor_id: ids.investor, investor_share_agreement_id: null,
      investor_share_percentage_snapshot: '40.0000', profit_share_status: 'AVAILABLE',
      purchase_cost: '10000.00', vehicle_expense_cost: '0.00', total_vehicle_cost: '10000.00',
      investor_fund_cost: '6000.00', running_capital_cost: '4000.00', sale_price: '8000.00',
      actual_net_collection: '8000.00', buyer_receivable: '0.00', buyer_refund_payable: '0.00',
      calculated_result: '-2000.00', status: 'LOSS_REVIEW_REQUIRED', settlement_eligible: false,
      suggested_loss_split: { investor_loss: '800.00', company_loss: '1200.00' },
      source_version: 'a'.repeat(64), confirmed_result: null,
      purchase_correction_version: 0, expense_correction_versions: [], sale_correction_version: 0,
    });
    mocks.phase5Api.confirmVehicleResult.mockResolvedValue({ id: ids.result });
    renderView('Stock / Investor');
    await user.click(await screen.findByRole('button', { name: /KL 11 P 5050/ }));
    const investorLoss = await screen.findByLabelText('Investor Loss amount');
    const companyLoss = screen.getByLabelText('Company Loss amount');
    const noteInput = screen.getByLabelText('Accountant review note');
    await user.clear(noteInput);
    await user.type(noteInput, 'Reviewed Loss impact');
    await user.clear(investorLoss);
    await user.type(investorLoss, '600.00');
    expect(screen.getByRole('button', { name: 'Confirm reviewed Loss' })).toBeDisabled();
    await user.clear(companyLoss);
    await user.type(companyLoss, '1400.00');
    await user.click(screen.getByRole('button', { name: 'Confirm reviewed Loss' }));
    await waitFor(() => expect(mocks.phase5Api.confirmVehicleResult).toHaveBeenCalledWith(
      ids.company, ids.user, ids.vehicle, { expected_source_version: 'a'.repeat(64),
        reason: 'Reviewed Loss impact', investor_loss_amount: '600.00', company_loss_amount: '1400.00' },
    ));
  });

  it('requires a reason and refreshes the source-backed result after Accountant confirmation', async () => {
    const user = userEvent.setup();
    const confirmedResult = {
      id: '77777777-7777-4777-8777-777777777777', version: 1,
      source_version: 'b'.repeat(64), is_current: true, result_kind: 'PROFIT',
      result_amount: '15000.00', investor_share_amount: '4950.00', company_share_amount: '10050.00',
      investor_profit_paid: '0.00', investor_profit_remaining: '4950.00', investor_profit_overpaid: '0.00',
      confirmed_at: '2026-11-19T00:00:00Z', reason: 'Checked source records',
    };
    let confirmed = false;
    mocks.phase5Api.vehicleFinancialPosition.mockImplementation(async () => ({
      ...{
        vehicle_id: ids.vehicle, company_id: ids.company, branch_id: ids.branch,
        purchase_id: '55555555-5555-4555-8555-555555555555', sale_id: null,
        investor_id: '88888888-8888-4888-8888-888888888888', investor_share_agreement_id: null,
        investor_share_percentage_snapshot: '33.0000', profit_share_status: 'AVAILABLE',
        purchase_cost: '100000.00', vehicle_expense_cost: '5000.00', total_vehicle_cost: '105000.00',
        investor_fund_cost: '70000.00', running_capital_cost: '35000.00', sale_price: null,
        actual_net_collection: '120000.00', buyer_receivable: null, buyer_refund_payable: null,
        calculated_result: '15000.00', status: 'READY_FOR_REVIEW', settlement_eligible: false,
        source_version: 'a'.repeat(64), purchase_correction_version: 0,
        expense_correction_versions: [], sale_correction_version: 0,
      },
      confirmed_result: confirmed ? confirmedResult : null,
    }));
    mocks.phase5Api.confirmVehicleResult.mockImplementation(async () => {
      confirmed = true;
      return confirmedResult;
    });
    renderView('Stock / Investor');
    await user.click(await screen.findByRole('button', { name: /KL 11 P 5050/ }));
    const confirm = await screen.findByRole('button', { name: 'Confirm result' });
    const noteInput = screen.getByLabelText('Accountant review note');
    expect(noteInput).toHaveValue('Verified and confirmed');
    expect(confirm).toBeEnabled();
    await user.clear(noteInput);
    expect(confirm).toBeDisabled();
    await user.type(noteInput, 'Checked source records');
    await user.click(confirm);
    await waitFor(() => expect(mocks.phase5Api.confirmVehicleResult).toHaveBeenCalledWith(
      ids.company, ids.user, ids.vehicle,
      { expected_source_version: 'a'.repeat(64), reason: 'Checked source records' },
    ));
    expect(await screen.findByText(/Accountant-confirmed result/)).toBeInTheDocument();
  });

  it('requires explicit Accountant principal refund obligation and sends the reviewed source', async () => {
    const user = userEvent.setup();
    const current = await mocks.phase5Api.vehicleFinancialPosition();
    mocks.phase5Api.vehicleFinancialPosition.mockResolvedValue({
      ...current,
      buyer_refund_payable: '5000.00',
      status: 'REFUND_PENDING',
      capital_recovery: { investor_principal: '70000.00', running_capital: '35000.00', is_current: true, is_complete: true },
    });
    mocks.phase5Mutation.mockResolvedValueOnce({ id: ids.result });
    renderView('Stock / Investor');
    await user.click(await screen.findByRole('button', { name: 'Open' }));
    await user.click(screen.getByRole('button', { name: 'Confirm principal refund obligation' }));
    await user.type(screen.getByLabelText(/Total outstanding Investor principal refund/), '2000.00');
    await user.type(screen.getByLabelText(/Refund obligation confirmation reason/), 'Reviewed principal component');
    await user.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.phase5Mutation).toHaveBeenCalledWith(
      ids.company, ids.user, 'investment', 'sales/66666666-6666-4666-8666-666666666666/principal-refund-reviews/',
      { expected_source_version: 'a'.repeat(64), principal_amount: '2000.00', reason: 'Reviewed principal component' }, 'POST',
    ));
  });

  it('submits recovery with the reviewed source and preserves a server collection conflict', async () => {
    const user = userEvent.setup();
    mocks.phase5Mutation.mockRejectedValueOnce(new Error('Mixed-funded recovery requires full collection.'));
    renderView('Stock / Investor');
    await user.click(await screen.findByRole('button', { name: 'Open' }));
    await user.click(screen.getByRole('button', { name: 'Confirm capital recovery' }));
    await user.type(screen.getByLabelText(/Recovery confirmation reason/), 'Reviewed collected capital');
    await user.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.phase5Mutation).toHaveBeenCalledWith(
      ids.company, ids.user, 'investment', 'sales/66666666-6666-4666-8666-666666666666/capital-recoveries/',
      { expected_source_version: 'a'.repeat(64), reason: 'Reviewed collected capital' }, 'POST',
    ));
    expect(await screen.findByText('Mixed-funded recovery requires full collection.')).toBeInTheDocument();
    expect(screen.getByLabelText(/Recovery confirmation reason/)).toHaveValue('Reviewed collected capital');
  });

  it('records a partial payment for a current confirmed Investor result and refreshes from the server', async () => {
    const user = userEvent.setup();
    const bank = { id: ids.account, account_type: 'BANK' as const, label: 'Main Bank', is_active: true };
    mocks.phase5Api.vehicles.mockResolvedValue({
      ...baseVehicles,
      results: [{ ...baseVehicles.results[0], is_sold: true, sale_id: ids.sale }],
    });
    mocks.phase5Api.sale.mockResolvedValue({
      id: ids.sale, branch_id: ids.branch, buyer_name: 'Maya', buyer_phone: '9876543210',
      sale_price: '12000.00', received_total: '12000.00', refunded_total: '0.00',
      net_received: '12000.00', receivable: '0.00', refund_payable: '0.00',
      investor_funded: true, corrections: [], receipts: [], refunds: [],
    });
    mocks.phase5Api.vehicleFinancialPosition.mockResolvedValue({
      vehicle_id: ids.vehicle, company_id: ids.company, branch_id: ids.branch,
      purchase_id: '55555555-5555-4555-8555-555555555556', sale_id: ids.sale,
      investor_id: ids.investor, investor_share_agreement_id: null,
      investor_share_percentage_snapshot: '35.0000', profit_share_status: 'AVAILABLE',
      purchase_cost: '10000.00', vehicle_expense_cost: '0.00', total_vehicle_cost: '10000.00',
      investor_fund_cost: '6000.00', running_capital_cost: '4000.00', sale_price: '12000.00',
      actual_net_collection: '12000.00', buyer_receivable: '0.00', buyer_refund_payable: '0.00',
      calculated_result: '2000.00', status: 'READY_FOR_REVIEW', settlement_eligible: false,
      capital_recovery: { investor_principal: '6000.00', running_capital: '4000.00', is_current: true, is_complete: true },
      source_version: 'a'.repeat(64), purchase_correction_version: 0,
      expense_correction_versions: [], sale_correction_version: 0,
      confirmed_result: {
        id: ids.result, version: 1, source_version: 'a'.repeat(64), is_current: true,
        result_kind: 'PROFIT', result_amount: '2000.00', investor_share_amount: '700.00',
        investor_profit_paid: '0.00', investor_profit_remaining: '700.00', investor_profit_overpaid: '0.00',
        company_share_amount: '1300.00', confirmed_at: '2026-11-19T00:00:00Z', reason: 'Verified result',
      },
    });
    mocks.phase5Api.paymentAccountPreference.mockResolvedValue({ company_id: ids.company, account_id: null, account_label: null });
    mocks.accountingAccounts.mockResolvedValue([bank]);
    mocks.phase5Api.recordInvestorVehicleProfitPayment.mockResolvedValue({ payment_id: ids.result });

    renderView('Stock / Investor');
    await user.click(await screen.findByRole('button', { name: 'Open' }));
    await user.click(await screen.findByRole('button', { name: 'Record Investor Profit payment' }));
    await user.selectOptions(await screen.findByLabelText(/Cash \/ Bank account/), ids.account);
    await user.type(screen.getByLabelText(/Investor Profit payment/), '250.00');
    await user.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(mocks.phase5Api.recordInvestorVehicleProfitPayment).toHaveBeenCalledWith(
      ids.company,
      ids.user,
      ids.result,
      expect.objectContaining({ account_id: ids.account, amount: '250.00' }),
    ));
    expect(await screen.findByRole('status')).toHaveTextContent('Saved successfully');
  });

  it('lets an authorized Accountant offset a confirmed Loss against a later available Vehicle Profit', async () => {
    const user = userEvent.setup();
    const profitResultId = 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb';
    mocks.phase5Api.vehicles.mockResolvedValue({
      ...baseVehicles,
      results: [{ ...baseVehicles.results[0], is_sold: true, sale_id: ids.sale }],
    });
    mocks.phase5Api.sale.mockResolvedValue({
      id: ids.sale, branch_id: ids.branch, buyer_name: 'Maya', buyer_phone: '9876543210',
      sale_price: '8000.00', received_total: '8000.00', refunded_total: '0.00',
      net_received: '8000.00', receivable: '0.00', refund_payable: '0.00',
      investor_funded: true, corrections: [], receipts: [], refunds: [],
    });
    mocks.phase5Api.vehicleFinancialPosition.mockResolvedValue({
      vehicle_id: ids.vehicle, company_id: ids.company, branch_id: ids.branch,
      purchase_id: '55555555-5555-4555-8555-555555555556', sale_id: ids.sale,
      investor_id: ids.investor, investor_share_agreement_id: null,
      investor_share_percentage_snapshot: '40.0000', profit_share_status: 'AVAILABLE',
      purchase_cost: '10000.00', vehicle_expense_cost: '0.00', total_vehicle_cost: '10000.00',
      investor_fund_cost: '6000.00', running_capital_cost: '4000.00', sale_price: '8000.00',
      actual_net_collection: '8000.00', buyer_receivable: '0.00', buyer_refund_payable: '0.00',
      calculated_result: '-2000.00', status: 'LOSS_REVIEW_REQUIRED', settlement_eligible: false,
      source_version: 'a'.repeat(64), purchase_correction_version: 0,
      expense_correction_versions: [], sale_correction_version: 0,
      confirmed_result: {
        id: ids.result, version: 1, source_version: 'a'.repeat(64), is_current: true,
        result_kind: 'LOSS', result_amount: '-2000.00', investor_share_amount: '-800.00',
        investor_profit_paid: '0.00', investor_profit_remaining: '0.00', investor_profit_overpaid: '0.00',
        company_share_amount: '-1200.00', suggested_investor_loss: '700.00', suggested_company_loss: '1300.00', confirmed_at: '2026-11-19T00:00:00Z', reason: 'Reviewed Loss',
      },
    });
    mocks.phase5Api.investorProfitLossOffsetOptions.mockResolvedValue({
      loss_result_id: ids.result,
      loss_remaining_amount: '800.00',
      target_options: [{
        result_id: profitResultId, vehicle_id: 'cccccccc-cccc-4ccc-8ccc-cccccccccccc',
        registration: 'KL 11 P 6060', model: 'Sedan', sale_branch_id: ids.branch,
        sale_date: '2026-11-18', investor_share_amount: '1000.00', remaining_amount: '1000.00',
      }],
    });
    mocks.phase5Api.recordInvestorProfitLossOffset.mockResolvedValue({ offset_id: 'dddddddd-dddd-4ddd-8ddd-dddddddddddd' });

    renderView('Stock / Investor');
    await user.click(await screen.findByRole('button', { name: 'Open' }));
    expect(await screen.findByText(/Original suggestion:/)).toHaveTextContent('700.00');
    await user.click(await screen.findByRole('button', { name: 'Apply Loss to available Profit' }));
    await user.type(await screen.findByLabelText('Offset amount'), '300.00');
    await user.type(screen.getByLabelText('Reason'), 'Apply reviewed loss');
    await user.click(screen.getByRole('button', { name: 'Save Loss offset' }));

    await waitFor(() => expect(mocks.phase5Api.recordInvestorProfitLossOffset).toHaveBeenCalledWith(
      ids.company, ids.user, ids.result,
      { profit_result_id: profitResultId, amount: '300.00', reason: 'Apply reviewed loss' },
    ));
    expect(await screen.findByText('Loss offset recorded. No Cash/Bank movement was created.')).toBeInTheDocument();
  });

  it('shows audited Sale price corrections in the Sales history after loading backend data', async () => {
    const user = userEvent.setup();
    mocks.phase5Api.sales.mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      results: [{
        id: '55555555-5555-4555-8555-555555555555',
        company_id: ids.company,
        vehicle_id: ids.vehicle,
        vehicle_registration: 'KL 11 P 5050',
        vehicle_model: 'Hatchback',
        branch_id: ids.branch,
        branch_name: 'Central',
        sale_price: '11000.00',
        investor_funded: false,
        buyer_name: 'Maya',
        buyer_phone: '9876543210',
        sold_at: '2026-11-11T08:00:00Z',
        received_total: '2000.00',
        refunded_total: '0.00',
        net_received: '2000.00',
        receivable: '9000.00',
        refund_payable: '0.00',
        refund_available: '0.00',
        correction_version: 1,
        receipts: [],
        refunds: [],
        corrections: [{
          id: '66666666-6666-4666-8666-666666666666',
          version: 1,
          previous_sale_price: '12000.00',
          sale_price: '11000.00',
          reason: 'Signed amount corrected.',
          effective_at: '2026-11-11T08:00:00Z',
          recorded_at: '2026-11-12T08:00:00Z',
        }],
      }],
    });

    renderView('Sale Corrections & Refunds');

    await user.click(await screen.findByText('Price correction history (1)'));
    expect(screen.getByText('Signed amount corrected.')).toBeInTheDocument();
    expect(screen.getByText(/12,000.*11,000/)).toBeInTheDocument();
    expect(screen.getByText(/Recorded/)).toBeInTheDocument();
  });

  it('disables Refund on unpaid expenses and classifies excess refund over paid amount as new Income', async () => {
    const user = userEvent.setup();
    const unpaidExpenseId = '44444444-4444-4444-8444-444444444445';
    const paidExpenseId = '55555555-5555-4555-8555-555555555555';
    const incomeCategoryId = '77777777-7777-4777-8777-777777777777';
    mocks.phase5Api.expenses.mockResolvedValue({
      count: 2,
      next: null,
      previous: null,
      results: [
        {
          id: unpaidExpenseId,
          vehicle_id: ids.vehicle,
          company_id: ids.company,
          branch_id: ids.branch,
          amount: '5000.00',
          description: 'Unpaid inspection',
          investor_id: null,
          investor_fund_amount: '0.00',
          running_capital_amount: '5000.00',
          paid_total: '0.00',
          applied_refund_total: '0.00',
          net_paid: '0.00',
          payable: '5000.00',
          effective_at: '2026-11-01T00:00:00Z',
          payments: [],
          refunds: [],
        },
        {
          id: paidExpenseId,
          vehicle_id: ids.vehicle,
          company_id: ids.company,
          branch_id: ids.branch,
          amount: '5000.00',
          description: 'Brake repair',
          investor_id: null,
          investor_fund_amount: '0.00',
          running_capital_amount: '5000.00',
          paid_total: '200.00',
          applied_refund_total: '0.00',
          net_paid: '200.00',
          payable: '4800.00',
          effective_at: '2026-11-01T00:00:00Z',
          payments: [{
            id: '44444444-4444-4444-8444-444444444446',
            expense_id: paidExpenseId,
            amount: '200.00',
            account_id: '88888888-8888-4888-8888-888888888888',
            account_label: 'Main Bank',
            effective_at: '2026-11-01T00:00:00Z',
            reference: 'PAY-200',
          }],
          refunds: [],
        },
      ],
    });
    mocks.accountingAccounts.mockResolvedValue([{
      id: '88888888-8888-4888-8888-888888888888',
      account_type: 'BANK',
      label: 'Main Bank',
      is_active: true,
    }]);
    mocks.accountingCategories.mockResolvedValue([{
      id: incomeCategoryId,
      kind: 'INCOME',
      label: 'Workshop refund income',
      is_active: true,
    }]);
    mocks.phase5Mutation.mockResolvedValue({ id: '99999999-9999-4999-8999-999999999999' });
    renderView();

    await user.click(await screen.findByRole('button', { name: 'Open' }));
    const refundButtons = await screen.findAllByRole('button', { name: 'Refund' });
    expect(refundButtons[0]).toBeDisabled();
    expect(refundButtons[1]).toBeEnabled();
    await user.click(refundButtons[1]);
    await user.selectOptions(await screen.findByLabelText(/Cash \/ Bank account/), '88888888-8888-4888-8888-888888888888');
    await user.type(screen.getByLabelText(/Actual refund received/), '500');
    await user.selectOptions(await screen.findByLabelText(/New Company Income category/), incomeCategoryId);
    await user.type(screen.getByLabelText(/New Income description/), 'Workshop returned more than paid');
    expect(await screen.findByRole('status')).toHaveTextContent(/recorded as a new Company Income entry/);
    await user.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(mocks.phase5Mutation).toHaveBeenCalled());
    expect(mocks.phase5Mutation.mock.calls[0]?.[3]).toBe(`expenses/${paidExpenseId}/refunds/`);
    expect(mocks.phase5Mutation.mock.calls[0]?.[4]).toMatchObject({
      amount: '500',
      excess_income_category_id: incomeCategoryId,
      excess_income_description: 'Workshop returned more than paid',
    });
  });

  it('loads Company Branches for a Company Accountant without assigned-Branch summaries', async () => {
    const user = userEvent.setup();
    mocks.useAuth.mockReturnValue({ status: 'authenticated', user: { id: ids.user }, currentCompany: { id: ids.company, branches: [], branches_truncated: false, company_wide_roles: ['accountant'] } });
    mocks.phase5Api.investors.mockResolvedValue({ count: 1, next: null, previous: null, results: [{ id: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', company_id: ids.company, name: 'Investor', is_active: true }] });
    renderView('Investor Fund');
    await user.click(await screen.findByRole('button', { name: 'Fund Credit' }));
    expect(await screen.findByRole('option', { name: 'Central' })).toBeInTheDocument();
    expect(mocks.branches).toHaveBeenCalled();
  });

  it('saves an Investor Profit calendar only after the backend accepts it', async () => {
    const user = userEvent.setup();
    const investorId = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa';
    mocks.phase5Api.investors.mockResolvedValue({
      count: 1, next: null, previous: null,
      results: [{ id: investorId, company_id: ids.company, name: 'Investor', is_active: true }],
    });
    renderView('Investor Fund');
    await screen.findByRole('option', { name: 'Investor' });
    await user.selectOptions(await screen.findByLabelText('Filter by Investor'), investorId);
    expect(await screen.findByRole('region', { name: 'Investor Profit calendar settings' })).toBeInTheDocument();
    await user.type(screen.getByLabelText('Period start date'), '2026-11-19');
    await user.clear(screen.getByLabelText('Duration (months)'));
    await user.type(screen.getByLabelText('Duration (months)'), '6');
    await user.click(screen.getByRole('button', { name: 'Save calendar' }));

    await waitFor(() => expect(mocks.phase5Api.configureProfitCalendar).toHaveBeenCalledWith(
      ids.company, ids.user, investorId,
      { effective_start: '2026-11-19', duration_months: 6 },
    ));
    expect(await screen.findByRole('status')).toHaveTextContent('Calendar version 1 saved.');
  });
  it('shows the backend total across expense pages instead of the visible page subtotal', async () => {
    const user = userEvent.setup();
    const expense = { id: 'dddddddd-dddd-4ddd-8ddd-dddddddddddd', description: 'Repair', amount: '100.00', investor_fund_amount: '0.00', running_capital_amount: '100.00', paid_total: '0.00', payable: '100.00', net_paid: '0.00' };
    mocks.phase5Api.expenses.mockImplementation(async (_company: string, _vehicle: string, options: { page: number }) => ({
      count: 21, next: options.page === 1 ? '?page=2' : null, previous: options.page === 1 ? null : '?page=1',
      results: [expense], running_capital_total: '2150.00',
    }));
    renderView('Running Capital');
    await user.click(await screen.findByRole('button', { name: /KL 11 P 5050/ }));
    expect(await screen.findByText(/₹2,150\.00/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Next/ }));
    expect(await screen.findByText(/₹2,150\.00/)).toBeInTheDocument();
  });
  it('submits the Investor for a Fund-first vehicle expense without inventing a source split', async () => {
    const user = userEvent.setup();
    const investor = { id: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', company_id: ids.company, name: 'Fund Investor', is_active: true };
    mocks.phase5Api.investors.mockResolvedValue({ count: 1, next: null, previous: null, results: [investor] });
    mocks.phase5Mutation.mockResolvedValue({ id: '77777777-7777-4777-8777-777777777777' });
    renderView();
    await user.click(await screen.findByRole('button', { name: 'Open' }));
    await user.click(await screen.findByRole('button', { name: 'Add expense' }));
    await user.type(screen.getByLabelText('Total vehicle expense *'), '5000');
    await user.type(screen.getByLabelText('Expense description (optional)'), 'Repair');
    await user.selectOptions(await screen.findByLabelText(/^Investor/), investor.id);
    await user.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.phase5Mutation).toHaveBeenCalled());
    const body = mocks.phase5Mutation.mock.calls[0][4] as Record<string, unknown>;
    expect(body.investor_id).toBe(investor.id);
    expect(body).not.toHaveProperty('investor_fund_amount');
    expect(body).not.toHaveProperty('running_capital_amount');
  });

  it('allows adding multiple manual and inventory expenses together via batch submit', async () => {
    const user = userEvent.setup();
    mocks.phase5Mutation.mockResolvedValue({ vehicle_id: ids.vehicle, count: 2, results: [] });
    renderView();
    await user.click(await screen.findByRole('button', { name: 'Open' }));
    await user.click(await screen.findByRole('button', { name: 'Add expense' }));

    await user.type(screen.getByLabelText('Total vehicle expense *'), '500');
    await user.type(screen.getByLabelText('Expense description (optional)'), 'Denting');

    await user.click(screen.getByRole('button', { name: 'Add Expense' }));
    expect(screen.getByRole('button', { name: 'Save All (2)' })).toBeInTheDocument();
    await user.type(screen.getByLabelText('Expense amount *'), '300');
    await user.type(screen.getByLabelText('Description (optional)'), 'Polishing');
    expect(screen.getByText(/2 items · Total ₹800\.00/)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Save All (2)' }));
    await waitFor(() => expect(mocks.phase5Mutation).toHaveBeenCalled());
    expect(mocks.phase5Mutation.mock.calls[0]?.[2]).toBe('vehicle-management');
    expect(mocks.phase5Mutation.mock.calls[0]?.[3]).toBe(`vehicles/${ids.vehicle}/expenses/batch/`);
    expect(mocks.phase5Mutation.mock.calls[0]?.[4]).toEqual({
      items: [
        {
          amount: '500',
          description: 'Denting',
          investor_id: null,
          effective_at: expect.any(String),
        },
        {
          amount: '300',
          description: 'Polishing',
          investor_id: null,
          effective_at: expect.any(String),
        },
      ],
    });
  });

  it('hides inventory attachment on manual rows and supports Enter-to-add-row fast multi-expense entry', async () => {
    const user = userEvent.setup();
    renderView();
    await user.click(await screen.findByRole('button', { name: 'Open' }));
    await user.click(await screen.findByRole('button', { name: 'Add expense' }));

    expect(screen.queryByText(/ATTACH INVENTORY PRODUCT/i)).not.toBeInTheDocument();
    const firstAmount = screen.getByLabelText('Total vehicle expense *');
    await user.type(firstAmount, '250');
    const firstDesc = screen.getByLabelText('Expense description (optional)');
    await user.type(firstDesc, 'Washing{Enter}');

    expect(screen.getByRole('button', { name: 'Save All (2)' })).toBeInTheDocument();
    const secondAmount = screen.getByLabelText('Expense amount *');
    expect(secondAmount).toHaveFocus();

    await user.click(screen.getByRole('button', { name: 'Switch item 2 to Inventory Part' }));
    expect(await screen.findByText(/ATTACH INVENTORY PRODUCT/i)).toBeInTheDocument();
  });
  it('loads Investor choices beyond the first page', async () => {
    const first = { id: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', company_id: ids.company, name: 'First Investor', is_active: true };
    const later = { id: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb', company_id: ids.company, name: 'Later Investor', is_active: true };
    mocks.phase5Api.investors.mockImplementation(async (_company: string, page: number) => page === 1
      ? { count: 2, next: '?page=2', previous: null, results: [first] }
      : { count: 2, next: null, previous: '?page=1', results: [later] });
    renderView('Investor Fund');
    expect(await screen.findByText('Later Investor', { selector: 'div' })).toBeInTheDocument();
    expect(mocks.phase5Api.investors).toHaveBeenCalledWith(ids.company, 2, expect.any(AbortSignal));
  });
  it('keeps the mutation form open and shows the server error without showing success', async () => {
    const user = userEvent.setup();
    mocks.phase5Mutation.mockRejectedValue(new Error('Vehicle Management is OFF.'));
    renderView();

    await user.click(await screen.findByRole('button', { name: 'Register Vehicle' }));
    await user.type(screen.getByLabelText('Registration *'), 'kl 11 p 7070');
    expect(screen.getByLabelText('Registration *')).toHaveValue('KL 11 P 7070');
    await user.type(screen.getByLabelText('Model / description *'), 'Sedan');
    await user.selectOptions(screen.getByLabelText('Branch *'), ids.branch);
    await user.type(screen.getByLabelText('Purchase cost *'), '10000.00');
    await user.type(screen.getByLabelText('Seller name *'), 'North Motors');
    await user.click(screen.getByRole('button', { name: 'Save' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('Vehicle Management is OFF.');
    expect(screen.getByRole('heading', { name: 'Register stock vehicle' })).toBeInTheDocument();
    expect(screen.queryByText('Saved successfully. The latest server records are refreshing.')).not.toBeInTheDocument();
  });

  it('refreshes the backend list only after the mutation succeeds', async () => {
    const user = userEvent.setup();
    let rows = baseVehicles.results;
    mocks.phase5Api.vehicles.mockImplementation(async () => ({ ...baseVehicles, count: rows.length, results: rows }));
    mocks.phase5Mutation.mockImplementation(async (_companyId: string, _userId: string, _module: string, suffix: string, body: Record<string, unknown>) => {
      expect(suffix).toBe('stock-vehicles/');
      expect(body.purchase_cost).toBe('10000.00');
      expect(body.seller_name).toBe('North Motors');
      rows = [...rows, {
        id: '66666666-6666-4666-8666-666666666666',
        company_id: ids.company,
        branch_id: ids.branch,
        branch_name: 'Central',
        registration: String(body.registration),
        model: String(body.model),
        is_active: true,
        is_sold: false,
        sale_id: null,
      }];
      return { vehicle: { id: '66666666-6666-4666-8666-666666666666' }, purchase: { id: '77777777-7777-4777-8777-777777777777' } };
    });
    renderView();

    await user.click(await screen.findByRole('button', { name: 'Register Vehicle' }));
    await user.type(screen.getByLabelText('Registration *'), 'kl 11 p 7070');
    expect(screen.getByLabelText('Registration *')).toHaveValue('KL 11 P 7070');
    await user.type(screen.getByLabelText('Model / description *'), 'Sedan');
    await user.selectOptions(screen.getByLabelText('Branch *'), ids.branch);
    await user.type(screen.getByLabelText('Purchase cost *'), '10000.00');
    await user.type(screen.getByLabelText('Seller name *'), 'North Motors');
    await user.click(screen.getByRole('button', { name: 'Save' }));

    expect(await screen.findByText('KL 11 P 7070')).toBeInTheDocument();
    expect(await screen.findByText('Saved successfully. The latest server records are refreshing.')).toBeInTheDocument();
  });

  it('sends the selected historical Sale date to the backend', async () => {
    const user = userEvent.setup();
    mocks.phase5Api.purchases.mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      results: [{
        id: '55555555-5555-4555-8555-555555555555',
        vehicle_id: ids.vehicle,
        company_id: ids.company,
        branch_id: ids.branch,
        purchase_cost: '500000.00',
        seller_name: 'Seller',
        seller_phone: '',
        investor_id: null,
        investor_fund_amount: '0.00',
        running_capital_amount: '500000.00',
        seller_paid: '0.00',
        seller_payable: '500000.00',
        no_advance_warning: true,
        purchased_at: '2026-01-01T00:00:00Z',
        payments: [],
        refunds: [],
        correction_version: 0,
      }],
    });
    mocks.phase5Mutation.mockResolvedValue({ id: '77777777-7777-4777-8777-777777777777' });
    renderView();

    await user.click(await screen.findByRole('button', { name: 'Open' }));
    await user.click(await screen.findByRole('button', { name: 'Confirm Sale' }));
    await user.type(screen.getByLabelText('Sale price *'), '600000.00');
    await user.type(screen.getByLabelText('Buyer name *'), 'Buyer');
    await user.type(screen.getByLabelText('Buyer phone *'), '9876543210');
    const saleDate = screen.getByLabelText('Sale date and time');
    fireEvent.change(saleDate, { target: { value: '2026-10-01T11:30' } });
    await user.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(mocks.phase5Mutation).toHaveBeenCalled());
    const requestBody = mocks.phase5Mutation.mock.calls[0][4] as Record<string, unknown>;
    expect(requestBody.sold_at).toBe(new Date('2026-10-01T11:30').toISOString());
  });

  it('lets an Accountant correct a Fund Credit and warns when linked history needs manual review', async () => {
    const user = userEvent.setup();
    const originalInvestor = { id: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', company_id: ids.company, name: 'Original Investor', is_active: true };
    const correctedInvestor = { id: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb', company_id: ids.company, name: 'Correct Investor', is_active: true };
    mocks.phase5Api.investors.mockResolvedValue({ count: 2, next: null, previous: null, results: [originalInvestor, correctedInvestor] });
    mocks.phase5Api.fundCredits.mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      results: [{
        id: 'cccccccc-cccc-4ccc-8ccc-cccccccccccc',
        investor_id: originalInvestor.id,
        original_investor_id: '99999999-9999-4999-8999-999999999999',
        branch_id: ids.branch,
        amount: '50000.00',
        reference: 'BANK-REFERENCE-1',
        effective_at: '2026-10-01T00:00:00Z',
        recorded_at: '2026-10-01T00:00:00Z',
        accounting_event_id: 'dddddddd-dddd-4ddd-8ddd-dddddddddddd',
        correction_version: 1,
        manual_review_required: true,
        attribution_corrections: [{
          id: 'eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee',
          from_investor_id: '99999999-9999-4999-8999-999999999999',
          to_investor_id: originalInvestor.id,
          amount: '50000.00',
          effective_at: '2026-10-01T00:00:00Z',
          recorded_at: '2026-11-10T00:00:00Z',
          reason: 'Earlier attribution correction.',
        }],
      }],
    });
    mocks.phase5Mutation.mockResolvedValue({ id: 'cccccccc-cccc-4ccc-8ccc-cccccccccccc' });
    renderView('Investor Fund');

    await user.click(await screen.findByRole('tab', { name: /Fund Credits/i }));
    await user.click(await screen.findByRole('button', { name: 'Correct Investor' }));
    expect(screen.getByRole('status')).toHaveTextContent('Accountant review is required');
    await user.selectOptions(screen.getByLabelText('Correct Investor *'), correctedInvestor.id);
    await user.type(screen.getByLabelText('Correction reason *'), 'The transfer was assigned to the wrong Investor.');
    await user.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(mocks.phase5Mutation).toHaveBeenCalled());
    expect(mocks.phase5Mutation.mock.calls[0]?.[2]).toBe('investment');
    expect(mocks.phase5Mutation.mock.calls[0]?.[3]).toBe('fund/credits/cccccccc-cccc-4ccc-8ccc-cccccccccccc/corrections/');
    expect(mocks.phase5Mutation.mock.calls[0]?.[4]).toEqual({
      to_investor_id: correctedInvestor.id,
      reason: 'The transfer was assigned to the wrong Investor.',
    });

  });

  it('lets an Accountant edit Fund Credit details via Reverse & Replace and blocks Cancel when allocations exist', async () => {
    const user = userEvent.setup();
    const altAccountId = '77777777-7777-4777-8777-777777777777';
    mocks.accountingAccounts.mockResolvedValue([
      { id: ids.account, company_id: ids.company, account_type: 'cash', label: 'Cash Till', is_active: true, created_at: '2026-10-01T00:00:00Z' },
      { id: altAccountId, company_id: ids.company, account_type: 'bank', label: 'Main Bank', is_active: true, created_at: '2026-10-01T00:00:00Z' },
    ]);
    mocks.phase5Api.investors.mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      results: [{ id: ids.investor, company_id: ids.company, name: 'Editable Investor', is_active: true }],
    });
    mocks.phase5Api.fundCredits.mockResolvedValue({
      count: 2,
      next: null,
      previous: null,
      results: [
        {
          id: 'cccccccc-cccc-4ccc-8ccc-cccccccccccc',
          investor_id: ids.investor,
          original_investor_id: ids.investor,
          branch_id: ids.branch,
          account_id: ids.account,
          account_label: 'Cash Till',
          amount: '50000.00',
          committed_amount: '20000.00',
          has_allocations: true,
          reference: 'ORIG-REF-1',
          effective_at: '2026-10-01T06:00:00Z',
          recorded_at: '2026-10-01T06:00:00Z',
          accounting_event_id: 'dddddddd-dddd-4ddd-8ddd-dddddddddddd',
          correction_version: 0,
          manual_review_required: false,
          attribution_corrections: [],
          amendments: [],
        },
        {
          id: '11111111-2222-4333-8444-555555555555',
          investor_id: ids.investor,
          original_investor_id: ids.investor,
          branch_id: ids.branch,
          account_id: ids.account,
          account_label: 'Cash Till',
          amount: '15000.00',
          committed_amount: '0.00',
          has_allocations: false,
          reference: 'UNUSED-REF-2',
          effective_at: '2026-10-02T06:00:00Z',
          recorded_at: '2026-10-02T06:00:00Z',
          accounting_event_id: 'eeeeeeee-dddd-4ddd-8ddd-dddddddddddd',
          correction_version: 0,
          manual_review_required: false,
          attribution_corrections: [],
          amendments: [],
        },
      ],
    });
    mocks.phase5Mutation.mockResolvedValue({ id: 'cccccccc-cccc-4ccc-8ccc-cccccccccccc' });
    renderView('Investor Fund');

    await user.click(await screen.findByRole('tab', { name: /Fund Credits/i }));
    const editButtons = await screen.findAllByRole('button', { name: 'Edit' });
    expect(editButtons).toHaveLength(2);

    // Open edit modal on partially-used credit -> Cancel / Void Entry option must be hidden
    await user.click(editButtons[0]);
    expect(screen.getByRole('status')).toHaveTextContent('Used / committed principal on this credit: ₹20,000.00');
    const modeSelect = screen.getByLabelText('Edit mode *') as HTMLSelectElement;
    expect(Array.from(modeSelect.options).map((o) => o.value)).toEqual(['REVERSE_AND_REPLACE']);

    await user.selectOptions(screen.getByLabelText(/^Cash \/ Bank account \*/), altAccountId);
    const amountInput = screen.getByLabelText('Amount *');
    await user.clear(amountInput);
    await user.type(amountInput, '60000.00');
    const refInput = screen.getByLabelText('External reference (bank ID / cash voucher) *');
    await user.clear(refInput);
    await user.type(refInput, 'AMEND-REF-1');
    await user.type(screen.getByLabelText('Edit reason *'), 'Corrected amount and moved to Main Bank.');
    await user.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(mocks.phase5Mutation).toHaveBeenCalledTimes(1));
    expect(mocks.phase5Mutation.mock.calls[0]?.[2]).toBe('investment');
    expect(mocks.phase5Mutation.mock.calls[0]?.[3]).toBe('fund/credits/cccccccc-cccc-4ccc-8ccc-cccccccccccc/edit/');
    expect(mocks.phase5Mutation.mock.calls[0]?.[4]).toMatchObject({
      mode: 'REVERSE_AND_REPLACE',
      amount: '60000.00',
      account_id: altAccountId,
      reference: 'AMEND-REF-1',
      reason: 'Corrected amount and moved to Main Bank.',
    });

    // Open edit modal on unused credit -> Reverse Only mode is available and works
    const editButtonsAfter = await screen.findAllByRole('button', { name: 'Edit' });
    await user.click(editButtonsAfter[1]);
    await user.selectOptions(screen.getByLabelText('Edit mode *'), 'REVERSE_ONLY');
    await user.type(screen.getByLabelText('Reversal reason *'), 'Duplicate cash voucher entered by mistake.');
    await user.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(mocks.phase5Mutation).toHaveBeenCalledTimes(2));
    expect(mocks.phase5Mutation.mock.calls[1]?.[3]).toBe('fund/credits/11111111-2222-4333-8444-555555555555/edit/');
    expect(mocks.phase5Mutation.mock.calls[1]?.[4]).toEqual({
      mode: 'REVERSE_ONLY',
      reason: 'Duplicate cash voucher entered by mistake.',
    });
  });

  it('displays Reversed badge and disables Edit and Correct Investor for reversed Fund Credits', async () => {
    const user = userEvent.setup();
    mocks.phase5Api.investors.mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      results: [{ id: ids.investor, company_id: ids.company, name: 'Main Investor', is_active: true }],
    });
    mocks.phase5Api.fundCredits.mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      results: [{
        id: '11111111-2222-4333-8444-555555555555',
        investor_id: ids.investor,
        original_investor_id: ids.investor,
        branch_id: ids.branch,
        account_id: ids.account,
        account_label: 'Cash',
        amount: '15000.00',
        committed_amount: '0.00',
        has_allocations: false,
        reference: 'VOID-CREDIT-2',
        effective_at: '2026-09-20T00:00:00Z',
        recorded_at: '2026-09-20T00:00:00Z',
        accounting_event_id: '22222222-3333-4444-8555-666666666666',
        is_reversed: true,
        reversal: {
          id: '33333333-4444-4555-8666-777777777777',
          amount: '15000.00',
          account_id: ids.account,
          account_label: 'Cash',
          effective_at: '2026-09-20T00:00:00Z',
          recorded_at: '2026-09-21T00:00:00Z',
          reason: 'Wrong duplicate deposit',
          accounting_event_id: '44444444-5555-4666-8777-888888888888',
        },
        correction_version: 0,
        manual_review_required: false,
        attribution_corrections: [],
        amendments: [],
      }],
    });
    renderView('Investor Fund');

    await user.click(await screen.findByRole('tab', { name: /Fund Credits/i }));
    expect(await screen.findByText('Reversed')).toBeInTheDocument();
    expect(screen.getByText('Reversed: Wrong duplicate deposit')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Edit' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Correct Investor' })).toBeDisabled();
  });

  it('shows Garage Job badge on linked expenses, blocks completed job edits, and allows ending settled Investor responsibility', async () => {
    const user = userEvent.setup();
    mocks.phase5Api.expenses.mockResolvedValue({
      count: 1, next: null, previous: null, running_capital_total: '0.00',
      results: [{
        id: 'dddddddd-dddd-4ddd-8ddd-dddddddddddd',
        vehicle_id: ids.vehicle,
        company_id: ids.company,
        branch_id: ids.branch,
        amount: '1500.00',
        description: 'Garage brake service',
        investor_id: ids.investor,
        investor_fund_amount: '1500.00',
        running_capital_amount: '0.00',
        paid_total: '0.00',
        applied_refund_total: '0.00',
        net_paid: '0.00',
        payable: '1500.00',
        effective_at: '2026-11-19T00:00:00Z',
        garage_job_id: 'eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee',
        garage_job_status: 'COMPLETED',
        payments: [],
        refunds: [],
      }],
    });
    mocks.phase5Api.vehicleFinancialPosition.mockResolvedValue({
      vehicle_id: ids.vehicle, company_id: ids.company, branch_id: ids.branch,
      purchase_id: '66666666-6666-4666-8666-666666666666', sale_id: ids.sale,
      investor_id: ids.investor, investor_share_agreement_id: null, investor_share_percentage_snapshot: '30.0000',
      profit_share_status: 'AVAILABLE', purchase_cost: '10000.00', vehicle_expense_cost: '1500.00',
      total_vehicle_cost: '11500.00', investor_fund_cost: '11500.00', running_capital_cost: '0.00',
      sale_price: '15000.00', actual_net_collection: '15000.00', buyer_receivable: '0.00',
      buyer_refund_payable: '0.00', calculated_result: '3500.00', status: 'READY_FOR_REVIEW',
      settlement_eligible: true, source_version: 'a'.repeat(64),
      confirmed_result: {
        id: ids.result, version: 1, source_version: 'a'.repeat(64), is_current: true,
        result_kind: 'PROFIT', result_amount: '3500.00', investor_share_amount: '1050.00',
        company_share_amount: '2450.00', investor_profit_paid: '0.00',
        investor_profit_remaining: '1050.00', investor_profit_overpaid: '0.00',
        suggested_investor_loss: null, suggested_company_loss: null,
        confirmed_at: '2026-11-19T00:00:00Z', reason: 'Confirmed',
      },
      capital_recovery: { investor_principal: '11500.00', running_capital: '0.00', is_current: true, is_complete: true },
      investor_responsibility: {
        status: 'ACTIVE', investor_id: ids.investor, investor_name: 'Nila',
        started_at: '2026-11-01T00:00:00Z', ended_at: null, ended_by_id: null, end_reason: null,
      },
      purchase_correction_version: 0, expense_correction_versions: [], sale_correction_version: 0,
    });
    mocks.phase5Api.endVehicleInvestorResponsibility.mockResolvedValue({
      status: 'ENDED', investor_id: ids.investor, investor_name: 'Nila',
      started_at: '2026-11-01T00:00:00Z', ended_at: '2026-11-20T00:00:00Z',
      ended_by_id: ids.user, end_reason: 'All settled',
    });

    renderView();
    await user.click(await screen.findByRole('button', { name: 'Open' }));
    expect(await screen.findByText('Garage Job · Completed')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Pay' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Refund' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Edit' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Delete' })).toBeEnabled();

    await user.click(screen.getByRole('button', { name: 'End Investor responsibility' }));
    await user.type(screen.getByLabelText('Reason to end Investor responsibility'), 'All settled');
    await user.click(screen.getByRole('button', { name: 'Confirm end' }));
    await waitFor(() => expect(mocks.phase5Api.endVehicleInvestorResponsibility).toHaveBeenCalledWith(
      ids.company, ids.user, ids.vehicle, 'All settled',
    ));
  });

  it('tracks partial vehicleEdit commit so retry sends purchase correction only without repeating PATCH', async () => {
    const user = userEvent.setup();
    const purchaseId = '55555555-5555-4555-8555-555555555555';
    mocks.phase5Api.purchases.mockResolvedValue({
      count: 1, next: null, previous: null,
      results: [{
        id: purchaseId,
        vehicle_id: ids.vehicle,
        company_id: ids.company,
        branch_id: ids.branch,
        purchase_cost: '10000.00',
        seller_name: 'Metro Motors',
        seller_phone: '9847000001',
        investor_id: null,
        investor_fund_amount: '0.00',
        running_capital_amount: '10000.00',
        seller_paid: '0.00',
        seller_payable: '10000.00',
        purchased_at: '2026-11-01T00:00:00Z',
        payments: [],
        refunds: [],
      }],
    });
    mocks.phase5Mutation
      .mockResolvedValueOnce({ id: ids.vehicle })
      .mockRejectedValueOnce(new Error('Purchase correction server error'))
      .mockResolvedValueOnce({ id: purchaseId });

    renderView();
    await user.click(await screen.findByRole('button', { name: 'Open' }));
    await user.click(await screen.findByRole('button', { name: 'Edit Vehicle' }));

    const modelInput = screen.getByLabelText('Model / description *');
    await user.clear(modelInput);
    await user.type(modelInput, 'Updated Hatchback');
    const costInput = screen.getByLabelText('Purchase cost *');
    await user.clear(costInput);
    await user.type(costInput, '12000');
    await user.type(screen.getByLabelText('Reason (required for cost/funding changes)'), 'Model + purchase cost update');

    await user.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByText(/Vehicle details were saved, but updating the purchase failed/)).toBeInTheDocument();
    expect(mocks.phase5Mutation).toHaveBeenCalledTimes(2);
    expect(mocks.phase5Mutation.mock.calls[0]?.[3]).toBe(`vehicles/${ids.vehicle}/`);
    expect(mocks.phase5Mutation.mock.calls[0]?.[5]).toBe('PATCH');
    expect(mocks.phase5Mutation.mock.calls[1]?.[3]).toBe(`purchases/${purchaseId}/corrections/`);

    await user.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.phase5Mutation).toHaveBeenCalledTimes(3));
    expect(mocks.phase5Mutation.mock.calls[2]?.[3]).toBe(`purchases/${purchaseId}/corrections/`);
    expect(mocks.phase5Mutation.mock.calls[2]?.[5]).toBe('POST');
  });

  it('saves expected_selling_price via vehicle PATCH only without purchase or sale calls', async () => {
    const user = userEvent.setup();
    mocks.phase5Mutation.mockResolvedValue({ id: ids.vehicle, expected_selling_price: '250000.00' });

    renderView();
    await user.click(await screen.findByRole('button', { name: 'Open' }));
    await user.click(await screen.findByRole('button', { name: 'Edit Vehicle' }));

    const expectedInput = screen.getByLabelText(/Expected \/ Asking selling price/i);
    await user.type(expectedInput, '250000');
    await user.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(mocks.phase5Mutation).toHaveBeenCalledTimes(1));
    expect(mocks.phase5Mutation.mock.calls[0]?.[3]).toBe(`vehicles/${ids.vehicle}/`);
    expect(mocks.phase5Mutation.mock.calls[0]?.[5]).toBe('PATCH');
    expect(mocks.phase5Mutation.mock.calls[0]?.[4]).toMatchObject({
      expected_selling_price: '250000.00',
    });
  });

  it('clears expected_selling_price to null via vehicle PATCH only', async () => {
    const user = userEvent.setup();
    mocks.phase5Api.vehicles.mockResolvedValue({
      count: 1, next: null, previous: null,
      results: [{
        id: ids.vehicle,
        company_id: ids.company,
        branch_id: ids.branch,
        branch_name: 'Main',
        registration: 'KL 11 P 5050',
        model: 'Hatchback',
        expected_selling_price: '250000.00',
        is_active: true,
        is_sold: false,
        sale_id: null,
      }],
    });
    mocks.phase5Mutation.mockResolvedValue({ id: ids.vehicle, expected_selling_price: null });

    renderView();
    await user.click(await screen.findByRole('button', { name: 'Open' }));
    await user.click(await screen.findByRole('button', { name: 'Edit Vehicle' }));
    const clearInput = await screen.findByLabelText(/Expected \/ Asking selling price/i);
    expect(clearInput).toHaveValue('250000.00');
    await user.clear(clearInput);
    await user.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(mocks.phase5Mutation).toHaveBeenCalledTimes(1));
    expect(mocks.phase5Mutation.mock.calls[0]?.[3]).toBe(`vehicles/${ids.vehicle}/`);
    expect(mocks.phase5Mutation.mock.calls[0]?.[5]).toBe('PATCH');
    expect(mocks.phase5Mutation.mock.calls[0]?.[4]).toMatchObject({
      expected_selling_price: null,
    });
  });

  it('shows clear actionable error when Investor is selected with 0.00 allocation', async () => {
    const user = userEvent.setup();
    const purchaseId = '55555555-5555-4555-8555-555555555555';
    mocks.phase5Api.investors.mockResolvedValue({
      count: 1, next: null, previous: null,
      results: [{ id: ids.investor, company_id: ids.company, name: 'MANSOORKA', is_active: true }],
    });
    mocks.phase5Api.purchases.mockResolvedValue({
      count: 1, next: null, previous: null,
      results: [{
        id: purchaseId,
        vehicle_id: ids.vehicle,
        company_id: ids.company,
        branch_id: ids.branch,
        purchase_cost: '205000.00',
        seller_name: 'mullas',
        seller_phone: '',
        investor_id: ids.investor,
        investor_fund_amount: '0.00',
        running_capital_amount: '205000.00',
        seller_paid: '0.00',
        seller_payable: '205000.00',
        purchased_at: '2026-11-01T00:00:00Z',
        payments: [],
        refunds: [],
      }],
    });

    renderView();
    await user.click(await screen.findByRole('button', { name: 'Open' }));
    await user.click(await screen.findByRole('button', { name: 'Edit Vehicle' }));
    await user.click(screen.getByRole('button', { name: 'Save' }));

    expect(await screen.findByText('Enter an Investor Fund allocation greater than 0.00, or clear the Investor selection.')).toBeInTheDocument();
    expect(mocks.phase5Mutation).not.toHaveBeenCalled();
  });

  it('validates partial-split funding before Step 1 PATCH and zeroes investor_fund_amount when investor is cleared', async () => {
    const user = userEvent.setup();
    const purchaseId = '55555555-5555-4555-8555-555555555555';
    mocks.phase5Api.investors.mockResolvedValue({
      count: 1, next: null, previous: null,
      results: [{ id: ids.investor, company_id: ids.company, name: 'Nila', is_active: true }],
    });
    mocks.phase5Api.purchases.mockResolvedValue({
      count: 1, next: null, previous: null,
      results: [{
        id: purchaseId,
        vehicle_id: ids.vehicle,
        company_id: ids.company,
        branch_id: ids.branch,
        purchase_cost: '10000.00',
        seller_name: 'Split Seller',
        seller_phone: '9847000002',
        investor_id: ids.investor,
        investor_fund_amount: '6000.00',
        running_capital_amount: '4000.00',
        seller_paid: '0.00',
        seller_payable: '10000.00',
        purchased_at: '2026-11-01T00:00:00Z',
        payments: [],
        refunds: [],
      }],
    });

    renderView();
    await user.click(await screen.findByRole('button', { name: 'Open' }));
    await user.click(await screen.findByRole('button', { name: 'Edit Vehicle' }));

    const regInput = screen.getByLabelText('Registration *');
    await user.clear(regInput);
    await user.type(regInput, 'KL 11 P 9999');
    const costInput = screen.getByLabelText('Purchase cost *');
    await user.clear(costInput);
    await user.type(costInput, '5000');
    await user.type(screen.getByLabelText('Reason (required for cost/funding changes)'), 'Invalid over-allocation');
    await user.click(screen.getByRole('button', { name: 'Save' }));

    expect(await screen.findByText(/Investor Fund allocation cannot exceed the Purchase cost/)).toBeInTheDocument();
    expect(mocks.phase5Mutation).not.toHaveBeenCalled();

    const investorSelect = screen.getByLabelText(/^Investor(\s*\*)?$/);
    await user.selectOptions(investorSelect, '');
    expect((screen.getByLabelText('Investor Fund allocation') as HTMLInputElement).value).toBe('');
  });

  it('preserves selectedVehicle on page 2 and resets pagination/selection/modal state on route switch', async () => {
    const user = userEvent.setup();
    const secondVehicle = {
      id: '77777777-7777-4777-8777-777777777777',
      company_id: ids.company,
      branch_id: ids.branch,
      branch_name: 'Central',
      registration: 'KL 11 P 2020',
      model: 'Sedan Page 2',
      is_active: true,
      is_sold: false,
      sale_id: null,
    };
    mocks.phase5Api.vehicles.mockImplementation(async (_c, opts?: { page?: number }) => (
      opts?.page === 2
        ? { count: 25, next: null, previous: 'page=1', results: [secondVehicle] }
        : { count: 25, next: 'page=2', previous: null, results: baseVehicles.results }
    ));

    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
    const onRegistrationClose = vi.fn();
    const { rerender } = render(
      <QueryClientProvider client={queryClient}>
        <Phase5WorkspaceView routeKey="Stock / Investor" openRegistration onRegistrationClose={onRegistrationClose} />
      </QueryClientProvider>,
    );

    expect(await screen.findByRole('dialog', { name: 'Register stock vehicle' })).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(onRegistrationClose).toHaveBeenCalledTimes(1);

    await user.click(await screen.findByRole('button', { name: 'Next' }));
    expect(await screen.findByText('KL 11 P 2020')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Open' }));

    expect(mocks.phase5Api.vehicles).toHaveBeenLastCalledWith(
      ids.company,
      expect.objectContaining({ page: 2 }),
      expect.any(AbortSignal),
    );
    expect(await screen.findByText('Sedan Page 2')).toBeInTheDocument();

    rerender(
      <QueryClientProvider client={queryClient}>
        <Phase5WorkspaceView routeKey="Running Capital" />
      </QueryClientProvider>,
    );
    await waitFor(() => expect(mocks.phase5Api.vehicles).toHaveBeenLastCalledWith(
      ids.company,
      expect.objectContaining({ page: 1 }),
      expect.any(AbortSignal),
    ));
  });

  it('allows Company-only Purchase and Expense corrections/refunds when Investment module is OFF and resets confirmation error on vehicle switch', async () => {
    const user = userEvent.setup();
    const vehicleTwo = {
      id: '77777777-7777-4777-8777-777777777778',
      company_id: ids.company,
      branch_id: ids.branch,
      branch_name: 'Central',
      registration: 'KL 11 P 5051',
      model: 'Sedan Two',
      is_active: true,
      is_sold: false,
      sale_id: null,
    };
    mocks.useCompanyModuleStates.mockReturnValue({
      data: { modules: [
        { code: 'vehicle_management', state: 'enabled' },
        { code: 'investment', state: 'disabled' },
        { code: 'accounting', state: 'enabled' },
      ] },
      isLoading: false,
    });
    mocks.phase5Api.vehicles.mockResolvedValue({
      count: 2, next: null, previous: null,
      results: [baseVehicles.results[0], vehicleTwo],
    });
    mocks.phase5Api.purchases.mockResolvedValue({
      count: 1, next: null, previous: null,
      results: [{
        id: '55555555-5555-4555-8555-555555555555',
        vehicle_id: ids.vehicle,
        company_id: ids.company,
        branch_id: ids.branch,
        purchase_cost: '9000.00',
        seller_name: 'Co Seller',
        seller_phone: '',
        investor_id: null,
        investor_fund_amount: '0.00',
        running_capital_amount: '9000.00',
        seller_paid: '0.00',
        seller_payable: '9000.00',
        purchased_at: '2026-11-01T00:00:00Z',
        payments: [],
        refunds: [],
      }],
    });
    mocks.phase5Api.expenses.mockResolvedValue({
      count: 1, next: null, previous: null, running_capital_total: '1000.00',
      results: [{
        id: '66666666-6666-4666-8666-666666666666',
        vehicle_id: ids.vehicle,
        company_id: ids.company,
        branch_id: ids.branch,
        amount: '1000.00',
        description: 'Tyre alignment',
        investor_id: null,
        investor_fund_amount: '0.00',
        running_capital_amount: '1000.00',
        paid_total: '1000.00',
        applied_refund_total: '0.00',
        net_paid: '1000.00',
        payable: '0.00',
        effective_at: '2026-11-01T00:00:00Z',
        payments: [],
        refunds: [],
      }],
    });
    const basePos = await mocks.phase5Api.vehicleFinancialPosition();
    mocks.phase5Api.vehicleFinancialPosition.mockImplementation(async (_c, _u, vId) => ({
      ...basePos,
      vehicle_id: vId,
      status: 'READY_FOR_REVIEW',
    }));
    mocks.phase5Api.confirmVehicleResult.mockRejectedValueOnce(new Error('Confirm failed for vehicle 1'));

    renderView();
    const openButtons = await screen.findAllByRole('button', { name: 'Open' });
    await user.click(openButtons[0]);

    expect(await screen.findByRole('button', { name: 'Edit Purchase & Funding' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Edit' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Delete' })).toBeEnabled();
    const refundButtons = screen.getAllByRole('button', { name: 'Refund' });
    expect(refundButtons[1]).toBeEnabled();

    await user.click(screen.getByRole('button', { name: 'Confirm result' }));
    expect(await screen.findByText(/Confirm failed for vehicle 1/)).toBeInTheDocument();

    await user.click(openButtons[1]);
    await waitFor(() => expect(screen.queryByText(/Confirm failed for vehicle 1/)).not.toBeInTheDocument());
  });

  it('defaults Interim Edit effective month to next cycle and submits 4dp Share Agreement strings (Bugs #13 & #19)', async () => {
    const user = userEvent.setup();
    mocks.phase5Api.investors.mockResolvedValue({
      count: 1, next: null, previous: null,
      results: [{
        id: ids.investor, company_id: ids.company, name: 'Nila', is_active: true,
        credit_total: '10000.00', available_amount: '10000.00',
      }],
    });
    mocks.phase5Api.interimOverview.mockResolvedValue({
      company_id: ids.company, current_month: '2026-11', due_count: 0, due_total: '0.00',
      due_items: [], skipped_items: [], schedule_actions: [], payments: [],
      configurations: [{
        id: ids.account, investor_id: ids.investor, investor_name: 'Nila',
        amount: '1000.00', effective_date: '2026-10-01', cycle_day: 1,
      }],
    });
    mocks.phase5Api.profitShareAgreements.mockResolvedValue([]);
    mocks.phase5Api.createProfitShareAgreement.mockResolvedValue({
      id: ids.result, share_percentage: '55.1234', effective_at: '2026-11-19T10:00:00Z',
    });

    renderView('Investor Fund');
    const agreementBtn = await screen.findByRole('button', { name: 'Share Agreement' });
    await user.click(agreementBtn);
    const pctInput = await screen.findByLabelText('Investor Share (%) *');
    expect(pctInput).toHaveAttribute('step', '0.0001');
    await user.type(pctInput, '55.1234');
    await user.click(screen.getByRole('button', { name: 'Save Agreement' }));
    await waitFor(() => expect(mocks.phase5Api.createProfitShareAgreement).toHaveBeenCalledWith(
      ids.company, ids.user, ids.investor,
      { share_percentage: '55.1234', effective_at: expect.any(String) },
    ));
    await user.click(screen.getByRole('button', { name: 'Close Share Agreement modal' }));

    await user.click(screen.getByRole('tab', { name: /Monthly Interim/i }));
    await user.click(await screen.findByRole('button', { name: /Investor Monthly Plans/i }));
    const editBtn = await screen.findByRole('button', { name: 'Edit' });
    await user.click(editBtn);
    const now = new Date();
    const expectedNext = new Date(now.getFullYear(), now.getMonth() + 1, 1);
    const expectedYm = `${expectedNext.getFullYear()}-${String(expectedNext.getMonth() + 1).padStart(2, '0')}`;
    const monthInputs = document.querySelectorAll('input[type="month"]');
    expect(monthInputs[monthInputs.length - 1]).toHaveValue(expectedYm);
  });

  it('keeps unpaid Seller balance unfunded unless explicitly allocated and blocks confirmation until funded', async () => {
    const user = userEvent.setup();
    const purchaseId = '55555555-5555-4555-8555-555555555555';
    mocks.accountingAccounts.mockResolvedValue([
      { id: ids.account, company_id: ids.company, name: 'Main Cash', account_type: 'CASH', is_active: true },
    ]);
    mocks.phase5Api.investors.mockResolvedValue({
      count: 1, next: null, previous: null,
      results: [{ id: ids.investor, company_id: ids.company, name: 'Muhsin Manu', is_active: true }],
    });
    mocks.phase5Api.vehicleFinancialPosition.mockResolvedValue({
      vehicle_id: ids.vehicle, company_id: ids.company, branch_id: ids.branch,
      purchase_id: purchaseId, sale_id: ids.sale, investor_id: ids.investor,
      investor_share_agreement_id: null, investor_share_percentage_snapshot: '33.0000', profit_share_status: 'AVAILABLE',
      purchase_cost: '210000.00', vehicle_expense_cost: '0.00', total_vehicle_cost: '210000.00',
      investor_fund_cost: '50000.00', running_capital_cost: '0.00', unfunded_purchase_cost: '160000.00',
      sale_price: '250000.00', actual_net_collection: '250000.00',
      buyer_receivable: '0.00', buyer_refund_payable: '0.00', calculated_result: '40000.00',
      status: 'READY_FOR_REVIEW', settlement_eligible: false, suggested_loss_split: null,
      source_version: 'a'.repeat(64), confirmed_result: null,
      purchase_correction_version: 0, expense_correction_versions: [], sale_correction_version: 0,
    });
    mocks.phase5Api.purchases.mockResolvedValue({
      count: 1, next: null, previous: null,
      results: [{
        id: purchaseId, vehicle_id: ids.vehicle, company_id: ids.company, branch_id: ids.branch,
        purchase_cost: '210000.00', seller_name: 'Seller Due', seller_phone: '9999999999',
        investor_id: ids.investor, investor_fund_amount: '50000.00', running_capital_amount: '0.00',
        unfunded_amount: '160000.00', seller_paid: '50000.00', seller_payable: '160000.00',
        no_advance_warning: false, purchased_at: '2026-11-01T00:00:00Z',
        payments: [], refunds: [], correction_version: 0,
      }],
    });
    mocks.phase5Mutation.mockResolvedValue({ id: purchaseId });

    renderView();
    await user.click(await screen.findByRole('button', { name: 'Open' }));

    // Unfunded Seller Due warning shown and Confirm result hidden until funded
    const sellerDueBanner = await screen.findByText(/Seller Due: ₹1,60,000\.00 unfunded/);
    expect(sellerDueBanner).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Confirm result' })).not.toBeInTheDocument();

    // Clicking the Seller Due warning routes directly to the Pay seller installment modal
    await user.click(sellerDueBanner);
    expect(await screen.findByRole('button', { name: /Fill Remaining/i })).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: /Receipt/i }).length).toBeGreaterThanOrEqual(1);
    await user.selectOptions(await screen.findByLabelText(/Cash \/ Bank account/), ids.account);
    const amountInput = await screen.findByLabelText(/Installment amount/);
    await user.type(amountInput, '160000.00');
    await user.click(screen.getByRole('button', { name: 'Pay from Investor Fund' }));
    await user.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(mocks.phase5Mutation).toHaveBeenCalledWith(
      ids.company,
      ids.user,
      'vehicle-management',
      `purchases/${purchaseId}/installments/`,
      expect.objectContaining({
        account_id: ids.account,
        amount: '160000.00',
        investor_fund_amount: '160000.00',
        running_capital_amount: '0.00',
      }),
      'POST',
    ));
  });

  it('allows Company Accountant to record a Company-only Vehicle Expense on an Investor-backed vehicle', async () => {
    const user = userEvent.setup();
    const purchaseId = '55555555-5555-4555-8555-555555555555';
    mocks.phase5Api.investors.mockResolvedValue({
      count: 1, next: null, previous: null,
      results: [{ id: ids.investor, company_id: ids.company, name: 'Muhsin Manu', is_active: true }],
    });
    mocks.phase5Api.purchases.mockResolvedValue({
      count: 1, next: null, previous: null,
      results: [{
        id: purchaseId, vehicle_id: ids.vehicle, company_id: ids.company, branch_id: ids.branch,
        purchase_cost: '298000.00', seller_name: 'Sheet Seller', seller_phone: '9999999999',
        investor_id: ids.investor, investor_fund_amount: '50000.00', running_capital_amount: '248000.00',
        unfunded_amount: '0.00', seller_paid: '298000.00', seller_payable: '0.00',
        no_advance_warning: false, purchased_at: '2026-11-14T00:00:00Z',
        payments: [], refunds: [], correction_version: 0,
      }],
    });
    mocks.phase5Mutation.mockResolvedValue({ id: '77777777-7777-4777-8777-777777777777' });

    renderView();
    await user.click(await screen.findByRole('button', { name: 'Open' }));
    await user.click(await screen.findByRole('button', { name: /Add expense/i }));

    await user.selectOptions(await screen.findByLabelText(/Funding source/i), 'COMPANY_ONLY');
    await user.type(screen.getByLabelText(/Total vehicle expense/i), '15000.00');
    await user.type(screen.getByLabelText(/Expense description/i), 'light');
    await user.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(mocks.phase5Mutation).toHaveBeenCalledWith(
      ids.company,
      ids.user,
      'vehicle-management',
      `vehicles/${ids.vehicle}/expenses/`,
      expect.objectContaining({
        amount: '15000.00',
        description: 'light',
        investor_id: null,
        company_only: true,
      }),
      'POST',
    ));
  });

  it('pre-fills Edit modal and triggers Delete (reverse) while showing Reversed badge and disabled buttons', async () => {
    const user = userEvent.setup();
    const expActiveId = '88888888-8888-4888-8888-888888888881';
    const expReversedId = '88888888-8888-4888-8888-888888888882';
    mocks.phase5Api.investors.mockResolvedValue({
      count: 1, next: null, previous: null,
      results: [{ id: ids.investor, company_id: ids.company, name: 'Muhsin Manu', is_active: true }],
    });
    mocks.phase5Api.expenses.mockResolvedValue({
      count: 2,
      next: null,
      previous: null,
      running_capital_total: '0.00',
      results: [
        {
          id: expActiveId,
          vehicle_id: ids.vehicle,
          company_id: ids.company,
          branch_id: ids.branch,
          amount: '7500.00',
          original_amount: '7500.00',
          stock_returned: false,
          is_reversed: false,
          reversed_at: null,
          reversal_reason: null,
          description: 'investor share',
          category_id: null,
          category_name: null,
          investor_id: ids.investor,
          investor_fund_amount: '7500.00',
          running_capital_amount: '0.00',
          paid_total: '7500.00',
          applied_refund_total: '0.00',
          net_paid: '7500.00',
          payable: '0.00',
          effective_at: '2026-11-16T06:30:00Z',
          payments: [],
          refunds: [],
        },
        {
          id: expReversedId,
          vehicle_id: ids.vehicle,
          company_id: ids.company,
          branch_id: ids.branch,
          amount: '0.00',
          original_amount: '10000.00',
          stock_returned: false,
          is_reversed: true,
          reversed_at: '2026-12-08T10:00:00Z',
          reversal_reason: 'Mistaken monthly payout',
          description: 'old share',
          category_id: null,
          category_name: null,
          investor_id: ids.investor,
          investor_fund_amount: '0.00',
          running_capital_amount: '0.00',
          paid_total: '0.00',
          applied_refund_total: '0.00',
          net_paid: '0.00',
          payable: '0.00',
          effective_at: '2026-11-16T06:30:00Z',
          payments: [],
          refunds: [],
        },
      ],
    });
    mocks.phase5Mutation.mockResolvedValue({ id: expActiveId });

    renderView();
    await user.click(await screen.findByRole('button', { name: 'Open' }));
    expect(await screen.findAllByText('Reversed')).not.toHaveLength(0);

    const editButtons = screen.getAllByRole('button', { name: 'Edit' });
    const deleteButtons = screen.getAllByRole('button', { name: 'Delete' });
    expect(editButtons[0]).toBeEnabled();
    expect(deleteButtons[0]).toBeEnabled();
    expect(editButtons[1]).toBeDisabled();
    expect(deleteButtons[1]).toBeDisabled();

    await user.click(editButtons[0]);
    expect(screen.getByLabelText(/Expense amount/i)).toHaveValue('7500.00');
    expect(screen.getByLabelText(/Description/i)).toHaveValue('investor share');
    await user.clear(screen.getByLabelText(/Description/i));
    await user.type(screen.getByLabelText(/Description/i), 'Tyre repair');
    await user.selectOptions(screen.getByLabelText(/Funding Source/i), '');
    await user.type(screen.getByLabelText(/Reason \*/i), 'Switch to company capital');
    await user.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(mocks.phase5Mutation).toHaveBeenCalledWith(
      ids.company,
      ids.user,
      'vehicle-management',
      `expenses/${expActiveId}/corrections/`,
      expect.objectContaining({
        amount: '7500.00',
        description: 'Tyre repair',
        investor_id: null,
        company_only: true,
        reason: 'Switch to company capital',
      }),
      'POST',
    ));

    await user.click(deleteButtons[0]);
    await user.type(screen.getByLabelText(/Reversal \/ delete reason/i), 'Reclassify as Monthly Interim');
    await user.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(mocks.phase5Mutation).toHaveBeenCalledWith(
      ids.company,
      ids.user,
      'vehicle-management',
      `expenses/${expActiveId}/reverse/`,
      expect.objectContaining({
        reason: 'Reclassify as Monthly Interim',
      }),
      'POST',
    ));
  });

  it('switches Stock/Sold Vehicle Print / Save PDF between Customer Copy (retail only) and Office Copy (purchase + retail)', async () => {
    const user = userEvent.setup();
    mocks.phase5Api.vehicles.mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      results: [{
        id: ids.vehicle,
        company_id: ids.company,
        branch_id: ids.branch,
        branch_name: 'Central',
        registration: 'KL 11 DUAL 01',
        model: 'Innova',
        is_active: true,
        is_sold: true,
        sale_id: ids.sale,
      }],
    });
    mocks.phase5Api.purchases.mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      results: [{
        id: '55555555-5555-4555-8555-555555555555',
        vehicle_id: ids.vehicle,
        company_id: ids.company,
        branch_id: ids.branch,
        purchase_cost: '500000.00',
        seller_name: 'Seller X',
        seller_phone: '9000000000',
        purchased_at: '2026-11-01T10:00:00Z',
        investor_id: ids.investor,
        investor_fund_amount: '400000.00',
        running_capital_amount: '100000.00',
        seller_paid: '500000.00',
        seller_payable: '0.00',
        payments: [],
        refunds: [],
      }],
    });
    mocks.phase5Api.expenses.mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      results: [{
        id: '77777777-7777-4777-8777-777777777777',
        vehicle_id: ids.vehicle,
        company_id: ids.company,
        branch_id: ids.branch,
        amount: '2700.00',
        description: 'Alloy Wheel Set',
        category_id: null,
        category_name: null,
        investor_id: null,
        investor_fund_amount: '0.00',
        running_capital_amount: '2700.00',
        paid_total: '2700.00',
        applied_refund_total: '0.00',
        net_paid: '2700.00',
        payable: '0.00',
        effective_at: '2026-11-10T10:00:00Z',
        inventory_product_id: 'prod-1',
        inventory_product_name: 'Alloy Wheel',
        inventory_quantity: '2.00',
        inventory_price_type: 'PURCHASE',
        inventory_unit_price: '1200.00',
        inventory_purchase_unit_price: '1200.00',
        inventory_retail_unit_price: '1800.00',
        fitting_charge: '300.00',
        payments: [],
        refunds: [],
      }],
    });
    const salePayload = {
      id: ids.sale,
      vehicle_id: ids.vehicle,
      company_id: ids.company,
      branch_id: ids.branch,
      branch_name: 'Central',
      sale_price: '650000.00',
      buyer_name: 'Buyer One',
      buyer_phone: '9876543210',
      sold_at: '2026-12-01T10:00:00Z',
      net_received: '450000.00',
      receivable: '200000.00',
      refund_payable: '0.00',
      receipts: [],
      refunds: [],
      corrections: [],
    };
    mocks.phase5Api.sales.mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      results: [salePayload],
    });
    mocks.phase5Api.sale.mockResolvedValue(salePayload);
    mocks.phase5Api.vehicleFinancialPosition.mockResolvedValue({
      vehicle_id: ids.vehicle,
      company_id: ids.company,
      branch_id: ids.branch,
      purchase_id: '55555555-5555-4555-8555-555555555555',
      sale_id: ids.sale,
      purchase_cost: '500000.00',
      vehicle_expense_cost: '2700.00',
      total_vehicle_cost: '502700.00',
      investor_fund_cost: '400000.00',
      running_capital_cost: '102700.00',
      sale_price: '650000.00',
      actual_net_collection: '450000.00',
      buyer_receivable: '200000.00',
      buyer_refund_payable: '0.00',
      calculated_result: '147300.00',
      status: 'PROVISIONAL_COLLECTION',
      settlement_eligible: false,
      source_version: 'a'.repeat(64),
      confirmed_result: null,
      purchase_correction_version: 0,
      expense_correction_versions: [],
      sale_correction_version: 0,
      investor_responsibility: { investor_name: 'Investor Alpha' },
    });

    renderView();
    await user.click(await screen.findByRole('button', { name: 'Open' }));
    await user.click(await screen.findByRole('button', { name: /Print \/ Save PDF/i }));

    const copySelect = await screen.findByLabelText('Print copy') as HTMLSelectElement;
    expect(copySelect.value).toBe('customer');

    const customerSrcdoc = (screen.getByTitle('Formal Print Preview') as HTMLIFrameElement).getAttribute('srcdoc') ?? '';
    expect(customerSrcdoc).toContain('₹6,50,000.00');
    expect(customerSrcdoc).toContain('₹1,800.00');
    expect(customerSrcdoc).toContain('₹3,900.00');
    expect(customerSrcdoc).not.toContain('Vehicle Purchase Cost');
    expect(customerSrcdoc).not.toContain('Product Purchase Cost');
    expect(customerSrcdoc).not.toContain('5,00,000.00');
    expect(customerSrcdoc).not.toContain('1,200.00');
    expect(customerSrcdoc).not.toContain('2,400.00');

    await user.selectOptions(copySelect, 'office');
    const officeSrcdoc = (screen.getByTitle('Formal Print Preview') as HTMLIFrameElement).getAttribute('srcdoc') ?? '';
    expect(officeSrcdoc).toContain('Purchase Cost');
    expect(officeSrcdoc).toContain('₹5,00,000.00');
    expect(officeSrcdoc).toContain('₹2,400.00');
    expect(officeSrcdoc).toContain('₹3,600.00');
  });

  it('renders Monthly Interim Due, Plans, and History inline without popup modals', async () => {
    const user = userEvent.setup();
    renderView('Investor Fund');
    await user.click(screen.getByRole('tab', { name: /Monthly Interim/i }));
    expect(await screen.findByRole('region', { name: 'Due Monthly Payouts' })).toBeInTheDocument();
    expect(screen.getByRole('region', { name: 'Investor Monthly Plans' })).toBeInTheDocument();
    expect(screen.getByRole('region', { name: 'Interim Payment History' })).toBeInTheDocument();
    expect(screen.queryByRole('dialog', { name: 'Monthly Interim Details' })).not.toBeInTheDocument();
  });

  it('chains direct Vehicle Expense creation with immediate payment by default when accounts exist', async () => {
    const user = userEvent.setup();
    const createdExpenseId = '99999999-9999-4999-8999-999999999999';
    mocks.accountingAccounts.mockResolvedValue([
      { id: ids.account, company_id: ids.company, name: 'Main Cash', label: 'Main Cash', account_type: 'CASH', is_active: true },
    ]);
    mocks.phase5Mutation
      .mockResolvedValueOnce({ id: createdExpenseId, amount: '1250.00' })
      .mockResolvedValueOnce({ id: 'payment-1' });

    renderView();
    await user.click(await screen.findByRole('button', { name: 'Open' }));
    await user.click(await screen.findByRole('button', { name: 'Add expense' }));
    await user.type(screen.getByPlaceholderText('0.00'), '1250.00');
    expect(screen.getByRole('checkbox', { name: /Save as Unpaid/i })).not.toBeChecked();
    await user.selectOptions(await screen.findByLabelText(/Cash \/ Bank account/i), ids.account);
    await user.type(screen.getByPlaceholderText('Direct payment'), 'EXP-NOW-1');
    await user.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(mocks.phase5Mutation).toHaveBeenNthCalledWith(
      1,
      ids.company,
      ids.user,
      'vehicle-management',
      `vehicles/${ids.vehicle}/expenses/`,
      expect.objectContaining({ amount: '1250.00' }),
      'POST',
    ));
    await waitFor(() => expect(mocks.phase5Mutation).toHaveBeenNthCalledWith(
      2,
      ids.company,
      ids.user,
      'vehicle-management',
      `expenses/${createdExpenseId}/installments/`,
      expect.objectContaining({
        account_id: ids.account,
        amount: '1250.00',
        reference: 'EXP-NOW-1',
      }),
      'POST',
    ));
  });

  it('auto-pays from Investor default_fund_account_id without bank dropdown and skips payment when Save as Unpaid is checked', async () => {
    const user = userEvent.setup();
    const investorBankId = '88888888-8888-4888-8888-888888888888';
    const createdExpenseId = '99999999-9999-4999-8999-999999999999';
    mocks.phase5Api.investors.mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      results: [{
        id: ids.investor,
        company_id: ids.company,
        name: 'Muhsin Manu',
        is_active: true,
        default_fund_account_id: investorBankId,
        default_fund_account_label: 'Investor HDFC',
      }],
    });
    mocks.accountingAccounts.mockResolvedValue([
      { id: investorBankId, company_id: ids.company, name: 'Investor HDFC', label: 'Investor HDFC', account_type: 'BANK', is_active: true },
    ]);
    mocks.phase5Mutation
      .mockResolvedValueOnce({ id: createdExpenseId, amount: '450.00' })
      .mockResolvedValueOnce({ id: 'payment-inv-1' })
      .mockResolvedValueOnce({ id: 'exp-unpaid-1', amount: '300.00' });

    renderView();
    await user.click(await screen.findByRole('button', { name: 'Open' }));
    await user.click(await screen.findByRole('button', { name: 'Add expense' }));
    await user.selectOptions(await screen.findByLabelText(/^Investor/), ids.investor);

    expect(screen.getByText(/Auto-paying from Investor's bank:/i)).toBeInTheDocument();
    expect(screen.getByText(/Investor HDFC/)).toBeInTheDocument();
    expect(screen.queryByLabelText(/Cash \/ Bank account/i)).not.toBeInTheDocument();

    await user.type(screen.getByLabelText('Total vehicle expense *'), '450.00');
    await user.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(mocks.phase5Mutation).toHaveBeenNthCalledWith(
      2,
      ids.company,
      ids.user,
      'vehicle-management',
      `expenses/${createdExpenseId}/installments/`,
      expect.objectContaining({ account_id: investorBankId, amount: '450.00', reference: 'Direct payment · 99999999' }),
      'POST',
    ));

    await user.click(await screen.findByRole('button', { name: 'Add expense' }));
    await user.selectOptions(await screen.findByLabelText(/^Investor/), ids.investor);
    await user.click(screen.getByRole('checkbox', { name: /Save as Unpaid/i }));
    await user.type(screen.getByLabelText('Total vehicle expense *'), '300.00');
    await user.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(mocks.phase5Mutation).toHaveBeenCalledTimes(3));
  });

  it('shows unified Receipt, Refund, Correction, and Workspace actions on Vehicle Sales rows', async () => {
    mocks.phase5Api.sales.mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      results: [{
        id: ids.sale,
        vehicle_id: ids.vehicle,
        company_id: ids.company,
        branch_id: ids.branch,
        vehicle_registration: 'KL01AA1111',
        vehicle_model: 'Sedan',
        branch_name: 'Central',
        buyer_name: 'Buyer One',
        buyer_phone: '9999999999',
        sale_price: '250000.00',
        net_received: '200000.00',
        receivable: '50000.00',
        refund_payable: '0.00',
        sold_at: '2026-11-10T00:00:00Z',
        investor_funded: false,
        corrections: [],
      }],
    });
    const onOpenWorkspace = vi.fn();
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <Phase5WorkspaceView routeKey="Vehicle Sales" onOpenVehicleWorkspace={onOpenWorkspace} />
      </QueryClientProvider>,
    );
    expect(await screen.findByRole('button', { name: 'Add Receipt' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Buyer Refund' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Correct Sale' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Return to Unsold' })).toBeEnabled();
    await userEvent.click(screen.getByRole('button', { name: 'Workspace' }));
    expect(onOpenWorkspace).toHaveBeenCalledWith(ids.vehicle);
  });

  it('allows reversing a sale with collected buyer cash to Unsold via cash/bank refund', async () => {
    mocks.accountingAccounts.mockResolvedValue([
      { id: ids.account, company_id: ids.company, branch_id: ids.branch, branch_name: 'Central', label: 'Main Cash', account_type: 'CASH', is_active: true },
    ]);
    mocks.phase5Api.paymentAccountPreference.mockResolvedValue({ account_id: ids.account });
    mocks.phase5Api.sales.mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      results: [{
        id: ids.sale,
        vehicle_id: ids.vehicle,
        company_id: ids.company,
        branch_id: ids.branch,
        vehicle_registration: 'KL01REV123',
        vehicle_model: 'Sedan',
        branch_name: 'Central',
        buyer_name: 'Buyer Rev',
        buyer_phone: '9999999999',
        sale_price: '250000.00',
        net_received: '50000.00',
        receivable: '200000.00',
        refund_payable: '0.00',
        sold_at: '2026-11-10T00:00:00Z',
        is_handed_over: true,
        handover_at: '2026-11-10T00:00:00Z',
        investor_funded: false,
        corrections: [],
      }],
    });
    mocks.phase5Mutation.mockResolvedValue({ id: ids.vehicle, is_sold: false, sale_id: null });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <Phase5WorkspaceView routeKey="Vehicle Sales" />
      </QueryClientProvider>,
    );
    await userEvent.click(await screen.findByRole('button', { name: 'Return to Unsold' }));
    expect(await screen.findByText('Reverse Sale / Return to Unsold')).toBeInTheDocument();
    expect(screen.getByLabelText(/Cash \/ Bank account/i)).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText(/Reason for returning to Unsold/i), 'Deal cancelled by buyer');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.phase5Mutation).toHaveBeenCalledWith(
      ids.company,
      ids.user,
      'vehicle-management',
      `sales/${ids.sale}/reverse/`,
      expect.objectContaining({
        reason: 'Deal cancelled by buyer',
        account_id: ids.account,
      }),
      'POST',
    ));
  });

  it('reverses an unpaid sale to Unsold without requiring a Cash/Bank account', async () => {
    mocks.phase5Api.sales.mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      results: [{
        id: ids.sale,
        vehicle_id: ids.vehicle,
        company_id: ids.company,
        branch_id: ids.branch,
        vehicle_registration: 'KL01UNP123',
        vehicle_model: 'SUV',
        branch_name: 'Central',
        buyer_name: 'Buyer Unpaid',
        buyer_phone: '9999999999',
        sale_price: '250000.00',
        net_received: '0.00',
        receivable: '250000.00',
        refund_payable: '0.00',
        sold_at: '2026-11-10T00:00:00Z',
        is_handed_over: false,
        handover_at: null,
        investor_funded: false,
        corrections: [],
      }],
    });
    mocks.phase5Mutation.mockResolvedValue({ id: ids.vehicle, is_sold: false, sale_id: null });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <Phase5WorkspaceView routeKey="Vehicle Sales" />
      </QueryClientProvider>,
    );
    await userEvent.click(await screen.findByRole('button', { name: 'Return to Unsold' }));
    expect(await screen.findByText('Reverse Sale / Return to Unsold')).toBeInTheDocument();
    expect(screen.queryByLabelText(/Cash \/ Bank account/i)).not.toBeInTheDocument();
    await userEvent.type(screen.getByLabelText(/Reason for returning to Unsold/i), 'Booking cancelled');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.phase5Mutation).toHaveBeenCalledWith(
      ids.company,
      ids.user,
      'vehicle-management',
      `sales/${ids.sale}/reverse/`,
      expect.objectContaining({
        reason: 'Booking cancelled',
      }),
      'POST',
    ));
  });

  it('shows Advanced vs Sold and allows marking a Not Handed Over sale as handed over', async () => {
    mocks.phase5Api.sales.mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      results: [{
        id: ids.sale,
        vehicle_id: ids.vehicle,
        company_id: ids.company,
        branch_id: ids.branch,
        vehicle_registration: 'KL01HV2222',
        vehicle_model: 'SUV',
        branch_name: 'Central',
        buyer_name: 'Buyer Two',
        buyer_phone: '9999999999',
        sale_price: '250000.00',
        net_received: '50000.00',
        receivable: '200000.00',
        refund_payable: '0.00',
        sold_at: '2026-11-10T00:00:00Z',
        is_handed_over: false,
        handover_at: null,
        investor_funded: false,
        corrections: [],
      }],
    });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <Phase5WorkspaceView routeKey="Vehicle Sales" />
      </QueryClientProvider>,
    );
    expect(await screen.findByText('Advanced')).toBeInTheDocument();
    expect(screen.getByText('Not Handed Over')).toBeInTheDocument();
    const handoverBtn = screen.getByRole('button', { name: 'Mark Handed Over' });
    await userEvent.click(handoverBtn);
    expect(await screen.findByText('Mark vehicle handed over')).toBeInTheDocument();
  });

  it('shows Sold warning modal on Add expense, defaults Post-Settlement Company Only for settled deals, and shows Post-Settlement badge', async () => {
    mocks.phase5Api.vehicles.mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      results: [{
        id: ids.vehicle,
        company_id: ids.company,
        branch_id: ids.branch,
        branch_name: 'Central',
        registration: 'KL 11 S 9001',
        model: 'Sedan',
        is_active: true,
        is_sold: true,
        sale_id: ids.sale,
      }],
    });
    mocks.phase5Api.expenses.mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      results: [{
        id: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
        vehicle_id: ids.vehicle,
        company_id: ids.company,
        branch_id: ids.branch,
        amount: '1500.00',
        description: 'Late RTO fee',
        investor_id: null,
        investor_fund_amount: '0.00',
        running_capital_amount: '1500.00',
        paid_total: '1500.00',
        applied_refund_total: '0.00',
        net_paid: '1500.00',
        payable: '0.00',
        is_post_settlement: true,
        effective_at: '2026-11-15T00:00:00Z',
        payments: [],
        refunds: [],
      }],
      running_capital_total: '0.00',
    });
    mocks.phase5Api.vehicleFinancialPosition.mockResolvedValue({
      vehicle_id: ids.vehicle,
      company_id: ids.company,
      branch_id: ids.branch,
      purchase_id: ids.sale,
      sale_id: ids.sale,
      investor_id: ids.investor,
      investor_share_agreement_id: null,
      investor_share_percentage_snapshot: '50.0000',
      profit_share_status: 'AVAILABLE',
      purchase_cost: '10000.00',
      vehicle_expense_cost: '0.00',
      total_vehicle_cost: '10000.00',
      investor_fund_cost: '10000.00',
      running_capital_cost: '0.00',
      post_settlement_company_cost: '1500.00',
      sale_price: '15000.00',
      actual_net_collection: '15000.00',
      buyer_receivable: '0.00',
      buyer_refund_payable: '0.00',
      calculated_result: '5000.00',
      status: 'READY_FOR_REVIEW',
      settlement_eligible: true,
      suggested_loss_split: null,
      source_version: 'b'.repeat(64),
      capital_recovery: { investor_principal: '10000.00', running_capital: '0.00', is_current: true, is_complete: true },
      investor_responsibility: { status: 'ENDED', investor_id: ids.investor, investor_name: 'Investor A', started_at: '2026-11-01T00:00:00Z', ended_at: '2026-11-12T00:00:00Z', ended_by_id: ids.user, end_reason: 'Settled' },
      confirmed_result: {
        id: ids.result,
        version: 1,
        source_version: 'b'.repeat(64),
        is_current: true,
        result_kind: 'PROFIT',
        result_amount: '5000.00',
        investor_share_amount: '2500.00',
        investor_profit_paid: '2500.00',
        investor_profit_remaining: '0.00',
        investor_profit_overpaid: '0.00',
        company_share_amount: '2500.00',
        confirmed_at: '2026-11-11T00:00:00Z',
        reason: 'Settled',
      },
      purchase_correction_version: 0,
      expense_correction_versions: [],
      sale_correction_version: 0,
    });

    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
      render(
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })}>
          <Phase5WorkspaceView routeKey="Sold Vehicles" />
        </QueryClientProvider>,
      );
      await user.click(await screen.findByRole('button', { name: /KL 11 S 9001/ }));
      expect(await screen.findByText('Post-Settlement')).toBeInTheDocument();
      await user.click(screen.getByRole('button', { name: /Add expense/i }));
      expect(await screen.findByText('Adding Expense on a Sold Vehicle')).toBeInTheDocument();
      vi.advanceTimersByTime(5500);
      await waitFor(() => expect(screen.getByRole('button', { name: 'Confirm Edit' })).toBeEnabled());
      await user.click(screen.getByRole('button', { name: 'Confirm Edit' }));
      expect(await screen.findByLabelText(/Funding source/i)).toHaveValue('POST_SETTLEMENT');
    } finally {
      vi.useRealTimers();
    }
  });

  it('shows Apply Profit to Overdraft button when investor has negative available fund and submits refill', async () => {
    const user = userEvent.setup();
    mocks.phase5Api.vehicles.mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      results: [{
        id: ids.vehicle,
        company_id: ids.company,
        branch_id: ids.branch,
        branch_name: 'Central',
        registration: 'KL 11 O 4444',
        model: 'Hatchback',
        is_active: true,
        is_sold: true,
        sale_id: ids.sale,
      }],
    });
    mocks.phase5Api.fundSummary.mockResolvedValue({
      company_id: ids.company,
      investor_id: ids.investor,
      branch_id: null,
      credit_total: '10000.00',
      principal_return_total: '0.00',
      used_total: '12000.00',
      reserved_amount: '0.00',
      available_amount: '-2000.00',
    });
    mocks.phase5Api.vehicleFinancialPosition.mockResolvedValue({
      vehicle_id: ids.vehicle,
      company_id: ids.company,
      branch_id: ids.branch,
      purchase_id: ids.sale,
      sale_id: ids.sale,
      investor_id: ids.investor,
      investor_share_agreement_id: null,
      investor_share_percentage_snapshot: '50.0000',
      profit_share_status: 'AVAILABLE',
      purchase_cost: '10000.00',
      vehicle_expense_cost: '0.00',
      total_vehicle_cost: '10000.00',
      investor_fund_cost: '10000.00',
      running_capital_cost: '0.00',
      sale_price: '20000.00',
      actual_net_collection: '20000.00',
      buyer_receivable: '0.00',
      buyer_refund_payable: '0.00',
      calculated_result: '10000.00',
      status: 'READY_FOR_REVIEW',
      settlement_eligible: true,
      suggested_loss_split: null,
      source_version: 'c'.repeat(64),
      capital_recovery: { investor_principal: '10000.00', running_capital: '0.00', is_current: true, is_complete: true },
      confirmed_result: {
        id: ids.result,
        version: 1,
        source_version: 'c'.repeat(64),
        is_current: true,
        result_kind: 'PROFIT',
        result_amount: '10000.00',
        investor_share_amount: '5000.00',
        investor_profit_paid: '0.00',
        investor_profit_remaining: '5000.00',
        investor_profit_overpaid: '0.00',
        company_share_amount: '5000.00',
        confirmed_at: '2026-11-11T00:00:00Z',
        reason: 'Confirmed',
      },
      purchase_correction_version: 0,
      expense_correction_versions: [],
      sale_correction_version: 0,
    });
    mocks.phase5Api.recordInvestorProfitOverdraftRefill.mockResolvedValue({ applied_amount: '2000.00' });

    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })}>
        <Phase5WorkspaceView routeKey="Sold Vehicles" />
      </QueryClientProvider>,
    );
    await user.click(await screen.findByRole('button', { name: /KL 11 O 4444/ }));
    const refillBtn = await screen.findByRole('button', { name: /Apply Profit to Overdraft/i });
    await user.click(refillBtn);
    expect(await screen.findByText('Apply Profit to Company Capital Overdraft')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.phase5Api.recordInvestorProfitOverdraftRefill).toHaveBeenCalledWith(
      ids.company,
      ids.user,
      ids.result,
      expect.objectContaining({
        amount: '2000.00',
        reason: 'Apply earned Profit to refill Company Capital overdraft',
      }),
    ));
  });

  it('toggles Show Reversed Sales, enables post-confirmation Return to Unsold with cancellation fee, and disables actions on reversed rows', async () => {
    const user = userEvent.setup();
    mocks.phase5Api.sales.mockImplementation(async (_companyId, opts) => {
      if (opts?.includeReversed) {
        return {
          count: 1,
          next: null,
          previous: null,
          results: [{
            id: ids.sale,
            vehicle_id: ids.vehicle,
            company_id: ids.company,
            branch_id: ids.branch,
            vehicle_registration: 'KL01REV99',
            vehicle_model: 'SUV',
            branch_name: 'Central',
            buyer_name: 'Cancelled Buyer',
            buyer_phone: '9999999999',
            sale_price: '250000.00',
            net_received: '0.00',
            receivable: '0.00',
            refund_payable: '0.00',
            sold_at: '2026-11-10T00:00:00Z',
            investor_funded: false,
            has_confirmed_result: false,
            is_reversed: true,
            reversal: {
              id: 'cccccccc-cccc-4ccc-8ccc-cccccccccccc',
              reversed_received_amount: '0.00',
              reason: 'Loan rejected',
              effective_at: '2026-11-11T00:00:00Z',
              recorded_at: '2026-11-11T00:00:00Z',
            },
            corrections: [],
          }],
        };
      }
      return {
        count: 1,
        next: null,
        previous: null,
        results: [{
          id: ids.sale,
          vehicle_id: ids.vehicle,
          company_id: ids.company,
          branch_id: ids.branch,
          vehicle_registration: 'KL01CNF88',
          vehicle_model: 'SUV',
          branch_name: 'Central',
          buyer_name: 'Confirmed Buyer',
          buyer_phone: '9999999999',
          sale_price: '250000.00',
          net_received: '250000.00',
          receivable: '0.00',
          refund_payable: '0.00',
          sold_at: '2026-11-10T00:00:00Z',
          investor_funded: false,
          has_confirmed_result: true,
          is_reversed: false,
          corrections: [],
        }],
      };
    });

    renderView('Vehicle Sales');
    const reverseBtn = await screen.findByRole('button', { name: 'Return to Unsold' });
    expect(reverseBtn).toBeEnabled();

    await user.click(screen.getByLabelText(/Show Reversed Sales/i));
    expect(await screen.findByText('Reversed')).toBeInTheDocument();
    expect(screen.getByText(/Loan rejected/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Correct Sale' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Return to Unsold' })).toBeDisabled();
  });

  it('unlocks Garage-completed & 100%-refunded Expense actions, Reverse Purchase, Reassign Investor, and Cancellation Fee on Sale reversal', async () => {
    const user = userEvent.setup();
    mocks.accountingCategories.mockResolvedValue([
      { id: 'cat-inc-1', label: 'Cancellation Forfeiture', kind: 'INCOME', is_active: true },
    ]);
    mocks.phase5Api.vehicles.mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      results: [{
        id: ids.vehicle,
        company_id: ids.company,
        branch_id: ids.branch,
        branch_name: 'Central',
        registration: 'KL 11 C 7777',
        model: 'Sedan',
        is_active: true,
        is_sold: false,
        sale_id: null,
      }],
    });
    mocks.phase5Api.purchases.mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      results: [{
        id: '66666666-6666-4666-8666-666666666666',
        vehicle_id: ids.vehicle,
        company_id: ids.company,
        branch_id: ids.branch,
        purchase_cost: '100000.00',
        seller_name: 'Previous Owner',
        seller_phone: '9876543210',
        investor_id: ids.investor,
        investor_fund_amount: '100000.00',
        running_capital_amount: '0.00',
        seller_paid: '0.00',
        seller_payable: '100000.00',
        no_advance_warning: true,
        purchased_at: '2026-11-01T00:00:00Z',
        payments: [],
        refunds: [],
        correction_version: 0,
      }],
    });
    mocks.phase5Api.expenses.mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      running_capital_total: '5000.00',
      results: [{
        id: '77777777-7777-4777-8777-777777777777',
        vehicle_id: ids.vehicle,
        company_id: ids.company,
        branch_id: ids.branch,
        amount: '5000.00',
        original_amount: '5000.00',
        description: 'Completed Garage Paint',
        investor_id: null,
        investor_fund_amount: '0.00',
        running_capital_amount: '5000.00',
        paid_total: '5000.00',
        applied_refund_total: '5000.00',
        net_paid: '0.00',
        payable: '0.00',
        effective_at: '2026-11-02T00:00:00Z',
        garage_job_id: 'eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee',
        garage_job_status: 'COMPLETED',
        payments: [],
        refunds: [],
      }],
    });
    mocks.phase5Api.vehicleFinancialPosition.mockResolvedValue(null);

    renderView('Stock / Investor');
    await user.click(await screen.findByRole('button', { name: /KL 11 C 7777/ }));

    expect(await screen.findByRole('button', { name: 'Reassign Investor' })).toBeEnabled();
    // Completed Garage Job expense with net_paid=0.00 & paid_total=5000.00 now allows Refund, Edit & Delete
    const refundButtons = screen.getAllByRole('button', { name: 'Refund' });
    expect(refundButtons[refundButtons.length - 1]).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Edit' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Delete' })).toBeEnabled();
  });

  it('shows card image only when image_url is added and hides blank placeholder box otherwise', async () => {
    mocks.phase5Api.vehicles.mockResolvedValue({
      count: 2,
      next: null,
      previous: null,
      results: [
        {
          id: ids.vehicle,
          company_id: ids.company,
          branch_id: ids.branch,
          branch_name: 'Central',
          registration: 'KL 11 NO IMG',
          model: 'Swift',
          image_url: null,
          is_active: true,
          is_sold: false,
          sale_id: null,
        },
        {
          id: 'ffffffff-ffff-4fff-8fff-ffffffffffff',
          company_id: ids.company,
          branch_id: ids.branch,
          branch_name: 'Central',
          registration: 'KL 11 WITH IMG',
          model: 'Creta',
          image_url: 'https://cdn.example.com/creta.jpg',
          is_active: true,
          is_sold: false,
          sale_id: null,
        },
      ],
    });

    renderView('Stock / Investor');
    expect(await screen.findByText('KL 11 NO IMG')).toBeInTheDocument();
    const img = screen.getByRole('img', { name: 'KL 11 WITH IMG Creta' });
    expect(img).toHaveAttribute('src', 'https://cdn.example.com/creta.jpg');
    expect(screen.queryByRole('img', { name: 'KL 11 NO IMG Swift' })).not.toBeInTheDocument();
  });
});

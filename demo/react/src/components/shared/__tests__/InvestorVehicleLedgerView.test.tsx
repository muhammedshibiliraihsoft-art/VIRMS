import React from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { InvestorVehicleLedgerView } from '../InvestorVehicleLedgerView';
import type { InvestorVehicleLedgerResponse } from '../../../api/phase5Api';

const mockLedger = vi.fn();

vi.mock('../../../api/phase5Api', async () => {
  const actual = await vi.importActual<typeof import('../../../api/phase5Api')>('../../../api/phase5Api');
  return {
    ...actual,
    phase5Api: {
      ...actual.phase5Api,
      investorVehicleLedger: (...args: unknown[]) => mockLedger(...args),
    },
  };
});

const baseResponse: InvestorVehicleLedgerResponse = {
  scope: {
    mode: 'investor',
    investor_id: 'inv-1',
    investor_name: 'MANSOORKA',
    vehicle_id: null,
    vehicle_registration: null,
    vehicle_model: null,
    branch_id: null,
  },
  summary: {
    total_inflow: '500000.00',
    total_outflow: '205000.00',
    net_flow: '295000.00',
    entry_count: 1,
    fund_credited: '500000.00',
    fund_returned: '0.00',
    available_fund: '-25000.00',
    vehicle_count: 1,
    pending_receivable: '50000.00',
    asking_price: null,
  },
  overdraft_refill: {
    available: true,
    overdraft_amount: '25000.00',
    eligible_results: [
      { result_id: 'res-1', vehicle_id: 'veh-1', registration: 'KL 11 C 603', remaining_profit: '40000.00' },
    ],
  },
  vehicles: [
    {
      id: 'veh-1',
      registration: 'KL 11 C 603',
      model: '1994',
      branch_id: 'br-1',
      branch_name: 'Main',
      is_sold: false,
      status: 'IN_STOCK',
      expected_selling_price: '245000.00',
      investor_id: 'inv-1',
      investor_name: 'MANSOORKA',
      sale_price: null,
      pending_receivable: '0.00',
    },
  ],
  count: 1,
  page: 1,
  page_size: 50,
  total_pages: 1,
  results: [
    {
      id: 'sr-1',
      effective_at: '2026-12-20T10:00:00Z',
      category: 'sale_receipt',
      category_label: 'Buyer Receipt',
      direction: 'inflow',
      is_non_cash: false,
      is_commitment_only: false,
      investor_id: 'inv-1',
      investor_name: 'MANSOORKA',
      vehicle_id: 'veh-1',
      vehicle_registration: 'KL 11 C 603',
      vehicle_model: '1994',
      branch_id: 'br-1',
      branch_name: 'Main',
      account_label: 'SBI Bank',
      reference: 'RCPT-1',
      description: 'Buyer payment · Ravi',
      inflow: '50000.00',
      outflow: '0.00',
      source_type: 'sale',
      source_id: 'sale-1',
      available_actions: [
        { key: 'sale_receipt', label: 'Add Receipt', enabled: true },
        { key: 'sale_refund', label: 'Buyer Refund', enabled: false, reason: 'No refund payable.' },
        { key: 'sale_correct', label: 'Correct Sale', enabled: true },
        { key: 'sale_reverse', label: 'Return to Unsold', enabled: true },
      ],
      action_context: { sale_id: 'sale-1', vehicle_id: 'veh-1', receivable: '50000.00' },
    },
  ],
};

function renderLedger(overrides: Partial<React.ComponentProps<typeof InvestorVehicleLedgerView>> = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const props: React.ComponentProps<typeof InvestorVehicleLedgerView> = {
    userId: 'user-1',
    companyId: 'comp-1',
    companyName: 'Mullas Garage',
    branches: [{ id: 'br-1', name: 'Main' }],
    investors: [
      { id: 'inv-1', company_id: 'comp-1', name: 'MANSOORKA', is_active: true },
      { id: 'inv-2', company_id: 'comp-1', name: 'BONE', is_active: true },
    ],
    onRowAction: vi.fn(),
    onOverdraftRefill: vi.fn(),
    onOpenVehicleWorkspace: vi.fn(),
    ...overrides,
  };
  render(
    <QueryClientProvider client={client}>
      <InvestorVehicleLedgerView {...props} />
    </QueryClientProvider>,
  );
  return props;
}

describe('InvestorVehicleLedgerView', () => {
  beforeEach(() => {
    mockLedger.mockReset();
    mockLedger.mockResolvedValue(baseResponse);
  });

  it('cascades Investor -> Vehicle selection and resets stale vehicleId on investor change', async () => {
    const user = userEvent.setup();
    renderLedger();

    await waitFor(() => expect(screen.getByText('Buyer payment · Ravi')).toBeInTheDocument());

    await user.click(screen.getByRole('combobox', { name: 'Filter by Investor' }));
    await user.type(screen.getByPlaceholderText('Search investor...'), 'MANSOOR');
    await user.click(screen.getByRole('option', { name: /MANSOORKA/i }));
    await waitFor(() => expect(mockLedger).toHaveBeenLastCalledWith(
      'comp-1',
      expect.objectContaining({ investorId: 'inv-1', vehicleId: undefined }),
      expect.anything(),
    ));

    await user.click(screen.getByRole('button', { name: 'KL 11 C 603 · IN STOCK' }));
    await waitFor(() => expect(mockLedger).toHaveBeenLastCalledWith(
      'comp-1',
      expect.objectContaining({ investorId: 'inv-1', vehicleId: 'veh-1' }),
      expect.anything(),
    ));

    // Switching Investor resets vehicleId
    await user.click(screen.getByRole('combobox', { name: 'Filter by Investor' }));
    await user.type(screen.getByPlaceholderText('Search investor...'), 'BONE');
    await user.click(screen.getByRole('option', { name: /BONE/i }));
    await waitFor(() => expect(mockLedger).toHaveBeenLastCalledWith(
      'comp-1',
      expect.objectContaining({ investorId: 'inv-2', vehicleId: undefined }),
      expect.anything(),
    ));
  });

  it('renders backend-driven row actions with disabled reasons and overdraft refill trigger', async () => {
    const user = userEvent.setup();
    const props = renderLedger();

    await waitFor(() => expect(screen.getByRole('button', { name: 'Add Receipt' })).toBeInTheDocument());

    const refundBtn = screen.getByRole('button', { name: 'Buyer Refund' });
    expect(refundBtn).toBeDisabled();
    expect(refundBtn).toHaveAttribute('title', 'No refund payable.');

    await user.click(screen.getByRole('button', { name: 'Add Receipt' }));
    expect(props.onRowAction).toHaveBeenCalledWith(
      expect.objectContaining({ id: 'sr-1' }),
      expect.objectContaining({ key: 'sale_receipt', enabled: true }),
    );

    await user.click(screen.getByRole('button', { name: /Apply Profit to Overdraft/i }));
    expect(props.onOverdraftRefill).toHaveBeenCalledWith('res-1', '40000.00', '25000.00');
  });
});

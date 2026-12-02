import React from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { InvestorExitProfitPaymentForm } from '../InvestorExitProfitPaymentForm';
import type { InvestorExitSettlementPosition } from '../../../api/phase5Api';

const ids = {
  company: '11111111-1111-4111-8111-111111111111',
  user: '22222222-2222-4222-8222-222222222222',
  investor: '33333333-3333-4333-8333-333333333333',
  exit: '44444444-4444-4444-8444-444444444444',
  branch: '55555555-5555-4555-8555-555555555555',
  account: '66666666-6666-4666-8666-666666666666',
  pos1: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
  pos2: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
};

const mocks = vi.hoisted(() => ({
  accountingAccounts: vi.fn(),
  phase5Branches: vi.fn(),
  recordInvestorExitProfitPayment: vi.fn(),
}));

vi.mock('../../../api/accountingApi', () => ({
  accountingAccounts: mocks.accountingAccounts,
}));

vi.mock('../../../api/authApi', () => ({
  authApi: {
    phase5Branches: mocks.phase5Branches,
  },
}));

vi.mock('../../../api/phase5Api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../api/phase5Api')>();
  return {
    ...actual,
    phase5Api: {
      ...actual.phase5Api,
      recordInvestorExitProfitPayment: mocks.recordInvestorExitProfitPayment,
    },
  };
});

function buildPosition(): InvestorExitSettlementPosition {
  return {
    investor_id: ids.investor,
    exit_request_id: ids.exit,
    notice_deadline: '2026-01-01T00:00:00Z',
    principal_available: '0.00',
    residual_confirmed_loss: '0.00',
    vehicles: [],
    confirmed_positions: [
      {
        id: ids.pos1,
        kind: 'PAYABLE',
        amount: '500.00',
        source_version: 'a'.repeat(64),
        is_current: true,
        period_start: '2026-01-01',
        period_end: '2026-06-30',
      },
      {
        id: ids.pos2,
        kind: 'PAYABLE',
        amount: '1250.00',
        source_version: 'b'.repeat(64),
        is_current: true,
        period_start: '2026-07-01',
        period_end: '2026-12-31',
      },
    ],
    confirmed_losses: [],
    blockers: [],
    settlement_order: ['PRINCIPAL', 'RESIDUAL_LOSS', 'REMAINING_PROFIT', 'CLOSE'],
    closure_implemented: false,
    source_version: 'c'.repeat(64),
  };
}

describe('InvestorExitProfitPaymentForm', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.accountingAccounts.mockResolvedValue([{ id: ids.account, label: 'Main Bank', is_active: true }]);
    mocks.phase5Branches.mockResolvedValue({ count: 1, next: null, previous: null, results: [{ id: ids.branch, name: 'Central' }] });
    mocks.recordInvestorExitProfitPayment.mockResolvedValue({ id: '99999999-9999-4999-8999-999999999999' });
  });

  it('lets the accountant choose which confirmed PAYABLE period to pay when multiple exist', async () => {
    const user = userEvent.setup();
    const onSaved = vi.fn().mockResolvedValue(undefined);
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });

    render(
      <QueryClientProvider client={queryClient}>
        <InvestorExitProfitPaymentForm
          companyId={ids.company}
          userId={ids.user}
          investorId={ids.investor}
          position={buildPosition()}
          onSaved={onSaved}
        />
      </QueryClientProvider>,
    );

    const periodSelect = await screen.findByLabelText('Exit Profit period');
    expect(screen.getByText(/Pay current confirmed Profit · payable 500\.00/)).toBeInTheDocument();

    await user.selectOptions(periodSelect, ids.pos2);
    expect(screen.getByText(/Pay current confirmed Profit · payable 1250\.00/)).toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText('Exit Profit payment Branch'), ids.branch);
    await user.selectOptions(screen.getByLabelText('Exit Profit Cash / Bank account'), ids.account);
    await user.type(screen.getByLabelText('Exit Profit amount'), '1250.00');
    await user.type(screen.getByLabelText('Exit Profit payment reason'), 'Final period settlement');
    await user.click(screen.getByRole('button', { name: 'Record partial payment' }));

    await waitFor(() =>
      expect(mocks.recordInvestorExitProfitPayment).toHaveBeenCalledWith(
        ids.company,
        ids.user,
        ids.investor,
        ids.exit,
        expect.objectContaining({
          position_id: ids.pos2,
          branch_id: ids.branch,
          account_id: ids.account,
          amount: '1250.00',
          reason: 'Final period settlement',
        }),
      ),
    );
    expect(onSaved).toHaveBeenCalled();
  });
});

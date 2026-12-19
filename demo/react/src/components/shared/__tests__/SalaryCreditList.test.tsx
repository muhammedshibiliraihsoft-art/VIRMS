import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { SalaryCreditList } from '../SalaryCreditList';

const api = vi.hoisted(() => ({
  openSalaryCredits: vi.fn(),
  previewSalaryCreditApplication: vi.fn(),
  applySalaryCredit: vi.fn(),
}));
vi.mock('../../../api/garageApi', () => ({ garageApi: api }));

beforeEach(() => {
  vi.clearAllMocks();
  api.openSalaryCredits.mockResolvedValue({
    count: 1, next: null, previous: null,
    results: [{ id: 'credit', person_id: 'worker', amount: '150.00', source: 'OVERTIME', created_at: '2026-12-18T10:00:00Z' }],
  });
  api.previewSalaryCreditApplication.mockResolvedValue({
    credit_id: 'credit', person_id: 'worker', amount: '150.00', paid_total: '1100.00',
    earned_total: '1150.00', open_credit: '150.00', before_balance: '200.00', after_balance: '50.00', token: 'a'.repeat(64),
  });
  api.applySalaryCredit.mockResolvedValue({
    credit_id: 'credit', person_id: 'worker', applied_amount: '150.00', balance_due: '50.00', open_salary_credit: '0.00',
  });
});

function renderCredits(canApply: boolean) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(<QueryClientProvider client={client}><SalaryCreditList companyId="company" userId="user" personId="worker" canApply={canApply} /></QueryClientProvider>);
}

describe('SalaryCreditList', () => {
  it('shows the balance impact and applies the selected credit only after confirmation', async () => {
    const user = userEvent.setup();
    renderCredits(true);
    await user.click(await screen.findByRole('button', { name: 'Apply to salary' }));
    const dialog = await screen.findByRole('dialog', { name: 'Apply open credit' });
    expect(within(dialog).getByText('₹50.00')).toBeInTheDocument();
    expect(api.applySalaryCredit).not.toHaveBeenCalled();
    await user.click(within(dialog).getByRole('button', { name: 'Confirm' }));
    await waitFor(() => expect(api.applySalaryCredit).toHaveBeenCalledWith('company', 'user', 'worker', 'credit', 'a'.repeat(64)));
  });

  it('keeps the apply action hidden from a read-only viewer', async () => {
    renderCredits(false);
    expect(await screen.findByText(/₹150.00/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Apply to salary' })).not.toBeInTheDocument();
  });
});

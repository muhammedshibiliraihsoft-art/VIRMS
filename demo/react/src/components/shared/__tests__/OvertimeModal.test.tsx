import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { OvertimeModal } from '../OvertimeModal';

const api = vi.hoisted(() => ({
  dailyAttendance: vi.fn(),
  overtimeRate: vi.fn(),
  overtimeEntries: vi.fn(),
  saveOvertime: vi.fn(),
  setOvertimeRate: vi.fn(),
  previewOvertimeCredit: vi.fn(),
}));
vi.mock('../../../api/garageApi', () => ({ garageApi: api }));

const personId = '11111111-1111-4111-8111-111111111111';
const absentId = '22222222-2222-4222-8222-222222222222';

beforeEach(() => {
  vi.clearAllMocks();
  api.dailyAttendance.mockResolvedValue({ results: [
    { person: { id: personId, name: 'Ali', branch_name: 'Main' }, attendance: { status: 'PRESENT' } },
    { person: { id: absentId, name: 'Manu', branch_name: 'Main' }, attendance: { status: 'ABSENT' } },
  ] });
  api.overtimeRate.mockResolvedValue({ person_id: personId, date: '2026-12-18', hourly_rate: '150.00', effective_on: '2026-12-18', version: 1 });
  api.overtimeEntries.mockResolvedValue({ results: [], previous: null, next: null, count: 0 });
  api.saveOvertime.mockResolvedValue({ id: personId, work_date: '2026-12-18', hours: '2.00', hourly_rate: '175.00', version: 1 });
  api.setOvertimeRate.mockResolvedValue({ person_id: personId, date: '2026-12-18', hourly_rate: '175.00', effective_on: '2026-12-18', version: 2 });
});

function renderModal(initialPerson?: { id: string; name: string }, canManageCredit = false) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}><OvertimeModal companyId="company" userId="user" initialPerson={initialPerson} canManageCredit={canManageCredit} onClose={vi.fn()} /></QueryClientProvider>);
}

describe('OvertimeModal', () => {
  it('shows attending workers, prefills the rate and saves an edited rate', async () => {
    const user = userEvent.setup();
    renderModal();
    const dialog = screen.getByRole('dialog', { name: 'Overtime' });
    const worker = await within(dialog).findByRole('combobox', { name: 'Worker' });
    await waitFor(() => expect(worker).not.toBeDisabled());
    await user.click(worker);
    const aliOption = await within(dialog).findByRole('option', { name: /Ali/ });
    expect(within(dialog).queryByRole('option', { name: /Manu/ })).not.toBeInTheDocument();
    await user.click(aliOption);
    expect(within(dialog).queryByRole('spinbutton', { name: 'Overtime hours' })).not.toBeInTheDocument();
    await user.click(await within(dialog).findByRole('button', { name: '+ Add overtime' }));
    const rate = await within(dialog).findByRole('spinbutton', { name: 'Overtime rate per hour' });
    await waitFor(() => expect(rate).toHaveValue(150));
    await user.clear(rate);
    await user.type(rate, '175');
    await user.type(within(dialog).getByRole('spinbutton', { name: 'Overtime hours' }), '2');
    expect(within(dialog).getByText('₹350.00')).toBeInTheDocument();
    await user.click(within(dialog).getByRole('button', { name: 'Save overtime' }));
    await waitFor(() => expect(api.saveOvertime).toHaveBeenCalledWith('company', 'user', personId, expect.objectContaining({
      hours: '2', hourly_rate: '175', expected_version: 0,
    }), undefined));
  });

  it('prevents adding overtime without attendance but permits setting the default rate', async () => {
    const user = userEvent.setup();
    renderModal({ id: absentId, name: 'Manu' });
    expect(await screen.findByText('Mark attendance before adding overtime.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Save overtime' })).not.toBeInTheDocument();
    await user.click(await screen.findByRole('button', { name: 'Change default' }));
    expect(screen.getByRole('button', { name: 'Save default' })).toBeInTheDocument();
  });

  it('reviews previous payments and requires an accountant to choose how to handle extra payment', async () => {
    const user = userEvent.setup();
    const entry = { id: personId, person_id: personId, branch_id: personId, work_date: '2026-12-18', hours: '2.00', hourly_rate: '150.00', earned_amount: '300.00', version: 1, is_void: false, updated_at: '2026-12-18T10:00:00Z' };
    api.overtimeEntries.mockResolvedValue({ results: [entry], previous: null, next: null, count: 1 });
    api.previewOvertimeCredit.mockResolvedValue({
      overtime_id: personId, version: 1, hours: '2.00', hourly_rate: '150.00', is_void: true,
      earned_total: '1100.00', paid_total: '1100.00', open_credit: '0.00', before_balance: '0.00',
      after_balance: '-300.00', additional_credit: '300.00', token: 'a'.repeat(64),
    });
    renderModal({ id: personId, name: 'Ali' }, true);
    await user.click(await screen.findByRole('button', { name: 'Remove' }));
    const review = await screen.findByRole('dialog', { name: 'Review salary before saving' });
    expect(within(review).getByText('₹1100.00')).toBeInTheDocument();
    expect(api.saveOvertime).not.toHaveBeenCalled();
    expect(within(review).getByRole('button', { name: 'Confirm and save' })).toBeDisabled();
    await user.click(within(review).getByRole('radio', { name: 'Keep as open credit' }));
    await user.click(within(review).getByRole('button', { name: 'Confirm and save' }));
    await waitFor(() => expect(api.saveOvertime).toHaveBeenCalledWith(
      'company', 'user', personId,
      expect.objectContaining({ is_void: true, credit_choice: 'OPEN', credit_preview_token: 'a'.repeat(64) }),
      personId,
    ));
  });

  it('shows an owner that an accountant must choose the extra payment treatment', async () => {
    const user = userEvent.setup();
    const entry = { id: personId, person_id: personId, branch_id: personId, work_date: '2026-12-18', hours: '2.00', hourly_rate: '150.00', earned_amount: '300.00', version: 1, is_void: false, updated_at: '2026-12-18T10:00:00Z' };
    api.overtimeEntries.mockResolvedValue({ results: [entry], previous: null, next: null, count: 1 });
    api.previewOvertimeCredit.mockResolvedValue({
      overtime_id: personId, version: 1, hours: '2.00', hourly_rate: '150.00', is_void: true,
      earned_total: '1100.00', paid_total: '1100.00', open_credit: '0.00', before_balance: '0.00',
      after_balance: '-300.00', additional_credit: '300.00', token: 'a'.repeat(64),
    });
    renderModal({ id: personId, name: 'Ali' });
    await user.click(await screen.findByRole('button', { name: 'Remove' }));
    const review = await screen.findByRole('dialog', { name: 'Review salary before saving' });
    expect(within(review).getByText(/Ask an accountant/)).toBeInTheDocument();
    expect(within(review).getByRole('button', { name: 'Confirm and save' })).toBeDisabled();
    expect(api.saveOvertime).not.toHaveBeenCalled();
  });
});

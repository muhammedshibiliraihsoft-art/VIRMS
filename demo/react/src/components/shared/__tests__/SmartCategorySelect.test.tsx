import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { SmartCategorySelect } from '../SmartCategorySelect';
import * as accountingApi from '../../../api/accountingApi';

describe('SmartCategorySelect', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('adds a custom category to the database on Enter and archives an existing one', async () => {
    const user = userEvent.setup();
    const queryClient = new QueryClient();
    const onChange = vi.fn();
    const mutationSpy = vi
      .spyOn(accountingApi, 'accountingMutation')
      .mockImplementation(async (_companyId, _userId, path, method, body) => {
        if (method === 'POST' && path === 'categories/') {
          return {
            id: '44444444-4444-4444-8444-444444444444',
            kind: (body as { kind: accountingApi.AccountingCategoryKind }).kind,
            label: (body as { label: string }).label,
            is_active: true,
          };
        }
        return { id: '33333333-3333-4333-8333-333333333333', is_active: false };
      });

    const categories: accountingApi.AccountingCategory[] = [
      {
        id: '33333333-3333-4333-8333-333333333333',
        kind: 'VEHICLE_EXPENSE',
        label: 'Denting',
        is_active: true,
      },
    ];

    render(
      <QueryClientProvider client={queryClient}>
        <SmartCategorySelect
          companyId="11111111-1111-4111-8111-111111111111"
          userId="22222222-2222-4222-8222-222222222222"
          kind="VEHICLE_EXPENSE"
          label="Expense category"
          categories={categories}
          value=""
          onChange={onChange}
        />
      </QueryClientProvider>
    );

    await user.click(screen.getByRole('button', { name: /Search or type new category/ }));
    expect(screen.getAllByRole('option', { name: 'Denting' }).length).toBeGreaterThan(0);

    // Archive existing category
    await user.click(screen.getByRole('button', { name: 'Remove category Denting' }));
    await waitFor(() =>
      expect(mutationSpy).toHaveBeenCalledWith(
        '11111111-1111-4111-8111-111111111111',
        '22222222-2222-4222-8222-222222222222',
        'categories/33333333-3333-4333-8333-333333333333/',
        'PATCH',
        { is_active: false }
      )
    );

    // Type non-existent category & press Enter to create in DB
    const searchInput = screen.getByPlaceholderText(/Search or type & press Enter/);
    await user.type(searchInput, 'AC Gas Refill{enter}');

    await waitFor(() =>
      expect(mutationSpy).toHaveBeenCalledWith(
        '11111111-1111-4111-8111-111111111111',
        '22222222-2222-4222-8222-222222222222',
        'categories/',
        'POST',
        { kind: 'VEHICLE_EXPENSE', label: 'AC Gas Refill' }
      )
    );
    expect(onChange).toHaveBeenCalledWith('44444444-4444-4444-8444-444444444444', 'AC Gas Refill');
  });
});

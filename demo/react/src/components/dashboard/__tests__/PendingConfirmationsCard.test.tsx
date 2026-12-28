import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { PendingConfirmationsCard } from '../PendingConfirmationsCard';
import type { PendingConfirmationsResponse } from '../../../api/accountingApi';

const mockUsePendingConfirmations = vi.fn();

vi.mock('../../../api/accountingQueries', () => ({
  usePendingConfirmations: (...args: unknown[]) => mockUsePendingConfirmations(...args),
}));

const sampleResponse: PendingConfirmationsResponse = {
  total_count: 2,
  critical_count: 1,
  categories: [
    { code: 'FUND_RECONCILIATION', label: 'Fund Reconciliation', count: 0 },
    { code: 'REFUND_REVIEW', label: 'Buyer Refund Review', count: 0 },
    { code: 'CAPITAL_RECOVERY', label: 'Capital Recovery', count: 1 },
    { code: 'RESULT_CONFIRMATION', label: 'Result Confirmation', count: 0 },
    { code: 'INVESTOR_EXIT', label: 'Investor Exit', count: 0 },
    { code: 'INTERIM_DUE', label: 'Monthly Interim Due', count: 1 },
    { code: 'PROFIT_PAYOUT', label: 'Profit Payout', count: 0 },
    { code: 'GARAGE_BILLING', label: 'Customer Bill / Unpaid', count: 0 },
  ],
  items: [
    {
      id: 'cap-recovery:1',
      category: 'CAPITAL_RECOVERY',
      category_label: 'Capital Recovery',
      priority: 'HIGH',
      title: 'KL11F3708 · Sheet Import',
      subtitle: 'Collected cash pending Capital Recovery confirmation',
      amount: '25000.00',
      branch_id: 'b-1',
      branch_name: 'pandikkad',
      target_route: 'Sold Vehicles',
      target_vehicle_id: 'v-1',
      target_investor_id: null,
      created_at: '2026-12-28T10:00:00Z',
    },
    {
      id: 'interim-due:inv-1:2026-12',
      category: 'INTERIM_DUE',
      category_label: 'Monthly Interim Due',
      priority: 'MEDIUM',
      title: 'MUHSIN MANU',
      subtitle: 'Monthly Interim due for 2026-12',
      amount: '7500.00',
      branch_id: null,
      branch_name: 'All Branches',
      target_route: 'Investor Profit & Interim',
      target_vehicle_id: null,
      target_investor_id: 'inv-1',
      created_at: null,
    },
  ],
};

describe('PendingConfirmationsCard', () => {
  it('turns red when items are pending, filters by category, and fires 1-click navigation', () => {
    mockUsePendingConfirmations.mockReturnValue({
      isSuccess: true,
      isLoading: false,
      isError: false,
      data: sampleResponse,
    });
    const onSelectItem = vi.fn();
    render(<PendingConfirmationsCard onSelectItem={onSelectItem} />);

    const card = screen.getByRole('region', { name: 'Pending Confirmations' });
    expect(card.className).toContain('border-red-400');
    expect(card.className).toContain('bg-red-50');
    expect(screen.getByText('2 pending')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('tab', { name: 'Capital Recovery (1)' }));
    expect(screen.getByText('KL11F3708 · Sheet Import')).toBeInTheDocument();
    expect(screen.queryByText('MUHSIN MANU')).not.toBeInTheDocument();

    fireEvent.click(screen.getByText('KL11F3708 · Sheet Import'));
    expect(onSelectItem).toHaveBeenCalledWith(sampleResponse.items[0]);
  });

  it('shows calm all-confirmed state when total_count is 0', () => {
    mockUsePendingConfirmations.mockReturnValue({
      isSuccess: true,
      isLoading: false,
      isError: false,
      data: { total_count: 0, critical_count: 0, categories: [], items: [] },
    });
    render(<PendingConfirmationsCard onSelectItem={vi.fn()} />);

    const card = screen.getByRole('region', { name: 'Pending Confirmations' });
    expect(card.className).not.toContain('bg-red-50');
    expect(screen.getByText('All confirmed')).toBeInTheDocument();
  });
});

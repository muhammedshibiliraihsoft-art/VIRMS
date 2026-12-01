import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { PrimaryBalanceCard } from '../PrimaryBalanceCard';

it('hides cached account details when the request fails', () => {
  render(<PrimaryBalanceCard accounts={[{ id: '1', label: 'Old bank', account_type: 'BANK', is_active: true, current_balance: '100.00' }]} isLoading={false} hasError onRecordReceipt={() => {}} onNewSale={() => {}} />);
  expect(screen.queryByText('Old bank')).not.toBeInTheDocument();
  expect(screen.getByText('Accounts unavailable')).toBeInTheDocument();
});

it('opens an account details pop-up and navigates to Cash / Bank Accounts', () => {
  const onOpenAccounts = vi.fn();
  render(
    <PrimaryBalanceCard
      accounts={[{ id: '1', label: 'TEST MAIN BANK ACCOUNT', account_type: 'BANK', is_active: true, current_balance: '2500.00' }]}
      isLoading={false}
      hasError={false}
      onRecordReceipt={() => {}}
      onNewSale={() => {}}
      onOpenAccounts={onOpenAccounts}
    />
  );
  fireEvent.click(screen.getByRole('button', { name: /TEST MAIN BANK ACCOUNT/i }));
  expect(screen.getByRole('dialog')).toBeInTheDocument();
  expect(screen.getByText('Bank Account')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: /Go to Cash \/ Bank Accounts/i }));
  expect(onOpenAccounts).toHaveBeenCalledTimes(1);
});

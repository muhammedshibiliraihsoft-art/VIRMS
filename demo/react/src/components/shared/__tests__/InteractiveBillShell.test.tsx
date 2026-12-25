import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { InteractiveBillShell } from '../InteractiveBillShell';

describe('InteractiveBillShell', () => {
  it('applies inline discount and edits an expense row without leaving the bill', async () => {
    const user = userEvent.setup();
    const onApply = vi.fn().mockResolvedValue(undefined);
    const onSaveEdit = vi.fn().mockResolvedValue(undefined);
    const onQuickPrint = vi.fn();

    render(
      <InteractiveBillShell
        title="Sale Bill"
        documentCode="SALE-12345678"
        directionBadge="OUT"
        statusLabel="UNPAID"
        isUnpaid
        metaItems={[
          { label: 'Vehicle', value: 'KL-11-AB-1234 · Swift' },
          { label: 'Buyer', value: 'Rahul' },
        ]}
        allowCopySwitch
        copyMode="customer"
        onCopyModeChange={() => {}}
        paperSize="A5"
        onPaperSizeChange={() => {}}
        rows={[
          {
            id: 'exp-1',
            sn: 1,
            description: 'Front Tyre',
            qty: '1.00',
            rate: '₹3,200.00',
            total: '₹3,200.00',
            canEdit: true,
            editAmount: '3200.00',
            onSaveEdit,
          },
        ]}
        discount={{
          currentDiscount: '0.00',
          currentReason: '',
          currentNetAmount: '3200.00',
          onApply,
        }}
        totals={[
          { label: 'Discount', value: '₹0.00' },
          { label: 'Net', value: '₹3,200.00', emphasize: true },
          { label: 'Due', value: '₹1,200.00', danger: true },
        ]}
        onQuickPrint={onQuickPrint}
        onClose={() => {}}
      />,
    );

    // Inline row edit
    await user.click(screen.getByRole('button', { name: 'Edit Front Tyre' }));
    const amtInput = screen.getByLabelText('Amount');
    await user.clear(amtInput);
    await user.type(amtInput, '3000.00');
    await user.click(screen.getByRole('button', { name: 'Save' }));
    expect(onSaveEdit).toHaveBeenCalledWith({
      amount: '3000.00',
      reason: 'Bill item updated',
    });

    // Inline discount apply
    const discInput = screen.getByLabelText('Discount (₹)');
    await user.clear(discInput);
    await user.type(discInput, '200');
    await user.click(screen.getByRole('button', { name: 'Apply Discount' }));
    expect(onApply).toHaveBeenCalledWith({
      discountAmount: '200.00',
      discountReason: '',
      newNetAmount: '3000.00',
    });
  });

  it('asks "Is this work complete?" with default-ticked handover checkbox on Quick Print', async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn().mockResolvedValue(undefined);
    const onQuickPrint = vi.fn();

    render(
      <InteractiveBillShell
        title="Sale Bill"
        documentCode="SALE-12345678"
        paperSize="A5"
        onPaperSizeChange={() => {}}
        metaItems={[]}
        rows={[]}
        totals={[{ label: 'Net', value: '₹10,000.00' }]}
        onQuickPrint={onQuickPrint}
        printConfirm={{
          hasOpenJob: true,
          jobLabel: 'Mark Stock garage job as Completed',
          hasHandoverPending: true,
          handoverLabel: 'Mark handed over?',
          unpaidWarning: 'Warning: Unpaid balance — ₹2,000.00 due.',
          onConfirm,
        }}
        onClose={() => {}}
      />,
    );

    await user.click(screen.getByRole('button', { name: 'Quick Print' }));
    expect(screen.getByRole('dialog', { name: 'Is this work complete?' })).toBeInTheDocument();
    expect(screen.getByRole('checkbox', { name: 'Mark handed over?' })).toBeChecked();
    expect(screen.getByRole('alert')).toHaveTextContent('Warning: Unpaid balance');

    await user.click(screen.getByRole('button', { name: 'Yes, Update & Print' }));
    expect(onConfirm).toHaveBeenCalledWith({ completeJob: true, markHandedOver: true });
    expect(onQuickPrint).toHaveBeenCalledTimes(1);
  });
});

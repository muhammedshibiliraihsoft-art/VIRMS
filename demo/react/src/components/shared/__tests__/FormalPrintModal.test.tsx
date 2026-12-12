import React from 'react';
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { FormalPrintModal } from '../FormalPrintModal';
import type { FormalDocumentSpec } from '../../../utils/formalPrint';

const landscapeSpec: FormalDocumentSpec = {
  companyName: 'VIRMS',
  title: 'Wide Landscape Report',
  orientation: 'landscape',
  sections: [
    {
      title: 'Ledger',
      columns: [{ key: 'col', label: 'Column', align: 'left', format: 'text' }],
      rows: [{ col: 'Value' }],
    },
  ],
};

describe('FormalPrintModal', () => {
  it('syncs orientation state when spec resolves asynchronously from null to landscape', () => {
    const { rerender } = render(
      <FormalPrintModal spec={null} isLoading onClose={() => {}} />,
    );
    expect(screen.getByRole('button', { name: /Portrait/i })).toHaveAttribute('aria-pressed', 'true');

    rerender(<FormalPrintModal spec={landscapeSpec} isLoading={false} onClose={() => {}} />);
    expect(screen.getByRole('button', { name: /Landscape/i })).toHaveAttribute('aria-pressed', 'true');
  });
});

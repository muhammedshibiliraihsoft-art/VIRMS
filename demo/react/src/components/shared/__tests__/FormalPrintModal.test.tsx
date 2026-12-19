import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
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
    expect(screen.getByRole('button', { name: 'A5 Landscape' })).toHaveAttribute('aria-pressed', 'true');

    rerender(<FormalPrintModal spec={landscapeSpec} isLoading={false} onClose={() => {}} />);
    expect(screen.getByRole('button', { name: 'A5 Landscape' })).toHaveAttribute('aria-pressed', 'true');
  });

  it('triggers onDownloadExcel and displays error if Excel export fails', async () => {
    const onDownloadExcel = vi.fn().mockRejectedValueOnce(new Error('Export timeout')).mockResolvedValueOnce(undefined);
    render(
      <FormalPrintModal
        spec={landscapeSpec}
        csvFilename="report"
        onDownloadExcel={onDownloadExcel}
        onClose={() => {}}
      />,
    );
    const excelBtn = screen.getByRole('button', { name: /Download Excel \(\.xlsx\)/i });
    fireEvent.click(excelBtn);
    expect(onDownloadExcel).toHaveBeenCalledTimes(1);
    expect(await screen.findByRole('alert')).toHaveTextContent('Export timeout');

    fireEvent.click(excelBtn);
    await waitFor(() => expect(onDownloadExcel).toHaveBeenCalledTimes(2));
  });
});

import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { AccountantAssistant } from '../AccountantAssistant';

describe('AccountantAssistant', () => {
  it('shows current page Malayalam tasks, detects typing suggestions, and opens detailed steps', async () => {
    const user = userEvent.setup();
    const onNavigate = vi.fn();

    render(<AccountantAssistant activeRoute="Stock / Investor" onNavigate={onNavigate} />);

    await user.click(screen.getByRole('button', { name: /അക്കൗണ്ടന്റ് സഹായി തുറക്കുക/ }));
    expect(screen.getByText(/ഇപ്പോഴുള്ള പേജ്: Stock \/ Investor/)).toBeInTheDocument();
    expect(screen.getByText(/ഈ പേജിൽ ചെയ്യാവുന്ന കാര്യങ്ങൾ/)).toBeInTheDocument();

    const searchInput = screen.getByPlaceholderText(/എന്താണ് ചെയ്യേണ്ടത് എന്ന് ടൈപ്പ് ചെയ്യൂ/);
    await user.type(searchInput, 'vandi');

    expect(screen.getByText(/നിങ്ങൾ തിരയുന്നത് തിരഞ്ഞെടുക്കൂ/)).toBeInTheDocument();
    const matchButtons = screen.getAllByRole('button', { name: /പുതിയ വാഹനം രജിസ്റ്റർ ചെയ്യുക/ });
    await user.click(matchButtons[0]);

    expect(screen.getByText(/എങ്ങനെയാണ് ചെയ്യേണ്ടത്\?/)).toBeInTheDocument();
    expect(screen.getAllByText(/\+ Register Vehicle/).length).toBeGreaterThan(0);
  });
});

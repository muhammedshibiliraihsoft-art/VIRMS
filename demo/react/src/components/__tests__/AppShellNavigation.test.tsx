import React from 'react';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { getRoleNavigation } from '../../data/roleNavigation';
import { AppShell } from '../AppShell';

function renderShell(
  companyWideRoles: string[],
  branchContexts: Array<{ id: string; name: string; roles: string[] }> = [],
  activeRoute = 'Dashboard'
) {
  const onSelectRoute = vi.fn();
  const rendered = render(
    <AppShell
      activeRoute={activeRoute}
      activeTab="Overview"
      theme="light"
      onToggleTheme={vi.fn()}
      onSelectRoute={onSelectRoute}
      onSelectTab={vi.fn()}
      garages={[]}
      selectedGarage="all"
      onSelectGarage={vi.fn()}
      onRefresh={vi.fn()}
      statusMessages={[]}
      onDismissStatus={vi.fn()}
      companyName="Example Company"
      companyWideRoles={companyWideRoles}
      branchContexts={branchContexts}
    >
      <div>Current demo page</div>
    </AppShell>
  );
  return { ...rendered, onSelectRoute };
}

describe('AppShell role-filtered navigation', () => {
  it('marks business screens as Demo while keeping backend Company context separate', () => {
    const { rerender } = renderShell(['owner'], [], 'Garage Job Detail');

    expect(screen.getByRole('note', { name: /Demo data and actions/i })).toHaveTextContent('Demo');

    rerender(
      <AppShell
        activeRoute="Dashboard"
        activeTab="Overview"
        theme="light"
        onToggleTheme={vi.fn()}
        onSelectRoute={vi.fn()}
        onSelectTab={vi.fn()}
        garages={[]}
        selectedGarage="all"
        onSelectGarage={vi.fn()}
        onRefresh={vi.fn()}
        statusMessages={[]}
        onDismissStatus={vi.fn()}
        companyName="Example Company"
        companyWideRoles={['owner']}
      >
        <div>Current dashboard</div>
      </AppShell>
    );

    expect(screen.queryByRole('note', { name: /Demo data and actions/i })).not.toBeInTheDocument();
  });

  it('labels the Garage Jobs API workspace as Backend API', () => {
    renderShell(['accountant'], [], 'Garage Jobs');
    expect(screen.getByRole('note', { name: 'Backend API data and actions' })).toHaveTextContent('Backend API');
    expect(screen.queryByRole('note', { name: /Demo data and actions/i })).not.toBeInTheDocument();
  });

  it('labels the Investor Fund workspace as Backend API instead of Demo', () => {
    renderShell(['accountant'], [], 'Investor Fund');

    expect(screen.getByRole('note', { name: 'Backend API data and actions' })).toHaveTextContent('Backend API');
    expect(screen.queryByRole('note', { name: /Demo data and actions/i })).not.toBeInTheDocument();
  });

  it('uses the clean portal shell for pure Owner while preserving full rail for Owner + Accountant', () => {
    const { rerender } = renderShell(['owner']);

    expect(screen.queryByRole('navigation', { name: 'Main Navigation Rail' })).not.toBeInTheDocument();
    expect(screen.queryByRole('navigation', { name: 'Quick section navigation' })).not.toBeInTheDocument();

    rerender(
      <AppShell
        activeRoute="Dashboard"
        activeTab="Overview"
        theme="light"
        onToggleTheme={vi.fn()}
        onSelectRoute={vi.fn()}
        onSelectTab={vi.fn()}
        garages={[]}
        selectedGarage="all"
        onSelectGarage={vi.fn()}
        onRefresh={vi.fn()}
        statusMessages={[]}
        onDismissStatus={vi.fn()}
        companyName="Example Company"
        companyWideRoles={['owner', 'accountant']}
      >
        <div>Current dual-role page</div>
      </AppShell>
    );

    const rail = screen.getByRole('navigation', { name: 'Main Navigation Rail' });
    expect(rail).toHaveAccessibleName('Main Navigation Rail');
    expect(within(rail).getByRole('button', { name: 'Vehicles' })).toBeInTheDocument();
    expect(within(rail).getByRole('button', { name: 'Reports' })).toBeInTheDocument();
    expect(within(rail).getByRole('button', { name: 'Inventory' })).toBeInTheDocument();

    const quickNavigation = screen.getByRole('navigation', { name: 'Quick section navigation' });
    expect(quickNavigation).toHaveTextContent('Overview');
    expect(quickNavigation).toHaveTextContent('Vehicles');
    expect(quickNavigation).toHaveTextContent('Inventory');
  });

  it('keeps long sidebar flyouts inside the viewport and scrollable', () => {
    renderShell(['owner', 'accountant']);

    fireEvent.click(screen.getByRole('button', { name: 'Company Accounting' }));

    const flyout = screen.getByRole('region', { name: 'Company Accounting submenu' });
    expect(flyout.style.maxHeight).toMatch(/^max\(0px, calc\(100dvh - \d+px\)\)$/);
    expect(flyout.style.overflowY).toBe('auto');
    expect(flyout).not.toHaveAttribute('tabindex');
    expect(flyout).toHaveClass('hide-scrollbar');
  });

  it('shows built-in Inventory in Accountant navigation', () => {
    renderShell(['accountant']);

    const rail = screen.getByRole('navigation', { name: 'Main Navigation Rail' });
    expect(within(rail).getByRole('button', { name: 'Vehicles' })).toBeInTheDocument();
    expect(within(rail).getByRole('button', { name: 'Reports' })).toBeInTheDocument();
    expect(within(rail).getByRole('button', { name: 'Inventory' })).toBeInTheDocument();

    const quickNavigation = screen.getByRole('navigation', { name: 'Quick section navigation' });
    expect(quickNavigation).toHaveTextContent('Inventory');
  });

  it('keeps Investor navigation within own-portfolio areas and hides Company reports', () => {
    renderShell(['investor']);

    // Pure Investor accounts render in the dedicated portal shell without the staff SidebarRail.
    expect(screen.queryByRole('navigation', { name: 'Main Navigation Rail' })).not.toBeInTheDocument();
    expect(screen.queryByRole('navigation', { name: 'Quick section navigation' })).not.toBeInTheDocument();

    const investorNav = getRoleNavigation(['investor'], []);
    const groupLabels = investorNav.map((group) => group.label);
    const childRoutes = investorNav.flatMap((group) => group.children.map((child) => child.routeKey));

    expect(groupLabels).toContain('Vehicles');
    expect(groupLabels).toContain('Investment Management');
    expect(groupLabels).not.toContain('Company Accounting');
    expect(groupLabels).not.toContain('Reports');
    expect(childRoutes).toContain('Investor Fund');
    expect(childRoutes).not.toContain('Vehicle Sales');
    expect(childRoutes).not.toContain('Collections');
  });

  it('keeps Media business routes out of the mobile menu when no Media screen exists', () => {
    renderShell(['media']);
    fireEvent.click(screen.getByRole('button', { name: 'Open mobile navigation menu' }));
    fireEvent.click(screen.getByRole('button', { name: 'Toggle Settings sub-items' }));

    expect(screen.getByRole('button', { name: 'Close mobile navigation menu' })).toBeInTheDocument();
    expect(screen.getByText('Appearance & Theme')).toBeInTheDocument();
    expect(screen.queryByText('Vehicles')).not.toBeInTheDocument();
    expect(screen.queryByText('Investor Fund')).not.toBeInTheDocument();
    expect(screen.queryByText('Garages / Branches')).not.toBeInTheDocument();
  });

  it('does not expose any business navigation for unknown or Platform roles', () => {
    const { rerender } = renderShell(['future_role']);
    expect(screen.getByRole('navigation', { name: 'Main Navigation Rail' }).children).toHaveLength(0);
    expect(screen.getByRole('navigation', { name: 'Quick section navigation' }).children).toHaveLength(0);

    rerender(
      <AppShell
        activeRoute="Dashboard"
        activeTab="Overview"
        theme="light"
        onToggleTheme={vi.fn()}
        onSelectRoute={vi.fn()}
        onSelectTab={vi.fn()}
        garages={[]}
        selectedGarage="all"
        onSelectGarage={vi.fn()}
        onRefresh={vi.fn()}
        statusMessages={[]}
        onDismissStatus={vi.fn()}
        companyWideRoles={['back_office']}
      >
        <div>Current demo page</div>
      </AppShell>
    );
    expect(screen.getByRole('navigation', { name: 'Main Navigation Rail' }).children).toHaveLength(0);
    expect(screen.getByRole('navigation', { name: 'Quick section navigation' }).children).toHaveLength(0);
  });

  it('shows Branch Accountant the supported branch Garage, Inventory, and Accounting navigation', () => {
    renderShell([], [{ id: 'd4c80f18-2255-4f68-b835-83b6a08103a1', name: 'North Branch', roles: ['accountant'] }]);

    fireEvent.click(screen.getByRole('button', { name: /All Branches/ }));
    expect(screen.getByRole('menuitem', { name: /North Branch/ })).toBeInTheDocument();
    expect(screen.getByText(/North Branch · Roles: accountant/)).toBeInTheDocument();

    const rail = screen.getByRole('navigation', { name: 'Main Navigation Rail' });
    expect(within(rail).getByRole('button', { name: 'Company Accounting' })).toBeInTheDocument();
    expect(within(rail).getByRole('button', { name: 'Vehicles' })).toBeInTheDocument();
    expect(within(rail).queryByRole('button', { name: 'Investment Management' })).not.toBeInTheDocument();

    fireEvent.click(within(rail).getByRole('button', { name: 'Company Accounting' }));
    expect(screen.getByText('Company Income')).toBeInTheDocument();
    expect(screen.getByText('Company Expenses')).toBeInTheDocument();
    expect(screen.getByText('Transactions')).toBeInTheDocument();
    expect(screen.getByText('Audit & Corrections')).toBeInTheDocument();
    expect(screen.queryByText('Running Capital')).not.toBeInTheDocument();
  });

  it('marks the prototype avatar initials as decorative inside the context filter', () => {
    renderShell(['owner']);

    const filter = screen.getByRole('button', { name: /Filter prototype garage data/ });
    expect(within(filter).getByText('OP')).toHaveAttribute('aria-hidden', 'true');
  });

  it('routes the desktop Settings shortcut to an allowed route', () => {
    const { onSelectRoute } = renderShell(['media']);

    fireEvent.click(screen.getByRole('button', { name: 'Settings' }));

    expect(onSelectRoute).toHaveBeenCalledWith('Appearance & Theme');
  });

  it('traps keyboard focus in the mobile drawer and restores the opener on close', () => {
    renderShell(['accountant']);

    const opener = screen.getByRole('button', { name: 'Open mobile navigation menu' });
    expect(opener).toHaveAttribute('aria-expanded', 'false');
    opener.focus();
    fireEvent.click(opener);
    expect(opener).toHaveAttribute('aria-expanded', 'true');

    const drawer = screen.getByRole('dialog', { name: 'Mobile navigation menu' });
    const close = within(drawer).getByRole('button', { name: 'Close mobile navigation menu' });
    const logout = within(drawer).getByRole('button', { name: 'Log Out' });
    expect(close).toHaveFocus();

    fireEvent.keyDown(document, { key: 'Tab', shiftKey: true });
    expect(logout).toHaveFocus();
    fireEvent.keyDown(document, { key: 'Tab' });
    expect(close).toHaveFocus();

    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.queryByRole('dialog', { name: 'Mobile navigation menu' })).not.toBeInTheDocument();
    expect(opener).toHaveAttribute('aria-expanded', 'false');
    expect(opener).toHaveFocus();
  });
});

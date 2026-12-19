import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { MobileBottomNav } from '../MobileBottomNav';
import { getRoleNavigation } from '../../data/roleNavigation';

describe('MobileBottomNav', () => {
  it('shows permitted primary routes and opens More for secondary destinations', async () => {
    const user = userEvent.setup();
    const onSelectRoute = vi.fn();
    const onOpenMore = vi.fn();
    const navigationGroups = getRoleNavigation(['accountant']);

    render(
      <MobileBottomNav
        navigationGroups={navigationGroups}
        activeRoute="Quick Entry"
        onSelectRoute={onSelectRoute}
        onOpenMore={onOpenMore}
      />
    );

    expect(screen.getByRole('button', { name: 'Entry' })).toHaveAttribute('aria-current', 'page');
    expect(screen.getByRole('button', { name: 'Overview' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Vehicles' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Jobs' })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Vehicles' }));
    expect(onSelectRoute).toHaveBeenCalledWith('Stock / Investor');

    await user.click(screen.getByRole('button', { name: 'Open more navigation options' }));
    expect(onOpenMore).toHaveBeenCalledTimes(1);
  });
});

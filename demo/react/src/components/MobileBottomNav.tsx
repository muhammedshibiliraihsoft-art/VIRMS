import React from 'react';
import { Car, Home, LayoutGrid, Menu, Wrench } from 'lucide-react';
import type { NavGroup } from '../data/navigationRegistry';

interface MobileBottomNavProps {
  navigationGroups: NavGroup[];
  activeRoute: string;
  onSelectRoute: (routeKey: string) => void;
  onOpenMore: () => void;
  moreOpen?: boolean;
}

interface BottomNavItem {
  routeKey: string;
  label: string;
  matchRoutes: string[];
  icon: React.ComponentType<{ className?: string }>;
}

const CANDIDATE_ITEMS: BottomNavItem[] = [
  {
    routeKey: 'Dashboard',
    label: 'Overview',
    matchRoutes: ['Dashboard', 'Overview'],
    icon: Home,
  },
  {
    routeKey: 'Quick Entry',
    label: 'Entry',
    matchRoutes: ['Quick Entry'],
    icon: LayoutGrid,
  },
  {
    routeKey: 'Stock / Investor',
    label: 'Vehicles',
    matchRoutes: ['Stock / Investor', 'All Vehicles', 'Sold Vehicles'],
    icon: Car,
  },
  {
    routeKey: 'Customer Vehicles',
    label: 'Customers',
    matchRoutes: ['Customer Vehicles', 'Garage Jobs', 'Labour'],
    icon: Wrench,
  },
];

function hasRoute(navigationGroups: NavGroup[], routeKey: string): boolean {
  return navigationGroups.some((group) =>
    group.children.some((child) => child.routeKey === routeKey)
  );
}

export const MobileBottomNav: React.FC<MobileBottomNavProps> = ({
  navigationGroups,
  activeRoute,
  onSelectRoute,
  onOpenMore,
  moreOpen = false,
}) => {
  const visibleItems = CANDIDATE_ITEMS.filter((item) =>
    hasRoute(navigationGroups, item.routeKey)
  ).slice(0, 4);

  return (
    <nav
      aria-label="Mobile primary navigation"
      className="fixed inset-x-0 bottom-0 z-30 border-t border-white/80 bg-white/72 px-3 pb-[max(0.5rem,env(safe-area-inset-bottom))] pt-2 shadow-[inset_0_1px_0_rgba(255,255,255,0.92),0_-8px_28px_rgba(15,23,42,0.08)] backdrop-blur-2xl dark:border-white/10 dark:bg-zinc-900/75 lg:hidden"
    >
      <div className="mx-auto flex max-w-md items-center justify-around gap-1">
        {visibleItems.map((item) => {
          const Icon = item.icon;
          const isActive = item.matchRoutes.includes(activeRoute);
          return (
            <button
              key={item.routeKey}
              type="button"
              onClick={() => onSelectRoute(item.routeKey)}
              aria-current={isActive ? 'page' : undefined}
              aria-label={item.label}
              title={item.label}
              className={`flex h-11 min-w-[56px] items-center justify-center rounded-full px-4 transition-all active:scale-95 cursor-pointer ${
                isActive
                  ? 'bg-[#eef2f6] text-gray-950 shadow-[inset_0_1px_1px_rgba(255,255,255,0.95),0_2px_8px_rgba(15,23,42,0.06)] dark:bg-white/15 dark:text-white'
                  : 'text-gray-400 hover:text-gray-800 dark:text-gray-400 dark:hover:text-white'
              }`}
            >
              <Icon className="h-[22px] w-[22px] shrink-0 stroke-[2]" />
              <span className="sr-only">{item.label}</span>
            </button>
          );
        })}

        <button
          type="button"
          onClick={onOpenMore}
          aria-expanded={moreOpen}
          aria-label="Open more navigation options"
          title="More"
          className={`flex h-11 min-w-[56px] items-center justify-center rounded-full px-4 transition-all active:scale-95 cursor-pointer ${
            moreOpen
              ? 'bg-[#eef2f6] text-gray-950 shadow-[inset_0_1px_1px_rgba(255,255,255,0.95),0_2px_8px_rgba(15,23,42,0.06)] dark:bg-white/15 dark:text-white'
              : 'text-gray-400 hover:text-gray-800 dark:text-gray-400 dark:hover:text-white'
          }`}
        >
          <Menu className="h-[22px] w-[22px] shrink-0 stroke-[2]" />
          <span className="sr-only">More</span>
        </button>
      </div>
    </nav>
  );
};

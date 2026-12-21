import type { NavGroup } from './navigationRegistry';
import { navigationRegistry } from './navigationRegistry';
import type { DashboardViewId } from '../types/dashboard';

type BusinessRole = 'owner' | 'accountant' | 'investor' | 'media';

type RoleNavigationPolicy = Partial<Record<string, readonly string[]>>;

export interface RoleQuickSection {
  key: string;
  label: string;
  shortLabel?: string;
}

interface QuickSectionDefinition extends RoleQuickSection {
  groupId: string;
}

const ROLE_NAVIGATION: Record<BusinessRole, RoleNavigationPolicy> = {
  accountant: {
    dashboard: ['Dashboard', 'Quick Entry'],
    vehicles: ['Stock / Investor', 'Sold Vehicles'],
    'garage-operations': ['Customer Vehicles', 'Labour'],
    inventory: ['Inventory'],
    'investment-management': [
      'Investor Fund',
      'Investor Ledger',
      'Vehicle Sales',
      'Collections',
      'Sale Corrections & Refunds',
      'Investor Profit & Interim',
      'Reconciliation & Settlement',
    ],
    'company-accounting': [
      'Garage Revenue',
      'Company Income',
      'Company Expenses',
      'Running Capital',
      'Company Result',
      'Transactions',
      'Owner Distribution',
      'Audit & Corrections',
    ],
    reports: [
      'All Reports',
      'Company Consolidated',
      'Garage-wise',
      'Vehicle Cost',
      'Investor Fund Report',
      'Investor Income & Expense',
      'Buyer Receivables',
    ],
    settings: ['Appearance & Theme', 'Garages / Branches'],
  },
  owner: {
    dashboard: ['Dashboard', 'Quick Entry'],
    vehicles: ['Stock / Investor', 'Sold Vehicles'],
    'garage-operations': ['Customer Vehicles', 'Labour'],
    inventory: ['Inventory'],
    'investment-management': [
      'Investor Fund',
      'Investor Ledger',
      'Vehicle Sales',
      'Collections',
      'Investor Profit & Interim',
      'Reconciliation & Settlement',
    ],
    'company-accounting': [
      'Garage Revenue',
      'Company Income',
      'Company Expenses',
      'Running Capital',
      'Company Result',
      'Transactions',
      'Owner Distribution',
      'Audit & Corrections',
    ],
    reports: [
      'All Reports',
      'Company Consolidated',
      'Garage-wise',
      'Vehicle Cost',
      'Investor Fund Report',
      'Investor Income & Expense',
      'Buyer Receivables',
    ],
    settings: ['Appearance & Theme', 'Garages / Branches'],
  },
  investor: {
    dashboard: ['Dashboard'],
    vehicles: ['Stock / Investor'],
    'investment-management': [
      'Investor Fund',
      'Investor Profit & Interim',
      'Reconciliation & Settlement',
    ],
    settings: ['Appearance & Theme'],
  },
  media: {
    settings: ['Appearance & Theme'],
  },
};

const QUICK_SECTIONS: QuickSectionDefinition[] = [
  { key: 'Overview', label: 'Overview', groupId: 'dashboard' },
  { key: 'Vehicles', label: 'Investor Vehicles', shortLabel: 'Vehicles', groupId: 'vehicles' },
  { key: 'Customer Vehicles', label: 'Customer Vehicles', shortLabel: 'Customers', groupId: 'garage-operations' },
  { key: 'Inventory', label: 'Inventory', groupId: 'inventory' },
  { key: 'Investor Fund', label: 'Investor Fund', shortLabel: 'Fund', groupId: 'investment-management' },
  { key: 'Accounting', label: 'Accounting', groupId: 'company-accounting' },
  { key: 'Reports', label: 'Reports', groupId: 'reports' },
] as const;

export function getRoleNavigation(
  companyWideRoles?: readonly string[],
  branchScopedRoles?: readonly string[],
): NavGroup[] {
  const roles = (companyWideRoles ?? []).filter(
    (role): role is BusinessRole => Object.hasOwn(ROLE_NAVIGATION, role)
  );
  if (!roles.length) {
    if (!(branchScopedRoles ?? []).includes('accountant')) return [];
    const groups: NavGroup[] = [];
    const vehiclesGroup = navigationRegistry.find((group) => group.id === 'vehicles');
    if (vehiclesGroup) {
      const children = vehiclesGroup.children
        .filter((child) => child.routeKey === 'Customer Vehicles')
        .map((child) => ({ ...child }));
      if (children.length) {
        groups.push({ ...vehiclesGroup, primaryRouteKey: children[0].routeKey, children });
      }
    }
    const garageGroup = navigationRegistry.find((group) => group.id === 'garage-operations');
    if (garageGroup) {
      const children = garageGroup.children
        .filter((child) => child.routeKey === 'Customer Vehicles' || child.routeKey === 'Labour')
        .map((child) => ({ ...child }));
      if (children.length) {
        groups.push({ ...garageGroup, primaryRouteKey: children[0].routeKey, children });
      }
    }
    const inventoryGroup = navigationRegistry.find((group) => group.id === 'inventory');
    if (inventoryGroup) {
      groups.push({ ...inventoryGroup, children: inventoryGroup.children.map((child) => ({ ...child })) });
    }
    const accountingGroup = navigationRegistry.find((group) => group.id === 'company-accounting');
    if (accountingGroup) {
      const accountingRoutes = new Set([
        'Garage Revenue',
        'Company Income',
        'Company Expenses',
        'Transactions',
        'Audit & Corrections',
      ]);
      const children = accountingGroup.children
        .filter((child) => accountingRoutes.has(child.routeKey))
        .map((child) => ({ ...child }));
      if (children.length) {
        groups.push({ ...accountingGroup, primaryRouteKey: children[0].routeKey, children });
      }
    }
    const settingsGroup = navigationRegistry.find((group) => group.id === 'settings');
    if (settingsGroup) {
      const children = settingsGroup.children
        .filter((child) => child.routeKey === 'Appearance & Theme')
        .map((child) => ({ ...child }));
      if (children.length) {
        groups.push({ ...settingsGroup, primaryRouteKey: children[0].routeKey, children });
      }
    }
    return groups;
  }

  const allowedRoutesByGroup = new Map<string, Set<string>>();
  for (const role of roles) {
    for (const [groupId, routeKeys] of Object.entries(ROLE_NAVIGATION[role])) {
      if (!routeKeys) continue;
      const allowedRoutes = allowedRoutesByGroup.get(groupId) ?? new Set<string>();
      routeKeys.forEach((routeKey) => allowedRoutes.add(routeKey));
      allowedRoutesByGroup.set(groupId, allowedRoutes);
    }
  }

  return navigationRegistry.flatMap((group) => {
    const allowedRoutes = allowedRoutesByGroup.get(group.id);
    if (!allowedRoutes) return [];
    const children = group.children
      .filter((child) => allowedRoutes.has(child.routeKey))
      .map((child) => ({ ...child }));
    if (!children.length) return [];
    return [{ ...group, children }];
  });
}

export function getRoleQuickSections(navigation: readonly NavGroup[]): RoleQuickSection[] {
  const visibleGroupIds = new Set(navigation.map((group) => group.id));
  return QUICK_SECTIONS
    .filter((section) => visibleGroupIds.has(section.groupId))
    .map(({ key, label, shortLabel }) =>
      shortLabel ? { key, label, shortLabel } : { key, label }
    );
}

export function canPresentBusinessWriteActions(
  companyWideRoles?: readonly string[],
  branchScopedRoles?: readonly string[],
): boolean {
  return (
    (companyWideRoles ?? []).includes('accountant') ||
    (branchScopedRoles ?? []).includes('accountant')
  );
}

export function isInvestorOnlyRole(companyWideRoles?: readonly string[]): boolean {
  const roles = companyWideRoles ?? [];
  return roles.includes('investor') && !roles.includes('owner') && !roles.includes('accountant');
}

export function isOwnerOnlyRole(
  companyWideRoles?: readonly string[],
  branchScopedRoles?: readonly string[],
): boolean {
  const companyRoles = companyWideRoles ?? [];
  const branchRoles = branchScopedRoles ?? [];
  return (
    companyRoles.includes('owner') &&
    !companyRoles.includes('accountant') &&
    !branchRoles.includes('accountant')
  );
}

export function getRoleDashboardViews(companyWideRoles?: readonly string[]): DashboardViewId[] {
  const roles = companyWideRoles ?? [];
  if (roles.includes('owner') || roles.includes('accountant')) {
    return ['overview', 'operations', 'analytics', 'financial'];
  }
  return roles.includes('investor') ? ['overview'] : [];
}

export function getInitialDashboardView(search: string, companyWideRoles?: readonly string[]): DashboardViewId {
  const allowedViews = getRoleDashboardViews(companyWideRoles);
  const requestedView = new URLSearchParams(search).get('view');
  return allowedViews.includes(requestedView as DashboardViewId)
    ? (requestedView as DashboardViewId)
    : 'overview';
}

export function isRoleRouteVisible(
  navigation: readonly NavGroup[],
  routeKey: string,
  companyWideRoles?: readonly string[]
): boolean {
  const visibleRouteKeys = new Set(navigation.flatMap((group) => group.children.map((child) => child.routeKey)));
  const visibleGroupIds = new Set(navigation.map((group) => group.id));
  if (routeKey === 'Overview') return visibleRouteKeys.has('Dashboard');
  if (routeKey === 'Accounting') return visibleGroupIds.has('company-accounting');
  if (routeKey === 'Vehicles' || routeKey === 'All Vehicles') return visibleGroupIds.has('vehicles');
  if (routeKey === 'Settings') return visibleGroupIds.has('settings');
  if (routeKey === 'Vehicle Detail') {
    if (!companyWideRoles || isInvestorOnlyRole(companyWideRoles)) return false;
    return visibleRouteKeys.has('Stock / Investor') || visibleRouteKeys.has('Customer Vehicles');
  }
  if (routeKey === 'Garage Jobs' || routeKey === 'Garage Job Detail') return visibleRouteKeys.has('Customer Vehicles');
  return visibleRouteKeys.has(routeKey);
}

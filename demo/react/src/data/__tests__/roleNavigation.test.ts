import { describe, expect, it } from 'vitest';
import {
  canPresentBusinessWriteActions,
  getInitialDashboardView,
  getRoleDashboardViews,
  getRoleNavigation,
  getRoleQuickSections,
  isInvestorOnlyRole,
  isOwnerOnlyRole,
  isRoleRouteVisible,
} from '../roleNavigation';
import { getFormDataSourceStatus, getRouteDataSourceStatus, navigationRegistry } from '../navigationRegistry';

const groupIds = (roles: readonly string[] | undefined) =>
  getRoleNavigation(roles).map((group) => group.id);

const routeKeys = (roles: readonly string[] | undefined) =>
  getRoleNavigation(roles).flatMap((group) => group.children.map((child) => child.routeKey));

describe('role-based navigation presentation', () => {
  it('marks wired Accounting, Phase 5 and Garage workspace routes as backend', () => {
    const backendRoutes = new Set([
      'Quick Entry',
      'Garage Jobs',
      'Labour',
      'Garage Revenue',
      'Customer Vehicles',
      'Stock / Investor',
      'Sold Vehicles',
      'Investor Fund',
      'Investor Ledger',
      'Vehicle Sales',
      'Collections',
      'Sale Corrections & Refunds',
      'Running Capital',
      'Investor Profit & Interim',
      'Reconciliation & Settlement',
      'Company Result',
      'Owner Distribution',
      'Company Income',
      'Company Expenses',
      'Transactions',
      'Audit & Corrections',
      'Garages / Branches',
      'Inventory',
      'All Reports',
      'Company Consolidated',
      'Garage-wise',
      'Vehicle Cost',
      'Investor Fund Report',
      'Investor Income & Expense',
      'Product Margin',
      'Buyer Receivables',
    ]);

    for (const group of navigationRegistry) {
      expect(group.dataSourceStatus).toBe(
        group.id === 'vehicles' || group.id === 'inventory' || group.id === 'garage-operations' || group.id === 'reports' ? 'backend' : 'demo'
      );
      for (const child of group.children) {
        expect(getRouteDataSourceStatus(child.routeKey)).toBe(
          backendRoutes.has(child.routeKey) ? 'backend' : 'demo'
        );
      }
    }

    expect(getRouteDataSourceStatus('Vehicle Detail')).toBe('demo');
    expect(getRouteDataSourceStatus('Vehicles')).toBe('backend');
    expect(getRouteDataSourceStatus('All Vehicles')).toBe('backend');
    expect(getRouteDataSourceStatus('Customer Vehicles')).toBe('backend');
    expect(getRouteDataSourceStatus('Garage Job Detail')).toBe('backend');
    expect(getRouteDataSourceStatus('Overview')).toBe('demo');
    expect(getRouteDataSourceStatus('Accounting')).toBe('backend');
  });

  it('resolves every mutation form to its owning module source status', () => {
    const formTypes = [
      'vehicle', 'job', 'jobWork', 'jobExpense', 'vehicleExpense', 'customerCharge',
      'customerReceipt', 'purchase', 'issue', 'collection', 'saleCorrection',
      'refund', 'fundCredit', 'investor', 'recovery',
      'capitalRecovery', 'garage', 'garageEdit',
    ];
    const originalGroupStatuses = navigationRegistry.map((group) => group.dataSourceStatus);
    const originalChildStatuses = navigationRegistry.map((group) =>
      group.children.map((child) => child.dataSourceStatus)
    );

    try {
      for (const group of navigationRegistry) {
        group.dataSourceStatus = 'backend';
        for (const child of group.children) child.dataSourceStatus = 'backend';
      }

      const legacyGarageForms = new Set(['job', 'jobWork', 'jobExpense', 'vehicleExpense', 'customerCharge', 'customerReceipt']);
      for (const formType of formTypes) {
        expect(getFormDataSourceStatus(formType), formType).toBe(legacyGarageForms.has(formType) ? 'demo' : 'backend');
      }
      expect(getFormDataSourceStatus('sale')).toBe('demo');
      expect(getFormDataSourceStatus('companyExpense')).toBe('demo');
      expect(getFormDataSourceStatus('otherIncome')).toBe('demo');
    } finally {
      navigationRegistry.forEach((group, groupIndex) => {
        group.dataSourceStatus = originalGroupStatuses[groupIndex];
        group.children.forEach((child, childIndex) => {
          child.dataSourceStatus = originalChildStatuses[groupIndex][childIndex];
        });
      });
    }
  });

  it('presents ordinary business write actions only for a Company-wide Accountant role', () => {
    expect(canPresentBusinessWriteActions(['accountant'])).toBe(true);
    expect(canPresentBusinessWriteActions(['owner'])).toBe(false);
    expect(canPresentBusinessWriteActions(['investor'])).toBe(false);
    expect(canPresentBusinessWriteActions(['media'])).toBe(false);
    expect(canPresentBusinessWriteActions(['back_office'])).toBe(false);
    expect(canPresentBusinessWriteActions(undefined)).toBe(false);
  });

  it('shows V2 Accountant operations including built-in Inventory while keeping platform/demo settings out', () => {
    expect(groupIds(['accountant'])).toEqual([
      'dashboard',
      'vehicles',
      'garage-operations',
      'inventory',
      'investment-management',
      'company-accounting',
      'reports',
      'settings',
    ]);
    expect(routeKeys(['accountant'])).toContain('Inventory');
    expect(routeKeys(['accountant'])).toContain('Sale Corrections & Refunds');
    expect(routeKeys(['accountant'])).toContain('Owner Distribution');
    expect(routeKeys(['accountant'])).toContain('Appearance & Theme');
    expect(routeKeys(['accountant'])).not.toContain('Items & Purchases');
    expect(routeKeys(['accountant'])).not.toContain('Stock Issues');
    expect(routeKeys(['accountant'])).not.toContain('Stock Reports');
    expect(routeKeys(['accountant'])).not.toContain('Product Margin');
    expect(routeKeys(['accountant'])).toContain('Garages / Branches');
    expect(routeKeys(['accountant'])).not.toContain('Demo Data');
  });

  it('limits Owner navigation to V2 Company-wide read, audit, and built-in Inventory areas', () => {
    expect(groupIds(['owner'])).toEqual([
      'dashboard',
      'vehicles',
      'garage-operations',
      'inventory',
      'investment-management',
      'company-accounting',
      'reports',
      'settings',
    ]);
    expect(routeKeys(['owner'])).toContain('Inventory');
    expect(routeKeys(['owner'])).toContain('Company Result');
    expect(routeKeys(['owner'])).toContain('Owner Distribution');
    expect(routeKeys(['owner'])).toContain('Audit & Corrections');
    expect(routeKeys(['owner'])).not.toContain('Sale Corrections & Refunds');
    expect(routeKeys(['owner'])).not.toContain('Product Margin');
    expect(routeKeys(['owner'])).not.toContain('Stock Issues');
  });

  it('shows only Investor areas named by V2 and does not show Company finance or reports', () => {
    expect(groupIds(['investor'])).toEqual([
      'dashboard',
      'vehicles',
      'investment-management',
      'settings',
    ]);
    expect(routeKeys(['investor'])).toEqual([
      'Dashboard',
      'Stock / Investor',
      'Investor Fund',
      'Investor Profit & Interim',
      'Reconciliation & Settlement',
      'Appearance & Theme',
    ]);
  });

  it('does not expose unrelated business pages to Media when no media-specific route exists', () => {
    expect(groupIds(['media'])).toEqual(['settings']);
    expect(routeKeys(['media'])).toEqual(['Appearance & Theme']);
  });

  it('unions Company-wide roles and ignores unknown/global roles', () => {
    expect(groupIds(['owner', 'accountant'])).toContain('inventory');
    expect(groupIds(['investor'])).not.toContain('inventory');
    expect(groupIds(['media'])).not.toContain('inventory');
    expect(groupIds(['back_office'])).toEqual([]);
    expect(groupIds(['future_role'])).toEqual([]);
    expect(groupIds(undefined)).toEqual([]);
  });

  it('keeps quick section tabs within the role-filtered navigation', () => {
    const ownerNavigation = getRoleNavigation(['owner']);
    expect(getRoleQuickSections(ownerNavigation).map((section) => section.key)).toEqual([
      'Overview',
      'Vehicles',
      'Customer Vehicles',
      'Inventory',
      'Investor Fund',
      'Accounting',
      'Reports',
    ]);
    expect(isRoleRouteVisible(ownerNavigation, 'Accounting', ['owner'])).toBe(true);
    expect(isRoleRouteVisible(getRoleNavigation(undefined, ['accountant']), 'Accounting')).toBe(true);
    expect(isRoleRouteVisible(getRoleNavigation(['media']), 'Accounting', ['media'])).toBe(false);
    expect(getRoleQuickSections(getRoleNavigation(['media']))).toEqual([]);
  });

  it('keeps detail routes within their role-visible parent modules', () => {
    expect(isRoleRouteVisible(getRoleNavigation(['owner']), 'Vehicle Detail', ['owner'])).toBe(true);
    expect(isRoleRouteVisible(getRoleNavigation(['owner']), 'Garage Job Detail')).toBe(true);
    expect(isRoleRouteVisible(getRoleNavigation(['investor']), 'Garage Job Detail')).toBe(false);
    expect(isRoleRouteVisible(getRoleNavigation(['future_role']), 'Dashboard')).toBe(false);
    expect(isRoleRouteVisible(getRoleNavigation(['investor']), 'Vehicle Detail')).toBe(false);
    expect(isRoleRouteVisible(getRoleNavigation(['investor']), 'Vehicle Detail', ['investor'])).toBe(false);
    expect(isRoleRouteVisible(getRoleNavigation(['owner', 'investor']), 'Vehicle Detail', ['owner', 'investor'])).toBe(true);
  });

  it('keeps vehicle and settings shortcuts aligned with visible role routes', () => {
    const owner = getRoleNavigation(['owner']);
    const investor = getRoleNavigation(['investor']);
    expect(isRoleRouteVisible(owner, 'Vehicles', ['owner'])).toBe(true);
    expect(isRoleRouteVisible(owner, 'All Vehicles', ['owner'])).toBe(true);
    expect(isRoleRouteVisible(owner, 'Settings', ['owner'])).toBe(true);
    expect(isRoleRouteVisible(investor, 'Vehicles', ['investor'])).toBe(true);
  });

  it('limits Investor dashboard subviews and rejects direct Company dashboard URLs', () => {
    expect(getRoleDashboardViews(['investor'])).toEqual(['overview']);
    expect(getInitialDashboardView('?view=financial', ['investor'])).toBe('overview');
    expect(getInitialDashboardView('?view=operations', ['investor'])).toBe('overview');
    expect(getRoleDashboardViews(['owner'])).toEqual(['overview', 'operations', 'analytics', 'financial']);
    expect(getInitialDashboardView('?view=financial', ['accountant'])).toBe('financial');
    expect(isInvestorOnlyRole(['investor'])).toBe(true);
    expect(isInvestorOnlyRole(['owner', 'investor'])).toBe(false);
  });

  it('exposes Inventory to Owner/Accountant and hides legacy demo Inventory sub-routes', () => {
    for (const role of ['accountant', 'owner']) {
      const navigation = getRoleNavigation([role]);
      expect(isRoleRouteVisible(navigation, 'Inventory'), `${role} should see Inventory`).toBe(true);
      for (const route of ['Items & Purchases', 'Stock Issues', 'Stock Reports', 'Product Margin']) {
        expect(isRoleRouteVisible(navigation, route), `${role} should not see ${route}`).toBe(false);
      }
    }
    expect(isRoleRouteVisible(getRoleNavigation(['investor']), 'Inventory')).toBe(false);
    expect(isRoleRouteVisible(getRoleNavigation(['media']), 'Inventory')).toBe(false);
  });

  it('exposes branch Garage, Inventory, and Accounting routes and write access to branch-scoped accountants', () => {
    const navigation = getRoleNavigation([], ['accountant']);
    for (const route of ['Customer Vehicles', 'Garage Jobs', 'Labour', 'Inventory', 'Garage Revenue', 'Company Income', 'Company Expenses', 'Transactions', 'Audit & Corrections']) {
      expect(isRoleRouteVisible(navigation, route), `branch accountant should see ${route}`).toBe(true);
    }
    expect(isRoleRouteVisible(navigation, 'Stock / Investor')).toBe(false);
    expect(isRoleRouteVisible(navigation, 'Investor Fund')).toBe(false);
    expect(canPresentBusinessWriteActions([], ['accountant'])).toBe(true);
  });

  it('returns filtered copies and leaves the shared navigation registry unchanged', () => {
    const before = JSON.stringify(navigationRegistry);
    const navigation = getRoleNavigation(['owner']);
    navigation[0].children.pop();
    expect(JSON.stringify(navigationRegistry)).toBe(before);
  });

  it('detects pure owner accounts while keeping owner + accountant dual-role accounts in full workspace', () => {
    expect(isOwnerOnlyRole(['owner'], [])).toBe(true);
    expect(isOwnerOnlyRole(['owner', 'investor'], [])).toBe(true);
    expect(isOwnerOnlyRole(['owner', 'accountant'], [])).toBe(false);
    expect(isOwnerOnlyRole(['owner'], ['accountant'])).toBe(false);
    expect(isOwnerOnlyRole(['accountant'], [])).toBe(false);
  });
});

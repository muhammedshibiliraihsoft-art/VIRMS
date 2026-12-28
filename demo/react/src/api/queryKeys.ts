export const queryKeys = {
  authMe: ['auth', 'me'] as const,
  companyAccounts: (userId: string, companyId: string) =>
    ['companies', userId, companyId, 'auth', 'accounts'] as const,
  passwordResetRequests: (userId: string, companyId: string) =>
    ['companies', userId, companyId, 'auth', 'reset-requests'] as const,
  companies: (userId: string) => ['companies', userId] as const,
  company: (userId: string, companyId: string) => ['companies', userId, companyId] as const,
  companyModuleStates: (userId: string, companyId: string) =>
    ['companies', userId, companyId, 'module-state'] as const,
  branches: (userId: string, companyId: string, page: number) =>
    ['branches', userId, companyId, page] as const,
  branch: (userId: string, companyId: string, branchId: string) =>
    ['branches', userId, companyId, branchId] as const,
  accountingBase: (userId: string, companyId: string) =>
    ['companies', userId, companyId, 'accounting'] as const,
  accountingBranches: (userId: string, companyId: string) =>
    ['companies', userId, companyId, 'accounting', 'branches'] as const,
  accountingAccounts: (userId: string, companyId: string) =>
    ['companies', userId, companyId, 'accounting', 'accounts'] as const,
  accountingCategories: (userId: string, companyId: string) =>
    ['companies', userId, companyId, 'accounting', 'categories'] as const,
  accountingEvents: (
    userId: string,
    companyId: string,
    page: number,
    eventType?: string,
    branchId?: string,
    currentOnly?: boolean,
    search?: string,
  ) => [
    'companies', userId, companyId, 'accounting', 'events', page, eventType ?? 'all', branchId ?? 'all',
    ...(currentOnly ? (['current'] as const) : ([] as const)),
    ...(search?.trim() ? ([search.trim()] as const) : ([] as const)),
  ] as const,
  accountingEvent: (userId: string, companyId: string, eventId: string) =>
    ['companies', userId, companyId, 'accounting', 'event', eventId] as const,
  accountingResult: (
    userId: string,
    companyId: string,
    period: string,
    year: number,
    month?: number,
    branchId?: string,
  ) => ['companies', userId, companyId, 'accounting', 'result', period, year, month ?? 'all', branchId ?? 'all'] as const,
  phase5: {
    investorPortal: (userId: string, companyId: string) =>
      ['companies', userId, companyId, 'investor-portal', 'self'] as const,
    investorPortalForOwner: (userId: string, companyId: string, investorId: string) =>
      ['companies', userId, companyId, 'owner-portal', 'investor-view', investorId] as const,
    investorPoolSummary: (userId: string, companyId: string, branchId?: string) =>
      ['companies', userId, companyId, 'owner-portal', 'investor-pool-summary', branchId ?? 'all'] as const,
    companyPoolSummary: (userId: string, companyId: string, branchId?: string) =>
      ['companies', userId, companyId, 'owner-portal', 'company-pool-summary', branchId ?? 'all'] as const,
    investorPoolBreakdown: (userId: string, companyId: string, branchId?: string) =>
      ['companies', userId, companyId, 'owner-portal', 'investor-pool-breakdown', branchId ?? 'all'] as const,
    investorFundHistory: (userId: string, companyId: string) =>
      ['companies', userId, companyId, 'investor-portal', 'fund-history'] as const,
    investorInterimPaymentHistory: (userId: string, companyId: string) =>
      ['companies', userId, companyId, 'investor-portal', 'interim-payment-history'] as const,
    profitCalendarConfigurations: (userId: string, companyId: string, investorId: string) =>
      ['companies', userId, companyId, 'phase5', 'profit-calendar', investorId] as const,
    investorProfitPeriodProjection: (userId: string, companyId: string, investorId: string) =>
      ['companies', userId, companyId, 'phase8', 'investor-profit-periods', investorId] as const,
    investorPortalBinding: (userId: string, companyId: string, investorId: string) =>
      ['companies', userId, companyId, 'phase10', 'investor-portal-binding', investorId] as const,
    vehicles: (userId: string, companyId: string, page: number, branchId?: string, search?: string, isSold?: boolean, investorId?: string, hasWorkers?: boolean, workDate?: string, context?: string) =>
      ['companies', userId, companyId, 'phase5', 'vehicles', page, branchId ?? 'all', search ?? '', isSold === undefined ? 'all' : isSold ? 'sold' : 'unsold', ...(investorId ? [investorId] : []), ...(hasWorkers ? ['with-workers', workDate || 'any-day'] : []), ...(context ? [context] : [])] as const,
    vehicleRegister: (
      userId: string,
      companyId: string,
      page: number,
      search: string,
      context: string,
      status: string,
      investorId?: string,
      hasWorkers?: boolean,
      workDate?: string,
    ) => ['companies', userId, companyId, 'vehicle-management', 'register-summary', page, search, context, status, ...(investorId ? [investorId] : []), ...(hasWorkers ? ['with-workers', workDate || 'any-day'] : [])] as const,
    vehicle: (userId: string, companyId: string, vehicleId: string) =>
      ['companies', userId, companyId, 'phase5', 'vehicle', vehicleId] as const,
    vehicleFinancialPosition: (userId: string, companyId: string, vehicleId: string) =>
      ['companies', userId, companyId, 'phase5', 'vehicle-financial-position', vehicleId] as const,
    purchases: (userId: string, companyId: string, page: number, branchId?: string, vehicleId?: string) =>
      ['companies', userId, companyId, 'phase5', 'purchases', page, branchId ?? 'all', vehicleId ?? 'all'] as const,
    purchase: (userId: string, companyId: string, purchaseId: string) =>
      ['companies', userId, companyId, 'phase5', 'purchase', purchaseId] as const,
    expenses: (userId: string, companyId: string, vehicleId: string, page: number, branchId?: string) =>
      ['companies', userId, companyId, 'phase5', 'expenses', vehicleId, page, branchId ?? 'all'] as const,
    expense: (userId: string, companyId: string, expenseId: string) =>
      ['companies', userId, companyId, 'phase5', 'expense', expenseId] as const,
    sales: (userId: string, companyId: string, page: number, branchId?: string, investorId?: string, search?: string, includeReversed?: boolean) =>
      ['companies', userId, companyId, 'phase5', 'sales', page, branchId ?? 'all', ...(investorId ? [investorId] : []), ...(search?.trim() ? [search.trim()] : []), ...(includeReversed ? ['with-reversed'] : [])] as const,
    sale: (userId: string, companyId: string, saleId: string) =>
      ['companies', userId, companyId, 'phase5', 'sale', saleId] as const,
    investors: (userId: string, companyId: string, page: number) =>
      ['companies', userId, companyId, 'phase5', 'investors', page] as const,
    investorDetail: (userId: string, companyId: string, investorId: string) =>
      ['companies', userId, companyId, 'phase5', 'investor-detail', investorId] as const,
    investorAgreements: (userId: string, companyId: string, investorId: string) =>
      ['companies', userId, companyId, 'phase5', 'profit-share-agreements', investorId] as const,
    investorInterimConfigurations: (userId: string, companyId: string, investorId: string) =>
      ['companies', userId, companyId, 'phase5', 'interim-configurations', investorId] as const,
    investorExitRequests: (userId: string, companyId: string, investorId: string) =>
      ['companies', userId, companyId, 'phase8', 'investor-exit-requests', investorId] as const,
    fundCredits: (userId: string, companyId: string, page: number, branchId?: string, investorId?: string) =>
      ['companies', userId, companyId, 'phase5', 'fund-credits', page, branchId ?? 'all', investorId ?? 'all'] as const,
    fundSummary: (userId: string, companyId: string, branchId?: string, investorId?: string) =>
      ['companies', userId, companyId, 'phase5', 'fund-summary', branchId ?? 'all', investorId ?? 'all'] as const,
    principalReturns: (userId: string, companyId: string, page: number, branchId?: string, investorId?: string) =>
      ['companies', userId, companyId, 'phase5', 'principal-returns', page, branchId ?? 'all', investorId ?? 'all'] as const,
    interimOverview: (userId: string, companyId: string, branchId?: string, investorId?: string) =>
      ['companies', userId, companyId, 'phase5', 'interim-overview', branchId ?? 'all', investorId ?? 'all'] as const,
    investorVehicleLedger: (
      userId: string,
      companyId: string,
      params: {
        investorId?: string;
        vehicleId?: string;
        branchId?: string;
        fromDate?: string;
        toDate?: string;
        direction?: string;
        category?: string;
        search?: string;
        page?: number;
      },
    ) => [
      'companies',
      userId,
      companyId,
      'phase5',
      'investor-ledger',
      params.investorId ?? 'all',
      params.vehicleId ?? 'all',
      params.branchId ?? 'all',
      params.fromDate ?? '',
      params.toDate ?? '',
      params.direction ?? 'all',
      params.category ?? 'all',
      params.search?.trim() ?? '',
      params.page ?? 1,
    ] as const,
    branches: (userId: string, companyId: string) =>
      ['companies', userId, companyId, 'phase5', 'branches'] as const,
    accounts: (userId: string, companyId: string) =>
      ['companies', userId, companyId, 'phase5', 'accounts'] as const,
    categories: (userId: string, companyId: string) =>
      ['companies', userId, companyId, 'phase5', 'income-categories'] as const,
    paymentPreference: (userId: string, companyId: string) =>
      ['companies', userId, companyId, 'phase5', 'payment-account-preference'] as const,
  },
  inventory: {
    base: (userId: string, companyId: string) =>
      ['companies', userId, companyId, 'inventory'] as const,
    products: (
      userId: string,
      companyId: string,
      filters: {
        branchId?: string;
        search?: string;
        isActive?: boolean;
        lowStockLte?: string;
        page?: number;
      } = {},
    ) =>
      [
        'companies',
        userId,
        companyId,
        'inventory',
        'products',
        filters.page ?? 1,
        filters.branchId ?? 'all',
        filters.search ?? '',
        filters.isActive === undefined ? 'all' : filters.isActive ? 'active' : 'inactive',
        filters.lowStockLte ?? 'all',
      ] as const,
    product: (userId: string, companyId: string, productId: string) =>
      ['companies', userId, companyId, 'inventory', 'product', productId] as const,
    movements: (
      userId: string,
      companyId: string,
      filters: {
        branchId?: string;
        productId?: string;
        movementType?: string;
        page?: number;
      } = {},
    ) =>
      [
        'companies',
        userId,
        companyId,
        'inventory',
        'movements',
        filters.page ?? 1,
        filters.branchId ?? 'all',
        filters.productId ?? 'all',
        filters.movementType ?? 'all',
      ] as const,
  },
};

export interface AccountantGuideItem {
  id: string;
  routeKey: string;
  pageLabelMl: string;
  titleMl: string;
  summaryMl: string;
  keywords: string[];
  stepsMl: string[];
  noteMl?: string;
  isDashboardCore?: boolean;
}

export const ACCOUNTANT_GUIDE_ITEMS: AccountantGuideItem[] = [
  // ── Dashboard / Overview ──────────────────────────────────────────────────
  {
    id: 'dash-overview',
    routeKey: 'Dashboard',
    pageLabelMl: 'ഡാഷ്‌ബോർഡ് (Dashboard)',
    titleMl: 'ബിസിനസ്സ് നില ഒറ്റനോട്ടത്തിൽ കാണുക',
    summaryMl: 'മൊത്തം കാഷ് ബാലൻസ്, സ്റ്റോക്കിലുള്ള വാഹനങ്ങൾ, വരവ്-ചെലവ് എന്നിവ കാണാം.',
    keywords: ['dashboard', 'overview', 'home', 'kpi', 'balance', 'summary', 'ഡാഷ്ബോർഡ്'],
    isDashboardCore: true,
    stepsMl: [
      'മുകളിലെ KPI കാർഡുകളിൽ മൊത്തം വാഹനങ്ങൾ, ബാലൻസ്, ലാഭനഷ്ട കണക്കുകൾ എന്നിവ കാണാം.',
      'താഴെയുള്ള ചാർട്ടുകളും റീസന്റ് ആക്ടിവിറ്റിയും വഴി ഇന്നത്തെ പ്രധാന മാറ്റങ്ങൾ പരിശോധിക്കാം.',
      'മുകളിലെ അപ്‌ഡേറ്റ് (Refresh) ബട്ടൺ അമർത്തി ഏറ്റവും പുതിയ ഡാറ്റ ലോഡ് ചെയ്യാം.',
    ],
  },
  {
    id: 'dash-branch-filter',
    routeKey: 'Dashboard',
    pageLabelMl: 'ഡാഷ്‌ബോർഡ് (Dashboard)',
    titleMl: 'ബ്രാഞ്ച് / ഗ്യാരേജ് തിരഞ്ഞെടുക്കുക',
    summaryMl: 'ഒരു പ്രത്യേക ബ്രാഞ്ചിന്റെയോ എല്ലാ ബ്രാഞ്ചുകളുടെയോ കണക്കുകൾ കാണാം.',
    keywords: ['branch', 'garage', 'filter', 'location', 'ബ്രാഞ്ച്', 'ഗ്യാരേജ്'],
    isDashboardCore: true,
    stepsMl: [
      'മുകളിലെ ടോപ്പ് ബാറിൽ കാണുന്ന Branch ഡ്രോപ്പ്‌ഡൗൺ ക്ലിക്ക് ചെയ്യുക.',
      'നിങ്ങൾക്ക് കാണേണ്ട ബ്രാഞ്ച് (ഉദാ: All Garages അല്ലെങ്കിൽ പ്രത്യേക ബ്രാഞ്ച്) തിരഞ്ഞെടുക്കുക.',
      'തിരഞ്ഞെടുക്കുന്നതനുസരിച്ച് പേജിലെ മുഴുവൻ കണക്കുകളും മാറും.',
    ],
  },

  // ── Stock / Investor ──────────────────────────────────────────────────────
  {
    id: 'stock-register-vehicle',
    routeKey: 'Stock / Investor',
    pageLabelMl: 'സ്റ്റോക്ക് / ഇൻവെസ്റ്റർ (Stock / Investor)',
    titleMl: 'പുതിയ വാഹനം ചേർക്കുക (Register Vehicle)',
    summaryMl: 'പുതിയതായി വാങ്ങിയ വാഹനവും അതിന്റെ പർച്ചേസ് വിവരങ്ങളും രേഖപ്പെടുത്താം.',
    keywords: ['vehicle', 'register', 'add', 'new', 'vandi', 'car', 'purchase', 'buy', 'വാഹനം', 'വണ്ടി'],
    isDashboardCore: true,
    stepsMl: [
      'Stock / Investor പേജിൽ മുകളിലെ "+ Register Stock Vehicle" ബട്ടൺ ക്ലിക്ക് ചെയ്യുക.',
      'വാഹനത്തിന്റെ Registration Number, Model, Branch, Purchase Cost, Seller Name എന്നിവ നൽകുക.',
      'ഇൻവെസ്റ്റർ ഫണ്ട് ഉപയോഗിക്കുന്നുണ്ടെങ്കിൽ Investor-നെ തിരഞ്ഞെടുത്ത് Investor Fund തുക നൽകുക (ബാക്കി തുക Running Capital ആയി കണക്കാക്കും).',
      'വാങ്ങിയ തീയതി (Purchase Date) തിരഞ്ഞെടുക്കുക. ഭാവിയിലെ തീയതിയാണെങ്കിൽ മഞ്ഞ വാണിംഗ് വരും — "Confirm & Save" അമർത്തി സേവ് ചെയ്യാം.',
      'ആവശ്യമെങ്കിൽ അഡ്വാൻസ് തുകയും (Initial Payment) വാഹനത്തിന്റെ ഫോട്ടോയും ചേർത്ത് Save ചെയ്യുക.',
    ],
    noteMl: 'ഫോട്ടോ അപ്‌ലോഡ് ചെയ്യുമ്പോൾ അത് സ്വയമേവ WebP ആക്കി സൈസ് കുറച്ച് സേവ് ചെയ്യപ്പെടും.',
  },
  {
    id: 'stock-edit-vehicle',
    routeKey: 'Stock / Investor',
    pageLabelMl: 'സ്റ്റോക്ക് / ഇൻവെസ്റ്റർ (Stock / Investor)',
    titleMl: 'വാഹനവും പർച്ചേസ് തീയതിയും എഡിറ്റ് ചെയ്യുക',
    summaryMl: 'വാഹനത്തിന്റെ നമ്പർ, മോഡൽ, വില, സെല്ലർ, പർച്ചേസ് തീയതി എന്നിവ തിരുത്താം.',
    keywords: ['edit', 'update', 'change', 'date', 'purchase date', 'future', 'thiruthal', 'എഡിറ്റ്', 'തീയതി'],
    isDashboardCore: true,
    stepsMl: [
      'ലിസ്റ്റിൽ നിന്ന് വാഹനം ക്ലിക്ക് ചെയ്ത് Vehicle Workspace തുറക്കുക.',
      'മുകളിലുള്ള "Edit Vehicle" ബട്ടൺ (അല്ലെങ്കിൽ Purchase കാർഡിലെ "Edit Purchase & Funding") ക്ലിക്ക് ചെയ്യുക.',
      'മാറ്റേണ്ട വിവരങ്ങൾ (Registration, Model, Purchase cost, Seller, Investor, Purchase date) തിരുത്തുക.',
      'ഭാവിയിലെ തീയതിയാണെങ്കിൽ മുകളിൽ മഞ്ഞ നിറത്തിൽ വാണിംഗ് കാണിക്കും; അത് ഉറപ്പാക്കി "Confirm & Save" അമർത്തുക.',
    ],
    noteMl: 'എഡിറ്റ് ചെയ്ത ശേഷം Vehicle Workspace-ൽ പഴയ ഡേറ്റിനൊപ്പം "Edited <തീയതി>" എന്നതും കാണാൻ സാധിക്കും.',
  },
  {
    id: 'stock-pay-seller',
    routeKey: 'Stock / Investor',
    pageLabelMl: 'സ്റ്റോക്ക് / ഇൻവെസ്റ്റർ (Stock / Investor)',
    titleMl: 'സെല്ലർക്ക് പണം നൽകുക / റീഫണ്ട് ചെയ്യുക',
    summaryMl: 'വാഹനം വാങ്ങിയ വകയിൽ സെല്ലർക്ക് കൊടുക്കാനുള്ള ബാക്കി തുക നൽകാം.',
    keywords: ['pay', 'seller', 'installment', 'payment', 'refund', 'cash', 'bank', 'കൊടുക്കാൻ', 'പണം'],
    isDashboardCore: true,
    stepsMl: [
      'Vehicle Workspace-ലെ Purchase കാർഡിൽ "Pay" ബട്ടൺ ക്ലിക്ക് ചെയ്യുക.',
      'പണം നൽകുന്ന Account (Cash / Bank), തുക (Amount), Reference, തീയതി എന്നിവ നൽകുക.',
      'സേവ് ചെയ്താൽ Paid തുകയും Payable തുകയും ഉടൻ അപ്‌ഡേറ്റ് ആകും.',
      'സെല്ലറിൽ നിന്ന് പണം തിരികെ വാങ്ങണമെങ്കിൽ "Refund" ബട്ടൺ ഉപയോഗിക്കുക.',
    ],
  },
  {
    id: 'stock-add-expense',
    routeKey: 'Stock / Investor',
    pageLabelMl: 'സ്റ്റോക്ക് / ഇൻവെസ്റ്റർ (Stock / Investor)',
    titleMl: 'വാഹന ചെലവുകൾ ചേർക്കുക (Direct Expense)',
    summaryMl: 'വർക്ക്‌ഷോപ്പ്, പെയിന്റിംഗ്, പാർട്സ് തുടങ്ങിയ നേരിട്ടുള്ള ചെലവുകൾ രേഖപ്പെടുത്താം.',
    keywords: ['expense', 'chelav', 'repair', 'parts', 'inventory', 'add expense', 'ചെലവ്'],
    isDashboardCore: true,
    stepsMl: [
      'Vehicle Workspace-ൽ "Direct vehicle expenses" എന്നതിന് നേരെയുള്ള "+ Add expense" ക്ലിക്ക് ചെയ്യുക.',
      'ചെലവിന്റെ വിവരം (Description), തുക (Amount), തീയതി എന്നിവ നൽകുക.',
      'ഇൻവെന്ററിയിലെ പാർട്സ് ആണ് ഉപയോഗിക്കുന്നതെങ്കിൽ മുകളിലെ Inventory ഭാഗത്ത് നിന്ന് പ്രോഡക്റ്റ് തിരഞ്ഞെടുക്കാം.',
      'ചെലവ് ഇൻവെസ്റ്റർ ഫണ്ടിൽ നിന്നോ റണ്ണിംഗ് കാപിറ്റലിൽ നിന്നോ വേർതിരിച്ച് Save ചെയ്യുക.',
      'സേവ് ചെയ്ത ശേഷം ലിസ്റ്റിൽ നിന്ന് ആ ചെലവിന് "Pay" / "Refund" / "Edit" ചെയ്യാനും കഴിയും.',
    ],
  },
  {
    id: 'stock-confirm-sale',
    routeKey: 'Stock / Investor',
    pageLabelMl: 'സ്റ്റോക്ക് / ഇൻവെസ്റ്റർ (Stock / Investor)',
    titleMl: 'വാഹനം വിൽക്കുക (Confirm Sale)',
    summaryMl: 'സ്റ്റോക്കിലുള്ള വാഹനം കസ്റ്റമർക്ക് വിൽക്കുമ്പോൾ സെയിൽ രേഖപ്പെടുത്താം.',
    keywords: ['sale', 'sell', 'vikkan', 'buyer', 'customer', 'confirm sale', 'വിൽപ്പന', 'സെയിൽ'],
    isDashboardCore: true,
    stepsMl: [
      'Vehicle Workspace തുറന്ന് ഏറ്റവും താഴെയുള്ള "Confirm Sale" ബട്ടൺ ക്ലിക്ക് ചെയ്യുക.',
      'വാങ്ങുന്നയാളുടെ പേര് (Buyer Name), ഫോൺ നമ്പർ, വിറ്റ തുക (Sale Price), വിറ്റ തീയതി എന്നിവ നൽകുക.',
      'അഡ്വാൻസ് തുക വാങ്ങിയിട്ടുണ്ടെങ്കിൽ Initial Receipt Amount-ഉം Account-ഉം നൽകുക.',
      'Save ചെയ്താൽ വാഹനം "Sold" ആകുകയും Sold Vehicles ലിസ്റ്റിലേക്ക് മാറുകയും ചെയ്യും.',
    ],
  },
  {
    id: 'stock-move-branch',
    routeKey: 'Stock / Investor',
    pageLabelMl: 'സ്റ്റോക്ക് / ഇൻവെസ്റ്റർ (Stock / Investor)',
    titleMl: 'വാഹനത്തിന്റെ ബ്രാഞ്ച് മാറ്റുക (Move Branch)',
    summaryMl: 'ഒരു ഗ്യാരേജിൽ നിന്ന് മറ്റൊരു ഗ്യാരേജിലേക്ക് വാഹനം മാറ്റാം.',
    keywords: ['move', 'branch', 'transfer', 'shift', 'മാറ്റുക', 'ട്രാൻസ്ഫർ'],
    stepsMl: [
      'Vehicle Workspace-ന്റെ മുകളിൽ വലതുവശത്തുള്ള "Move Branch" ബട്ടൺ ക്ലിക്ക് ചെയ്യുക.',
      'പുതിയ Branch തിരഞ്ഞെടുത്ത് കാരണം (Reason) നൽകി Save ചെയ്യുക.',
    ],
  },

  // ── Sold Vehicles ─────────────────────────────────────────────────────────
  {
    id: 'sold-receipt-refund',
    routeKey: 'Sold Vehicles',
    pageLabelMl: 'വിറ്റ വാഹനങ്ങൾ (Sold Vehicles)',
    titleMl: 'ബയറിൽ നിന്ന് ബാക്കി തുക വാങ്ങുക / സെയിൽ തിരുത്തുക',
    summaryMl: 'വിറ്റ വാഹനങ്ങളുടെ ബാക്കി തുക (Receipt), റീഫണ്ട്, പ്രോഫിറ്റ് കൺഫർമേഷൻ എന്നിവ ചെയ്യാം.',
    keywords: ['sold', 'receipt', 'collection', 'correct sale', 'profit', 'recovery', 'വിറ്റ', 'ബാക്കി'],
    stepsMl: [
      'Sold Vehicles പേജിൽ നിന്ന് വാഹനം തിരഞ്ഞെടുക്കുക.',
      'Confirmed Sale കാർഡിൽ "Receipt" ക്ലിക്ക് ചെയ്ത് കസ്റ്റമർ തന്ന ബാക്കി തുക രേഖപ്പെടുത്തുക.',
      'വിറ്റ വിലയിലോ വിവരങ്ങളിലോ മാറ്റമുണ്ടെങ്കിൽ "Correct Sale" ഉപയോഗിക്കുക.',
      'ബാക്കി തിരിച്ചുനൽകാനുണ്ടെങ്കിൽ "Refund" ബട്ടൺ വഴി നൽകാം.',
      'എല്ലാ കണക്കും പൂർത്തിയായാൽ മുകളിലെ "Confirm capital recovery" അല്ലെങ്കിൽ "Confirm Result" വഴി ലാഭം ഉറപ്പിക്കാം.',
    ],
  },

  // ── Customer Vehicles & Garage Jobs & Labour ──────────────────────────────
  {
    id: 'customer-vehicles',
    routeKey: 'Customer Vehicles',
    pageLabelMl: 'കസ്റ്റമർ വാഹനങ്ങൾ (Customer Vehicles)',
    titleMl: 'സർവീസിന് വരുന്ന കസ്റ്റമർ വാഹനങ്ങൾ',
    summaryMl: 'വില്പനയ്ക്കുള്ളതല്ലാതെ സർവീസിന് വരുന്ന വാഹനങ്ങളുടെ വിവരങ്ങൾ സൂക്ഷിക്കാം.',
    keywords: ['customer', 'service', 'client', 'vehicle', 'കസ്റ്റമർ', 'സർവീസ്'],
    stepsMl: [
      'കസ്റ്റമർ വാഹനത്തിന്റെ രജിസ്ട്രേഷൻ, മോഡൽ, ഉടമയുടെ പേര്, ഫോൺ എന്നിവ ചേർക്കുക.',
      'ഈ വാഹനത്തിന് ഗ്യാരേജ് ജോബ് കാർഡ് തുടങ്ങാൻ ലിസ്റ്റിൽ നിന്ന് തിരഞ്ഞെടുക്കുക.',
    ],
  },
  {
    id: 'garage-jobs',
    routeKey: 'Garage Jobs',
    pageLabelMl: 'ഗ്യാരേജ് ജോബ്സ് (Garage Jobs)',
    titleMl: 'ജോബ് കാർഡ് തുടങ്ങുക & ബിൽ ചെയ്യുക',
    summaryMl: 'വാഹന റിപ്പയർ ജോബുകൾ, ലേബർ ചാർജ്, സ്പെയർ പാർട്സ്, ബില്ലിംഗ് എന്നിവ ചെയ്യാം.',
    keywords: ['job', 'garage', 'repair', 'work order', 'bill', 'invoice', 'ജോബ്', 'റിപ്പയർ'],
    stepsMl: [
      'പുതിയ ജോബ് തുടങ്ങാൻ "+ New Job" ക്ലിക്ക് ചെയ്ത് വാഹനവും ബ്രാഞ്ചും തിരഞ്ഞെടുക്കുക.',
      'ഉപയോഗിച്ച സ്പെയർ പാർട്സും ലേബർ ചാർജും ജോബിലേക്ക് ചേർക്കുക.',
      'ജോലി തീർന്നാൽ സ്റ്റാറ്റസ് "Completed" ആക്കി കസ്റ്റമറിൽ നിന്ന് പണം (Receipt) സ്വീകരിക്കാം.',
    ],
  },
  {
    id: 'labour',
    routeKey: 'Labour',
    pageLabelMl: 'ലേബർ (Labour)',
    titleMl: 'ലേബർ ചാർജുകൾ & വർക്ക് വിവരങ്ങൾ',
    summaryMl: 'ജോബ് കാർഡുകളിലെ ലേബർ വിവരങ്ങളും നിരക്കുകളും പരിശോധിക്കാം.',
    keywords: ['labour', 'labor', 'mechanic', 'charge', 'പണി', 'ലേബർ'],
    stepsMl: [
      'ഓരോ ബ്രാഞ്ചിലെയും ജോബുകളിലെ ലേബർ തുകകൾ ഈ പേജിൽ പരിശോധിക്കാം.',
      'പുതിയ ലേബർ ഇനങ്ങൾ ചേർക്കാനും തിരുത്താനും സാധിക്കും.',
    ],
  },

  // ── Inventory ─────────────────────────────────────────────────────────────
  {
    id: 'inventory-manage',
    routeKey: 'Inventory',
    pageLabelMl: 'ഇൻവെന്ററി / സ്റ്റോക്ക് (Inventory)',
    titleMl: 'സ്പെയർ പാർട്സ് സ്റ്റോക്ക് ചേർക്കുക & നിയന്ത്രിക്കുക',
    summaryMl: 'പാർട്സുകൾ ചേർക്കാനും സ്റ്റോക്ക് കൂട്ടാനും കുറവ് പരിശോധിക്കാനും ഉപയോഗിക്കാം.',
    keywords: ['inventory', 'stock', 'parts', 'spare', 'product', 'item', 'സ്റ്റോക്ക്', 'പാർട്സ്'],
    stepsMl: [
      'പുതിയ പ്രോഡക്റ്റ് ചേർക്കാൻ Add Product ക്ലിക്ക് ചെയ്ത് പേര്, യൂണിറ്റ്, വാങ്ങിയ വില, വിൽക്കുന്ന വില എന്നിവ നൽകുക.',
      'സ്റ്റോക്ക് കൂട്ടാൻ Stock In / Purchase വഴി അളവ് ചേർക്കുക.',
      'വാഹന ചെലവിലും ഗ്യാരേജ് ജോബിലും ഉപയോഗിക്കുമ്പോൾ സ്റ്റോക്ക് തനിയെ കുറയും.',
    ],
  },

  // ── Investor Fund & Investment Management ─────────────────────────────────
  {
    id: 'investor-fund-credit',
    routeKey: 'Investor Fund',
    pageLabelMl: 'ഇൻവെസ്റ്റർ ഫണ്ട് (Investor Fund)',
    titleMl: 'ഇൻവെസ്റ്ററെ ചേർക്കുക & ഫണ്ട് ക്രെഡിറ്റ് ചെയ്യുക',
    summaryMl: 'ഇൻവെസ്റ്റർമാരുടെ വിവരങ്ങളും അവർ നൽകിയ മൂലധനവും (Fund) തിരികെ നൽകലും രേഖപ്പെടുത്താം.',
    keywords: ['investor', 'fund', 'credit', 'return', 'principal', 'capital', 'ഇൻവെസ്റ്റർ', 'ഫണ്ട്'],
    isDashboardCore: true,
    stepsMl: [
      'പുതിയ ഇൻവെസ്റ്ററെ ചേർക്കാൻ "+ Add Investor" അമർത്തുക.',
      'ഇൻവെസ്റ്റർ പണം തരുമ്പോൾ "Credit Fund" ക്ലിക്ക് ചെയ്ത് Branch, Investor, Account, തുക, തീയതി എന്നിവ ചേർക്കുക.',
      'ഫണ്ട് തിരികെ കൊടുക്കുമ്പോൾ "Return Principal" ഉപയോഗിക്കുക.',
      'തെറ്റ് തിരുത്തണമെങ്കിൽ ക്രെഡിറ്റ് വരിയിലെ Edit / Correct ബട്ടൺ ഉപയോഗിക്കാം.',
    ],
  },
  {
    id: 'vehicle-sales-collections',
    routeKey: 'Vehicle Sales',
    pageLabelMl: 'വെഹിക്കിൾ സെയിൽസ് (Vehicle Sales)',
    titleMl: 'വിറ്റ വാഹനങ്ങളുടെ സെയിൽസ് & കളക്ഷൻ',
    summaryMl: 'വിറ്റ വാഹനങ്ങളുടെ മുഴുവൻ സെയിൽസ് ലിസ്റ്റും ലഭിക്കാനുള്ള തുകയും കാണാം.',
    keywords: ['vehicle sales', 'sales', 'due', 'receivable', 'സെയിൽസ്'],
    stepsMl: [
      'ബ്രാഞ്ച് അല്ലെങ്കിൽ ഇൻവെസ്റ്റർ ഫിൽട്ടർ ഉപയോഗിച്ച് സെയിൽസ് ലിസ്റ്റ് കാണാം.',
      'കിട്ടാനുള്ള തുക സ്വീകരിക്കാൻ "Receipt", തിരികെ നൽകാൻ "Refund", വില മാറ്റാൻ "Correct Sale" എന്നിവ ക്ലിക്ക് ചെയ്യുക.',
    ],
  },
  {
    id: 'collections-page',
    routeKey: 'Collections',
    pageLabelMl: 'കളക്ഷൻസ് (Collections)',
    titleMl: 'കസ്റ്റമർമാരിൽ നിന്ന് കിട്ടാനുള്ള ബാക്കി തുകകൾ',
    summaryMl: 'ബയർമാർ തരാനുള്ള ബാക്കി (Due) തുകകൾ ഇവിടെ നിന്ന് വേഗത്തിൽ സ്വീകരിക്കാം.',
    keywords: ['collections', 'due', 'pending', 'receipt', 'balance', 'കളക്ഷൻ', 'ബാക്കി'],
    stepsMl: [
      'ബാക്കിയുള്ള സെയിലുകളുടെ ലിസ്റ്റിൽ നിന്ന് വേണ്ട വാഹനത്തിന് നേരെയുള്ള "Receipt" ബട്ടൺ ക്ലിക്ക് ചെയ്യുക.',
      'ലഭിച്ച തുകയും Account-ഉം തീയതിയും നൽകി Save ചെയ്യുക.',
    ],
  },
  {
    id: 'sale-corrections-refunds',
    routeKey: 'Sale Corrections & Refunds',
    pageLabelMl: 'സെയിൽ തിരുത്തലുകളും റീഫണ്ടുകളും',
    titleMl: 'സെയിൽ വില തിരുത്തലും ബയർ റീഫണ്ടും',
    summaryMl: 'കൺഫേം ചെയ്ത സെയിലുകളിൽ തിരുത്തലുകളോ റീഫണ്ടുകളോ രേഖപ്പെടുത്താം.',
    keywords: ['correction', 'refund', 'buyer refund', 'റീഫണ്ട്', 'തിരുത്തൽ'],
    stepsMl: [
      'ബന്ധപ്പെട്ട സെയിൽ തിരഞ്ഞെടുത്ത് "Correct Sale" അല്ലെങ്കിൽ "Refund" ക്ലിക്ക് ചെയ്യുക.',
      'കാരണവും (Reason) ശരിയായ തുകയും നൽകി Save ചെയ്യുക.',
    ],
  },
  {
    id: 'investor-profit-interim',
    routeKey: 'Investor Profit & Interim',
    pageLabelMl: 'ഇൻവെസ്റ്റർ പ്രോഫിറ്റ് & ഇന്ററിം',
    titleMl: 'ഇൻവെസ്റ്റർ ലാഭവും മാസന്തോറുമുള്ള ഇന്ററിം പേമെന്റും',
    summaryMl: 'ഇൻവെസ്റ്റർമാരുടെ പ്രോഫിറ്റ് ഷെയർ കലണ്ടറും പേമെന്റുകളും നിയന്ത്രിക്കാം.',
    keywords: ['profit', 'interim', 'share', 'calendar', 'payout', 'ലാഭം', 'പ്രോഫിറ്റ്'],
    stepsMl: [
      'ഇൻവെസ്റ്റർക്കുള്ള ഇന്ററിം പ്രോഫിറ്റ് കലണ്ടർ സെറ്റ് ചെയ്യാനും മാസാമാസം പേമെന്റ് നൽകാനും ഈ പേജ് ഉപയോഗിക്കാം.',
      'വിറ്റ വാഹനങ്ങളുടെ കൺഫേം ചെയ്ത ലാഭവിഹിതം ഇവിടെ നിന്ന് പേ ചെയ്യാൻ സാധിക്കും.',
    ],
  },
  {
    id: 'reconciliation-settlement',
    routeKey: 'Reconciliation & Settlement',
    pageLabelMl: 'റീകൺസിലിയേഷൻ & സെറ്റിൽമെന്റ്',
    titleMl: 'ഇൻവെസ്റ്റർ കണക്ക് ഒത്തുനോക്കലും ഫൈനൽ സെറ്റിൽമെന്റും',
    summaryMl: 'ഇന്ററിം പേമെന്റുകളും ഫൈനൽ ലാഭവും ഒത്തുനോക്കി സെറ്റിൽ ചെയ്യാം.',
    keywords: ['reconciliation', 'settlement', 'loss offset', 'final', 'സെറ്റിൽമെന്റ്'],
    stepsMl: [
      'ഓരോ ഇൻവെസ്റ്ററുടെയും പ്രിൻസിപ്പൽ, ലാഭം, നഷ്ടം (Loss Offset), മുൻകൂർ നൽകിയ ഇന്ററിം തുക എന്നിവ ഇവിടെ പരിശോധിക്കാം.',
      'കണക്കുകൾ ശരിയാണെന്ന് ഉറപ്പാക്കിയ ശേഷം സെറ്റിൽമെന്റ് കൺഫേം ചെയ്യുക.',
    ],
  },

  // ── Company Accounting ────────────────────────────────────────────────────
  {
    id: 'accounting-garage-revenue',
    routeKey: 'Garage Revenue',
    pageLabelMl: 'ഗ്യാരേജ് റവന്യൂ (Garage Revenue)',
    titleMl: 'ഗ്യാരേജ് സർവീസ് വരുമാനം കാണുക',
    summaryMl: 'ഗ്യാരേജ് ജോബുകൾ വഴി ലഭിച്ച വരുമാനവും കിട്ടാനുള്ള ബാക്കിയും പരിശോധിക്കാം.',
    keywords: ['garage revenue', 'service income', 'revenue', 'വരുമാനം'],
    stepsMl: [
      'ഓരോ ബ്രാഞ്ചിലെയും ഗ്യാരേജ് ജോബുകളിൽ നിന്ന് വന്ന വരുമാനം ഇവിടെ കാണാം.',
      'തീർപ്പാകാത്ത കസ്റ്റമർ ബില്ലുകളുടെ രസീതുകൾ രേഖപ്പെടുത്താം.',
    ],
  },
  {
    id: 'accounting-income-expense',
    routeKey: 'Company Income',
    pageLabelMl: 'കമ്പനി വരവ് / ചെലവ് (Income & Expenses)',
    titleMl: 'കമ്പനിയുടെ പൊതുവായ വരവും ചെലവും രേഖപ്പെടുത്തുക',
    summaryMl: 'വാടക, കറന്റ് ബിൽ, ശമ്പളം, മറ്റ് കമ്പനി വരവ്-ചെലവുകൾ എന്നിവ ചേർക്കാം.',
    keywords: ['company income', 'company expense', 'rent', 'salary', 'bill', 'വരവ്', 'ചെലവ്'],
    stepsMl: [
      'Company Income അല്ലെങ്കിൽ Company Expenses പേജിൽ "+ Add" ബട്ടൺ ക്ലിക്ക് ചെയ്യുക.',
      'കാറ്റഗറി (Category), തുക, Account (Cash / Bank), തീയതി, വിവരണം എന്നിവ നൽകി Save ചെയ്യുക.',
    ],
  },
  {
    id: 'accounting-company-expenses',
    routeKey: 'Company Expenses',
    pageLabelMl: 'കമ്പനി ചെലവുകൾ (Company Expenses)',
    titleMl: 'കമ്പനി ചെലവുകൾ ചേർക്കുക & തിരുത്തുക',
    summaryMl: 'ഓഫീസ്/ഗ്യാരേജ് ചെലവുകൾ (വാടക, ശമ്പളം, ബില്ലുകൾ) രേഖപ്പെടുത്താം.',
    keywords: ['expense', 'company expenses', 'salary', 'rent', 'ചെലവ്', 'ശമ്പളം'],
    stepsMl: [
      '"+ Add Expense" ക്ലിക്ക് ചെയ്ത് Branch, Category, തുക, Account എന്നിവ നൽകുക.',
      'തെറ്റുണ്ടെങ്കിൽ Edit / Reverse ഓപ്ഷൻ ഉപയോഗിച്ച് തിരുത്താം.',
    ],
  },
  {
    id: 'accounting-running-capital',
    routeKey: 'Running Capital',
    pageLabelMl: 'റണ്ണിംഗ് കാപിറ്റൽ (Running Capital)',
    titleMl: 'കമ്പനിയുടെ സ്വന്തം മൂലധന ചെലവുകൾ',
    summaryMl: 'ഇൻവെസ്റ്റർ ഫണ്ട് കൂടാതെ കമ്പനി സ്വന്തമായി മുടക്കിയ തുകയുടെ കണക്കുകൾ കാണാം.',
    keywords: ['running capital', 'company capital', 'capital', 'കാപിറ്റൽ'],
    stepsMl: [
      'വാഹനങ്ങൾ വാങ്ങാനും ചെലവുകൾക്കും കമ്പനി സ്വന്തമായി മുടക്കിയ തുക ഇവിടെ കാണാം.',
      'ഇൻവെസ്റ്റർ ഫണ്ടും റണ്ണിംഗ് കാപിറ്റലും വേർതിരിച്ച് പരിശോധിക്കാൻ ഇത് സഹായിക്കും.',
    ],
  },
  {
    id: 'accounting-transactions',
    routeKey: 'Transactions',
    pageLabelMl: 'ട്രാൻസാക്ഷൻസ് (Transactions)',
    titleMl: 'ക്യാഷ് / ബാങ്ക് ഇടപാടുകളും ട്രാൻസ്ഫറുകളും',
    summaryMl: 'എല്ലാ ക്യാഷ്/ബാങ്ക് അക്കൗണ്ടുകളിലെയും വരവ്-പോക്ക് വിവരങ്ങൾ കാണാം.',
    keywords: ['transaction', 'bank', 'cash', 'transfer', 'ledger', 'അക്കൗണ്ട്', 'ബാങ്ക്', 'ക്യാഷ്'],
    stepsMl: [
      'Account ഫിൽട്ടർ ഉപയോഗിച്ച് ഓരോ ക്യാഷ്/ബാങ്ക് അക്കൗണ്ടിലെയും ബാലൻസ് പരിശോധിക്കാം.',
      'ക്യാഷിൽ നിന്ന് ബാങ്കിലേക്കോ തിരിച്ചോ പണം മാറ്റാൻ Account Transfer ഉപയോഗിക്കാം.',
    ],
  },
  {
    id: 'accounting-result-distribution',
    routeKey: 'Company Result',
    pageLabelMl: 'കമ്പനി റിസൾട്ട് & ഡിസ്ട്രിബ്യൂഷൻ',
    titleMl: 'കമ്പനിയുടെ ലാഭനഷ്ടവും ഓണർ ഡിസ്ട്രിബ്യൂഷനും',
    summaryMl: 'കമ്പനിയുടെ മൊത്തം പ്രവർത്തന ലാഭവും പാർട്ണർമാർക്കുള്ള വീതിക്കലും കാണാം.',
    keywords: ['company result', 'owner distribution', 'net profit', 'ലാഭം', 'ഓണർ'],
    stepsMl: [
      'Company Result പേജിൽ കമ്പനിയുടെ മൊത്തം വരവ്, ചെലവ്, അറ്റാദായം എന്നിവ കാണാം.',
      'Owner Distribution പേജിൽ ഓണർമാർക്ക് നൽകുന്ന തുക രേഖപ്പെടുത്താം.',
    ],
  },
  {
    id: 'accounting-audit',
    routeKey: 'Audit & Corrections',
    pageLabelMl: 'ഓഡിറ്റ് & കറക്ഷൻസ് (Audit & Corrections)',
    titleMl: 'തിരുത്തലുകളുടെ ഓഡിറ്റ് വിവരങ്ങൾ പരിശോധിക്കുക',
    summaryMl: 'ആരൊക്കെ എപ്പോഴൊക്കെ എന്ത് തിരുത്തലുകൾ വരുത്തി എന്ന് പരിശോധിക്കാം.',
    keywords: ['audit', 'log', 'history', 'corrections', 'ഓഡിറ്റ്'],
    stepsMl: [
      'തീയതിയും ബ്രാഞ്ചും അനുസരിച്ച് സിസ്റ്റത്തിൽ നടന്ന എല്ലാ തിരുത്തലുകളുടെയും ചരിത്രം ഇവിടെ കാണാം.',
    ],
  },

  // ── Reports ───────────────────────────────────────────────────────────────
  {
    id: 'reports-all',
    routeKey: 'All Reports',
    pageLabelMl: 'റിപ്പോർട്ടുകൾ (Reports)',
    titleMl: 'റിപ്പോർട്ടുകൾ പരിശോധിക്കുക & ഡൗൺലോഡ് ചെയ്യുക',
    summaryMl: 'കമ്പനി, ഗ്യാരേജ്, വാഹന ചെലവ്, ഇൻവെസ്റ്റർ, റിസീവബിൾ റിപ്പോർട്ടുകൾ എടുക്കാം.',
    keywords: ['report', 'pdf', 'csv', 'export', 'download', 'print', 'റിപ്പോർട്ട്'],
    stepsMl: [
      'Reports പേജിൽ നിന്ന് നിങ്ങൾക്ക് വേണ്ട റിപ്പോർട്ട് (ഉദാ: Vehicle Cost, Investor Fund Report, Buyer Receivables) തിരഞ്ഞെടുക്കുക.',
      'തീയതിയും ബ്രാഞ്ചും ഫിൽട്ടർ ചെയ്ത് റിപ്പോർട്ട് പരിശോധിക്കുക.',
      'ആവശ്യമെങ്കിൽ Export / Print ബട്ടൺ വഴി ഡൗൺലോഡ് ചെയ്യാം.',
    ],
  },

  // ── Settings ──────────────────────────────────────────────────────────────
  {
    id: 'settings-theme-branches',
    routeKey: 'Appearance & Theme',
    pageLabelMl: 'സെറ്റിംഗ്സ് (Settings)',
    titleMl: 'തീം & ബ്രാഞ്ചുകൾ ക്രമീകരിക്കുക',
    summaryMl: 'ലൈറ്റ്/ഡാർക്ക് മോഡ്, ബ്രാഞ്ചുകൾ, അക്കൗണ്ടുകൾ എന്നിവ ക്രമീകരിക്കാം.',
    keywords: ['settings', 'theme', 'dark', 'light', 'branch', 'account', 'സെറ്റിംഗ്സ്', 'തീം'],
    stepsMl: [
      'Appearance & Theme പേജിൽ ലൈറ്റ്/ഡാർക്ക് മോഡും നിറങ്ങളും മാറ്റാം.',
      'Garages / Branches പേജിൽ പുതിയ ബ്രാഞ്ചുകൾ കാണാനും ക്രമീകരിക്കാനും സാധിക്കും.',
    ],
  },
];

const ROUTE_NORMALIZE: Record<string, string> = {
  Overview: 'Dashboard',
  Dashboard: 'Dashboard',
  Vehicles: 'Stock / Investor',
  'Stock / Investor': 'Stock / Investor',
  'Sold Vehicles': 'Sold Vehicles',
  'Customer Vehicles': 'Customer Vehicles',
  'Garage Jobs': 'Garage Jobs',
  Labour: 'Labour',
  Inventory: 'Inventory',
  'Investor Fund': 'Investor Fund',
  'Vehicle Sales': 'Vehicle Sales',
  Collections: 'Collections',
  'Sale Corrections & Refunds': 'Sale Corrections & Refunds',
  'Investor Profit & Interim': 'Investor Profit & Interim',
  'Reconciliation & Settlement': 'Reconciliation & Settlement',
  'Garage Revenue': 'Garage Revenue',
  'Company Income': 'Company Income',
  'Company Expenses': 'Company Expenses',
  'Running Capital': 'Running Capital',
  'Company Result': 'Company Result',
  Transactions: 'Transactions',
  'Owner Distribution': 'Owner Distribution',
  'Audit & Corrections': 'Audit & Corrections',
  Reports: 'All Reports',
  'All Reports': 'All Reports',
  'Company Consolidated': 'All Reports',
  'Garage-wise': 'All Reports',
  'Vehicle Cost': 'All Reports',
  'Investor Fund Report': 'All Reports',
  'Buyer Receivables': 'All Reports',
  'Appearance & Theme': 'Appearance & Theme',
  'Garages / Branches': 'Appearance & Theme',
};

export function normalizeGuideRoute(activeRoute: string): string {
  return ROUTE_NORMALIZE[activeRoute] ?? activeRoute;
}

export function searchGuideItems(query: string): AccountantGuideItem[] {
  const q = query.trim().toLowerCase();
  if (!q) return [];
  const tokens = q.split(/\s+/).filter(Boolean);
  return ACCOUNTANT_GUIDE_ITEMS
    .map((item) => {
      const haystack = [
        item.titleMl,
        item.summaryMl,
        item.pageLabelMl,
        item.routeKey,
        ...item.keywords,
        ...item.stepsMl,
      ]
        .join(' ')
        .toLowerCase();
      let score = 0;
      for (const token of tokens) {
        if (item.keywords.some((k) => k.toLowerCase().startsWith(token))) score += 4;
        else if (item.keywords.some((k) => k.toLowerCase().includes(token))) score += 3;
        else if (item.titleMl.toLowerCase().includes(token) || item.routeKey.toLowerCase().includes(token)) score += 2;
        else if (haystack.includes(token)) score += 1;
      }
      return { item, score };
    })
    .filter((entry) => entry.score > 0)
    .sort((a, b) => b.score - a.score)
    .map((entry) => entry.item);
}

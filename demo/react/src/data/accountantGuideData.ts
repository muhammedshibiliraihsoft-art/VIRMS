export interface AccountantGuideItem {
  id: string;
  routeKey: string;
  pageLabelMl: string;
  titleMl: string;
  summaryMl: string;
  keywords: string[];
  stepsMl: string[];
  noteMl?: string;
}

export const ACCOUNTANT_GUIDE_ITEMS: AccountantGuideItem[] = [
  // ── Quick Entry Hub ───────────────────────────────────────────────────────
  {
    id: 'quick-entry-overview',
    routeKey: 'Quick Entry',
    pageLabelMl: 'ക്വിക്ക് എൻട്രി ഹബ് (Quick Entry)',
    titleMl: 'എല്ലാ എൻട്രികളും ഒറ്റ പേജിൽ ചെയ്യുക (Excel-പോലെ)',
    summaryMl: 'Investor Pool, Company & Garage Pool, Shared Inventory എന്നീ 3 ഭാഗങ്ങളിലെയും മുഴുവൻ എൻട്രികളും ഇവിടെ നിന്ന് വേഗത്തിൽ ചേർക്കാം.',
    keywords: ['quick entry', 'entry hub', 'excel', 'fast', 'all in one', 'എൻട്രി', 'ക്വിക്ക്'],
    stepsMl: [
      'മുകളിൽ Investor & Vehicle Pool, Company & Garage Pool, Shared Inventory എന്നിവയിൽ നിന്ന് ആവശ്യമുള്ള വിഭാഗം തിരഞ്ഞെടുക്കുക (അല്ലെങ്കിൽ സെർച്ച് ബോക്സിൽ ടൈപ്പ് ചെയ്യുക).',
      'ചെയ്യേണ്ട എൻട്രി (ഉദാ: Fund Added, Register Vehicle + Purchase, Vehicle Expense, Pay Seller, Confirm Sale, Garage Job Cost, Company Expense, Stock In) കാർഡിൽ ക്ലിക്ക് ചെയ്യുക.',
      'കാറ്റഗറി ആവശ്യമുള്ളിടത്ത് Smart Search ബോക്സിൽ ടൈപ്പ് ചെയ്ത് സെർച്ച് ചെയ്യാം; പുതിയ കാറ്റഗറി വേണമെങ്കിൽ പേര് അടിച്ച് Enter അമർത്തിയാൽ ഉടനെ ഡാറ്റാബേസിൽ സേവ് ആകും.',
      'Save Entry അമർത്തിയാൽ തത്സമയം പ്രധാന ലെഡ്ജറിൽ സേവ് ആകും; താഴെയുള്ള ലിസ്റ്റിൽ നിന്ന് എപ്പോൾ വേണമെങ്കിലും Open / Edit ചെയ്യാനും കഴിയും.',
    ],
  },
  // ── Dashboard / Overview ──────────────────────────────────────────────────
  {
    id: 'dash-overview',
    routeKey: 'Dashboard',
    pageLabelMl: 'ഡാഷ്‌ബോർഡ് (Dashboard)',
    titleMl: 'ബിസിനസ്സിന്റെ ഇന്നത്തെ നില ഒറ്റനോട്ടത്തിൽ കാണുക',
    summaryMl: 'മൊത്തം ക്യാഷ് ബാലൻസ്, സ്റ്റോക്കിലുള്ള വാഹനങ്ങൾ, വരവ്-ചെലവ് ചാർട്ടുകൾ എന്നിവ കാണാം.',
    keywords: ['dashboard', 'overview', 'home', 'kpi', 'balance', 'summary', 'ഡാഷ്ബോർഡ്'],
    stepsMl: [
      'മുകളിലെ KPI കാർഡുകളിൽ ഇപ്പോഴത്തെ മൊത്തം വാഹനങ്ങൾ, ക്യാഷ്/ബാങ്ക് ബാലൻസ്, ലാഭ-നഷ്ട നില എന്നിവ ഉടൻ കാണാം.',
      'താഴെയുള്ള ചാർട്ടുകളും റീസന്റ് ആക്ടിവിറ്റി ലിസ്റ്റും നോക്കിയാൽ അവസാനമായി നടന്ന വരവ്-ചെലവുകളും വില്പനകളും മനസ്സിലാക്കാം.',
      'ഏറ്റവും പുതിയ കണക്കുകൾ കാണാൻ മുകളിലെ റിഫ്രഷ് (Update) ബട്ടൺ ക്ലിക്ക് ചെയ്താൽ മതി.',
    ],
  },
  {
    id: 'dash-branch-filter',
    routeKey: 'Dashboard',
    pageLabelMl: 'ഡാഷ്‌ബോർഡ് (Dashboard)',
    titleMl: 'ഗ്യാരേജ് / ബ്രാഞ്ച് തിരിച്ച് കണക്കുകൾ കാണുക',
    summaryMl: 'എല്ലാ ബ്രാഞ്ചുകളുടെയും ഒരുമിച്ചോ, ഒരു ബ്രാഞ്ചിന്റെ മാത്രമായോ വിവരങ്ങൾ കാണാം.',
    keywords: ['branch', 'garage', 'filter', 'location', 'ബ്രാഞ്ച്', 'ഗ്യാരേജ്'],
    stepsMl: [
      'മുകളിലെ ടോപ്പ് ബാറിൽ കാണുന്ന Branch ഡ്രോപ്പ്‌ഡൗൺ ക്ലിക്ക് ചെയ്യുക.',
      'എല്ലാ ബ്രാഞ്ചുകളും ഒരുമിച്ച് കാണാൻ "All Garages" തിരഞ്ഞെടുക്കുക, അല്ലെങ്കിൽ ആവശ്യമുള്ള ബ്രാഞ്ച് മാത്രം തിരഞ്ഞെടുക്കുക.',
      'ബ്രാഞ്ച് മാറ്റുന്നതോടെ പേജിലെ കാർഡുകളും ഗ്രാഫുകളും ആ ബ്രാഞ്ചിന് അനുസരിച്ച് തനിയെ മാറും.',
    ],
  },
  {
    id: 'dash-navigation',
    routeKey: 'Dashboard',
    pageLabelMl: 'ഡാഷ്‌ബോർഡ് (Dashboard)',
    titleMl: 'മറ്റു പേജുകളിലേക്ക് വേഗത്തിൽ മാറുക',
    summaryMl: 'വാഹനങ്ങൾ, ജോബ്സ്, ഇൻവെസ്റ്റർ ഫണ്ട്, അക്കൗണ്ടിംഗ്, റിപ്പോർട്ടുകൾ എന്നിവയിലേക്ക് പോകാം.',
    keywords: ['menu', 'navigation', 'page', 'swipe', 'sidebar', 'മെനു', 'പേജ്'],
    stepsMl: [
      'വലിയ സ്ക്രീനിൽ ഇടതുവശത്തെ മെനുവിൽ നിന്നും, മൊബൈൽ/ടാബ്‌ലെറ്റിൽ താഴെയുള്ള ഗ്ലാസ് നാവിഗേഷൻ ബാറിൽ നിന്നും വേണ്ട പേജ് തിരഞ്ഞെടുക്കാം.',
      'പേജുകൾക്കിടയിൽ സ്ക്രീൻ ഇടത്തോട്ടോ വലത്തോട്ടോ സ്വൈപ്പ് ചെയ്തും വേഗത്തിൽ മാറാവുന്നതാണ്.',
      'ലോഗ് ഔട്ട് ചെയ്യണമെങ്കിൽ മുകളിൽ ഇടതുവശത്തെ Mullas Garage ഐക്കണിൽ ക്ലിക്ക് ചെയ്യുക.',
    ],
    noteMl: 'Operations, Analytics, Financial എന്നീ ടാബുകൾ ഉടൻ വരാനിരിക്കുന്ന ഫീച്ചറുകളാണ് (Coming Soon).',
  },

  // ── Stock / Investor ──────────────────────────────────────────────────────
  {
    id: 'stock-register-vehicle',
    routeKey: 'Stock / Investor',
    pageLabelMl: 'സ്റ്റോക്ക് / ഇൻവെസ്റ്റർ (Stock / Investor)',
    titleMl: 'പുതിയ വാഹനം രജിസ്റ്റർ ചെയ്യുക (+ Register Vehicle)',
    summaryMl: 'വാങ്ങിയ പുതിയ വാഹനവും അതിന്റെ പർച്ചേസ് വിലയും ഫണ്ടിംഗും ഒറ്റയടിക്ക് ചേർക്കാം.',
    keywords: ['vehicle', 'register', 'add', 'new', 'vandi', 'car', 'purchase', 'buy', 'വാഹനം', 'വണ്ടി'],
    stepsMl: [
      'പേജിന്റെ മുകളിൽ വലതുവശത്തുള്ള "+ Register Vehicle" എന്ന കറുത്ത ബട്ടൺ ക്ലിക്ക് ചെയ്യുക.',
      'വാഹനത്തിന്റെ Registration നമ്പർ, Model / description, Branch, Purchase cost (വാങ്ങിയ വില), Seller name, Seller phone എന്നിവ കൃത്യമായി നൽകുക.',
      'വാഹനം ഇൻവെസ്റ്റർ ഫണ്ട് ഉപയോഗിച്ചാണ് വാങ്ങുന്നതെങ്കിൽ Investor-നെ തിരഞ്ഞെടുത്ത് Investor Fund allocation തുക നൽകുക. ബാക്കി തുക കമ്പനിയുടെ Running Capital ആയി സിസ്റ്റം തനിയെ കണക്കാക്കും.',
      'Purchase date തിരഞ്ഞെടുക്കുക. ഭാവിയിലെ തീയതിയാണെങ്കിൽ മഞ്ഞ വാണിംഗ് കാണിക്കും — അത് ശരിയാണെങ്കിൽ "Confirm & Save" അമർത്തി സേവ് ചെയ്യാം.',
      'വാങ്ങുമ്പോൾ അഡ്വാൻസ് കൊടുത്തിട്ടുണ്ടെങ്കിൽ Initial payment amount-ഉം പണം കൊടുത്ത Account-ഉം ചേർക്കുക; ഫോട്ടോ ഉണ്ടെങ്കിൽ Upload photo വഴി ചേർത്ത് Save അമർത്തുക.',
    ],
    noteMl: 'അഡ്വാൻസ് തുക നൽകിയില്ലെങ്കിൽ "No advance paid" എന്നും, മൊത്തം തുക സെല്ലർക്ക് കൊടുക്കാനുണ്ടെന്നും (Payable) കണക്കാക്കും.',
  },
  {
    id: 'stock-edit-vehicle',
    routeKey: 'Stock / Investor',
    pageLabelMl: 'സ്റ്റോക്ക് / ഇൻവെസ്റ്റർ (Stock / Investor)',
    titleMl: 'വാഹന വിവരങ്ങളും പർച്ചേസ് തീയതിയും എഡിറ്റ് ചെയ്യുക (Edit Vehicle)',
    summaryMl: 'രജിസ്ട്രേഷൻ, മോഡൽ, ഫോട്ടോ, വില, സെല്ലർ, ഇൻവെസ്റ്റർ, പർച്ചേസ് തീയതി എന്നിവ തിരുത്താം.',
    keywords: ['edit', 'update', 'change', 'date', 'purchase date', 'future', 'thiruthal', 'എഡിറ്റ്', 'തീയതി'],
    stepsMl: [
      'ലിസ്റ്റിൽ നിന്ന് മാറ്റം വരുത്തേണ്ട വാഹനത്തിൽ ക്ലിക്ക് ചെയ്ത് Vehicle Workspace തുറക്കുക.',
      'മുകളിൽ വലതുവശത്തുള്ള "Edit Vehicle" ബട്ടൺ ക്ലിക്ക് ചെയ്യുക (അല്ലെങ്കിൽ Purchase ഭാഗത്തെ "Edit Purchase & Funding" ക്ലിക്ക് ചെയ്യുക).',
      'തിരുത്തേണ്ട Registration, Model, Purchase cost, Seller name, Seller phone, Investor, Investor Fund allocation, Purchase date എന്നിവ മാറ്റുക.',
      'പർച്ചേസ് ചെലവോ ഫണ്ടിംഗോ മാറ്റുമ്പോൾ കാരണം (Reason) നൽകുന്നത് ഓഡിറ്റിന് നല്ലതാണ്.',
      'ഭാവിയിലെ തീയതിയാണെങ്കിൽ മുകളിൽ മഞ്ഞ വാണിംഗ് ബോക്സ് വരും — ഉറപ്പാക്കി "Confirm & Save" ക്ലിക്ക് ചെയ്താൽ തടസ്സമില്ലാതെ സേവ് ആകും.',
    ],
    noteMl: 'സേവ് ചെയ്ത ശേഷം Vehicle Workspace-ൽ "Added <തീയതി> · Edited <തീയതി>" എന്നും Purchase കാർഡിൽ "Purchase date <തീയതി> · Edited <തീയതി>" എന്നും കൃത്യമായി കാണാം.',
  },
  {
    id: 'stock-pay-seller',
    routeKey: 'Stock / Investor',
    pageLabelMl: 'സ്റ്റോക്ക് / ഇൻവെസ്റ്റർ (Stock / Investor)',
    titleMl: 'സെല്ലർക്ക് പണം നൽകുക / റീഫണ്ട് ചെയ്യുക (Pay / Refund)',
    summaryMl: 'വാഹനം വാങ്ങിയ വകയിൽ സെല്ലർക്ക് കൊടുക്കാനുള്ള ബാക്കി തുക ഗഡുക്കളായോ ഒന്നിച്ചോ നൽകാം.',
    keywords: ['pay', 'seller', 'installment', 'payment', 'refund', 'cash', 'bank', 'കൊടുക്കാൻ', 'പണം'],
    stepsMl: [
      'Vehicle Workspace തുറന്ന് Purchase കാർഡിലെ "Pay" ബട്ടൺ ക്ലിക്ക് ചെയ്യുക.',
      'പണം നൽകുന്ന Account (Cash / Bank), നൽകുന്ന തുക (Amount), Reference നമ്പർ, തീയതി എന്നിവ നൽകി Save അമർത്തുക.',
      'ഉടൻ തന്നെ Paid തുക കൂടുകയും Payable ബാക്കി തുക കുറയുകയും അക്കൗണ്ട് ബാലൻസ് അപ്‌ഡേറ്റ് ആകുകയും ചെയ്യും.',
      'സെല്ലർക്ക് കൊടുത്ത പണം ഏതെങ്കിലും കാരണത്താൽ തിരികെ വാങ്ങിയാൽ "Refund" ബട്ടൺ ഉപയോഗിച്ച് അത് രേഖപ്പെടുത്താം.',
    ],
  },
  {
    id: 'stock-add-expense',
    routeKey: 'Stock / Investor',
    pageLabelMl: 'സ്റ്റോക്ക് / ഇൻവെസ്റ്റർ (Stock / Investor)',
    titleMl: 'വാഹന ചെലവുകൾ ചേർക്കുക (+ Add expense)',
    summaryMl: 'റിപ്പയർ, പെയിന്റിംഗ്, ടിങ്കറിംഗ്, പാർട്സ് തുടങ്ങിയ നേരിട്ടുള്ള ചെലവുകൾ ചേർക്കാം.',
    keywords: ['expense', 'chelav', 'repair', 'parts', 'inventory', 'add expense', 'ചെലവ്'],
    stepsMl: [
      'Vehicle Workspace-ൽ "Direct vehicle expenses" തലക്കെട്ടിന് നേരെയുള്ള "+ Add expense" ബട്ടൺ ക്ലിക്ക് ചെയ്യുക.',
      'ഇൻവെന്ററിയിൽ നിന്നുള്ള സ്പെയർ പാർട്സ് ആണ് ഉപയോഗിച്ചതെങ്കിൽ മുകളിലെ Inventory ഭാഗത്ത് നിന്ന് പ്രോഡക്റ്റും അളവും തിരഞ്ഞെടുക്കുക (സ്റ്റോക്കിൽ നിന്ന് തനിയെ കുറയും).',
      'ചെലവിന്റെ വിവരം (Description), തുക (Amount), തീയതി (Effective date) എന്നിവ നൽകുക. ഇൻവെസ്റ്റർ ഫണ്ടിൽ നിന്നാണോ Running Capital-ൽ നിന്നാണോ എന്നതും തിരഞ്ഞെടുക്കാം.',
      'ഇപ്പോൾ തന്നെ പണം കൊടുത്തതാണെങ്കിൽ Initial payment amount-ഉം Account-ഉം നൽകി Save ചെയ്യുക.',
      'ചേർത്ത ചെലവിന് പിന്നീട് പണം കൊടുക്കാൻ "Pay" ബട്ടണും, തിരുത്താൻ "Edit"-ഉം, റീഫണ്ടിന് "Refund"-ഉം ഉപയോഗിക്കാം.',
    ],
    noteMl: 'ഓരോ ചെലവിന്റെയും താഴെ ആ ചെലവിന്റെ തീയതിയും എഡിറ്റ് ചെയ്തിട്ടുണ്ടെങ്കിൽ Edited തീയതിയും കാണിക്കും.',
  },
  {
    id: 'stock-confirm-sale',
    routeKey: 'Stock / Investor',
    pageLabelMl: 'സ്റ്റോക്ക് / ഇൻവെസ്റ്റർ (Stock / Investor)',
    titleMl: 'വാഹനം വിൽക്കുക (Confirm Sale)',
    summaryMl: 'വാഹനം കസ്റ്റമർക്ക് വിൽക്കുമ്പോൾ ബയർ വിവരങ്ങളും വിറ്റ വിലയും രേഖപ്പെടുത്താം.',
    keywords: ['sale', 'sell', 'vikkan', 'buyer', 'customer', 'confirm sale', 'വിൽപ്പന', 'സെയിൽ'],
    stepsMl: [
      'Vehicle Workspace-ന്റെ ഏറ്റവും താഴെ കാണുന്ന "Confirm Sale" ബട്ടൺ ക്ലിക്ക് ചെയ്യുക.',
      'വാങ്ങുന്നയാളുടെ പേര് (Buyer name), ഫോൺ നമ്പർ, വിറ്റ തുക (Sale price), വിറ്റ തീയതി (Sold date) എന്നിവ നൽകുക.',
      'കസ്റ്റമറിൽ നിന്ന് അഡ്വാൻസോ മുഴുവൻ തുകയോ ലഭിച്ചെങ്കിൽ Initial receipt amount-ഉം പണം വാങ്ങിയ Account-ഉം തിരഞ്ഞെടുക്കുക.',
      'Save ചെയ്താൽ വാഹനത്തിന്റെ സ്റ്റാറ്റസ് "Sold" ആകുകയും Sold Vehicles പേജിലേക്ക് മാറുകയും ചെയ്യും.',
    ],
    noteMl: 'വാഹനത്തിന് Purchase റെക്കോർഡ് ചേർത്തിട്ടുണ്ടെങ്കിൽ മാത്രമേ Confirm Sale ബട്ടൺ ലഭ്യമാകൂ. ഇല്ലെങ്കിൽ ആദ്യം "Record Purchase" ചെയ്യുക.',
  },
  {
    id: 'stock-move-branch',
    routeKey: 'Stock / Investor',
    pageLabelMl: 'സ്റ്റോക്ക് / ഇൻവെസ്റ്റർ (Stock / Investor)',
    titleMl: 'വാഹനത്തിന്റെ ബ്രാഞ്ച് മാറ്റുക (Move Branch)',
    summaryMl: 'ഒരു ബ്രാഞ്ചിൽ നിന്ന് മറ്റൊരു ബ്രാഞ്ചിലേക്ക് വാഹനം മാറ്റാം.',
    keywords: ['move', 'branch', 'transfer', 'shift', 'മാറ്റുക', 'ട്രാൻസ്ഫർ'],
    stepsMl: [
      'Vehicle Workspace-ന്റെ മുകളിൽ വലതുവശത്തുള്ള "Move Branch" ബട്ടൺ ക്ലിക്ക് ചെയ്യുക.',
      'വാഹനം മാറ്റേണ്ട പുതിയ Branch തിരഞ്ഞെടുത്ത് Reason നൽകി Save അമർത്തുക.',
    ],
  },

  // ── Sold Vehicles ─────────────────────────────────────────────────────────
  {
    id: 'sold-receipt-refund',
    routeKey: 'Sold Vehicles',
    pageLabelMl: 'വിറ്റ വാഹനങ്ങൾ (Sold Vehicles)',
    titleMl: 'ബാക്കി തുക വാങ്ങുക, സെയിൽ തിരുത്തുക, ലാഭം ഉറപ്പിക്കുക',
    summaryMl: 'വിറ്റ വാഹനങ്ങളുടെ ബാക്കി കളക്ഷൻ (Receipt), സെയിൽ തിരുത്തൽ (Correct Sale), പ്രോഫിറ്റ് കൺഫർമേഷൻ എന്നിവ ചെയ്യാം.',
    keywords: ['sold', 'receipt', 'collection', 'correct sale', 'profit', 'recovery', 'വിറ്റ', 'ബാക്കി'],
    stepsMl: [
      'Sold Vehicles ലിസ്റ്റിൽ നിന്ന് വാഹനം തുറക്കുക.',
      'Confirmed Sale കാർഡിൽ ബയർ തരാനുള്ള ബാക്കി തുക (Receivable) ഉണ്ടെങ്കിൽ "Receipt" ബട്ടൺ ക്ലിക്ക് ചെയ്ത് പണം സ്വീകരിച്ച Account-ഉം തുകയും രേഖപ്പെടുത്തുക.',
      'വിറ്റ വിലയിൽ മാറ്റം വരുത്തണമെങ്കിൽ "Correct Sale" ക്ലിക്ക് ചെയ്ത് പുതിയ വിലയും കാരണവും നൽകുക; അധികം വാങ്ങിയ തുക തിരികെ നൽകാൻ "Refund" ഉപയോഗിക്കുക.',
      'കണക്കുകളെല്ലാം ശരിയായാൽ മുകളിലുള്ള "Confirm capital recovery" അല്ലെങ്കിൽ Financial Position കാർഡിലെ "Confirm Result" വഴി ഇൻവെസ്റ്റർ/കമ്പനി ലാഭവിഹിതം ഉറപ്പിക്കാം.',
    ],
  },

  // ── Customer Vehicles ─────────────────────────────────────────────────────
  {
    id: 'customer-vehicles',
    routeKey: 'Customer Vehicles',
    pageLabelMl: 'കസ്റ്റമർ വാഹനങ്ങൾ (Customer Vehicles)',
    titleMl: 'സർവീസ് കസ്റ്റമർ വാഹനങ്ങൾ ചേർക്കുക & കാണുക',
    summaryMl: 'വില്പനയ്ക്കുള്ളതല്ലാതെ സർവീസിനും റിപ്പയറിനുമായി വരുന്ന കസ്റ്റമർ വാഹനങ്ങൾ കൈകാര്യം ചെയ്യാം.',
    keywords: ['customer', 'service', 'client', 'vehicle', 'കസ്റ്റമർ', 'സർവീസ്'],
    stepsMl: [
      'കസ്റ്റമർ വാഹനത്തിന്റെ രജിസ്ട്രേഷൻ നമ്പർ, മോഡൽ, ഉടമയുടെ പേര്, ഫോൺ നമ്പർ എന്നിവ ചേർക്കുക.',
      'നിലവിലുള്ള വാഹനങ്ങൾ തിരഞ്ഞ് അവയുടെ പഴയ സർവീസ് വിവരങ്ങൾ കാണാനും പുതിയ ഗ്യാരേജ് ജോബ് തുടങ്ങാനും കഴിയും.',
    ],
  },

  // ── Garage Jobs & Labour ──────────────────────────────────────────────────
  {
    id: 'garage-jobs',
    routeKey: 'Garage Jobs',
    pageLabelMl: 'ഗ്യാരേജ് ജോബ്സ് (Garage Jobs)',
    titleMl: 'ജോബ് കാർഡ് തുടങ്ങുക, പാർട്സ് ചേർക്കുക, ബിൽ ചെയ്യുക',
    summaryMl: 'ഗ്യാരേജിൽ വരുന്ന വർക്കുകളുടെ ജോബ് കാർഡ്, സ്പെയർ പാർട്സ്, ലേബർ, കസ്റ്റമർ ബില്ലിംഗ് എന്നിവ ചെയ്യാം.',
    keywords: ['job', 'garage', 'repair', 'work order', 'bill', 'invoice', 'ജോബ്', 'റിപ്പയർ'],
    stepsMl: [
      'പുതിയ വർക്ക് കാർഡ് തുടങ്ങാൻ "New Job" ക്ലിക്ക് ചെയ്ത് ബ്രാഞ്ചും വാഹനവും തിരഞ്ഞെടുക്കുക.',
      'ജോബിൽ ഉപയോഗിച്ച സ്പെയർ പാർട്സ് (Inventory) ഉം ലേബർ ചാർജുകളും ചേർക്കുക.',
      'വർക്ക് പൂർത്തിയാകുമ്പോൾ ജോബ് സ്റ്റാറ്റസ് "Completed" ആക്കി കസ്റ്റമർ പേമെന്റ് (Receipt) രേഖപ്പെടുത്തുക.',
    ],
  },
  {
    id: 'labour',
    routeKey: 'Labour',
    pageLabelMl: 'ലേബർ (Labour)',
    titleMl: 'ലേബർ ചാർജുകൾ & വർക്ക് നിരക്കുകൾ',
    summaryMl: 'ജോബ് കാർഡുകളിലെ മെക്കാനിക് ലേബർ ചാർജുകൾ ചേർക്കാനും പരിശോധിക്കാനും ഉപയോഗിക്കാം.',
    keywords: ['labour', 'labor', 'mechanic', 'charge', 'പണി', 'ലേബർ'],
    stepsMl: [
      'വിവിധ സർവീസ് വർക്കുകളുടെ ലേബർ ഇനങ്ങളും നിരക്കുകളും ഇവിടെ കാണാം.',
      'പുതിയ ലേബർ ഇനങ്ങൾ ചേർക്കാനും ആവശ്യമായ തിരുത്തലുകൾ വരുത്താനും സാധിക്കും.',
    ],
  },

  // ── Inventory ─────────────────────────────────────────────────────────────
  {
    id: 'inventory-manage',
    routeKey: 'Inventory',
    pageLabelMl: 'ഇൻവെന്ററി (Inventory)',
    titleMl: 'സ്പെയർ പാർട്സ് സ്റ്റോക്ക് ചേർക്കുക & നിയന്ത്രിക്കുക',
    summaryMl: 'പാർട്സുകൾ ചേർക്കാനും സ്റ്റോക്ക് എണ്ണം കൂട്ടാനും കുറവ് പരിശോധിക്കാനും ഉപയോഗിക്കാം.',
    keywords: ['inventory', 'stock', 'parts', 'spare', 'product', 'item', 'സ്റ്റോക്ക്', 'പാർട്സ്'],
    stepsMl: [
      'പുതിയ പ്രോഡക്റ്റ് ചേർക്കാൻ Add Product ക്ലിക്ക് ചെയ്ത് പേര്, യൂണിറ്റ്, Purchase price, Retail price എന്നിവ നൽകുക.',
      'പുതിയ സ്റ്റോക്ക് വരുമ്പോൾ Stock In വഴി അളവ് കൂട്ടുക.',
      'Vehicle Expense-ലോ Garage Job-ലോ ഈ പാർട്സ് തിരഞ്ഞെടുക്കുമ്പോൾ സ്റ്റോക്ക് തനിയെ കുറയുകയും ചെലവിലേക്ക് ചേരുകയും ചെയ്യും.',
    ],
  },

  // ── Investor Fund & Investment Management ─────────────────────────────────
  {
    id: 'investor-fund-credit',
    routeKey: 'Investor Fund',
    pageLabelMl: 'ഇൻവെസ്റ്റർ ഫണ്ട് (Investor Fund)',
    titleMl: 'ഇൻവെസ്റ്ററെ ചേർക്കുക & ഫണ്ട് ക്രെഡിറ്റ് / റിട്ടേൺ ചെയ്യുക',
    summaryMl: 'ഇൻവെസ്റ്റർമാരുടെ പ്രൊഫൈലും അവർ നൽകുന്ന മൂലധനവും തിരികെ നൽകലും രേഖപ്പെടുത്താം.',
    keywords: ['investor', 'fund', 'credit', 'return', 'principal', 'capital', 'ഇൻവെസ്റ്റർ', 'ഫണ്ട്'],
    stepsMl: [
      'പുതിയ ഇൻവെസ്റ്ററെ ചേർക്കാൻ മുകളിലുള്ള "+ Add Investor" ബട്ടൺ ക്ലിക്ക് ചെയ്ത് പേര് നൽകുക.',
      'ഇൻവെസ്റ്റർ പണം നൽകുമ്പോൾ "Credit Fund" ക്ലിക്ക് ചെയ്ത് Branch, Investor, പണം കയറിയ Account, തുക, തീയതി എന്നിവ ചേർക്കുക.',
      'ഉപയോഗിക്കാതെ ബാക്കിയുള്ള മൂലധനം ഇൻവെസ്റ്റർക്ക് തിരികെ നൽകാൻ "Return principal" ബട്ടൺ ഉപയോഗിക്കുക.',
      'ഫണ്ട് ക്രെഡിറ്റ് ചെയ്തതിൽ തെറ്റുണ്ടെങ്കിൽ ആ വരിയിലെ Edit/Correct ബട്ടൺ വഴി തിരുത്താം.',
    ],
  },
  {
    id: 'vehicle-sales-collections',
    routeKey: 'Vehicle Sales',
    pageLabelMl: 'വെഹിക്കിൾ സെയിൽസ് (Vehicle Sales)',
    titleMl: 'മുഴുവൻ വാഹന വില്പനകളും ബാക്കി തുകയും കാണുക',
    summaryMl: 'വിറ്റ എല്ലാ വാഹനങ്ങളുടെയും സെയിൽ തുക, കിട്ടിയ തുക, കിട്ടാനുള്ള ബാക്കി എന്നിവ പരിശോധിക്കാം.',
    keywords: ['vehicle sales', 'sales', 'due', 'receivable', 'സെയിൽസ്'],
    stepsMl: [
      'Branch, Investor അല്ലെങ്കിൽ Search ഉപയോഗിച്ച് ആവശ്യമുള്ള സെയിൽ കണ്ടെത്തുക.',
      'ആ വരിയിൽ നിന്ന് നേരിട്ട് "Receipt" (പണം വാങ്ങാൻ), "Refund" (ബയർക്ക് തിരികെ നൽകാൻ), "Correct Sale" (വില തിരുത്താൻ) എന്നിവ ചെയ്യാം.',
    ],
  },
  {
    id: 'collections-page',
    routeKey: 'Collections',
    pageLabelMl: 'കളക്ഷൻസ് (Collections)',
    titleMl: 'കസ്റ്റമർമാരിൽ നിന്ന് കിട്ടാനുള്ള ബാക്കി തുകകൾ വാങ്ങുക',
    summaryMl: 'പണം മുഴുവൻ കിട്ടാത്ത സെയിലുകൾ മാത്രം വേർതിരിച്ച് കണ്ട് Receipt രേഖപ്പെടുത്താം.',
    keywords: ['collections', 'due', 'pending', 'receipt', 'balance', 'കളക്ഷൻ', 'ബാക്കി'],
    stepsMl: [
      'ബാക്കി തുക (Due) ഉള്ള വാഹനങ്ങളുടെ ലിസ്റ്റിൽ നിന്ന് വേണ്ട വരിയുടെ നേരെയുള്ള "Receipt" ക്ലിക്ക് ചെയ്യുക.',
      'ലഭിച്ച തുക, പണം കയറിയ Account, തീയതി എന്നിവ നൽകി Save അമർത്തുക.',
    ],
  },
  {
    id: 'sale-corrections-refunds',
    routeKey: 'Sale Corrections & Refunds',
    pageLabelMl: 'സെയിൽ തിരുത്തലുകളും റീഫണ്ടുകളും',
    titleMl: 'സെയിൽ വില തിരുത്തലും ബയർ റീഫണ്ടും',
    summaryMl: 'വില്പന വിലയിലോ അഡ്വാൻസിലോ മാറ്റം വന്നാൽ തിരുത്തലും റീഫണ്ടും രേഖപ്പെടുത്താം.',
    keywords: ['correction', 'refund', 'buyer refund', 'റീഫണ്ട്', 'തിരുത്തൽ'],
    stepsMl: [
      'ബന്ധപ്പെട്ട സെയിൽ തിരഞ്ഞെടുത്ത് വില മാറ്റാൻ "Correct Sale"-ഉം അധിക തുക തിരികെ നൽകാൻ "Refund"-ഉം ക്ലിക്ക് ചെയ്യുക.',
      'കാരണവും (Reason) ശരിയായ തുകയും Account-ഉം നൽകി Save ചെയ്യുക.',
    ],
  },
  {
    id: 'investor-profit-interim',
    routeKey: 'Investor Profit & Interim',
    pageLabelMl: 'ഇൻവെസ്റ്റർ പ്രോഫിറ്റ് & ഇന്ററിം',
    titleMl: 'മാസന്തോറുമുള്ള ഇന്ററിം പ്രോഫിറ്റും ഡീൽ ലാഭവും',
    summaryMl: 'ഇൻവെസ്റ്റർക്കുള്ള ഇന്ററിം പേമെന്റ് കലണ്ടറും വിറ്റ വാഹനങ്ങളുടെ ലാഭവിഹിതവും നൽകാം.',
    keywords: ['profit', 'interim', 'share', 'calendar', 'payout', 'ലാഭം', 'പ്രോഫിറ്റ്'],
    stepsMl: [
      'ഇൻവെസ്റ്ററുടെ പ്രോഫിറ്റ് ഷെയർ കരാറും (Share Agreement) ഇന്ററിം പേമെന്റ് കലണ്ടറും ഇവിടെ നിന്ന് സെറ്റ് ചെയ്യാം.',
      'കൺഫേം ചെയ്ത ഡീൽ പ്രോഫിറ്റും ഇന്ററിം തുകയും പേമെന്റ് അക്കൗണ്ട് തിരഞ്ഞെടുത്ത് നൽകാവുന്നതാണ്.',
    ],
  },
  {
    id: 'reconciliation-settlement',
    routeKey: 'Reconciliation & Settlement',
    pageLabelMl: 'റീകൺസിലിയേഷൻ & സെറ്റിൽമെന്റ്',
    titleMl: 'കണക്ക് ഒത്തുനോക്കലും ഫൈനൽ സെറ്റിൽമെന്റും',
    summaryMl: 'മുൻകൂർ നൽകിയ ഇന്ററിം തുകയും ഫൈനൽ ലാഭ-നഷ്ടവും ഒത്തുനോക്കി സെറ്റിൽ ചെയ്യാം.',
    keywords: ['reconciliation', 'settlement', 'loss offset', 'final', 'സെറ്റിൽമെന്റ്'],
    stepsMl: [
      'ഓരോ ഇൻവെസ്റ്ററുടെയും പ്രിൻസിപ്പൽ, ഡീൽ പ്രോഫിറ്റ്, Loss Offset, നൽകിയ ഇന്ററിം തുക എന്നിവ ഇവിടെ ഒന്നിച്ച് പരിശോധിക്കാം.',
      'കണക്കുകൾ ഒത്തുനോക്കി ഉറപ്പാക്കിയ ശേഷം സെറ്റിൽമെന്റ് രേഖപ്പെടുത്താം.',
    ],
  },

  // ── Company Accounting ────────────────────────────────────────────────────
  {
    id: 'accounting-garage-revenue',
    routeKey: 'Garage Revenue',
    pageLabelMl: 'ഗ്യാരേജ് റവന്യൂ (Garage Revenue)',
    titleMl: 'ഗ്യാരേജ് സർവീസ് വരുമാനവും ബിൽ രസീതുകളും',
    summaryMl: 'സർവീസ് ജോബുകളിൽ നിന്നുള്ള വരുമാനവും കസ്റ്റമർ ബാക്കി തുകയും കൈകാര്യം ചെയ്യാം.',
    keywords: ['garage revenue', 'service income', 'revenue', 'വരുമാനം'],
    stepsMl: [
      'ഗ്യാരേജ് ജോബുകളിൽ നിന്നുള്ള ആകെ ബിൽ തുകയും ലഭിച്ച തുകയും കിട്ടാനുള്ള ബാക്കിയും ഇവിടെ കാണാം.',
      'ബാക്കി തുക ലഭിക്കുമ്പോൾ Receipt വഴി അക്കൗണ്ടിലേക്ക് വരവ് വെക്കാം.',
    ],
  },
  {
    id: 'accounting-income-expense',
    routeKey: 'Company Income',
    pageLabelMl: 'കമ്പനി വരവ് (Company Income)',
    titleMl: 'കമ്പനിയുടെ മറ്റ് വരവുകൾ രേഖപ്പെടുത്തുക',
    summaryMl: 'വാഹന വില്പന കൂടാതെയുള്ള കമ്പനി വരുമാനങ്ങൾ ഇവിടെ ചേർക്കാം.',
    keywords: ['company income', 'income', 'other income', 'വരവ്'],
    stepsMl: [
      '"+ Add" ബട്ടൺ ക്ലിക്ക് ചെയ്ത് Branch, Income Category, തുക, പണം ലഭിച്ച Account, തീയതി, വിവരണം എന്നിവ നൽകുക.',
      'Save ചെയ്താൽ അത് അക്കൗണ്ട് ബാലൻസിലേക്കും കമ്പനി റിസൾട്ടിലേക്കും ചേരും.',
    ],
  },
  {
    id: 'accounting-company-expenses',
    routeKey: 'Company Expenses',
    pageLabelMl: 'കമ്പനി ചെലവുകൾ (Company Expenses)',
    titleMl: 'വാടക, ശമ്പളം, ബില്ലുകൾ തുടങ്ങിയ കമ്പനി ചെലവുകൾ',
    summaryMl: 'ഒരു വാഹനത്തിന് മാത്രമല്ലാത്ത പൊതുവായ ഓഫീസ്/ഗ്യാരേജ് ചെലവുകൾ ചേർക്കാം.',
    keywords: ['expense', 'company expenses', 'salary', 'rent', 'bill', 'ചെലവ്', 'ശമ്പളം'],
    stepsMl: [
      '"+ Add" ബട്ടൺ ക്ലിക്ക് ചെയ്ത് Branch, Expense Category (ഉദാ: Rent, Salary, Electricity), തുക, Account, തീയതി എന്നിവ നൽകുക.',
      'പേമെന്റ് അടയ്ക്കാത്ത ബില്ലുകൾ പിന്നീട് Pay വഴി അടയ്ക്കാനും, തെറ്റ് വന്നാൽ തിരുത്താനും സാധിക്കും.',
    ],
  },
  {
    id: 'accounting-running-capital',
    routeKey: 'Running Capital',
    pageLabelMl: 'റണ്ണിംഗ് കാപിറ്റൽ (Running Capital)',
    titleMl: 'കമ്പനിയുടെ സ്വന്തം മൂലധന വിനിയോഗം കാണുക',
    summaryMl: 'ഇൻവെസ്റ്റർ ഫണ്ട് കൂടാതെ കമ്പനി സ്വന്തമായി വാഹനങ്ങളിൽ മുടക്കിയ തുക പരിശോധിക്കാം.',
    keywords: ['running capital', 'company capital', 'capital', 'കാപിറ്റൽ'],
    stepsMl: [
      'ഓരോ വാഹനത്തിന്റെയും പർച്ചേസിലും ചെലവുകളിലും കമ്പനിയുടെ Running Capital എത്ര രൂപ ഉപയോഗിച്ചു എന്ന് ഇവിടെ കാണാം.',
      'വാഹനം തുറന്ന് അതിന്റെ പർച്ചേസ് + എക്സ്പെൻസ് റണ്ണിംഗ് കാപിറ്റൽ ആകെ തുകയും പരിശോധിക്കാം.',
    ],
  },
  {
    id: 'accounting-result',
    routeKey: 'Company Result',
    pageLabelMl: 'കമ്പനി റിസൾട്ട് (Company Result)',
    titleMl: 'കമ്പനിയുടെ പ്രവർത്തന ലാഭനഷ്ടം പരിശോധിക്കുക',
    summaryMl: 'മൊത്തം വരവും ചെലവും കുറച്ചുള്ള കമ്പനിയുടെ അറ്റാദായം ഇവിടെ കാണാം.',
    keywords: ['company result', 'net profit', 'pnl', 'ലാഭം'],
    stepsMl: [
      'തീയതിയും ബ്രാഞ്ചും അനുസരിച്ച് കമ്പനിയുടെ വരുമാനവും ചെലവുകളും അറ്റാദായവും ഇവിടെ പരിശോധിക്കാം.',
    ],
  },
  {
    id: 'accounting-transactions',
    routeKey: 'Transactions',
    pageLabelMl: 'ട്രാൻസാക്ഷൻസ് (Transactions)',
    titleMl: 'ക്യാഷ് / ബാങ്ക് ഇടപാടുകളും അക്കൗണ്ട് ട്രാൻസ്ഫറും',
    summaryMl: 'എല്ലാ ക്യാഷ്/ബാങ്ക് അക്കൗണ്ടുകളുടെയും ബാലൻസും ഇടപാടുകളുടെ ചരിത്രവും കാണാം.',
    keywords: ['transaction', 'bank', 'cash', 'transfer', 'ledger', 'അക്കൗണ്ട്', 'ബാങ്ക്', 'ക്യാഷ്'],
    stepsMl: [
      'ഓരോ Cash / Bank അക്കൗണ്ടിലും ഇപ്പോൾ എത്ര ബാലൻസ് ഉണ്ട് എന്ന് മുകളിൽ കാണാം.',
      'ഒരു അക്കൗണ്ടിൽ നിന്ന് മറ്റൊന്നിലേക്ക് (ഉദാ: Cash -> Bank) പണം മാറ്റാൻ Transfer ഓപ്ഷൻ ഉപയോഗിക്കാം.',
    ],
  },
  {
    id: 'accounting-owner-distribution',
    routeKey: 'Owner Distribution',
    pageLabelMl: 'ഓണർ ഡിസ്ട്രിബ്യൂഷൻ (Owner Distribution)',
    titleMl: 'ഓണർമാർക്കുള്ള ലാഭവിഹിത വിതരണം',
    summaryMl: 'കമ്പനി ലാഭത്തിൽ നിന്ന് ഓണർമാർക്ക് നൽകുന്ന തുക രേഖപ്പെടുത്താം.',
    keywords: ['owner distribution', 'owner', 'drawings', 'payout', 'ഓണർ'],
    stepsMl: [
      'ഓണർമാർക്ക് നൽകുന്ന തുക, Account, തീയതി, വിവരണം എന്നിവ നൽകി രേഖപ്പെടുത്താം.',
    ],
  },
  {
    id: 'accounting-audit',
    routeKey: 'Audit & Corrections',
    pageLabelMl: 'ഓഡിറ്റ് & കറക്ഷൻസ് (Audit & Corrections)',
    titleMl: 'എല്ലാ തിരുത്തലുകളുടെയും ഓഡിറ്റ് ലോഗ് കാണുക',
    summaryMl: 'കണക്കുകളിൽ വരുത്തിയ മാറ്റങ്ങളും കാരണങ്ങളും തീയതിയും പരിശോധിക്കാം.',
    keywords: ['audit', 'log', 'history', 'corrections', 'ഓഡിറ്റ്'],
    stepsMl: [
      'ആര്, എപ്പോൾ, ഏത് റെക്കോർഡിൽ, എന്ത് തിരുത്തൽ വരുത്തി എന്നതിന്റെ പൂർണ്ണ ചരിത്രം ഇവിടെ പരിശോധിക്കാം.',
    ],
  },

  // ── Reports ───────────────────────────────────────────────────────────────
  {
    id: 'reports-all',
    routeKey: 'All Reports',
    pageLabelMl: 'റിപ്പോർട്ടുകൾ (Reports)',
    titleMl: 'റിപ്പോർട്ടുകൾ പരിശോധിക്കുക & എക്സ്പോർട്ട് ചെയ്യുക',
    summaryMl: 'Company Consolidated, Garage-wise, Vehicle Cost, Investor Fund, Buyer Receivables റിപ്പോർട്ടുകൾ എടുക്കാം.',
    keywords: ['report', 'pdf', 'csv', 'export', 'download', 'print', 'റിപ്പോർട്ട്'],
    stepsMl: [
      'Reports പേജിൽ നിന്ന് ആവശ്യമുള്ള റിപ്പോർട്ട് കാർഡ് തിരഞ്ഞെടുക്കുക.',
      'ബ്രാഞ്ചും തീയതിയും ഫിൽട്ടർ ചെയ്ത് വിവരങ്ങൾ ഒത്തുനോക്കുക.',
      'പ്രിന്റ് എടുക്കാനോ ഫയലായി സൂക്ഷിക്കാനോ Export / Print ബട്ടൺ ഉപയോഗിക്കാം.',
    ],
  },

  // ── Settings ──────────────────────────────────────────────────────────────
  {
    id: 'settings-theme-branches',
    routeKey: 'Appearance & Theme',
    pageLabelMl: 'സെറ്റിംഗ്സ് (Settings)',
    titleMl: 'തീം & ഗ്യാരേജ് ബ്രാഞ്ചുകൾ ക്രമീകരിക്കുക',
    summaryMl: 'ലൈറ്റ്/ഡാർക്ക് മോഡ്, കളർ തീം, ബ്രാഞ്ച് വിവരങ്ങൾ എന്നിവ ക്രമീകരിക്കാം.',
    keywords: ['settings', 'theme', 'dark', 'light', 'branch', 'account', 'സെറ്റിംഗ്സ്', 'തീം'],
    stepsMl: [
      'Appearance & Theme പേജിൽ നിന്ന് Light / Dark മോഡും തീം നിറവും മാറ്റാം.',
      'Garages / Branches പേജിൽ ബ്രാഞ്ചുകളുടെ പേരും വിശദാംശങ്ങളും പരിശോധിക്കാം.',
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

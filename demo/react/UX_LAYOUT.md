# VIRMS UX & Layout Guide (`UX_LAYOUT.md`)

This guide is derived directly from the UX improvements implemented on the **Vehicle Position & Finance Detail Modal** (`Phase5WorkspaceView.tsx`). Use it as the shared blueprint for **How to Create UX** and the **Shared Layout for Cards & Pop-ups** across VIRMS (`demo/react/`).

---

## 1. How to Create UX

1. **Start from the User's Decision Flow:**
   - Identify the exact question the user is answering on the screen (e.g., *"How much did this vehicle cost, what did it sell for, and what is the net Profit/Loss?"*).
   - Surface the answer to that primary question **above the fold** before showing supporting line items or history.
2. **Establish Clear Hierarchy & Grouping:**
   - Group related figures into distinct visual tiers:
     - **Tier 1 (Primary Summary):** 2–3 key totals (e.g., `Total cost`, `Sale price`, `Calculated result` with a Profit/Loss badge).
     - **Tier 2 (Supporting Breakdown):** Secondary allocations and balances (`Purchase cost`, `Vehicle expenses`, `Investor Fund`, `Running Capital`, `Net collected`, `Receivable/Payable`).
     - **Tier 3 (Disclaimers & Audit Notes):** Required canonical/accounting notices kept intact below the metrics.
3. **Prevent Errors & Remove Redundant Controls:**
   - **Never duplicate status and action:** If an item already displays a `PAID` status badge, do **not** render a disabled `Paid` button next to `Refund` / `Correct`. Only render the `Pay` button when an unpaid balance exists.
   - Disable destructive/invalid actions with clear inline context rather than letting the user hit a late error.
4. **Provide Clear, Immediate Feedback:**
   - Use `tabular-nums` for all currency and quantity values so columns align cleanly.
   - Keep loading states (`role="status"`), inline error alerts (`role="alert"`), and status badges (`Paid`, `Unpaid`, `Profit`, `Loss`, `Sold`, `Active`) consistent with VIRMS theme tokens (`--theme-primary`, `.dashboard-card-solid`, `dark:` variants).

---

## 2. Shared Layout for Top Chrome, Cards & Lists

### Compact Top Section & Settings-Only Module Status
- **No Extra Data-Source Row:** Place `BackendBadge` / `DemoBadge` inline inside `TopBar` rather than adding a dedicated vertical row above `<main>`.
- **Compact Page Header:** Use `pb-2`, `text-lg sm:text-xl` title, `mt-0.5 text-[11px]` subtitle, and `gap-2.5 sm:gap-3` section spacing to maximize viewport space for content.
- **Compact KPI Strip (`PageKpiRow`):** Keep KPI cards compact (`min-h-[54px]`, `px-3 py-2 sm:px-3.5 sm:py-2.5`, `gap-2`, `text-lg sm:text-xl tabular-nums`).
- **Settings-Only Module Status:** Do **not** repeat `Vehicles: ON`, `Investment: ON`, `Accounting: ON`, or `Garage: ON` pills in operational page headers. Display company module ON/OFF states centrally in **Settings -> Modules** (`SettingsAdminView.tsx`), while keeping all `useCompanyModuleStates()` business-rule guards active in code.

### Zero Nested ("Back") Wrapper Cards
- **Single-Layer Elevation:** Never wrap a grid of entity cards or a list of row cards inside an outer `rounded-2xl border bg-white p-4` container. Render cards and full-width rows directly on the page canvas with crisp 1px borders (`border-[#eee6de] dark:border-zinc-800`).
- **No Filler Count Cards:** Do not create standalone bordered cards solely to hold a filter dropdown and a record-count label; keep toolbar controls inline in a single compact row.

### Summary & Preview Cards

Use **solid cards** (`.dashboard-card-solid` / `rounded-2xl border border-[#e2d8ce] dark:border-zinc-700`) for summaries, structured sections, and live calculation previews:

- **Header Row:** Left-aligned title (`text-xs font-extrabold`), right-aligned status pill (`rounded-full px-2.5 py-0.5 text-[10px] font-bold`).
- **Primary Summary Strip:** `grid grid-cols-1 gap-2 sm:grid-cols-3` with nested metric tiles (`rounded-xl border border-[#ede7e1] bg-white px-3 py-2 dark:border-zinc-800 dark:bg-zinc-900`) and `tabular-nums` values.
- **Supporting Breakdown Grid:** `grid grid-cols-2 gap-x-4 gap-y-2 border-t pt-2.5 text-[11px] tabular-nums sm:grid-cols-3`.
- **When to Use Cards vs. Pop-ups:**
  - Use **Cards** for at-a-glance KPIs, summary breakdowns, entity grids, and inline live previews (e.g., inventory auto-total calculation).
  - Use **Pop-ups / Modals** for multi-field create/edit forms, stock-in actions, detailed item workspaces, and paginated history logs so the main page stays uncluttered.

### Entity Card (Card + Image) Standard Layout
Whenever a grid displays an entity with an image or visual preview (such as Vehicle cards in `Phase5WorkspaceView.tsx`), use this exact card anatomy and responsive grid (`grid grid-cols-2 gap-3 sm:grid-cols-[repeat(auto-fill,minmax(200px,225px))]`):

```tsx
<div className="flex flex-col rounded-2xl border border-[#eee6de] bg-white p-2 shadow-2xs transition hover:border-[#dfd4c8] hover:shadow-md dark:border-zinc-800 dark:bg-zinc-950/60 dark:hover:border-zinc-700">
  {/* 1. Top 4:3 Media / Image Placeholder with top-left Status Pill */}
  <button type="button" className="group flex flex-1 flex-col text-left cursor-pointer">
    <div className="relative flex aspect-[4/3] w-full items-center justify-center overflow-hidden rounded-xl border border-dashed border-[#dfd4c8] bg-[#faf7f4] text-gray-300 transition group-hover:border-[#cbbcae] dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-600">
      <span className="absolute left-2 top-2 rounded-full bg-white/95 px-2 py-0.5 text-[9px] font-bold text-gray-800 shadow-xs dark:bg-zinc-900/95 dark:text-gray-100">
        {statusLabel}
      </span>
      <ImageIcon className="h-7 w-7" />
    </div>

    {/* 2. Primary Title (left) + Secondary Tag/Code (right) */}
    <div className="mt-2 flex items-baseline justify-between gap-1.5 px-0.5">
      <span className="truncate text-xs font-extrabold tracking-tight text-gray-950 dark:text-white">{title}</span>
      <span className="shrink-0 truncate text-[11px] font-semibold text-gray-700 dark:text-gray-300">{secondaryTag}</span>
    </div>

    {/* 3. Muted Context Subtitle */}
    <div className="mt-0.5 truncate px-0.5 text-[10px] text-gray-500 dark:text-gray-400">
      {branchName} · {statusSubtitle}
    </div>
  </button>

  {/* 4. Bottom Action Row (1–2 equal-width compact buttons) */}
  <div className="mt-2 flex items-center justify-between gap-1.5 border-t border-[#f0eae4] pt-2 dark:border-zinc-800">
    <button type="button" className="h-7 flex-1 rounded-lg border border-[#e2d8ce] px-2 text-[10px] font-bold ...">Open</button>
    <button type="button" className="h-7 flex-1 rounded-lg border border-[#e2d8ce] px-2 text-[10px] font-bold ...">Secondary</button>
  </div>
</div>
```

### Unified List System: Compact Cards + Full-Width Rows (`EntityViewToggle`)
All product and entity listing screens (`All Vehicles`, `Stock / Investor`, `Customer Vehicles`, `Sold Vehicles`, `Running Capital`, `Vehicle Sales`, `Collections`, `Sale Corrections & Refunds`, `Inventory`, `Garage Jobs`) support switching between **Compact Cards** and **Full-Width Rows** via `EntityViewToggle`:
- **Compact Cards Mode (`cards`):**
  - **With Image (Vehicles):** Use the `4:3` Entity Card layout above in a dense grid (`grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 gap-2.5`).
  - **Without Image (Inventory, Sales, Garage Jobs):** Omit the image box; render a compact card with Title + Status/Branch pill, 2–4 key `tabular-nums` figures, and 1–2 bottom action buttons.
- **Full-Width Rows / Table Mode (`rows`):**
  - Use the shared `LockedTableShell` component (`rounded-lg`, compact 8px border radius, `h-[clamp(280px,calc(100dvh-285px),600px)]` locked viewport height) with `LOCKED_TABLE_THEAD_CLASS` (`sticky top-0`) and `LOCKED_TABLE_TBODY_CLASS` so tables fill the remaining screen cleanly without growing the page as rows increase.
  - Keep row actions inline on the right of the same table row rather than splitting them onto a second blank row underneath.
  - **With Image (Vehicles):** Include a compact `4:3` mini-thumbnail (`h-9 w-12 shrink-0 rounded-md`) in the first cell.
  - **Without Image (Inventory, Sales, Fund Credits, Principal Returns, Garage Jobs, Accounting):** Clean `<table>` without placeholder image boxes.
  - **More Real Details, Zero Mock Data:** Rows surface expanded breakdown fields (e.g., `purchase_cost`, `total_cost`, `customer_charge_total`, `customer_outstanding_total`, `purchase_price`, `retail_price`, `margin`, `default_fitting_charge`, `sale_price`, `net_received`, `receivable`, `refund_payable`) **strictly from real API responses**—never invent or display mock/placeholder values.

---

## 3. Shared Layout for Pop-ups / Modals

All detail and action modals should follow the **Sticky Header + Scrollable Body** shell:

```tsx
<div className="fixed inset-0 z-40 flex items-start justify-center overflow-y-auto bg-black/45 p-3 pt-6 backdrop-blur-[1px] sm:items-center sm:p-6">
  <div
    role="dialog"
    aria-modal="true"
    className="my-auto flex max-h-[90vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-[#e2d8ce] bg-white shadow-2xl dark:border-zinc-700 dark:bg-zinc-900"
  >
    {/* Sticky Header (shrink-0) */}
    <div className="shrink-0 border-b border-[#efe7df] bg-white px-4 py-3.5 dark:border-zinc-800 dark:bg-zinc-900 sm:px-5">
      {/* Eyebrow + status pills + title + unmistakable Close (X) button */}
    </div>

    {/* Scrollable Body (flex-1 overflow-y-auto) */}
    <div className="flex-1 space-y-3 overflow-y-auto p-4 sm:p-5">
      {/* Primary summary card -> supporting sections -> line items */}
    </div>
  </div>
</div>
```

**Modal Rules:**
1. **Sticky Context & Close Control:** The entity title, status pill, and `X` close button stay pinned in `shrink-0` header so users never lose orientation while scrolling.
2. **Clean Action Hierarchy:** Primary action (`bg-[#18181b] text-white dark:bg-white dark:text-black`), secondary actions (`border border-[#e2d8ce]`), and no duplicate disabled status buttons (`Paid` button hidden when `PAID` badge is shown).
3. **Keyboard & Backdrop Safety:** Support `role="dialog" aria-modal="true"`, Escape key / backdrop click dismissal (guarded while a mutation is pending).

---

## 4. Explicit-Only Rollout Rule

- **Do NOT** automatically refactor or restyle other screens/cards when working on unrelated tasks.
- Apply this `UX_LAYOUT.md` guide **only** to the specific screens, cards, or modals explicitly requested by the user in a given task.

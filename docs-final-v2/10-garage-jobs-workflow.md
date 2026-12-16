# 10 — Garage Jobs & Work Workflow

Status: DRAFT V2 — Garage operations source after approval

### ADDITION — Customer Job cost payment (approved 2026-11-18)

- An actual payment to the workshop for a Customer Job cost may be recorded in instalments linked to that Job cost; show the remaining amount.
- Accounting owns each actual payment and records its cash effect once. A Job cost is not itself an actual payment.
- This decision does not determine final Company Profit recognition or authorize automatic payment.

## Scope and separation

The Garage Module operates within a Company and its Branches. A Branch/Garage is not a Tenant. Vehicle Management owns the single Company-wide Vehicle aggregate, stable identity, lifecycle, current Branch/location and movement history. Garage supports Stock Vehicle work and external-customer work as distinct per-Job contexts. Garage owns Job work/status/history, approved Job cost source, customer charge and Branch attribution; Investment owns Investor/Fund and financial events; Accounting owns actual Company receipts/payments and Garage Revenue. The Garage Module must function when Investment is OFF.

Every protected Garage action also requires authenticated Company membership, effective Branch assignment, enabled Garage module, role/action permission and object scope under 02. The frontend is presentation only. The Garage workflow does not add cross-Branch correction authority.

The BILLTECH legacy system is a process reference only. It does not define VIRMS architecture, UI, authentication, accounting rules, tyre-retail features or database schema. Use only real work concepts needed by this business.

## Company/Investor Stock Vehicle work

A funded Stock Vehicle has one active Investor responsibility. A Garage Job records the Company, working Branch, stable Vehicle UUID, explicit per-Job responsibility context, work, status and source references. A Job on an active Investor-funded Vehicle does not by itself debit Investor Fund. The approved financial source is recorded only by its owning module and authorized operation; actual Company Running Capital is separate. Relevant approved Job cost joins consolidated Vehicle costing once and keeps its original Branch attribution. Work in another Branch references the same Vehicle after a recorded movement; it never duplicates Vehicle identity or silently changes Investor responsibility.

Vehicle-level Labour Expense can be the total approved work cost. A manual Labour Payment to a worker is a separate Company/Branch transaction and is not automatically allocated to the Vehicle. Labour remains a managed record with basic details, Active/Inactive state, manual amount/date, optional note and payment history. Login, fixed salary, payroll, attendance, worker-to-Vehicle assignment, Work-Type scheduling and worker-level costing are not initial requirements unless separately approved.

## External customer Vehicle work

The same Vehicle UUID may later be used for external-customer Garage work after Investor responsibility ends. A new Job in that context does not affect the former Investor's Fund, principal, Profit, reconciliation or settlement. Job service-contact context is limited to Name and Phone; it does not prove legal Vehicle ownership or payer identity, and phone is not a unique identity key. The Garage workflow does not create a reusable Customer/CRM, merge, deduplication or marketing workflow. The approved field set is Name and Phone; whether each field is mandatory remains unresolved because no current Garage form or V2 rule establishes requiredness. Resolve that input before schema/API implementation or treat it as an explicit business-decision gate.

The Job records Vehicle, Company, Branch, context, work, approved cost source, agreed customer charge, OPEN/COMPLETED status and audit history. Accounting records the single actual Company receipt and Garage Revenue event; the Job references the Accounting receipt identifier rather than maintaining a second receipt amount. Outstanding balance is derived from charge and linked valid receipt/correction events. Each receipt requires an operator-supplied external reference unique Company-wide across Branches; another Company may use the same reference. Total valid receipts must not exceed the applicable Job charge, and a charge cannot be reduced below valid receipts. Do not add automatic refund or customer-credit behavior. The backend must enforce the cap atomically so concurrent receipts cannot over-collect. Conceptual flow: external-customer Job → work and approved costs → Garage charge/receivable → one Accounting receipt/revenue source → derived outstanding balance.

An agreed charge is not an actual receipt. Partial customer collection and remaining balance are recorded and visible. Investment Fund, Investor percentage, Investor principal recovery and Stock Vehicle positive-share allocation do not arise solely from the external customer Job. Any explicit investment relationship would require its own approved business rule rather than silent reuse of a funded Stock Vehicle workflow.

## Branch activity and correction

Every Job, work entry, movement and cost retains its Company, creating Branch, Vehicle and actor context. Authorized same-Company users may read previous-Branch history of a moved Vehicle. Phase 6 denies cross-Branch mutation by default and introduces no Company-level correction grant; a broader grant remains outside ordinary Phase 6 behavior. Transfer changes current Branch/location and preserves all prior Jobs, costs and source attribution. Company reports can consolidate a Vehicle and filter Branch activity without creating Branch financial silos.

The only current Garage Job status values are OPEN and COMPLETED. A new Job is OPEN. OPEN may transition to COMPLETED, and COMPLETED may be reopened to OPEN. While COMPLETED, work, cost, charge, and Vehicle Expense edit/reversal entries cannot be added or changed without reopening the Job first (absent an authorized post-completion override where explicitly permitted), while already-approved open `VehicleExpense` payable installments and refunds remain settleable through Vehicle Expense / Accounting without reopening the Job (`W4-BDR-02`). An unsold or unhanded-over Stock Vehicle (including 100%-Company-funded Stock Purchases) requires a `STOCK` Garage Job and cannot open an `EXTERNAL_CUSTOMER` Job until sold and handed over. Keep status values centralized and preserve status history with actor and time. Future status values may be added without changing Vehicle identity or rewriting Job history.

Amounts and outstanding balance are derived from their authoritative sources; an agreed charge is not a receipt. Actual Company receipt/payment and sensitive correction require human confirmation. A confirmed financial fact is never silently deleted or rewritten. Corrections preserve original record, old/new values, reason, actor and timezone-aware time and reconcile through the authoritative module without a second revenue or cost event.

When Garage is OFF, deny new Jobs, optional expansion of existing Jobs and unrelated new Garage charges. Authorized history/read access remains available. Actions strictly required to resolve already-open financial obligations may remain available only through their authoritative module (for example Accounting) and its normal role/object permissions. Do not create a generic Garage shutdown or settlement engine.

Under 01's automation levels, backend-calculated approved Job totals and customer outstanding balances are Level 1. Editable expected work/charge suggestions where allowed are Level 2. OPEN/COMPLETED Job status and unpaid customer charge are not receipts. Actual customer receipt is a Level 4 Accounting event; cost/payment and consequential correction use their owning module and authorized operation. Unusual Job/funding corrections are Level 5 manual exceptional handling with reason and audit; any resulting financial event still requires its own authorized confirmation. Garage automation does not grant Investment access, post Investor Fund money or settle a Stock Vehicle automatically.

## Materials, media and current exclusions

Initial parts/materials may be recorded as approved Vehicle or Job costs. Full stock-level Parts Inventory, barcodes, tyre-retail schemes, manufacturing and generic ERP processes are not required. The design may later integrate an approved Inventory module without changing the ownership of existing Job and financial history. Current approved Vehicle media/publication rules in 08 are not automatically expanded into a public gallery of external customer work; private customer records remain protected.

## Approved Business Decision Additions

### ADDITION — Company-wide approval mode governs Garage automation

**Status:** APPROVED BUSINESS DECISION

**Effective documentation state:** Current V2 addition

**Rule**
- The Company-wide Automation Approval setting in 01 governs consequential Garage automation. ON requires an authorized person to approve each proposed state-changing action; OFF allows only already-approved automation to run under existing Garage rules.
- For calculation-based or materially consequential automation, show compact Details beside Approve; the responsive popup explains business inputs, calculation and result.

**Scope**
- Garage Job and cost/charge automation, without creating Accounting events by itself.

**Preserve unchanged**
- Job status, costs and charges remain distinct from actual receipts/payments. Garage automation cannot post money or cross into Investment/Accounting without the owning module's authorized operation.

**Supersedes**
- None; this applies the Company-wide mode to Garage while preserving the existing automation levels.

**Implementation impact**
- Keep the approval action within the Garage workflow, call the owning backend operation, and retain the policy revision, approver and outcome. Do not add a global approval queue or redesign Garage UI as part of this rule.

### ADDITION — Pending Garage automation remains pending after mode changes

**Status:** APPROVED BUSINESS DECISION

**Effective documentation state:** Current V2 addition

**Rule**
- Turning Company-wide Automation Approval OFF affects future Garage automation only. Existing pending Job or cost/charge actions remain pending until separately approved or cancelled in the Garage workflow.

**Scope**
- Pending Garage automation actions.

**Preserve unchanged**
- Garage actions do not post actual Accounting receipts/payments or cross module ownership boundaries.

**Supersedes**
- None; this applies the global pending-action rule to Garage.

**Implementation impact**
- Do not batch-execute or erase pending Garage actions when the Company mode changes.

### ADDITION — Garage automation OFF remains within module ownership

**Status:** APPROVED BUSINESS DECISION

**Effective documentation state:** Current V2 addition

**Rule**
- Company-wide Automation Approval OFF can skip per-action confirmation only for a Garage action explicitly approved for automatic execution. It does not allow Garage to post an Accounting receipt/payment or cross module ownership.

**Scope**
- Consequential automated Garage Job, cost, or charge actions.

**Preserve unchanged**
- Actual Company receipts/payments remain Accounting events with real source evidence and their own authorized operation.

**Supersedes**
- SUPERSEDES EARLIER UNRESOLVED/STALE STATEMENT: Level 4 confirmation for every automated Garage action, only to the extent the action is explicitly approved for automation with the Company mode OFF; Accounting cash events retain Accounting ownership and authorization.

**Implementation impact**
- Keep Garage automation policy separate from Accounting posting permission; do not invent an automatic receipt or payment.

### ADDITION — external-customer Job service contact requiredness

**Status:** APPROVED BUSINESS DECISION (2026-11-17)

**Rule**
- When creating an external-customer Garage Job, service-contact **Name is required** and **Phone is optional**.
- Name and Phone remain context on that Job. Phone is not a unique identity or proof of Vehicle ownership or payer identity.

**Scope**
- External-customer Garage Job input and validation only. Stock Vehicle Job contact requirements are not changed.

**Supersedes**
- The earlier unresolved sentence in “External customer Vehicle work” about whether Name and Phone are mandatory.

**Implementation impact**
- Validate a nonblank Name on external-customer Job creation. Permit an absent Phone. Preserve the existing no-CRM/no-deduplication boundary.

### ADDITION — External-customer Job cost refunds and excess allocation (2026-11-18)

**Status:** APPROVED BUSINESS DECISION (Q123, Q124, Q132)

**Rule**
- When a workshop or other supplier returns money for an already-recorded external-customer Job cost, record the actual amount received once through Accounting and link it to that Job cost. This is money received by the Company; it is not a refund paid to the customer and does not create customer credit.
- Apply only the amount supported by the cost's remaining net actual payments after prior applied refunds. The rest must be assigned to a separate suitable Accounting record. If no eligible destination exists, the Accountant must explicitly create/select one before the refund can be completed.
- If the Accountant chooses a new Company Income record for the excess, require an active Income category and explanatory note. Create a separate Income event linked to the refund receipt; do not create a second cash movement or classify the excess automatically.
- The full actual receipt creates exactly one positive Cash/Bank movement. The applied cost portion and the Income classification are typed Accounting relationships; neither creates another movement.
- The payable balance is derived as current Job cost minus valid payments plus applied refunds. Future cost payments may not exceed that balance. A payment correction may not reduce net payments below previously applied refunds.

**Scope and module gates**
- Applies to costs on an external-customer Garage Job only. Garage and Accounting must be ON when the refund is recorded. Investment is not required for this Customer Job cost flow.
- Use the Job's Company and Branch scope and the existing authorized Branch/Company Accountant rules. Keep actual Cash/Bank ownership in Accounting.

**Preserve unchanged**
- A Garage cost refund is not generic Company Income by default and does not authorize customer refunds or credits. No refund edit/reversal workflow is added by this decision.
- Preserve the original cost, payments, refund, optional Income event, audit evidence and idempotent retry behavior.

**Supersedes**
- SUPERSEDES the earlier broad “do not add automatic refund or customer-credit behavior” statement only for an explicit incoming workshop/supplier refund linked to an external-customer Job cost. The exclusion on customer refunds/credit remains.

**Implementation impact**
- Recalculate under the locked Job transaction at posting time; reject a missing or stale Income classification rather than creating unclassified Income. Enforce exactly one refund source, one Cash/Bank movement and an exact excess Income application in PostgreSQL.

### ADDITION — FIFO Inventory Integration & Completed Stock Job Settlement (`W4-BDR-01`, `W4-BDR-02`, Wave 4 Reconciliation)

**Status:** APPROVED BUSINESS DECISION

**Rules**
- Customer Garage costs (`GARAGE_OUT`) and Stock Vehicle expenses (`VEHICLE_OUT`) may optionally attach Company/Branch FIFO `InventoryProduct` stock without requiring a separate `CompanyModuleCode.INVENTORY` toggle.
- Multi-batch FIFO consumptions track per-batch allocations (`StockMovementBatchAllocation`) so edits enforce the authoritative consumed FIFO floor (never deadlocking on weighted-average rounding) and full cancellation or stock-restoring refund (`RETURN_IN`) restores original `StockBatch` layers and queue priority paise-for-paise.
- Once a `RETURN_IN` `StockMovement` exists for a `GarageCustomerCost`, both Python services and PostgreSQL triggers block further cost corrections, payments, or payment corrections on that cost.
- While a Stock Garage Job is `COMPLETED`, new or edited work entries, costs, charges, and non-overridden Vehicle Expense corrections/reversals stay blocked, whereas cash installments and refunds on already-approved `VehicleExpense` rows remain settleable.

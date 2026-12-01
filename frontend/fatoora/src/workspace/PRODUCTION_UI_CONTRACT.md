# Production UI/UX Contract — Upgrade 25

Upgrade 15 freezes the React prototype as the frontend design contract. New backend work should integrate into these surfaces instead of creating parallel UI patterns.

## Canonical interaction rules

- Shared buttons default to `type=button`; forms must opt into submit behavior explicitly.
- Shared fields expose labels, required state, validation state and descriptive/error relationships to assistive technology.
- Mouse focus on checkboxes stays visually clean; keyboard focus remains visible.
- Global search supports Ctrl/Cmd+K, arrow-key result navigation, Enter selection, Escape close and focus restoration.
- Resizable sidebar/table columns support pointer and keyboard resizing.
- Inventory and payroll high-volume lists use bounded pagination contracts suitable for server pagination; 25/50/100 is the inventory page-size contract and payroll keeps 25/50/100.
- Dense table wrappers may scroll horizontally where necessary, but must not trap vertical page scrolling.
- Permission availability is fail-closed and must be enforced by the eventual backend as well as the UI.

## Backend integration rule

Prototype browser storage is demo persistence only. Production repositories/hooks must preserve the UI state contracts while moving authoritative state, permissions, audit records and configuration revisions to APIs.

## Freeze rule

After this upgrade, feature work should reuse the existing shell, fields, buttons, tables, management patterns, states and module navigation. Redesigns require an explicit product decision rather than incidental backend implementation.

## U23 — application-wide consistency freeze

U23 is the final cross-module visual/interaction normalization pass before production-state hardening. It does not redesign any module or replace domain-specific workspaces.

- Search controls reserve one canonical leading-icon lane so icons cannot overlap typed or placeholder text. Specialized Payroll grid-search geometry and Universal Document ribbon search remain intentional exceptions.
- Top-bar breadcrumb parents are real navigation actions. Truncated breadcrumb labels retain their full label through the native title affordance; the current location remains non-interactive and carries `aria-current=page`.
- Normal register/list tables use the page as the vertical scrolling surface. Horizontal overflow may remain local to a table wrapper. Bounded vertical scrolling is reserved for deliberate workspaces such as Timesheets, dialogs, pickers and finite option lists.
- Ordinary table wrappers do not reserve an empty vertical scrollbar gutter when no bounded vertical scrollbar exists.
- Form controls share the same sizing, focus, disabled, invalid and numeric/date reading behavior. Date/time/numeric values keep stable LTR/tabular reading even inside RTL business documents.
- Page, section and management action groups may wrap without squeezing titles, search fields or filters. Primary/secondary/quiet/destructive hierarchy remains owned by the shared Button component.
- Inventory and non-spreadsheet Payroll tables retain compact business density but may not use microscopic primary values. Timesheet cells and the Universal Document editor retain their specialized dense geometry.
- The shell exposes stable `data-area`, `data-active-nav` and `data-document-environment` hooks for QA and future production integration; page components must not introduce new global layout shells to solve local spacing issues.

After U23, search placement, breadcrumbs, normal table scrolling, form geometry and common toolbar/action rhythm are frozen shared UI contracts. Future module work should fix concrete defects through these shared patterns instead of adding another page-specific override layer.


## U24 — Production experience hardening

- Every business workspace must distinguish loading, true-empty, filtered no-results, recoverable request failure, partial failure, offline, permission denial, concurrent-update conflict, success and immutable/read-only states.
- Background refresh preserves the last usable data and current filters/selection. A recoverable request error belongs to the affected panel or command, not a full-page crash surface.
- Full-page error recovery is reserved for errors that make the current screen unsafe to continue; business users receive a safe recovery message and reference, with technical details secondary.
- Network loss is announced once and does not imply that server-authoritative commands completed. Reconnection triggers fresh server validation before queued or retried work is executed.
- Success feedback names the business result (for example, accounting posting created) rather than generic “Success”, and must not imply unrelated lifecycle states changed.
- Deep-linked restricted records return a permission state rather than masquerading as an empty/missing record. The message may describe the user’s allowed scope but must not disclose restricted record data.
- Optimistic concurrency/version checks are the production contract for mutable server records. The client never silently overwrites a newer revision.
- Keyboard focus remains visible, dialogs retain focus, reduced motion is respected, and ordinary coarse-pointer actions retain a practical touch target without inflating spreadsheet/editor controls.

## U25 — final production freeze and handoff

U25 closes the planned UI/UX upgrade sequence. The normal application surface is production-facing; internal QA utilities are opt-in and do not compete with business navigation.

- The Experience States laboratory and identity/access preview tools are available only when `VITE_ENABLE_UI_QA=true`. Normal builds expose the actual product navigation and authenticated-user context only.
- Sign out is a real shell callback rather than a decorative account-menu action.
- Business switching is wired to the active business context and the Businesses page reflects the actual active workspace.
- Known decorative/no-op controls in General Documents administration, reports, billing and Payroll organization/timesheet surfaces were removed or made functional. A visible action must either perform its prototype contract or be supplied by the production integration; do not add fake buttons to imply backend capability.
- General report and audit exports produce the currently filtered CSV dataset. Document numbering has a functional editable/discard/save interaction while retaining the rule that the backend owns final number reservation.
- QA-only placeholder pages and the obsolete shell-preview stylesheet were removed. Unknown normal Document navigation falls back to the real Documents overview instead of exposing a “scheduled prototype” surface.
- User-facing placeholder wording such as “prototype balance/user/relationship” was removed from ordinary operational copy. Internal source names/storage keys may retain `prototype` for migration stability until backend repositories replace them.
- `npm run verify:production-ui` performs a dependency-free structural gate for relative imports, CSS imports, known legacy runtime hazards, QA gating and required handoff contracts.
- `PRODUCTION_READINESS_CHECKLIST.md` is the authoritative backend/security/compliance/QA handoff checklist for converting fixture/local state into the live application.

After U25, this React implementation is frozen as the backend-ready product UI/UX specification. Regulatory implementation, server authority, security, real persistence, rendering and external integrations remain production engineering responsibilities rather than reasons to redesign the interface.

## U25.1 — Phase 2 corrective lifecycle freeze

The final corrective Phase 2 pass fixes the branch form/switch defects found after U25 and completes the invoice-family UI contract for Tax Invoice (388), Prepayment Tax Invoice (386), Credit Note (381) and Debit Note (383). Standard and Simplified lanes remain separate; VAT category/reason handling, prepayment references, immutable evidence and source-first correction behavior are now part of the frozen UI. Any further Phase 2 UI change should be corrective, backed by a backend integration requirement, or driven by a verified ZATCA specification change.

## U36 — Accounting VAT / Tax boundary

- VAT return preparation is an Accounting workflow; ZATCA Phase 2 owns e-invoice compliance and submission evidence only.
- Accounting VAT exposes Overview, Transactions, Reconciliation, Adjustments, Returns & filing, and Settings without duplicating source transactions.
- Posted VAT activity must drill to Journal and its operational source; exceptions are corrected at the source.
- Return finalization freezes a controlled snapshot and must not be possible while material VAT controls are unresolved.
- Filed means externally filed evidence has been recorded; the UI does not claim a direct ZATCA filing action unless a production backend integration actually provides it.


## U38 Accounting close workspace
- `Period Close` is a dedicated Accounting navigation destination and full-page workflow.
- Accounting Controls keeps fiscal calendar configuration only; it links into Period Close instead of embedding the close workflow.
- Period close shows Overview / Period review / Fiscal year / History with immutable closed-state evidence.
- Hard blockers cannot be overridden; warning acknowledgement is explicit and retained.
- Reopen and fiscal-year close are permission/approval-aware and never edit prior posted history.
- Inventory and Payroll readiness route back to their owning modules; no duplicate source transaction is created by close review.

## U40 — operational financial surfaces

- Operational modules remain production-usable when company Accounting is not connected. Local financial views must not be replaced by upgrade prompts.
- ZATCA E-Invoicing may summarize issued/outstanding/collected/overdue/VAT while keeping compliance state separate from Accounting posting state.
- Payroll exposes **Costs & Financials** separately for Internal Company and Rental Manpower using source-owned run/settlement/payment records.
- Inventory uses **Valuation & Cost** / **Financial Settings** terminology for its local finance surface; “Accounting” is reserved for the company-wide Accounting area except where describing an explicit integration/posting state.
- Connected/Standalone state is compact and contextual. Historical posting evidence survives disconnect; disconnected sources cannot create new handoffs.
- Module-local financial widgets are read models and navigation surfaces only. They cannot duplicate source records, journals or Bank/Cash effects.


## U41 — Accounting production freeze

- Accounting navigation is permission-filtered and deep routes are independently fail-closed. Hidden navigation is UX, not authorization; the backend must enforce the same permission/scope contract.
- Specialized finance roles expose only relevant destinations/actions. Read-only modes do not show enabled mutation controls.
- Accounting owns approvals, integrity, reports and company financial Audit Trail; ZATCA owns e-invoice compliance/submission evidence.
- Accounting Audit Trail is read-only, filterable, paginated, source-traceable and export permission-aware.
- Financial exports are separate permissions from read access.
- The U24 loading/error/offline/conflict/permission/immutable-state contract applies to every new Accounting production route.
- U26–U41 establishes the frozen Accounting frontend workflow contract for server/API integration.

## U50 prototype-wide scrolling contract

- Ordinary register/list tables never own vertical scrolling. Their wrapper may scroll horizontally for genuinely wide columns, while the page remains the vertical scroll owner.
- Module-specific `*table-wrap` classes follow the same rule across Documents, ZATCA, Accounting, Inventory, Payroll and Business Administration.
- Horizontal tabs/filter strips must not swallow vertical mouse-wheel input.
- Bounded local scrolling remains intentional only for spreadsheet/timesheet workspaces, drawers, dialogs, menus, pickers and document-editor canvases.
- A normal business page must continue to scroll when the pointer is over its table, card, filter strip, status row or other non-modal content.

## Upgrade 52 · Billing & Access foundation
Billing is an account-level subscription workspace rather than a Documents/ZATCA-only surface. It must support five independently entitled products (Documents, ZATCA Phase 2, Payroll, Inventory and Accounting), plan-level business capacity, unlimited internal business users, and a shared storage pool contributed by active products. Subscription entitlement, product setup/readiness, user authorization and business-scoped operating data are separate concepts. Billing navigation provides Overview, Plans & products, Usage & storage, Billing history and Payment & billing destinations. Pricing and payment truth remain backend/CMS-owned.

## Upgrade 53 · production plan selector
The Plans & products workspace provides three operating-scale choices: Essentials, Business and Scale. Plan selection changes capacity rather than removing core product functionality. Every plan keeps unlimited internal business users; the differentiators are business allowance, shared-storage contribution per active product, operating capacity and support level. A plan selection is a proposed subscription configuration only and does not mutate the current subscription until the later review/payment lifecycle confirms it. Product prices remain a separate, backend/CMS-owned catalog dimension and are configured after plan selection.

### Billing product configurator
The Plans & products workspace exposes Documents, ZATCA Phase 2, Payroll, Inventory and Accounting as independently selectable products. Each row shows the selected-plan catalog price, the storage contribution added to the shared business pool, current/proposed state and an explicit selection control. Existing product entitlements and the proposed subscription are kept visually distinct: selecting or removing a product only changes the proposed configuration until review/payment confirms the change. Product pricing shown by the prototype follows the launch catalog contract but remains backend/CMS-owned in production.


## Upgrade 55 · shared storage configurator
The proposed subscription computes shared storage as selected products × the selected plan's storage contribution plus any explicitly selected storage add-on. Storage is one pooled entitlement across enabled products; product-level usage is informational and never an isolated product quota. Optional storage capacity can be added without forcing a plan change. Add-on pricing shown in the prototype follows the launch catalog contract but remains backend/CMS-owned, and selecting an add-on is only a proposed subscription change until review/payment confirms it.

## Upgrade 56 · Billing pricing engine
The Plans & products workspace calculates a proposed recurring price from the selected operating plan, products, bundle tier, shared-storage add-on and billing cadence. Bundle savings are 5% at three selected products, 8% at four and 10% at all five. Monthly billing charges one recurring month; annual billing provides 12 months of access for the price of 10. VAT is shown at 15% after recurring discounts. All catalog prices, discount eligibility, tax treatment, proration and final payable totals remain server-authoritative and must be recalculated by the billing backend before review/payment; frontend calculations are presentation/state-preview only.

## Upgrade 63 · subscription change lifecycle
The Plans & products workspace compares the active subscription with the proposed configuration before checkout. Capacity expansion, product additions and paid storage additions are presented as immediate-after-payment changes; plan/product/storage reductions are scheduled for renewal and must never silently remove access or data. Downgrade eligibility checks current active-business count and current pooled-storage usage against the target entitlement, while internal users remain unlimited and therefore never block a downgrade. Mixed expansion/reduction proposals are explicitly identified and the billing backend must separate effective timing, proration and final payable amounts. Frontend proration is preview-only; server-side subscription/billing records remain authoritative.


## Upgrade 65 · payment, invoice & billing administration
Billing history is an account-level financial evidence register for subscription invoices, credits and refunds. Issued records are immutable in the UI; corrections create separate credit/refund evidence. The register supports scoped search/filtering, export, record inspection and download actions while production content remains backend-owned. Payment & billing administration separates the provider-managed payment method from legal billing identity and from application user permissions. Raw card credentials are never collected by the application UI; replacement methods remain pending until authoritative provider/backend confirmation. Renewal amount/date, VAT, refunds, credits, billing identity persistence and invoice delivery remain server-authoritative.

# Upgrade 103 — ZATCA prepayment 386 + adjustment VAT authority

Upgrade 103 closes the newest-frontend production gap for ZATCA prepayment tax invoices and document-level allowance/charge VAT without reopening the mature submission, credential, correction, Payroll, Inventory, Accounting, Billing or General Documents engines.

## Prepayment authority

- Production Standard and Simplified prepayment builders now persist `document_type_code=386` instead of failing closed in the browser.
- A final invoice may persist `prepayment_references`; the browser values are only draft intent. The Rust snapshot boundary reacquires each referenced prepayment under a transaction-scoped advisory lock and requires a frozen same-business type-code 386 source with the same buyer, currency, lane/environment and integration profile/EGS.
- The source must have successful `phase2_accepted` ZATCA evidence. The server sums prior retained `DocumentRelation(relation_type=settles)` application evidence and rejects over-application.
- The server reconstructs the accepted prepayment's frozen VAT-category/rate breakdown from invoice lines plus signed document-level adjustments. Partial application is allocated deterministically across the remaining frozen categories; retained relations store a category-level breakdown so subsequent applications cannot silently drift or over-consume a VAT category.
- Each authoritative category allocation is emitted as its own zero-value prepayment adjustment line with the original type-code 386 document reference and its KSA-31 taxable amount, KSA-32 tax amount, KSA-33 category and KSA-34 rate. Zero-rated/exempt/out-of-scope categories remain at 0%; historical standard-rated prepayments such as 5% are preserved rather than coerced to the current 15% rate.
- `PrepaidAmount` is the sum of the category taxable + category VAT applications, and `PayableAmount` is frozen as tax-inclusive total less that applied prepayment amount.

## Document allowance/charge VAT authority

- The shared Rust invoice canonicalizer recognizes `discount` as an allowance rather than silently mapping it to shipping.
- Each document adjustment is normalized with charge/allowance direction, VAT category/rate, absolute amount, tax amount and signed tax amount. Standard-rated adjustments require 15% VAT.
- Invoice tax equals line VAT plus signed adjustment VAT. Tax-exclusive amount equals line subtotal plus document charges minus document allowances.
- Rust and Python Phase 2 XML builders emit document `AllowanceCharge` elements and VAT-category tax subtotals that include their signed effect. `ChargeTotalAmount`, `AllowanceTotalAmount`, `PrepaidAmount` and `PayableAmount` are retained consistently.

## Scope protection

No new database table is introduced. Existing frozen snapshot, ZATCA record, document relation and audit authorities are reused. Credit/debit note source-first behavior remains unchanged. Upgrade 104 owns Phase 2 query scale, saved views and full-query export authority.

## Verification

Run `python3 scripts/verify-zatca-prepayment-adjustment-authority-upgrade103.py`, `PYTHONPATH=. python3 scripts/verify-zatca-prepayment-category-smoke-upgrade103.py`, the Upgrade 102/101/100 authority gates, `python3 scripts/verify-global-authority-baseline.py`, and the frozen frontend production suite. The executable smoke covers exempt 0%, standard 15%, and historical standard 5% prepayment categories in one final invoice.

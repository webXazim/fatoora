# Subscription expiry and retained records

Commercial entitlement remains the authority for paid work. A trial or paid period ending must not delete records or conceal the previously assigned business areas.

- Explicit acceptance-test plan activation changes the subscription to active, clears trial/cancellation deadlines, and establishes a bounded period using its billing interval. An already live active period is preserved. Activation remains idempotent and audited and creates no invoice or payment evidence. Expired/cancelled subscriptions can be reactivated only while the existing test flag is enabled; suspended subscriptions/accounts cannot.
- Generic subscription-product/business assignment history grants read-only discovery after ordinary expiry, cancellation, or restriction. This is separate from commercial entitlement. Legacy subscriptions never grant access. Account, subscription, or product suspension, inactive businesses, explicitly revoked assignments, and revoked user memberships remain closed.
- Reads retain current authorization and record scopes. Expired member permissions are reduced to view permissions. Normal Rust/Django command entry points still require current commercial entitlement, including commands whose role permission happens to be a view permission.
- Existing generated document artifacts, attachments, XML, and history use read entry points. Stored preview opens without a rendering job. New generation, issuing, changes, submission, delivery, initialization, and other paid commands remain gated. Inventory/Payroll skip automatic initialization for read-only access.
- The workspace shows a read-only notice and renewal action. Opening existing Documents from a list leads to its lifecycle/history rather than editing it. Accounting setup-only still cannot become an operational workspace through this exception.

## Deploy and validate

Deploy the Docs frontend, Django control plane, and Rust runtime together using `sh manage deploy`. For an account previously test-activated while its trial dates were stale, select Activate on the desired plan once after deployment. This repairs that account through the normal audited action; no direct database update or new trial is needed. Keep the acceptance-test flag enabled for the current testing exercise.

Regression checks: `tests/test_billing_retained_access.py`, the ignored PostgreSQL `docgen-auth` retained_access integration test (BILLING_TEST_DATABASE_URL must target a disposable QA database), and `npm run test:billing-retained-access`. The regular production-freeze, source-portability, production frontend build, and pinned Rust workspace compile gates also apply.

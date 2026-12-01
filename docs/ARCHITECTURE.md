# CS Fatoora architecture

The React workspace serves Phase 1 invoicing, Phase 2 e-invoicing, and the business and account settings those workflows use. Nginx serves the frontend and routes API requests to the owning runtime.

Django owns identity, MFA, browser sessions, token issuance, business roles, subscription administration, and schema migrations. Its ZATCA endpoints expose onboarding settings, readiness and retained evidence.

The Rust API owns invoices, numbered sequences, customer and supplier records, document lifecycle and verification. Phase 1 synchronizes a QR record with the invoice. Phase 2 binds its own immutable invoice snapshot, credentials and counter chain to an invoicing unit and environment.

The dispatcher publishes transactional outbox entries to NATS JetStream. Workers claim the matching PostgreSQL job before rendering PDFs, delivering customer copies, or processing ZATCA work. Phase 2 signing and transport run in isolated queues. Standard invoices use clearance before customer release. Simplified invoices use reporting. Simulation and production keep separate credentials, document state and evidence.

Public verification and signed customer links work without a workspace login. The application serves private invoices and evidence through authorized endpoints.

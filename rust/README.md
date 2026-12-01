# CS Fatoora Rust runtime

This workspace is CS Fatoora's authoritative application runtime.

- `services/api` — Axum HTTP API.
- `services/dispatcher` — PostgreSQL transactional outbox → NATS JetStream.
- `services/worker` — durable isolated worker queues.
- `crates/documents` — document lifecycle, exact finance, relations, attachments, Phase 1 state and Phase 2 document boundaries.
- `crates/business-runtime` — businesses, parties, definitions, templates, sequences, billing reads and runtime metadata.
- `crates/renderer` — native PDF/DOCX presentation.
- `crates/document-delivery` — signed customer links and SMTP delivery.
- `crates/zatca-*` — ZATCA credentials, UBL/signing SDK integration, orchestration and transport.

PostgreSQL is authoritative; JetStream distributes durable work. Django is not a runtime fallback.

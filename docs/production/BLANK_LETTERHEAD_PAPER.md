# Builder paper selection

The shared builder command bar uses one **Paper** selector:

- **Standard**: normal A4 output.
- **Blank letterhead paper**: A4 portrait with an empty 45 mm header area on the first page and 20 mm on continuation pages. Seller details, invoice title, QR and dates remain below the reserved space. No uploaded design or business default is applied.
- Configured business/default and named ready letterheads: uploaded stationery with its calibrated paper geometry.

Blank paper is stored as `paper_layout=letterhead` and `letterhead_selection=blank`, with no profile or version references. The setting persists through saving and issuance. The frozen selection is recorded in output metadata, and the integrity audit accepts blank paper without weakening uploaded-letterhead version requirements.

Deploy frontend, Django schema and Rust services together using the existing Docs deployment command. Migration `0026_blank_letterhead_paper` permits blank paper to be finalized without an uploaded asset and rejects blank preferences that reference assets.

Validation includes frontend build/production checks, renderer tests and visual PDFs, focused Django save/freeze/regeneration tests, migration/model consistency and an isolated application of migration 0026. The entire historical migration chain requires PostgreSQL; its PostgreSQL-only SQL cannot run on the local SQLite test backend.

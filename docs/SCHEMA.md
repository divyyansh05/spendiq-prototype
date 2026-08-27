<!--
docs/SCHEMA.md — Data model for SpendIQ.
Audience: Build agents (Stage 1 & 2) and the walkthrough. Grounded in DATA_PROFILE.md.
Two layers of the SQL store (raw_* and curated views), plus the Chroma collection schema.
-->

# SpendIQ — Data Model

Store paths (config, see `docs/TDD.md §7`):
- DuckDB: `data/processed/spendiq.duckdb`
- Chroma: `data/processed/chroma/`
- DQ report: `data/processed/dq_report.json`

---

## 1. Raw layer (`raw_*` in DuckDB)

One table per CSV, loaded 1:1 with pandera schema validation at the boundary. **No cleaning.** Rejected rows are quarantined to `dq_report.json` with the offending row and reason (see `docs/ADR.md` ADR-007). Row counts are the observed counts from `DATA_PROFILE.md §1`.

### 1.1 `raw_departments` (20 rows)

| Column | Type | Nullable | Notes |
|--------|------|----------|-------|
| department_id | VARCHAR | no (PK) | `DEPT-###` |
| name | VARCHAR | no | |
| cost_center_code | VARCHAR | no | `CC-#####` |
| vp_name | VARCHAR | no | |

Constraints observed: PK unique, no nulls.

### 1.2 `raw_vendors` (200 rows)

| Column | Type | Nullable | Notes |
|--------|------|----------|-------|
| vendor_id | VARCHAR | no (PK) | `VEND-#####` |
| vendor_name | VARCHAR | no | |
| tax_id | VARCHAR | no | synthetic `TX-########` |
| country | VARCHAR | no | |
| category | VARCHAR | no | ∈ {SaaS, IT Hardware, Cloud Infrastructure, Marketing Services, Logistics, Professional Services, Office Supplies, Facilities, Legal, Travel, Telecom, Staffing} |
| onboarded_date | DATE | no | |
| preferred_status | BOOLEAN | no | |
| risk_rating | VARCHAR | no | ∈ {Low, Medium, High} — 148 / 39 / 13 |
| payment_terms_default | INTEGER | no | net-days |
| status | VARCHAR | no | ∈ {Active, Suspended, Inactive} — 181 / 7 / 12 |

### 1.3 `raw_contracts` (80 rows)

| Column | Type | Nullable | Notes |
|--------|------|----------|-------|
| contract_id | VARCHAR | no (PK) | `CTR-####` |
| vendor_id | VARCHAR | no (FK → vendors) | 0 orphans |
| contract_name | VARCHAR | no | |
| contract_type | VARCHAR | no | ∈ {MSA, SOW, Subscription, Retainer, Blanket PO} |
| start_date | DATE | no | 2023-01-01 … 2026-01-15 |
| end_date | DATE | no | 2024-04-23 … 2028-11-11 |
| auto_renew | BOOLEAN | no | 45 True / 35 False |
| notice_period_days | INTEGER | no | |
| total_value_cap_usd | DECIMAL(18,2) | no | **USD-authoritative** (see ADR-009) |
| currency | VARCHAR | no | USD 72 / GBP 6 / EUR 2 — display only |
| payment_terms_days | INTEGER | no | governs over vendor default |
| status | VARCHAR | no | ∈ {Active, Expired, Terminated} — 47 / 33 / 0 |
| document_path | VARCHAR | **yes** (65 nulls) | populated for the 15 contracts with docs |

Known data-quality flags (not cleaned; surfaced by DQ report + curated views):
- CTR-0016 is `Active` but `end_date = 2025-12-31`, past the reference date.

### 1.4 `raw_purchase_orders` (1,967 rows)

| Column | Type | Nullable | Notes |
|--------|------|----------|-------|
| po_id | VARCHAR | no (PK) | `PO-#####` |
| vendor_id | VARCHAR | no (FK → vendors) | 0 orphans |
| contract_id | VARCHAR | **yes** (1,497 nulls, 76.1%) | FK → contracts; empty string treated as NULL at load |
| department_id | VARCHAR | no (FK → departments) | 0 orphans |
| po_date | DATE | no | 2023-01-01 … 2026-04-20 |
| line_description | VARCHAR | no | |
| total_amount | DECIMAL(18,2) | no | |
| currency | VARCHAR | no | USD 100% |
| status | VARCHAR | no | ∈ {Open, Received, Closed, Cancelled} — 287 / 600 / 956 / 124 |
| requestor_name | VARCHAR | no | |
| approval_level | VARCHAR | no | ∈ {Dept Head, VP, CFO, CEO} — 1095 / 579 / 234 / 59 |

### 1.5 `raw_invoices` (1,610 rows)

| Column | Type | Nullable | Notes |
|--------|------|----------|-------|
| invoice_id | VARCHAR | no (PK) | `INV-######` |
| po_id | VARCHAR | **yes** (37 nulls, 2.3%) | FK → purchase_orders; empty → NULL |
| vendor_id | VARCHAR | no (FK → vendors) | 0 orphans |
| invoice_date | DATE | no | 2023-01-10 … 2026-04-21 |
| due_date | DATE | no | |
| amount | DECIMAL(18,2) | no | |
| currency | VARCHAR | no | USD 100% |
| status | VARCHAR | no | ∈ {Paid, Pending, Overdue, Disputed} — 1301 / 77 / 148 / 84 |
| payment_terms_days | INTEGER | no | may disagree with contract (surfaced, see §2) |
| paid_date | DATE | **yes** (309 nulls) | populated iff status = Paid |

Cross-table integrity (all clean): every non-null FK resolves; blank strings treated as NULL at load.

---

## 2. Curated layer (SQL views over raw)

All views live in the `main` schema of the same DuckDB file, prefixed `curated_*` or `v_*`. Each view has a header comment: purpose, policy §, and the exact `REFERENCE_DATE = 2026-04-21` binding it uses. Views are `CREATE OR REPLACE VIEW` — cheap, deterministic, and re-derivable from raw.

Base curated views (typed passthroughs with derived columns):
- `curated_vendors` — `raw_vendors` + `is_active := status = 'Active'`.
- `curated_contracts` — `raw_contracts` + `days_to_expiry := end_date - REFERENCE_DATE`, `is_active_by_date := end_date >= REFERENCE_DATE`.
- `curated_pos` — `raw_purchase_orders` unchanged, exposed for uniform naming.
- `curated_invoices` — `raw_invoices` + `is_overdue := due_date < REFERENCE_DATE AND status <> 'Paid'`.

Question-anchored views (one per T-question class from `PLAN.md §Stage 2`):

| View | Grain | Columns | Purpose |
|------|-------|---------|---------|
| `v_contract_expiry` | contract_id | contract_id, vendor_id, contract_name, end_date, days_to_expiry, auto_renew, notice_period_days, notice_deadline | T3 renewal-window question (expected: 12 expiring ≤90d, 9 auto-renew — `DATA_PROFILE.md §16`). |
| `v_spend_by_vendor_ytd` | vendor_id | vendor_id, vendor_name, ytd_spend_usd, invoice_count | T1 top-vendors YTD (2026-01-01 … 2026-04-21); excludes `Disputed`. |
| `v_spend_by_vendor_ttm` | vendor_id | vendor_id, vendor_name, ttm_spend_usd, invoice_count | Rolling 12-month spend ending 2026-04-21. |
| `v_over_cap_contracts` | contract_id | contract_id, vendor_id, contract_name, total_value_cap_usd, cumulative_invoice_usd, over_by_usd, over_pct | T4 cap-breach (expected: 11 rows — `DATA_PROFILE.md §9`). |
| `v_terms_mismatch_invoices` | invoice_id | invoice_id, contract_id, contract_terms, invoice_terms, delta_days, direction (shorter/longer) | T3 AP-policy §2 terms mismatch (expected: 6 rows; 4 shorter — `§8`). |
| `v_duplicate_invoice_candidates` | pair (inv_a, inv_b) | invoice_a, invoice_b, vendor_id, amount, date_delta_days | T4 AP-policy §5 duplicate detection (expected: 13 pairs — `§10`). |
| `v_split_po_candidates` | pair (po_a, po_b) | po_a, po_b, vendor_id, department_id, po_date_a, po_date_b, combined_amount | T3 procurement §3 split-PO (expected: 10 pairs — `§11`). |
| `v_no_contract_over_10k_pos` | po_id | po_id, vendor_id, department_id, po_date, total_amount | Procurement §4 exception list (expected: 670 rows — `§6`). |
| `v_no_active_contract_over_50k_ytd_vendors` | vendor_id | vendor_id, vendor_name, ytd_spend_usd | T3 cross-source (expected: 20 vendors — `§6`). |

Every view header cites the driving policy § (procurement §3/§4/§7 or AP §2/§5/§6) so the agent can quote it in citations without re-reading the policy.

---

## 3. Document store (ChromaDB)

Single persistent client at `data/processed/chroma/`. One collection: `spendiq_docs`. Embedding model: `text-embedding-3-small` (OpenAI) with local-fallback `sentence-transformers/all-MiniLM-L6-v2` (see ADR-012).

Chunking: markdown `##` header sections; oversized sections split at 1,500 chars with 100-char overlap (see D-013 / ADR-004).

Chunk metadata schema:

| Field | Type | Notes |
|-------|------|-------|
| `doc_type` | string | ∈ {`contract`, `policy`} |
| `contract_id` | string | `CTR-####`; null for policy chunks |
| `vendor_id` | string | resolved from `raw_contracts` at ingestion; null for policies |
| `contract_name` | string | null for policies |
| `policy_id` | string | e.g. `POL-PROC-2025-01`; null for contracts |
| `section_title` | string | e.g. `§3 Renewal` — enables citation |
| `source_path` | string | relative path from repo root |
| `chunk_index` | int | 0-indexed within the source doc |
| `chunk_char_start` | int | offset in source text |
| `chunk_char_end` | int | offset in source text |

Documents ingested (see D-004 / ADR-003):
- 12 real markdown contracts (CTR-0002/0004/0005/0006/0007/0008/0009/0010/0011/0012/0014/0015).
- 3 PDF contracts (CTR-0001, CTR-0003, CTR-0013). Their `.md` siblings are stubs and are **skipped** via the stub heuristic (`file < 500 bytes` AND contains `"no contract terms"`).
- 3 policy markdown files.

---

## 4. Data-quality report

Written to `data/processed/dq_report.json` at ingestion. Includes row counts per raw table, null counts per column, FK-integrity checks (all pass), anomaly counts from `DATA_PROFILE.md §18`, and stub-skip log. The curated views are what the agent queries; DQ is a static artifact to defend the pipeline in the walkthrough.

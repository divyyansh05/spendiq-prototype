# DATA_PROFILE.md

**Written by:** Tech Lead (planning phase)
**Reference date used throughout:** **2026-04-21** (per brief).
**How this was produced:** loaded each CSV with pandas, computed shape / dtypes / nulls / dup PKs / FK integrity / categorical distributions / date ranges, then ran targeted probes for every failure mode a well-designed agent should surface. Exact counts below are reproducible from `data/raw/*.csv`.

Read this before writing any transform, retrieval, or agent code. The design of the pipeline is driven by these findings — the mess is not incidental, it is what the agent is expected to reason about.

---

## 1. Shape overview

| Table | Rows | Cols | Grain |
|-------|------|------|-------|
| `departments.csv` | 20 | 4 | One row per department |
| `vendors.csv` | 200 | 10 | One row per vendor |
| `contracts.csv` | 80 | 13 | One row per contract |
| `purchase_orders.csv` | 1,967 | 11 | One row per PO |
| `invoices.csv` | 1,610 | 10 | One row per invoice |

No PK duplicates in any table. All PKs load cleanly.

## 2. Contract documents

| Format | Count | IDs |
|--------|-------|-----|
| Markdown (real content) | 12 | CTR-0002, 0004, 0005, 0006, 0007, 0008, 0009, 0010, 0011, 0012, 0014, 0015 |
| Markdown (**stub redirects only**) | 3 | CTR-0001, CTR-0003, CTR-0013 |
| PDF (real content) | 3 | CTR-0001, CTR-0003, CTR-0013 |

**Concrete example of the stub problem:** `CTR-0001_stratos_cloud_msa.md` contains only:
> `> This contract is authored as a PDF for this exercise.`
> `> Please ingest CTR-0001_stratos_cloud_msa.pdf in the same directory.`
> `> This markdown stub intentionally contains no contract terms.`

**Implication for ingestion:** if we naively load all `.md` files we will index three empty stubs and *miss* Stratos Cloud, Orion Logistics, and Aperture SaaS — three of the largest and most-questioned contracts in the data. Ingestion must (a) detect stubs (heuristic: file <500 bytes and contains "Redirect" or "no contract terms"), and (b) parse the sibling `.pdf`. Chosen policies (see DECISIONS.md #4).

Policies (`task-docs/policies/*.md`, 3 files) are plain markdown — no special handling.

## 3. Nulls and expected-nullable fields

| Table.field | Null count | Interpretation |
|-------------|-----------|----------------|
| `contracts.document_path` | 65 / 80 | **Expected.** Only 15 contracts have backing docs. |
| `purchase_orders.contract_id` | 1,497 / 1,967 (76.1%) | **Expected per data dict** — non-PO / no-contract POs. But *most* of these are policy-relevant (see §6). |
| `invoices.po_id` | 37 / 1,610 (2.3%) | Non-PO invoices (utilities / tax / legal / reimbursements per AP policy) — but the categories don't fully match (see §7). |
| `invoices.paid_date` | 309 / 1,610 | **Consistent.** All 309 nulls are `status != Paid`. No `Paid` invoice is missing `paid_date`; no non-`Paid` invoice has one. |

## 4. Foreign-key integrity

Every declared FK resolves for all non-null values:

| From → To | Result |
|-----------|--------|
| `purchase_orders.vendor_id` → `vendors.vendor_id` | 0 orphans |
| `purchase_orders.department_id` → `departments.department_id` | 0 orphans |
| `purchase_orders.contract_id` → `contracts.contract_id` (non-null) | 0 orphans |
| `contracts.vendor_id` → `vendors.vendor_id` | 0 orphans |
| `invoices.vendor_id` → `vendors.vendor_id` | 0 orphans |
| `invoices.po_id` → `purchase_orders.po_id` (non-null) | 0 orphans |

**FK integrity is clean.** All the "mess" in this dataset is semantic, not referential.

Also: the data dictionary says the empty FK sentinel is an empty string; in practice it is `NaN` on load (pandas reads blank cells as NaN). Handled uniformly by treating both as "missing."

## 5. Timeline anomalies (contracts vs POs)

Joining POs to contracts and comparing dates against the contract window:

| Signal | Count | Meaning |
|--------|-------|---------|
| POs dated **before** their contract's `start_date` | 224 | Retroactive PO, or backdated contract |
| POs dated **after** their contract's `end_date` | 50 | Order placed after contract expired |
| POs against contracts whose status is `Expired` | 186 | Same shape as above; some overlap |

**Concrete example:** any PO where `po_date > contract.end_date` is a candidate for "you were still ordering after the contract expired." That is exactly the kind of thing the analyst wants surfaced — treat as anomaly to expose, not to drop.

## 6. Contract-requirement policy signals

Procurement policy (`task-docs/policies/procurement_policy.md` §4) says a written contract is required for any purchase expected to exceed **USD 25,000** annually with a single vendor, and any single PO **> USD 10,000 without a contract must be escalated to the CFO as an exception**.

| Signal | Count |
|--------|-------|
| POs with no `contract_id` | 1,497 (76.1%) |
| Of those, POs with `total_amount` > USD 10,000 | **670** (34.1% of all POs) |
| Vendors with 2026 YTD invoice spend > USD 50,000 but no `Active` contract | **20** |

The top offender: VEND-00017 with **USD 243,000** YTD spend and no active contract.

## 7. Non-PO invoices vs AP policy

AP policy (`task-docs/policies/expense_payment_policy.md` §4) restricts non-PO invoices to utilities, taxes, regulatory fees, legal settlements, or reimbursements.

Actual non-PO invoices in the data (n=37) by vendor category:

| Vendor category | Count | Policy status |
|-----------------|-------|---------------|
| Logistics | 6 | **Not allowed** |
| Facilities | 4 | Likely OK (utilities-adjacent) |
| Professional Services | 4 | Likely OK if legal-adjacent, otherwise **flag** |
| Telecom | 4 | Likely OK (utilities-adjacent) |
| Travel | 4 | **Not allowed** |
| Office Supplies | 3 | **Not allowed** |
| SaaS | 3 | **Not allowed** |
| Legal | 3 | OK |
| Cloud Infrastructure | 2 | **Not allowed** |
| Marketing Services | 2 | **Not allowed** |
| IT Hardware | 1 | **Not allowed** |
| Staffing | 1 | **Not allowed** |

Most non-PO invoices are **outside** the policy's permitted list. Good agent surface.

## 8. Contract-terms vs invoice-billed-terms mismatch

The AP policy says the contract's payment terms govern, and "AP shall not accept invoices that bill against shorter terms than the contract allows."

Joining invoices → PO → contract and comparing `invoices.payment_terms_days` to `contracts.payment_terms_days`:

| Signal | Count |
|--------|-------|
| Invoices whose billed terms differ from the underlying contract's terms | 6 |
| Of those, invoices billed **shorter** than the contract allows (policy violation) | **4** |

Small number, but they are exactly the T3 sample the client called out: "Are we paying any invoices on terms shorter than the contract allows?"

## 9. Contract value-cap breaches

Cumulative invoice spend per `contract_id` versus `contracts.total_value_cap_usd`:

| Signal | Count |
|--------|-------|
| Contracts where cumulative invoice spend already **exceeds** the value cap | **11 / 80** |

Concrete examples:
- **CTR-0002** (Keystone Analytics Subscription): cap **USD 420,000**; cumulative invoice spend **USD 494,300** — 17.7% over.
- **CTR-0008** (Meridian Office Blanket): cap **USD 95,000**; cumulative invoice spend **USD 364,450** — ~3.8× over.
- **CTR-0014** (Summit Cloud Subscription): cap **USD 240,000**; cumulative invoice spend **USD 604,700** — 2.5× over.

This is exactly the T4 stretch question in the brief: "flag contracts where cumulative invoice spend has exceeded the stated cap."

## 10. Duplicate-looking invoices

Applying AP policy §5 ("same vendor, same amount, invoice dates within 30 days"):

| Signal | Count |
|--------|-------|
| Suspect duplicate pairs | **13** |

Concrete examples:
- `INV-000071` and `INV-001560` — vendor VEND-00001, amount USD 40,500, **0 days apart** (same day).
- `INV-001565` and `INV-000683` — vendor VEND-00002, amount USD 4,500, 8 days apart.
- `INV-001561` and `INV-000604` — vendor VEND-00003, amount USD 5,800, 14 days apart.

Directly matches the T4 "surface duplicate-looking invoices from the same vendor in the last six months" question.

## 11. Split-PO candidates (per procurement policy §3)

Same vendor + same department + PO dates within 7 days + both POs < USD 10,000 individually + combined ≥ USD 10,000:

| Signal | Count |
|--------|-------|
| Candidate split-PO pairs | **10** |

Concrete examples:
- `PO-01950` + `PO-01951` — vendor VEND-00008, dept DEPT-007, same day, combined USD 19,600.
- `PO-01941` + `PO-01942` — vendor VEND-00008, dept DEPT-018, same day, combined USD 19,300.
- `PO-01947` + `PO-01948` — vendor VEND-00011, dept DEPT-018, same day, combined USD 19,800.

Matches the T3 sample: "Identify POs that appear to have been split to stay under approval thresholds."

## 12. Currency

| Field | Distribution |
|-------|-------------|
| `contracts.currency` | USD 72, GBP 6, EUR 2 |
| `purchase_orders.currency` | USD 1,967 (100%) |
| `invoices.currency` | USD 1,610 (100%) |

**Silent normalization risk.** 8 contracts are denominated in GBP or EUR, but every one of the 43 POs and every invoice against those contracts is in USD. Either (a) the CSVs pre-normalized invoice amounts to USD without recording a FX rate, or (b) the `contracts.total_value_cap_usd` field name is already USD-normalized (name suggests yes) while `contracts.currency` describes only the *native contract currency* for display. **Chose interpretation (b)** — the `_usd` suffix is authoritative — and cap-breach math uses `total_value_cap_usd` directly. Recorded in DECISIONS.md.

## 13. Vendor-status inconsistencies

19 vendors are `Suspended` or `Inactive`. Yet:
- 2 POs to these vendors are dated **on/after 2026-01-01**.
- 2 invoices to these vendors are dated **on/after 2026-01-01**.

Small volume, but the AP/procurement policy prohibits new activity on suspended vendors — worth surfacing.

## 14. Contract-status inconsistency

**CTR-0016** is marked `Active` but its `end_date` is **2025-12-31** — already 4 months past the reference date. Only 1 row, but a good example of "status column disagrees with derived state." Everything else is consistent (all `Expired` contracts have `end_date < 2026-04-21`, all remaining `Active` contracts have `end_date >= 2026-04-21`).

## 15. Overdue-detection consistency check

Reference date 2026-04-21. Invoices where `due_date < today` and `status != Paid`:

| Bucket | Count |
|--------|-------|
| Status `Overdue` | 148 |
| Status `Disputed` | 84 |
| Status `Pending` (past due) | 6 |
| **Total actually overdue** | **238** |

The `Pending` bucket is where the system disagrees with itself — should be `Overdue`. Small number but a real bug in the source data; surface, don't hide.

## 16. Categorical distributions worth knowing

- **Vendor categories** (12 distinct): Legal 22, Travel 22, Facilities 20, Professional Services 19, SaaS 17, Logistics 17, Office Supplies 16, Cloud Infrastructure 15, Staffing 15, Telecom 15, IT Hardware 15, Marketing Services 7.
- **Vendor risk**: Low 148, Medium 39, High 13.
- **Vendor status**: Active 181, Inactive 12, Suspended 7.
- **Contract type**: MSA 19, Subscription 17, Blanket PO 16, Retainer 15, SOW 13.
- **Contract status**: Active 47, Expired 33.
- **Contract auto_renew**: True 45, False 35. In next 90 days: **12 expiring, 9 of which auto-renew** — this is the exact target set for the T3 auto-renewal question.
- **PO status**: Closed 956, Received 600, Open 287, Cancelled 124.
- **PO approval level**: Dept Head 1095, VP 579, CFO 234, CEO 59.
- **Invoice status**: Paid 1301, Overdue 148, Disputed 84, Pending 77.

## 17. Date coverage

| Field | Min | Max |
|-------|-----|-----|
| `contracts.start_date` | 2023-01-01 | 2026-01-15 |
| `contracts.end_date` | 2024-04-23 | 2028-11-11 |
| `purchase_orders.po_date` | 2023-01-01 | 2026-04-20 |
| `invoices.invoice_date` | 2023-01-10 | 2026-04-21 |
| `invoices.due_date` | 2023-02-10 | 2026-06-20 |
| `invoices.paid_date` | 2023-02-09 | 2026-06-12 |

Full ~3.3-year history, ending on the reference date. Enough for "last 12 months" and "YTD 2026" style queries.

## 18. Anomaly counts summary (for tests and the walkthrough)

| Anomaly | Count | Where it comes from |
|---------|-------|--------------------|
| MD stubs redirecting to PDF | 3 | Ingestion must handle |
| POs > $10K without contract (policy §4 exception) | 670 | Policy rule |
| Vendors > $50K YTD spend without active contract | 20 | Cross-source rule |
| Contract-terms ↔ billed-terms mismatch | 6 | AP §2 |
| Of which billed **shorter** than allowed | 4 | Direct violation |
| Contract value-cap breach | 11 | AP §6 |
| Duplicate-invoice candidates (vendor + amount, 30d) | 13 | AP §5 |
| Split-PO candidates (vendor + dept, 7d, sum ≥ $10K) | 10 | Procurement §3 |
| Active contract with past end_date | 1 (CTR-0016) | Status field bug |
| Non-PO invoices outside the AP §4 categories | ~26 of 37 | Policy |
| POs on `Expired` contracts | 186 | Timeline |
| POs dated before `start_date` | 224 | Timeline |
| POs dated after `end_date` | 50 | Timeline |
| Recent (2026+) POs to `Suspended`/`Inactive` vendors | 2 | Governance |
| Recent (2026+) invoices to `Suspended`/`Inactive` vendors | 2 | Governance |
| Past-due invoices still marked `Pending` | 6 | Status bug |

Each of these numbers gives us a concrete question the agent should be able to answer, with citations to the specific IDs.

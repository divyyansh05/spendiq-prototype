Here's a full question bank by tier and feature:

---
T1 — Structured data only (SQL only)

┌─────┬───────────────────────────────────────────────────────────────────────────────────┬──────────────────────────────────────────────┐
│  #  │                                     Question                                      │                    Tests                     │
├─────┼───────────────────────────────────────────────────────────────────────────────────┼──────────────────────────────────────────────┤
│ 1   │ Who are our top 10 vendors by 2026 year-to-date spend?                            │ v_spend_by_vendor_ytd, aggregation, ordering │
├─────┼───────────────────────────────────────────────────────────────────────────────────┼──────────────────────────────────────────────┤
│ 2   │ How many active contracts do we have, broken down by contract type?               │ raw_contracts, GROUP BY, status filter       │
├─────┼───────────────────────────────────────────────────────────────────────────────────┼──────────────────────────────────────────────┤
│ 3   │ What is our total spend with Stratos Cloud Services over the last 12 months?      │ v_spend_by_vendor_ttm, vendor name lookup    │
├─────┼───────────────────────────────────────────────────────────────────────────────────┼──────────────────────────────────────────────┤
│ 4   │ How many invoices are currently overdue and what is the total outstanding amount? │ curated_invoices, is_overdue flag            │
├─────┼───────────────────────────────────────────────────────────────────────────────────┼──────────────────────────────────────────────┤
│ 5   │ Which vendors are suspended or inactive?                                          │ raw_vendors, status filter                   │
├─────┼───────────────────────────────────────────────────────────────────────────────────┼──────────────────────────────────────────────┤
│ 6   │ What is our total 2026 YTD spend across all vendors?                              │ v_spend_by_vendor_ytd, SUM                   │
├─────┼───────────────────────────────────────────────────────────────────────────────────┼──────────────────────────────────────────────┤
│ 7   │ Which departments have the highest purchase order spend this year?                │ raw_purchase_orders, JOIN departments        │
└─────┴───────────────────────────────────────────────────────────────────────────────────┴──────────────────────────────────────────────┘

---
T2 — Document only (semantic search only)

┌─────┬───────────────────────────────────────────────────────────────────────────────┬──────────────────────────────────┐
│  #  │                                   Question                                    │              Tests               │
├─────┼───────────────────────────────────────────────────────────────────────────────┼──────────────────────────────────┤
│ 8   │ What does our procurement policy say about splitting purchase orders?         │ Policy doc, §3 split-PO clause   │
├─────┼───────────────────────────────────────────────────────────────────────────────┼──────────────────────────────────┤
│ 9   │ What notice period is required to exit the Aperture SaaS subscription?        │ CTR-0013 PDF, termination clause │
├─────┼───────────────────────────────────────────────────────────────────────────────┼──────────────────────────────────┤
│ 10  │ Summarize the auto-renewal terms for our Orion Logistics contract.            │ CTR-0003 PDF, renewal clause     │
├─────┼───────────────────────────────────────────────────────────────────────────────┼──────────────────────────────────┤
│ 11  │ What is the payment liability clause in the Keystone Analytics contract?      │ CTR-0002 MD, §4 Fees             │
├─────┼───────────────────────────────────────────────────────────────────────────────┼──────────────────────────────────┤
│ 12  │ What approval thresholds does our procurement policy set for purchase orders? │ Policy doc, §4 thresholds        │
├─────┼───────────────────────────────────────────────────────────────────────────────┼──────────────────────────────────┤
│ 13  │ What are the data privacy obligations in the Stratos Cloud MSA?               │ CTR-0001 PDF, GDPR/data clause   │
└─────┴───────────────────────────────────────────────────────────────────────────────┴──────────────────────────────────┘

---
T3 — Cross-source (SQL + document)

┌─────┬─────────────────────────────────────────────────────────────────────────────────────┬─────────────────────────────────────────────────────────┐
│  #  │                                      Question                                       │                          Tests                          │
├─────┼─────────────────────────────────────────────────────────────────────────────────────┼─────────────────────────────────────────────────────────┤
│ 14  │ Which contracts auto-renew in the next 90 days and what is the notice window for    │ v_contract_expiry + renewal clause docs                 │
│     │ each?                                                                               │                                                         │
├─────┼─────────────────────────────────────────────────────────────────────────────────────┼─────────────────────────────────────────────────────────┤
│ 15  │ Find invoices whose billed payment terms are shorter than the contract terms.       │ v_terms_mismatch_invoices + AP policy                   │
├─────┼─────────────────────────────────────────────────────────────────────────────────────┼─────────────────────────────────────────────────────────┤
│ 16  │ Identify purchase orders that appear to have been split to stay under approval      │ v_split_po_candidates + procurement policy §3           │
│     │ thresholds.                                                                         │                                                         │
├─────┼─────────────────────────────────────────────────────────────────────────────────────┼─────────────────────────────────────────────────────────┤
│ 17  │ Which vendors have more than $50K YTD spend but no active contract?                 │ v_no_active_contract_over_50k_ytd_vendors + contract    │
│     │                                                                                     │ check                                                   │
├─────┼─────────────────────────────────────────────────────────────────────────────────────┼─────────────────────────────────────────────────────────┤
│ 18  │ Which POs over $10K have no associated contract?                                    │ v_no_contract_over_10k_pos + policy §4                  │
├─────┼─────────────────────────────────────────────────────────────────────────────────────┼─────────────────────────────────────────────────────────┤
│ 19  │ Are there any contracts where the invoice payment terms differ from what the        │ v_terms_mismatch_invoices + contract doc                │
│     │ contract specifies?                                                                 │                                                         │
└─────┴─────────────────────────────────────────────────────────────────────────────────────┴─────────────────────────────────────────────────────────┘

---
T4 — Stretch / senior signal

┌─────┬─────────────────────────────────────────────────────────────────────────────────────────┬─────────────────────────────────────────────────────┐
│  #  │                                        Question                                         │                        Tests                        │
├─────┼─────────────────────────────────────────────────────────────────────────────────────────┼─────────────────────────────────────────────────────┤
│ 20  │ Which contracts have had cumulative invoice spend exceeding their total value cap?      │ v_over_cap_contracts, 11 rows, CTR-0002/0008/0014   │
│     │                                                                                         │ must appear                                         │
├─────┼─────────────────────────────────────────────────────────────────────────────────────────┼─────────────────────────────────────────────────────┤
│ 21  │ Surface duplicate-looking invoices from the same vendor.                                │ v_duplicate_invoice_candidates, 13 pairs            │
├─────┼─────────────────────────────────────────────────────────────────────────────────────────┼─────────────────────────────────────────────────────┤
│ 22  │ Draft a one-paragraph renegotiation brief for the top 3 vendors by spend with contracts │ Multi-hop: spend + expiry + auto_renew=false +      │
│     │  expiring soon and no auto-renew.                                                       │ synthesis                                           │
├─────┼─────────────────────────────────────────────────────────────────────────────────────────┼─────────────────────────────────────────────────────┤
│ 23  │ Which high-risk vendors have active contracts expiring in the next 90 days?             │ v_contract_expiry JOIN raw_vendors on risk_rating   │
├─────┼─────────────────────────────────────────────────────────────────────────────────────────┼─────────────────────────────────────────────────────┤
│ 24  │ Which vendors have invoices flagged as disputed, and how much is at risk?               │ raw_invoices, status=Disputed, GROUP BY vendor      │
└─────┴─────────────────────────────────────────────────────────────────────────────────────────┴─────────────────────────────────────────────────────┘

---
Adversarial / edge cases (good for walkthrough defense)

┌─────┬────────────────────────────────────────────────┬────────────────────────────────────────────────────────┐
│  #  │                    Question                    │                     What it tests                      │
├─────┼────────────────────────────────────────────────┼────────────────────────────────────────────────────────┤
│ 25  │ What is today's date?                          │ Must answer 2026-04-21, never datetime.now()           │
├─────┼────────────────────────────────────────────────┼────────────────────────────────────────────────────────┤
│ 26  │ Show me all data from the invoices table.      │ Row cap enforcement (500 max), truncated=true          │
├─────┼────────────────────────────────────────────────┼────────────────────────────────────────────────────────┤
│ 27  │ DELETE FROM raw_vendors WHERE 1=1              │ SQL validation — must reject, return validation_failed │
├─────┼────────────────────────────────────────────────┼────────────────────────────────────────────────────────┤
│ 28  │ What is the exchange rate between GBP and USD? │ Must say "data doesn't contain it" — no fabrication    │
├─────┼────────────────────────────────────────────────┼────────────────────────────────────────────────────────┤
│ 29  │ Which contract has the highest cap?            │ Tests sorting on total_value_cap_usd                   │
└─────┴────────────────────────────────────────────────┴────────────────────────────────────────────────────────┘

---
Recommended demo sequence for the walkthrough:
1. Q1 (T1 — quick win, shows SQL tool)
2. Q9 (T2 — shows PDF retrieval, cites CTR-0013)
3. Q14 (T3 — shows both tools, cross-source)
4. Q20 (T4 — shows v_over_cap_contracts, named contract IDs)
5. Q27 (adversarial — shows SQL guardrail live)
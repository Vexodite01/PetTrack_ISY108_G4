# PetTrack V5.1 — verification report

Only what was actually executed is reported as tested. Section 4 lists what could **not** be executed and must
be repeated on the team's Windows PC before release.

## 1. Test environment (and how it differs from yours)

| | Used for V5.1 verification | Your PC |
|---|---|---|
| OS | Linux (container) | Windows |
| Python | 3.13 | 3.14.5 |
| PostgreSQL | **16.15, real server** | 18.4 |
| PostgreSQL driver | **libpq via a test-only psycopg-compatible shim** (see 4.1) | psycopg 3.2.13 |
| Browser tests | Playwright 1.63 + Chromium | — |
| CSS build | Tailwind compiler not available; CSS edited by hand (see 4.2) | `npm run build:css` available |

## 2. Automated tests — executed: **155 passed, 0 failed, 0 skipped** (run twice in a row, plus earlier runs)

| File | Tests | Covers |
|---|---:|---|
| `test_auth.py` | 15 | sign-in, wrong credentials, throttling, logout/CSRF, sessions, remember-me, request access, Owner-created staff, resets (updated for usernames) |
| `test_rbac.py` | 31 | every Owner-only endpoint refused for Staff, page permissions, notifications |
| `test_inventory.py` | 10 | products, adjustments, sales, idempotent stock-out, insufficient stock |
| `test_procurement.py` | 7 | PO create/approve/reject, transitions, receiving rules, direct stock-in |
| `test_defects.py` | 7 | deduct-once, resolve/write-off effects |
| `test_integrity.py` | 5 | full rollback of a failing receipt, ledger consistency |
| `test_concurrency.py` | 4 | simultaneous sales / receipts cannot oversell or double-receive |
| `test_database.py` | 11 | constraints, grants, no secrets in source |
| `test_reports_search.py` | 6 | reports from the database, CSV exports, search |
| **`test_v51.py`** (new) | 38 | see table below |
| **`test_migrations.py`** (new) | 3 | V5 → V5.1 upgrade, failed-migration rollback, fresh install |
| `browser/test_browser.py` | 18 (6 new) | real Chromium against the live app (see below) |

### V5.1 requirement → executed test

| Requirement (brief §23) | Evidence |
|---|---|
| Existing accounts keep passwords | `test_upgrade_existing_v5_database_preserves_everything` (hashes byte-identical) and the upgrade rehearsal (§3) signing in as `sam`/`miguel` with their old passwords |
| Username login / email login / wrong credentials | `test_username_and_email_both_sign_in`, `test_old_email_form_field_still_accepted`, `test_wrong_credentials_rejected_with_same_message` |
| Duplicate usernames prevented | `test_duplicate_usernames_prevented` (API 422 and DB UNIQUE), `test_username_rules_enforced_by_database` |
| Owner/Staff restrictions | `test_owner_sets_username_and_staff_cannot`, `test_rbac.py`, `test_next_sku_preview_is_owner_only`, `test_supplier_shortcut_api_is_owner_only`, document 403 for Staff |
| Throttling still effective, no username/email bypass | `test_throttling_locks_after_repeated_failures`, `test_throttling_cannot_be_bypassed_by_switching_username_and_email` |
| Automatic SKU / concurrency / custom SKU | `test_sku_generated_from_category_prefix`, `test_sku_uses_highest_number_not_row_count`, `test_concurrent_product_creation_never_duplicates_skus` (6 parallel saves → CAT-002…CAT-007), `test_custom_sku_validated_and_duplicates_explained`, `test_sku_not_changed_when_category_changes` |
| Active product count and unit total | `test_active_products_and_units_follow_stock_movements` (stock-out, stock-in, new product, deactivation; Dashboard = Products = Reports), `test_dashboard_shows_active_products_label` |
| Searchable stock-out selector | browser: `test_stock_out_modal_records_real_sale`, `test_stock_out_combobox_mouse_keyboard_and_stale_selection` (typing, Enter, arrows, chevron, disabled out-of-stock, stale selection cleared, Escape, outside click) |
| Automatic sale references | `test_sale_reference_always_generated_by_server`, `test_sale_reference_skips_numbers_already_used`, browser receipt shows `SALE-0001` |
| Insufficient stock rejected | `test_sale_cannot_exceed_stock`, `test_two_sales_cannot_oversell` |
| Supplier creation and selection, searchable PO products, duplicate lines | browser `test_create_po_with_quick_supplier_and_searchable_products` (order lines kept, new supplier selected, duplicate product disabled) |
| PO totals, approval/rejection, transitions | `test_procurement.py`, `test_receiving_requires_order_to_be_marked_sent` |
| PO document (data, print, PDF, access) | `test_document_only_after_approval_and_owner_only` (every required field), `test_document_pdf_download` (`%PDF-`, audit), browser `test_po_document_and_mark_as_sent_confirmation` |
| Mark as Sent confirmation; not sent by download | same browser test (exact confirmation text, `sent_by`, status unchanged after viewing) |
| Delivery current/projected stock; damaged/missing not stocked | `test_deliveries_page_flags_only_sent_orders_as_receivable`, browser `test_receive_view_shows_current_and_projected_stock` (20 → 40 → 38, committed 38) |
| Duplicate receiving / concurrency | `test_concurrent_receipt_confirmed_once`, `test_receiving_stocks_only_accepted_units` |
| Other issue type | `test_other_issue_requires_description_and_deducts_once`, `test_predefined_issue_ignores_other_text`, `test_other_constraint_in_database`, `test_other_in_reports_search_and_exports`, browser `test_defect_other_type_filters_and_export_purpose` |
| Combined defect filters, open/closed actions, deduct once | same browser test; `test_defects.py` |
| Exports: purpose, filters, CSV safety, authorization | `test_export_purpose_is_optional_validated_and_audited`, `test_report_export_purpose_written_and_audited`, `test_defect_export_with_empty_selection_is_empty`, `test_csv_injection_still_neutralised`, `test_staff_cannot_export_reports` |
| Six pages, shell mounted, page JS, no console errors | `test_every_page_loads_without_errors`, `test_htmx_navigation_keeps_shell_mounted` (all browser tests fail on any console error, page error or missing static file) |
| Modals and pickers after repeated navigation; no duplicate listeners | `test_comboboxes_and_modals_survive_repeated_navigation`, `test_htmx_back_forward_and_no_duplicate_listeners`, `test_modals_open_and_close` |
| Date inputs | `test_date_fields_open_picker_on_click` (click on the text part calls `showPicker`, read-only field does not) |
| Migration from V5, records intact, re-run safe, fresh install, rollback | `test_migrations.py` (3 tests) + rehearsal §3 |
| Deployment settings | `test_database_url_and_ssl_settings`, `test_production_refuses_unsafe_settings`, `test_trusted_proxy_hops_use_forwarded_client_ip` |

The original V5 suite was also run unchanged first: 96/96 server tests passed; 10/11 browser tests passed. The failing
`test_htmx_back_forward_and_no_duplicate_listeners` was a race in the test (it clicked the next menu item before the
previous page had been swapped in); it now waits for the page swap and passes.

## 3. Upgrade rehearsal on a copy of a realistic V5 database — executed

A V5 database was built with the **original V5 code** (`init_db.py`, `seed-demo`: 53 products, 16 POs, 513 sales,
11 incidents) and then used through the V5 API like your manual testing (received a delivery, recorded a sale,
added product `ACC-020`, logged a defect). A pg_dump of it was restored into fresh databases and upgraded with V5.1:

* `manage.py check` before: reconciliation OK (54 products, 620 movements).
* `init_db.py --skip-create`: applied 0002 and 0003; a second run applied nothing.
* User ids, names, emails, roles, statuses and password hashes identical before/after; usernames
  `sam, miguel, paolo, angela, joshua`. Every product's SKU and quantity identical before/after.
* `manage.py check` after: latest migration `0003_incident_other_issue_type`, reconciliation OK.
* V5.1 smoke run on the upgraded copy: sign-in as `sam`, `miguel` and by email; new product got `ACC-021` (after the
  manually added ACC-020); sale got `SALE-0515` (continues the sequence); PO document 409 before approval, 200 after
  (HTML and PDF), 403 for Staff; receiving refused before *Mark as sent*, accepted after; *Other* incident saved;
  units in stock moved exactly as expected (727 → 738); report export with purpose; reconciliation OK.

## 4. Not executed / limitations (please repeat on the Windows PC)

1. **Real Psycopg was not used.** The container had no network, so `psycopg[binary]==3.2.13` could not be installed.
   Tests ran through a small test-only module that implements the psycopg 3 calls PetTrack uses on top of the real
   PostgreSQL client library (libpq), following psycopg's rules (placeholders, implicit transactions, type mapping,
   error classes). It is **not** included in the zip. The original V5 suite passed 96/96 through it before any change,
   which supports its fidelity, but `python -m pytest` on your PC with the real driver is the authoritative check.
2. **Python 3.14 / PostgreSQL 18 / Windows** were not available. Nothing in V5.1 uses version-specific features, and
   the SQL uses only features present since PostgreSQL 12, but run the suite on your PC.
3. **Tailwind was not rebuilt** (no Tailwind 3.4 compiler offline). New shared CSS is plain CSS written identically into
   `static/src/tailwind.css` and `static/css/app.css`; 15 missing utility classes were added by hand at the end of
   `app.css`. A script compared every class used in templates/JS with the compiled CSS: no class is missing. Running
   `npm run build:css` later is safe and regenerates the same rules.
4. **ReportLab 5.0.1** PDF generation was tested here with Python 3.13; its installation on Python 3.14/Windows was not.
   If it fails to install, the Download PDF button is hidden automatically and printing still works.
5. Waitress is not installed in the container; tests use Werkzeug's server. `run.py` and the documented
   `waitress-serve` command were not executed here.
6. Only Chromium was used for browser tests (no Firefox/Safari/Edge); layouts were checked at 1280 and 1440 px wide,
   not systematically on phones or tablets. `showPicker()` support differs by browser (Chrome/Edge yes; older Safari
   falls back to the normal date field).
7. Screen-reader behaviour of the new pickers was reviewed in code (combobox/listbox roles, `aria-expanded`,
   `aria-activedescendant`) but not tested with a screen reader.
8. No online deployment was performed (by request).

## 5. Visual check

Screenshots of all six pages and the main dialogs were taken before and after with the same data
(`docs/visual-comparison-v5.1/`, V5 left, V5.1 right). Colours, sidebar, header, logo, typography, buttons, badges,
tables, charts and modal designs are unchanged; differences are the standardised page margins/headings, the shared
KPI card layout, the new fields and controls described in `CHANGES_V5.1.md`.

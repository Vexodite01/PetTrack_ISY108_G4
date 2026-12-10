# Assumptions, open questions and limitations

Order of authority used: **confirmed client requirements → selected BPMD → PetTrack V3.1 frontend → project brief baseline**.
No client-confirmed requirement document was available. The draft SRS (`PET_SHOP_SYSTEM.docx`) was used only as a
**supplementary** reference (section C). Every rule below that has no confirmed source is **provisional**. Each one is
implemented conservatively (protects stock and history, Owner-controlled) and kept in one place so it is easy to change.

## A. Provisional business rules — need client confirmation

| ID | Question | What V5 does now | Where to change |
|---|---|---|---|
| A1 | Who may generate and export reports? | **Owner only** (brief's baseline). The SRS (RTM-07, activity diagram, UC-02) says Staff can also produce reports. | `services/permissions.py` → `reports.view`, `reports.export` |
| A2 | Exact Owner/Staff permissions | Brief's proposed matrix (see table in IMPLEMENTATION_REPORT §3). Both roles may prepare POs (BPMD: Staff prepares; SRS UC-01: Owner creates). | `services/permissions.py` |
| A3 | Is stock-in **without** a purchase order allowed? | Kept from V3.1 as an Owner-only exception: supplier, written reason and inspection quantities required; recorded as a "Direct stock in" delivery and stock movement. | `stock.direct_in` permission; `services/procurement.direct_stock_in` |
| A4 | Partial deliveries / back-orders | **Not supported.** One receipt per PO; every ordered unit is classed as accepted, damaged or missing. Units the supplier will ship later must be ordered on a new PO. (SRS class diagram allows several shipments per PO.) | unique index `uq_deliveries_one_per_po`; `receive_purchase_order` |
| A5 | Return-to-stock | Owner only; allowed only for **existing-inventory** incidents, because delivery discrepancies were never added to stock. Adds the units back once. | `services/incidents.resolve_defect` |
| A6 | Supplier replacement and credit | *Replacement* = replacement units physically received → stock increases by the incident quantity. *Credit* = money/credit note, **no** stock change. *Write Off* = loss accepted, **no** stock change (the units were already removed or never added). | `services/incidents.py` |
| A7 | Incident write-off approval | Owner only, two-step confirmation; Staff can log incidents and add follow-ups. | `incidents.write_off` |
| A8 | Manual stock corrections | Owner only, reason required, recorded as a "Manual adjustment" movement. Quantity cannot be edited directly. | `stock.adjust` |
| A9 | Selling price below cost | Allowed (promos, clearance); no rule rejects it. | `services/inventory._validate_product` |
| A10 | Low/critical thresholds | Low = below `minimum_stock`; Critical = at or below `critical_threshold` (default: minimum − 1, capped at 4, as in V3.1); Out of stock = 0. | generated column `products.stock_status` |
| A11 | PO "Draft" and "Cancelled", sale "Voided" | Statuses exist in the schema but there is no Save-as-draft, Cancel PO or Void sale action (V3.1 had none either; the Drafts tab stays empty). | add when confirmed |
| A12 | Public "Request access" | Kept (adapted from V3.1 Register): creates a *Pending* Staff account with no access until the Owner approves. Can be removed if the client prefers Owner-only provisioning. | `routes/auth.register` |
| A13 | Account lockout | 5 failed sign-ins per email (15 per IP address) within 15 minutes → wait 15 minutes. Idle timeout 30 minutes; Remember me 7 days. | `.env` / `config.py` |

### A (V5.1). New provisional rules — need client confirmation

| ID | Question | What V5.1 does now | Where to change |
|---|---|---|---|
| A14 | Who may view, print and download the official purchase order document? | **Owner only** (the Owner sends orders to suppliers). Staff still see order details in the drawer. | `services/permissions.py` → `po.document` |
| A15 | Can a delivery be received before the order is marked as sent? | **No.** Only *Awaiting Delivery* orders can be received; the Owner marks the order as sent (confirmation dialog, user + time recorded). No exception path was kept, so nothing bypasses the BPMD's "Send Approved Order" step. If the client wants an exception (e.g. supplier arrives first), add it as an Owner-only, audited action. | `services/procurement.RECEIVABLE` |
| A16 | Is an email address required for every account? | Yes, still required (unique) for account records and recovery; it is no longer needed to sign in. | `services/auth._validate_new_account`, `chk_users_email` |
| A17 | Usernames for existing accounts | Assigned by migration 0002: Samantha Reyes → `sam`, Miguel Dela Cruz → `miguel`, others → first name (then first.last, then name + number). The Owner can change any username in Staff accounts. | `database/migrations/0002_usernames.sql` |
| A18 | SKU numbering | Next number per **prefix** (categories that share a prefix, e.g. *Dog food* and *Treats & toys* → `DOG`, share one sequence), at least 3 digits, never reusing a number. The Owner may type a custom SKU (validated, unique). An existing product's SKU never changes automatically. | `services/inventory.next_sku` |
| A19 | Sale references | Always generated by PetTrack (`SALE-0001` …). No separate external/official receipt number is recorded, because none was confirmed as required. | `services/inventory.record_sale` |
| A20 | "Other" incident type | Free-text *Specify issue* (max 120 characters) is required; reports count all such incidents under one *Other* row, so no uncontrolled categories appear. Stock is deducted exactly as for the other types. | `services/incidents.py`, migration 0003 |
| A21 | Export purpose | Optional (max 120 characters), recorded in the audit log and printed on report exports. Staff keep their existing access to Products and Defective/Missing CSV exports; Reports exports stay Owner-only (A1). | `routes/helpers.export_purpose` |
| A22 | "Active Products" and units in stock | Active Products = number of **active** product records; units in stock = sum of available quantity of active products. Deactivated products are excluded from both. | `services/insights.stock_summary` |
| A23 | PDF currency sign | The downloadable PDF prints amounts as "PHP 1,234.50" because the built-in PDF fonts have no ₱ glyph; the web/print version shows ₱. | `services/po_document.py` |

## B. Interface changes from V3.1 (all kept within the V3.1 visual language)

* **Login:** the hard-coded `jeolee@pawpetshop.ph` value and the role chips were removed (the role comes from the database); fields start empty.
  *Register* became **Request access** (no role choice). "Forgot password" explains the Owner-assisted reset instead of pretending to send an email.
* **Sidebar:** logo/wordmark centred with flexbox on a trimmed copy of the same transparent PNG (no negative margins). Reports is hidden for Staff.
* **Owner-credential pop-up removed:** V3.1 let Staff type the Owner's username and password to unlock an action. Sharing credentials defeats
  server-side authorization, so V5 shows an "Owner approval required" notice and the Owner performs the action from their own account.
* **Overview:** the PO and incident drawers on the dashboard were replaced by links to the full record on Orders / Defective-Missing, so each record has one
  implementation. The product drawer stays.
* **KPI mini bar graphics** are kept exactly as decoration (`aria-hidden`); they do not claim to show a trend. Real trends are on the Reports page.
* **Additions required by real functions:** Orders "Suppliers" button (Owner); "Mark as sent to supplier"; reject reason; Deliveries status
  "Approved · not yet sent"; Defective/Missing source filter, "Not stocked" stock effect and pagination; Reports filter box, report-type
  choice in the export dialog and a sales/COGS/gross-profit row; **Staff accounts** and **Change password** pages (new, same card/table/modal styles).
* **Dates** are today's real dates in Asia/Manila (V3.1 had fixed October 2026 dates).

## C. Draft SRS cross-reference (supplementary; not treated as confirmed)

The SRS was **not** rewritten or completed. Placeholders and unfinished sections were not turned into business rules.

### C1. Requirements extracted and how V5 covers them

| SRS source | Requirement | V5 |
|---|---|---|
| Obj. 1, RTM-01/02, UC-01 | Product catalogue, search/filter, stock vs minimum threshold, low-stock notifications, dashboard | Implemented (Products, Dashboard, bell) |
| Obj. 2, RTM-03 | Supplier and purchase-order management | Implemented; supplier records Owner-only |
| Obj. 3, RTM-04/05, UC-02 | Receive shipments, compare with expected quantities, record missing/defective items and delivery notes immediately | Implemented (Deliveries → Receive Items) |
| Obj. 4, RTM-06 | Automatic stock update on sales, with user accountability | Implemented (stock-out + ledger + `sold_by`, `created_by`) |
| Obj. 5, RTM-07 | Inventory, shipment and sales reporting for daily reconciliation | Implemented (Reports, 7 CSV exports incl. sales and deliveries, print summary, reconciliation check) — Owner-only, see A1 |
| UC diagram | Owner inherits Staff functions plus manage products, set stock levels, supplier orders, reports, manage users | Matches the permission matrix |
| Scope/limitations | Internal use only; no storefront, supplier portal, payment gateway, POS/barcode hardware; single store; ordinary PCs/tablets in a browser | Respected; responsive V3.1 layout kept |
| UC-02 exception 2b | Unmatched delivery → flag for manager review | Staff log an incident or tell the Owner; only the Owner can record a delivery without a PO (A3) |

### C2. Conflicts and outdated items (V5 follows the brief/BPMD; SRS to be updated by the team)

| SRS says | V5 / reason |
|---|---|
| Tables `shipments`, `shipment_items`, `sales_transactions`, `sales_items`, `stock_logs`; 10 tables | Implemented names: `deliveries`, `delivery_inspections`, `sales`, `sale_items`, `stock_movements`, plus `po_status_history`, `defect_logs`, `defect_followups`, `audit_log`, `product_categories`, `login_attempts`, `schema_migrations` (see `docs/ERD.md`) |
| `users.username` | **Implemented in V5.1** (`users.username`, unique). Sign-in uses the username; the email address is still accepted |
| `shipment_items`: expected / received / defective quantities | `delivery_inspections`: ordered / accepted / damaged / missing (missing units are distinguished from damaged ones, as the brief requires) |
| Product: unit price only | Unit **cost** and selling **price** are both stored, so valuation (cost), revenue and gross profit can be told apart |
| Sequence diagram: PO saved as "Pending/Ordered" | Statuses Pending Approval → Approved → Awaiting Delivery → Received (BPMD has an approval gateway) |
| UC-01: Owner creates supply orders | BPMD: Staff prepares, Owner reviews → both may prepare (A2) |
| Activity diagram / RTM-07: Staff generate reports | Owner-only for now (A1) |
| Class diagram: a PO fulfilled by 0..many shipments | One receipt per PO (A4) |
| Shop address and project-team names appear in the SRS | Not used in the application or demo data |

### C3. SRS sections that are placeholders (not implemented as requirements)

2.6 Benchmark Systems, 2.7 Salient Features, 7.3 System Functions, 8.1 Performance, 8.2 Safety, 8.3 Security, 8.4 Software Quality
Attributes, 9–11 and Appendices A–D contain template text only. Non-functional behaviour in V5 (password hashing, CSRF,
session expiry, least-privilege database role, audit log, transactions, backups) comes from the project brief, not from the SRS.

### C4. Requirements to confirm with the client
A1–A23 above, plus: daily reconciliation format (is the CSV/print summary enough?), which payment methods to record (now Cash, GCash, Maya, Card),
whether Staff should see purchase costs, and how long login and audit records must be kept.

## D. Known limitations

* HTMX 2.0.4 is bundled in `static/vendor/htmx.min.js` (added by the team after V5); `scripts/fetch_vendor.py` is only
  needed again if that file is lost. Without it pages switch with normal full page loads.
* Single shop, single database; no email, SMS, barcode or POS integration; no supplier portal.
* No automatic import of the V3.1 browser (localStorage) demo data; it was never real business data.
* Local HTTP by default. HTTPS and `SESSION_COOKIE_SECURE=1` are required before exposing PetTrack outside the shop network.
* Partial deliveries are still not supported (A4); the direct stock-in product list is a normal dropdown (it was not part of the V5.1 request).
* Inspection entries are kept in the page until confirmed; a half-finished inspection is not saved to the database (leaving the page discards it).
* Reports compare history with **current** minimum-stock levels when rebuilding the low-stock trend (past threshold values are not versioned).

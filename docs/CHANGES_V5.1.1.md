# PetTrack V5.1.1 change checklist

| Fix | Status | Change |
|---|---|---|
| 01 | Complete | Products default to newest first. After saving, the catalog returns to the unfiltered first page so the new item is visible. |
| 02 | Complete | The add form and success dialog say Initial stock. The drawer uses Available stock and movement history retains Opening Balance. |
| 03 | Complete | Stock thresholds use Reorder threshold in controls, validation, and exports. |
| 04 | Complete | The Products and Overview drawers show inventory value in pesos using available stock × purchase cost. |
| 05 | Complete | Header and page magnifying glasses use outlined icons. |
| 06 | Complete | Supplier name is required. Contact person, phone, email, and address are labeled optional. |
| 07 | Complete | Both supplier forms validate email when present. The server checks creates and edits. |
| 08 | Complete | Suppliers shows saved feedback and highlights the saved row. Quick Add returns to the existing order draft with the new supplier selected. |
| 09 | Complete | Expected delivery opens empty and requires a valid date on or after the order date. |
| 10 | Complete | Continue to Order opens the approved drawer and its document and dispatch actions. Back to orders closes the confirmation. |
| 11 | Complete | Order activity lists the actors, roles, and Manila timestamps available in recorded data. Delivery and incident details also show recorded accountability. |
| 12 | Complete | Pending deliveries use expected date ascending, with an Overdue tab. Received records use receipt date and time descending. All groups pending first. Orders use creation time descending. |
| 13 | Complete | A newly added product gets a temporary highlight as the confirmation closes. |
| 14 | Complete | The five product sorts apply to the filtered results before pagination. The alerts queue retains its urgency ordering. |
| 15 | Complete | Shortened employee copy for reporting, order dispatch, inventory, incident handling, receipt review, account access, and errors. |
| 16 | Complete | Incident sources display as Delivery Inspection and Existing Inventory. |
| 17 | Complete | Write-off opens a confirmation with the product, affected units, recorded loss, stock effect, and its own optional notes. |
| 18 | Complete | Resolve Incident and Write Off have distinct actions and outcomes. |
| 19 | Complete | A resolution method must be chosen. The UI previews the effect and the existing atomic update protects stock against repeat requests. |
| 20 | Complete | Reports has an outlined date control with calendar and chevron icons, focus styling, and the existing date presets. |
| 21 | Complete | Export has a single report selector, preset or custom dates, movement search scope when applicable, format, optional purpose, and the effective period. |
| 22 | Complete | Report, product, and incident CSV exports use readable headings and retain formula protection. |
| 23 | Complete | CSV dates use ISO dates or Manila date and time. Monetary values remain numeric. Formatted XLSX is outside this release. |
| 24 | Complete | Printable reports include the shop logo, report title, period or snapshot timestamp, generation time, and signed-in user. |
| 25 | Complete | Period-specific CSV and print variants use the same report selection and date rules. The summary places current inventory in a separate timestamped section. |
| 26 | Complete | Owner and Staff can upload, replace, or remove their own profile picture. PostgreSQL stores bounded, re-encoded JPEG bytes. Initials appear when no image exists. |
| 27 | Complete | Staff accounts uses shared KPI cards, portraits or initials, a current-account marker, a visible status filter, and a compact More control for secondary actions. Pending approvals remain prominent. |

## Report periods and formats

| Report | Date used |
|---|---|
| Inventory movement | When the movement was recorded, in Asia/Manila. |
| Sales and stock out | Confirmed sale time, in Asia/Manila. |
| Purchase orders | Order date. Status and later events are the latest recorded values. |
| Deliveries and inspections | Receipt date for completed receipts. Use Deliveries for pending shipments. |
| Defects and discrepancies | Incident date. Resolution and status are the latest recorded values. |
| Inventory value and low-stock products | Current Inventory Snapshot at generation time, using current quantities, costs, and thresholds. |
| Inventory summary | Period activity plus a separately timestamped Current Inventory Snapshot. Available through Print / Save as PDF. |

All time starts at the earliest applicable business date across the transaction tables and runs through today. A custom range is inclusive. For the movement report, **Current view** applies the search and selected dates. **All transactions in the selected period** ignores the search and keeps those dates. Select **All time** as the date range to include all recorded dates. CSV includes additional fields beyond the print layout. Movement unit values are blank when the original transaction has no corresponding recorded value. The on-screen low-stock trend compares ledger balances with present-day reorder thresholds.

## Local readiness

See [upgrade instructions](../UPGRADE_V5.1.1.md), [verification](VERIFICATION_V5.1.1.md), and the [schema reference](ERD.md). Hosted rollout and acceptance testing against the team's Windows installation are outstanding.

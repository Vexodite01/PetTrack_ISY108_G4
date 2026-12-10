# PetTrack V5.1.2

## Upgrade from an installed V5.1.1

1. Stop the running PetTrack process. Extract this ZIP beside the existing V5.1.1 folder.
2. Copy the installed application's private `.env` into the new folder on the shop computer. Keep the same database connection and secret key.
3. Open PowerShell in the new folder. Use the same Python environment you used to run V5.1.1. If the previous installation has a sibling folder named `PetTrackV5.1.1` with its own virtual environment, the command is `..\PetTrackV5.1.1\.venv\Scripts\python.exe run.py`. With that environment already active, use `python run.py`.
4. Open the usual local URL and reload any already-open PetTrack tabs.

This patch needs no migration, database initialization, package installation or CSS build on a working V5.1.1 installation. To return to V5.1.1, stop the new process and start the old copy with its existing settings.

## Modified files

| File | Reason |
| --- | --- |
| `templates/pages/inspection.html` | All four delivery filters share one sizing rule and form a two-column grid on small screens. |
| `templates/pages/defects.html` | Put the full-width method selector, stock effect and optional notes above the action buttons. Align actions on desktop and stack them on mobile. |
| `static/js/pages/defects.js` | Open table write-offs directly. Preserve the details form on cancel. On success, close the dialogs, clear selection, refresh incidents and show the existing success message. |
| `templates/pages/reports.html` | Associate the PDF-only explanation with the file format selector. |
| `static/js/pages/reports.js` | Show the explanation for Inventory Summary and hide it for other types. |
| `static/css/app.css` | Compile the template utility classes with the project's existing Tailwind configuration. |
| `app.py` | Update the default static asset cache version so returning browsers request the patch. |
| `tests/browser/test_browser.py` | Retain the existing write-off note check by reopening the saved incident from its row. Add coverage for cancellation, focus context, stock, tab geometry, sorting, report formats and repeated HTMX navigation. |

## Verification

The baseline was the attached `PetTrackV5.1.1 - Copy.rar`. All test records were created in disposable local PostgreSQL clusters. The schema, migrations, transaction handlers, permissions and installed database were outside the patch.

| Area | Observed result |
| --- | --- |
| Deliveries | All four tabs had equal heights of 40 CSS pixels and widths within one pixel at viewport widths of 390, 768 and 1440 pixels. Awaiting showed overdue first, then the upcoming order. Overdue and Received showed their respective records. All showed both awaiting orders followed by the received order. |
| Table write-off | Confirmation opened directly over the incident table. Cancel and Escape both left the incident open and the stock count intact. Reopening discarded canceled notes. Confirmation saved the new notes and the refreshed row offered View. |
| Details and resolution | Cancel and Escape from confirmation returned to the open details. Escape preserved the selected supplier credit method and draft notes. Confirmation closed the dialogs and kept stock unchanged. Submitting Resolve without a selected method showed the existing validation message. |
| Exports | Inventory Summary selected PDF and explained the restriction. Cycling through each other report type restored CSV selection and printable PDF. Existing CSV and print tests exercised the export endpoints. |
| Navigation and other features | Two successive HTMX visits to each affected page kept the header element and produced no console errors or uncaught JavaScript exceptions in the monitored scenario. Existing automated coverage exercised login, global search, profile picture handling and Staff Accounts. |
| Visual comparison | Reviewed matched Chromium screenshots at 1440 × 900 and 390 × 844. Desktop resolution actions fit on one line. Mobile fields and buttons stack vertically. Both sizes show the table behind direct write-off confirmation and the explanation below the summary format. |

Full-size screenshots are in `docs/v5.1.2/before/` and `docs/v5.1.2/after/`. Match filenames to compare the same screen and viewport. Resolution screenshots show Supplier credit selected. The mobile resolution view is scrolled to the action area.

**Automated results.** The complete release suite passed twice on Linux: 170 passed on Python 3.14.10 and 170 passed on Python 3.12.16. Both runs used PostgreSQL 16.2 and Chromium 158 with Playwright. The Windows/PostgreSQL 18 installation was not exercised. The screenshots came from separate live baseline and patch runs.

**Package check.** All 161 files in the previous V5.1.1 release ZIP matched the supplied RAR baseline byte for byte. The release retains the application, earlier migrations, tests, bundled assets and historical documentation. The new guide and 16 screenshots are the release documentation additions.

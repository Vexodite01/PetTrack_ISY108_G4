"""Reports & Insights (Owner) - on-demand reports, CSV exports and a printable PDF summary."""
import csv
import io
from datetime import datetime

from flask import Blueprint, Response, g, render_template, request

import db
from services import reports
from services.common import MANILA, ValidationError, audit

from .helpers import client_ip, csv_safe, export_header, export_purpose, export_value, json_ok, permission_required, render_page

bp = Blueprint("reports", __name__)

EXPORTS = {
    # key: (label, columns)
    "movements": ("Inventory movement", [
        "movement_id", "moved_at", "sku", "product_name", "category", "movement_type", "quantity_change",
        "balance_after", "unit_value", "reference_code", "reason", "performed_by"]),
    "valuation": ("Inventory value", [
        "sku", "product_name", "category", "display_group", "quantity_in_stock", "unit_cost", "unit_price",
        "value_at_cost", "value_at_price"]),
    "low_stock": ("Low-stock products", [
        "sku", "product_name", "category", "quantity_in_stock", "minimum_stock", "critical_threshold", "stock_status",
        "supplier_name", "unit_cost"]),
    "sales": ("Sales and stock out", [
        "sale_number", "sold_at", "sku", "product_name", "quantity", "unit_price", "line_total", "cost", "gross_profit",
        "payment_method", "sold_by"]),
    "purchase_orders": ("Purchase orders", [
        "po_number", "supplier_name", "status", "order_date", "expected_delivery_date", "items", "total_amount",
        "created_by", "approved_by", "approved_at", "sent_at", "received_at"]),
    "deliveries": ("Deliveries and inspections", [
        "delivery_reference", "receipt_number", "source", "po_number", "supplier_name", "status", "expected_date",
        "received_date", "received_by", "ordered_qty", "accepted_qty", "damaged_qty", "missing_qty", "direct_reason"]),
    "defects": ("Defects and discrepancies", [
        "issue_code", "incident_date", "source", "sku", "product_name", "issue_type", "issue_other", "quantity",
        "unit_cost",
        "loss_value", "status", "resolution_type", "stock_effect", "logged_by", "issue_notes"]),
}


SNAPSHOTS = {"valuation", "low_stock"}
DATE_BASIS = {
    "summary": "Stock movements by movement time, sales by sale time, purchase orders by order date, "
               "deliveries by receipt date, and defects by incident date.",
    "movements": "Based on movement time. Unit values appear where a transaction recorded them.",
    "sales": "Based on confirmed sale time.",
    "purchase_orders": "Based on order date. Status and later activity reflect the latest record.",
    "deliveries": "Based on receipt date. Pending deliveries are listed on the Deliveries page.",
    "defects": "Based on incident date. Resolution status reflects the latest record.",
}
PRINT_COLUMNS = {
    "movements": ("moved_at", "sku", "product_name", "movement_type", "quantity_change", "balance_after",
                  "reference_code", "performed_by"),
    "sales": ("sold_at", "sale_number", "product_name", "quantity", "unit_price", "line_total", "cost", "gross_profit"),
    "purchase_orders": ("order_date", "po_number", "supplier_name", "expected_delivery_date", "status", "items", "total_amount"),
    "deliveries": ("received_date", "receipt_number", "po_number", "supplier_name", "accepted_qty", "damaged_qty",
                   "missing_qty", "received_by"),
    "defects": ("incident_date", "issue_code", "product_name", "source", "issue_type", "issue_other", "quantity",
                "loss_value", "status"),
    "valuation": ("sku", "product_name", "quantity_in_stock", "unit_cost", "value_at_cost", "value_at_price"),
    "low_stock": ("sku", "product_name", "quantity_in_stock", "minimum_stock", "stock_status", "supplier_name"),
}
MONEY_COLUMNS = {"unit_cost", "unit_price", "value_at_cost", "value_at_price", "line_total", "cost",
                 "gross_profit", "total_amount", "loss_value", "unit_value"}


def _dashboard_data(conn):
    return reports.report_data(conn, request.args.get("range"), request.args.get("q"),
                               request.args.get("from"), request.args.get("to"))


@bp.route("/reports")
@permission_required("reports.view")
def reports_page():
    conn = db.get_db()
    data = _dashboard_data(conn)
    periods = {key: reports.range_bounds(conn, key) for key in reports.RANGES}
    choices = {"summary": "Inventory summary", **{key: value[0] for key, value in EXPORTS.items()}}
    return render_page("pages/reports.html", "reports",
                       page_data={"report": data, "exports": choices, "periods": periods})


@bp.route("/api/reports")
@permission_required("reports.view")
def report_api():
    return json_ok(_dashboard_data(db.get_db()))


def _rows(conn, key, start, end, q):
    if key == "movements":
        return reports.movement_rows(conn, start, end, q)
    if key == "valuation":
        return reports.valuation_rows(conn)
    if key == "low_stock":
        return reports.low_stock_rows(conn)
    if key == "sales":
        return reports.sales_rows(conn, start, end)
    if key == "purchase_orders":
        return reports.purchase_order_rows(conn, start, end)
    if key == "deliveries":
        return reports.delivery_rows(conn, start, end)
    return reports.defect_rows(conn, start, end)


def _selection(conn, key):
    scope = request.args.get("scope", "view")
    if scope not in ("view", "period", "all"):
        raise ValidationError("Choose a report scope.")
    if key in SNAPSHOTS:
        return None, None, None, None, "snapshot"
    range_key = "all" if scope == "all" else reports.parse_range(request.args.get("range"))
    start, end = reports.range_bounds(conn, range_key, request.args.get("from"), request.args.get("to"))
    q = (request.args.get("q") or None) if scope == "view" and key == "movements" else None
    return range_key, start, end, q, scope


def _audit_export(conn, key, file_format, range_key, start, end, q, scope, purpose, count=None):
    details = {"format": file_format, "range": range_key, "scope": scope, "purpose": purpose,
               "from": start.isoformat() if start else None, "to": end.isoformat() if end else None,
               "search": q}
    if count is not None:
        details["rows"] = count
    audit(conn, g.user, "report.export", "report", key, details, client_ip())
    conn.commit()


@bp.route("/reports/export.csv")
@permission_required("reports.export")
def export_csv():
    key = request.args.get("report", "movements")
    if key not in EXPORTS:
        raise ValidationError("Choose a report available as CSV.")
    purpose = export_purpose()
    conn = db.get_db()
    range_key, start, end, q, scope = _selection(conn, key)
    generated = datetime.now(MANILA)
    label, cols = EXPORTS[key]
    rows = _rows(conn, key, start, end, q)
    out = io.StringIO()
    out.write("\ufeff")
    w = csv.writer(out)
    w.writerow([f"PetTrack - Sam's Pet Corner - {label}"])
    if start:
        w.writerow([f"Period: {start.isoformat()} to {end.isoformat()} (Asia/Manila)"])
    else:
        w.writerow([f"Current Inventory Snapshot: {generated:%Y-%m-%d %H:%M} (Asia/Manila)"])
    w.writerow([f"Generated: {generated:%Y-%m-%d %H:%M} (Asia/Manila) by {g.user['full_name']}"])
    if purpose:
        w.writerow([csv_safe(f"Purpose: {purpose}")])
    if q:
        w.writerow([csv_safe(f"Search: {q}")])
    w.writerow([])
    w.writerow(export_header(cols))
    for row in rows:
        w.writerow([csv_safe(export_value(column, row[column])) for column in cols])
    _audit_export(conn, key, "csv", range_key, start, end, q, scope, purpose, len(rows))
    period = f"{start.isoformat()}_to_{end.isoformat()}" if start else f"as_of_{generated.date().isoformat()}"
    return Response(out.getvalue(), mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="pettrack_{key}_{period}.csv"',
                             "X-Row-Count": str(len(rows))})


@bp.route("/reports/print")
@permission_required("reports.export")
def print_report():
    key = request.args.get("report", "summary")
    if key not in EXPORTS and key != "summary":
        raise ValidationError("Choose a report to print.")
    purpose = export_purpose()
    conn = db.get_db()
    range_key, start, end, q, scope = _selection(conn, key)
    generated = datetime.now(MANILA)
    context = {"title": "Inventory summary" if key == "summary" else EXPORTS[key][0],
               "generated": generated, "snapshot": key in SNAPSHOTS, "purpose": purpose, "q": q,
               "period_start": start, "period_end": end, "date_basis": DATE_BASIS.get(key)}
    if key == "summary":
        data = reports.report_data(conn, "custom", date_from=start.isoformat(), date_to=end.isoformat(),
                                   include_trend=False)
        context.update(data=data, low_stock=reports.low_stock_rows(conn),
                       purchase_orders=reports.purchase_order_rows(conn, start, end),
                       deliveries=reports.delivery_rows(conn, start, end))
        count = None
    else:
        cols = PRINT_COLUMNS[key]
        rows = _rows(conn, key, start, end, q)
        context.update(headings=export_header(cols), records=[
            [export_value(column, row[column]) for column in cols] for row in rows
        ], money_columns=[column in MONEY_COLUMNS for column in cols], total=len(rows))
        count = len(rows)
    _audit_export(conn, key, "pdf-print", range_key, start, end, q, scope, purpose, count)
    return render_template("reports_print.html", **context)

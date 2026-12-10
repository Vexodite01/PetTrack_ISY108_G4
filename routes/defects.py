"""Defective / Missing incidents."""
import csv
import io

from datetime import datetime

from flask import Blueprint, Response, g, request

import db
from services import incidents
from services.common import MANILA, audit

from .helpers import (body_json, client_ip, csv_safe, export_header, export_purpose, export_value, json_ok, permission_required,
                      render_page)

bp = Blueprint("defects", __name__)


def page_payload():
    conn = db.get_db()
    return {
        "defects": incidents.list_defects(conn),
        "products": conn.execute(
            """SELECT product_id, sku, product_name, quantity_in_stock, unit_cost FROM products
               WHERE is_active ORDER BY product_name""").fetchall(),
        "issue_types": list(incidents.INVENTORY_ISSUE_TYPES),
        "other_max": incidents.OTHER_MAX,
    }


@bp.route("/defects")
@permission_required("products.view")
def defects_page():
    return render_page("pages/defects.html", "defects", page_data=page_payload())


@bp.route("/api/defects")
@permission_required("products.view")
def list_defects():
    return json_ok(page_payload())


@bp.route("/api/defects/<int:defect_id>")
@permission_required("products.view")
def get_defect(defect_id):
    return json_ok(incidents.get_defect(db.get_db(), defect_id))


@bp.route("/api/defects", methods=["POST"])
@permission_required("incidents.log")
def log_defect():
    with db.transaction() as conn:
        result = incidents.log_inventory_defect(conn, g.user, body_json(), client_ip())
    return json_ok(result, 201)


@bp.route("/api/defects/<int:defect_id>/resolve", methods=["POST"])
@permission_required("incidents.resolve")
def resolve(defect_id):
    data = body_json()
    with db.transaction() as conn:
        result = incidents.resolve_defect(conn, g.user, defect_id, data.get("resolution_type"),
                                          data.get("resolution_notes"), client_ip())
    return json_ok(result)


@bp.route("/api/defects/<int:defect_id>/write-off", methods=["POST"])
@permission_required("incidents.write_off")
def write_off(defect_id):
    data = request.get_json(silent=True) or {}
    with db.transaction() as conn:
        result = incidents.write_off_defect(conn, g.user, defect_id, data.get("resolution_notes"), client_ip())
    return json_ok(result)


@bp.route("/api/defects/<int:defect_id>/followups", methods=["POST"])
@permission_required("incidents.followup")
def followup(defect_id):
    data = body_json()
    with db.transaction() as conn:
        result = incidents.add_followup(conn, g.user, defect_id, data.get("action"), client_ip())
    return json_ok(result)


@bp.route("/defects/export.csv")
@permission_required("products.view")
def export_defects():
    """CSV of the incidents currently shown (ids are sent by the page so the filters match exactly)."""
    purpose = export_purpose()
    rows = incidents.list_defects(db.get_db())
    wanted = {int(x) for x in (request.args.get("ids") or "").split(",") if x.isdigit()}
    if request.args.get("ids") is not None:          # an empty selection exports an empty file, not everything
        rows = [r for r in rows if r["defect_id"] in wanted]
    out = io.StringIO()
    out.write("\ufeff")
    w = csv.writer(out)
    cols = ["issue_code", "incident_date", "source", "sku", "product_name", "quantity", "issue_type", "issue_other",
            "status", "resolution_type", "loss_value", "logged_by_name", "issue_notes"]
    w.writerow(export_header(cols))
    for r in rows:
        w.writerow([csv_safe(export_value(c, r[c])) for c in cols])
    conn = db.get_db()
    audit(conn, g.user, "defects.export", "report", "defects",
          {"format": "csv", "rows": len(rows), "filters": (request.args.get("filters") or "")[:200],
           "purpose": purpose}, client_ip())
    conn.commit()
    stamp = datetime.now(MANILA).strftime("%Y-%m-%d")
    return Response(out.getvalue(), mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="defect_logs_{stamp}.csv"',
                             "X-Row-Count": str(len(rows))})

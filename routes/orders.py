"""Purchase orders, the official purchase order document and supplier records."""
from datetime import datetime
from pathlib import Path

from flask import Blueprint, Response, current_app, g, render_template, request

import db
from services import po_document, procurement
from services.auth import EMAIL_RE
from services.common import MANILA, ValidationError, audit, parse_text

from .helpers import body_json, client_ip, json_ok, permission_required, render_page

bp = Blueprint("orders", __name__)


def page_payload():
    conn = db.get_db()
    return {
        "pdf_available": po_document.PDF_AVAILABLE,
        "orders": procurement.list_purchase_orders(conn),
        "suppliers": conn.execute(
            """SELECT supplier_id, supplier_name, contact_person, phone, email, address, is_active
               FROM suppliers ORDER BY supplier_name""").fetchall(),
    }


@bp.route("/orders")
@permission_required("products.view")
def orders_page():
    return render_page("pages/orders.html", "orders", page_data=page_payload())


@bp.route("/api/orders")
@permission_required("products.view")
def list_orders():
    return json_ok(page_payload())


@bp.route("/api/orders/<po_number>")
@permission_required("products.view")
def get_order(po_number):
    return json_ok(procurement.get_purchase_order(db.get_db(), po_number=po_number))


@bp.route("/api/orders", methods=["POST"])
@permission_required("po.create")
def create_order():
    with db.transaction() as conn:
        po = procurement.create_purchase_order(conn, g.user, body_json(), client_ip())
    return json_ok(po, 201)


@bp.route("/api/orders/<int:po_id>/approve", methods=["POST"])
@permission_required("po.approve")
def approve_order(po_id):
    with db.transaction() as conn:
        po = procurement.approve_purchase_order(conn, g.user, po_id, client_ip())
    return json_ok(po)


@bp.route("/api/orders/<int:po_id>/reject", methods=["POST"])
@permission_required("po.reject")
def reject_order(po_id):
    data = request.get_json(silent=True) or {}
    with db.transaction() as conn:
        po = procurement.reject_purchase_order(conn, g.user, po_id, data.get("reason"), client_ip())
    return json_ok(po)


@bp.route("/api/orders/<int:po_id>/send", methods=["POST"])
@permission_required("po.send")
def send_order(po_id):
    with db.transaction() as conn:
        po = procurement.mark_purchase_order_sent(conn, g.user, po_id, client_ip())
    return json_ok(po)


# ----------------------------------------------------------------- purchase order document (Owner)

def _logo_path():
    path = Path(current_app.static_folder) / "assets" / "sam_s_pet_corner_logo_trimmed.png"
    return path if path.exists() else None


@bp.route("/orders/<po_number>/document")
@permission_required("po.document")
def po_document_page(po_number):
    """Printable purchase order (open in a new tab; "Print / Save as PDF" uses the browser's print dialog)."""
    conn = db.get_db()
    po = procurement.purchase_order_document(conn, po_number)
    audit(conn, g.user, "po.document", "purchase_order", po["po_number"],
          {"format": "print" if request.args.get("print") else "view"}, client_ip())
    conn.commit()
    return render_template("po_document.html", po=po, generated=datetime.now(MANILA),
                           autoprint=bool(request.args.get("print")), pdf_available=po_document.PDF_AVAILABLE)


@bp.route("/orders/<po_number>/document.pdf")
@permission_required("po.document")
def po_document_pdf(po_number):
    conn = db.get_db()
    po = procurement.purchase_order_document(conn, po_number)
    if not po_document.PDF_AVAILABLE:
        raise ValidationError("PDF download is unavailable. "
                              "Use View purchase order → Print / Save as PDF instead.", status=503)
    pdf = po_document.render_pdf(po, current_app.config["SHOP_NAME"], _logo_path(), datetime.now(MANILA),
                                 f"{g.user['full_name']} ({g.user['role']})")
    audit(conn, g.user, "po.document", "purchase_order", po["po_number"], {"format": "pdf"}, client_ip())
    conn.commit()
    return Response(pdf, mimetype="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{po["po_number"]}.pdf"',
                             "Cache-Control": "no-store"})


# ----------------------------------------------------------------- suppliers (Owner)

def _supplier_fields(data):
    errors = {}
    clean = {
        "supplier_name": parse_text(data.get("supplier_name"), "supplier_name", errors, 120, required=True,
                                    label="the supplier name"),
        "contact_person": parse_text(data.get("contact_person"), "contact_person", errors, 100),
        "phone": parse_text(data.get("phone"), "phone", errors, 30),
        "email": parse_text(data.get("email"), "email", errors, 150),
        "address": parse_text(data.get("address"), "address", errors, 255),
    }
    if clean["email"] and not EMAIL_RE.fullmatch(clean["email"]):
        errors["email"] = "Enter a valid email address, or leave it blank."
    if errors:
        raise ValidationError("Please correct the supplier details.", errors)
    return clean


@bp.route("/api/suppliers", methods=["POST"])
@permission_required("suppliers.manage")
def create_supplier():
    clean = _supplier_fields(body_json())
    with db.transaction() as conn:
        exists = conn.execute("SELECT 1 FROM suppliers WHERE lower(supplier_name) = lower(%s)",
                              (clean["supplier_name"],)).fetchone()
        if exists:
            raise ValidationError("A supplier with this name already exists.", {"supplier_name": "Already exists."})
        row = conn.execute(
            """INSERT INTO suppliers (supplier_name, contact_person, phone, email, address)
               VALUES (%(supplier_name)s, %(contact_person)s, %(phone)s, %(email)s, %(address)s) RETURNING *""",
            clean,
        ).fetchone()
        audit(conn, g.user, "supplier.create", "supplier", row["supplier_id"], {"name": row["supplier_name"]}, client_ip())
    return json_ok(row, 201)


@bp.route("/api/suppliers/<int:supplier_id>", methods=["PATCH"])
@permission_required("suppliers.manage")
def update_supplier(supplier_id):
    data = body_json()
    clean = _supplier_fields(data)
    with db.transaction() as conn:
        clash = conn.execute("SELECT 1 FROM suppliers WHERE lower(supplier_name) = lower(%s) AND supplier_id <> %s",
                             (clean["supplier_name"], supplier_id)).fetchone()
        if clash:
            raise ValidationError("A supplier with this name already exists.", {"supplier_name": "Already exists."})
        row = conn.execute(
            """UPDATE suppliers SET supplier_name = %(supplier_name)s, contact_person = %(contact_person)s,
                      phone = %(phone)s, email = %(email)s, address = %(address)s,
                      is_active = %(is_active)s, updated_at = NOW()
               WHERE supplier_id = %(supplier_id)s RETURNING *""",
            dict(clean, supplier_id=supplier_id, is_active=bool(data.get("is_active", True))),
        ).fetchone()
        if not row:
            raise ValidationError("That supplier was not found.")
        audit(conn, g.user, "supplier.update", "supplier", supplier_id, {"name": row["supplier_name"]}, client_ip())
    return json_ok(row)

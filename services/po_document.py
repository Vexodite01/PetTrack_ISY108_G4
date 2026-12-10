"""
Official purchase order document as a downloadable PDF (V5.1).

The same data is also shown as a printable web page (templates/po_document.html), whose
"Print / Save as PDF" button works in any browser. This module produces a real PDF file
with ReportLab. If ReportLab is not installed, PDF_AVAILABLE is False and PetTrack simply
hides the "Download PDF" button; printing from the web page still works.

Everything printed comes from the PostgreSQL records passed in (no sample values).
Amounts are written as "PHP 1,234.50" because the built-in PDF fonts have no peso sign.
"""
from decimal import Decimal
from io import BytesIO
from xml.sax.saxutils import escape

try:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    PDF_AVAILABLE = True
except ImportError:                       # pragma: no cover - depends on the installed packages
    PDF_AVAILABLE = False

from .common import to_manila

INK = "#1E1F22"
MUTED = "#6B7280"
AMBER = "#FFBB01"


def php(value):
    return f"PHP {Decimal(str(value or 0)):,.2f}"


def _date(value):
    return value.strftime("%b %d, %Y") if value else "-"


def _datetime(value):
    return to_manila(value).strftime("%b %d, %Y %I:%M %p") if value else "-"


def render_pdf(po, shop_name, logo_path, generated_at, generated_by):
    """Return the PDF bytes for one approved purchase order (dict from procurement.purchase_order_document)."""
    if not PDF_AVAILABLE:
        raise RuntimeError("ReportLab is not installed")
    styles = {
        "small": ParagraphStyle("small", fontName="Helvetica", fontSize=8, leading=10, textColor=MUTED),
        "body": ParagraphStyle("body", fontName="Helvetica", fontSize=9, leading=12, textColor=INK),
        "bold": ParagraphStyle("bold", fontName="Helvetica-Bold", fontSize=9, leading=12, textColor=INK),
        "title": ParagraphStyle("title", fontName="Helvetica-Bold", fontSize=20, leading=24, textColor=INK),
        "shop": ParagraphStyle("shop", fontName="Helvetica-Bold", fontSize=13, leading=16, textColor=INK),
        "right": ParagraphStyle("right", fontName="Helvetica", fontSize=9, leading=12, textColor=INK, alignment=TA_RIGHT),
        "right_bold": ParagraphStyle("right_bold", fontName="Helvetica-Bold", fontSize=9, leading=12, textColor=INK,
                                     alignment=TA_RIGHT),
    }
    P = lambda text, style="body": Paragraph(escape(str(text)), styles[style])  # noqa: E731

    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=14 * mm,
                            bottomMargin=16 * mm, title=f"Purchase order {po['po_number']}", author=shop_name,
                            subject=f"{po['po_number']} - {po['supplier_name']}")
    width = doc.width
    story = []

    # --- header: logo + shop name | PURCHASE ORDER + number
    logo = Image(str(logo_path), width=22 * mm, height=21 * mm) if logo_path else P("")
    left = Table([[logo, [P(shop_name, "shop"), P("Pet feeds and accessories · Purchasing", "small")]]],
                 colWidths=[25 * mm, width * 0.55 - 25 * mm])
    left.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    right = [Paragraph("PURCHASE ORDER", ParagraphStyle("t", parent=styles["title"], alignment=TA_RIGHT)),
             Paragraph(escape(po["po_number"]), ParagraphStyle("n", parent=styles["shop"], alignment=TA_RIGHT)),
             P(f"Status: {po['status']}", "right")]
    head = Table([[left, right]], colWidths=[width * 0.55, width * 0.45])
    head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                              ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                              ("LINEBELOW", (0, 0), (-1, 0), 1.2, colors.HexColor(INK)),
                              ("BOTTOMPADDING", (0, 0), (-1, -1), 8)]))
    story += [head, Spacer(1, 6 * mm)]

    # --- supplier and order details
    contact = [x for x in (po.get("contact_person"), po.get("phone"), po.get("supplier_email")) if x]
    supplier_block = [P("SUPPLIER", "small"), P(po["supplier_name"], "bold")]
    supplier_block += [P(line) for line in contact]
    if po.get("supplier_address"):
        supplier_block.append(P(po["supplier_address"]))
    details = [
        ["Order date", _date(po["order_date"])],
        ["Expected delivery", _date(po["expected_delivery_date"])],
        ["Prepared by", po.get("created_by_name") or "-"],
        ["Approved by", po.get("approved_by_name") or "-"],
        ["Approval date", _datetime(po.get("approved_at"))],
    ]
    if po.get("sent_at"):
        details.append(["Sent to supplier", f"{_datetime(po['sent_at'])} ({po.get('sent_by_name') or '-'})"])
    detail_table = Table([[P(k, "small"), P(v, "bold")] for k, v in details], colWidths=[30 * mm, width * 0.5 - 30 * mm])
    detail_table.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 1),
                                      ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]))
    info = Table([[supplier_block, detail_table]], colWidths=[width * 0.5, width * 0.5])
    info.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    story += [info, Spacer(1, 7 * mm)]

    # --- order lines
    rows = [[P("#", "bold"), P("Product", "bold"), P("SKU", "bold"), P("Qty", "right_bold"),
             P("Purchase cost", "right_bold"), P("Subtotal", "right_bold")]]
    for i, item in enumerate(po["items"], start=1):
        rows.append([P(i), P(item["product_name"]), P(item["sku"]), P(f"{item['quantity_ordered']:,}", "right"),
                     P(php(item["unit_cost"]), "right"), P(php(item["line_total"]), "right")])
    units = sum(i["quantity_ordered"] for i in po["items"])
    rows.append(["", P(f"{len(po['items'])} line item(s) · {units:,} unit(s)", "small"), "", "", P("Total", "right_bold"),
                 P(php(po["total_amount"]), "right_bold")])
    items = Table(rows, colWidths=[8 * mm, width - 8 * mm - 24 * mm - 14 * mm - 30 * mm - 30 * mm, 24 * mm, 14 * mm,
                                   30 * mm, 30 * mm], repeatRows=1)
    items.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F7F8FA")),
        ("LINEABOVE", (0, 0), (-1, 0), 0.8, colors.HexColor(INK)),
        ("LINEBELOW", (0, 0), (-1, 0), 0.8, colors.HexColor(INK)),
        ("LINEBELOW", (0, 1), (-1, -2), 0.3, colors.HexColor("#D9DCE1")),
        ("LINEABOVE", (0, -1), (-1, -1), 0.8, colors.HexColor(INK)),
        ("BACKGROUND", (4, -1), (-1, -1), colors.HexColor("#FFF6D9")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story += [items, Spacer(1, 6 * mm)]

    if po.get("notes"):
        story += [P("NOTES", "small"), P(po["notes"]), Spacer(1, 5 * mm)]

    # --- authorization
    approved = (f"Approved by {po.get('approved_by_name') or '-'} on {_datetime(po.get('approved_at'))} "
                f"in PetTrack (Owner approval).")
    sign = Table([[P("Prepared by", "small"), P("Approved by (Owner)", "small")],
                  [P(po.get("created_by_name") or "-", "bold"), P(po.get("approved_by_name") or "-", "bold")],
                  [P("Signature over printed name", "small"), P("Signature over printed name", "small")]],
                 colWidths=[width * 0.5, width * 0.5], rowHeights=[None, 16 * mm, None])
    sign.setStyle(TableStyle([("VALIGN", (0, 1), (-1, 1), "BOTTOM"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                              ("LINEBELOW", (0, 1), (0, 1), 0.6, colors.HexColor(INK)),
                              ("LINEBELOW", (1, 1), (1, 1), 0.6, colors.HexColor(INK)),
                              ("RIGHTPADDING", (0, 0), (0, -1), 14 * mm)]))
    story += [P("AUTHORIZATION", "small"), P(approved), Spacer(1, 3 * mm), sign]

    footer_text = (f"{shop_name} · {po['po_number']} · Generated {generated_at.strftime('%b %d, %Y %I:%M %p')} "
                   f"(Asia/Manila) by {generated_by} · Sent to the supplier outside PetTrack.")

    def on_page(canvas, document):
        canvas.saveState()
        canvas.setFillColor(colors.HexColor(AMBER))
        canvas.rect(0, A4[1] - 4 * mm, A4[0], 4 * mm, stroke=0, fill=1)
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(colors.HexColor(MUTED))
        canvas.drawString(16 * mm, 9 * mm, footer_text[:150])
        canvas.drawRightString(A4[0] - 16 * mm, 9 * mm, f"Page {document.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
    return buffer.getvalue()

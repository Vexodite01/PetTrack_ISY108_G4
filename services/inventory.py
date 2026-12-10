"""
Inventory service: the ONLY code that changes products.quantity_in_stock.

Every stock change follows the same steps inside the caller's transaction:
  1. lock the product row (SELECT ... FOR UPDATE) so concurrent requests wait,
  2. check the new balance is not negative,
  3. update the quantity and write one stock_movements row with balance_after.

Because the product row stays locked until COMMIT, two simultaneous stock-outs
for the last units cannot both succeed: the second one waits, re-reads the
reduced quantity and is rejected.
"""
import re
from decimal import Decimal

from psycopg import errors as pg_errors

from .common import (
    Conflict, NotFound, ValidationError, audit, parse_int, parse_money, parse_request_id,
    parse_text,
)

SKU_PATTERN = r"^[A-Z0-9][A-Z0-9-]{1,19}$"


class InsufficientStock(ValidationError):
    """Not enough units on hand. HTTP 409: the request was valid but conflicts with current stock."""
    status = 409


# --------------------------------------------------------------------------- core

def lock_product(conn, product_id):
    row = conn.execute(
        """SELECT product_id, sku, product_name, quantity_in_stock, unit_cost, unit_price,
                  minimum_stock, critical_threshold, is_active
           FROM products WHERE product_id = %s FOR UPDATE""",
        (product_id,),
    ).fetchone()
    if row is None:
        raise NotFound("That product no longer exists.")
    return row


def lock_products(conn, product_ids):
    """Lock several products in a fixed order (by id) to avoid deadlocks."""
    return {pid: lock_product(conn, pid) for pid in sorted(set(product_ids))}


def apply_movement(conn, *, product_id, change, movement_type, user_id, reference_code=None,
                   reason=None, sale_id=None, delivery_id=None, defect_id=None, moved_at=None):
    """Change stock by `change` units and record the movement. Returns the new balance."""
    if not isinstance(change, int) or change == 0:
        raise ValueError("change must be a non-zero integer")
    product = lock_product(conn, product_id)
    new_balance = product["quantity_in_stock"] + change
    if new_balance < 0:
        available = product["quantity_in_stock"]
        unit_word = "unit" if available == 1 else "units"
        raise InsufficientStock(
            f"Only {available} {unit_word} of {product['product_name']} in stock.",
            {"quantity": f"Only {available} {unit_word} available."},
        )
    conn.execute(
        "UPDATE products SET quantity_in_stock = %s, updated_at = NOW(), updated_by = %s WHERE product_id = %s",
        (new_balance, user_id, product_id),
    )
    conn.execute(
        """INSERT INTO stock_movements (product_id, movement_type, quantity_change, balance_after,
                                        reference_code, reason, sale_id, delivery_id, defect_id,
                                        created_by, moved_at)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, COALESCE(%s, NOW()))""",
        (product_id, movement_type, change, new_balance, reference_code, reason,
         sale_id, delivery_id, defect_id, user_id, moved_at),
    )
    return {"product": product, "balance_before": product["quantity_in_stock"], "balance_after": new_balance}


# --------------------------------------------------------------------------- products

def _validate_product(conn, data, errors, partial=False, current=None):
    clean = {}
    if not partial or "product_name" in data:
        clean["product_name"] = parse_text(data.get("product_name"), "product_name", errors, 150,
                                           required=True, label="a product name")
    if not partial or "sku" in data:
        sku = (data.get("sku") or "").strip().upper()
        if not sku:
            if partial:
                errors["sku"] = "Enter a SKU."
            # New product without a SKU: the server generates one in create_product().
        elif not re.match(SKU_PATTERN, sku):
            errors["sku"] = "Use 2–20 letters, numbers and dashes only (e.g. DOG-015)."
        else:
            clean["sku"] = sku
    if not partial or "category" in data:
        category = data.get("category")
        exists = conn.execute("SELECT 1 FROM product_categories WHERE category_name = %s",
                              (category,)).fetchone() if category else None
        if not exists:
            errors["category"] = "Choose a category."
        else:
            clean["category"] = category
    if not partial or "unit_cost" in data:
        clean["unit_cost"] = parse_money(data.get("unit_cost"), "unit_cost", errors)
    if not partial or "unit_price" in data:
        clean["unit_price"] = parse_money(data.get("unit_price"), "unit_price", errors)
    if not partial or "minimum_stock" in data:
        clean["minimum_stock"] = parse_int(data.get("minimum_stock"), "minimum_stock", errors, minimum=0,
                                           maximum=100000)
    if "critical_threshold" in data and data.get("critical_threshold") not in (None, ""):
        clean["critical_threshold"] = parse_int(data.get("critical_threshold"), "critical_threshold", errors,
                                                minimum=0, maximum=100000)
    if "supplier_id" in data:
        sid = data.get("supplier_id")
        if sid in (None, ""):
            clean["supplier_id"] = None
        else:
            sid = parse_int(sid, "supplier_id", errors, minimum=1)
            if sid and not conn.execute("SELECT 1 FROM suppliers WHERE supplier_id = %s", (sid,)).fetchone():
                errors["supplier_id"] = "Choose a supplier."
            clean["supplier_id"] = sid
    return clean


def default_critical(minimum):
    """Default critical threshold used by the original screens: min - 1, capped at 4."""
    return max(0, min(4, (minimum or 0) - 1))


# --------------------------------------------------------------------------- SKUs

def _category_prefix(conn, category):
    row = conn.execute("SELECT sku_prefix FROM product_categories WHERE category_name = %s", (category,)).fetchone()
    return row["sku_prefix"] if row else None


def _lock_sku_prefix(conn, prefix):
    """Serialise SKU numbering for one prefix until COMMIT (two Owners saving at once get DOG-015 and DOG-016)."""
    conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("pettrack.sku." + prefix,))


def next_sku(conn, category, lock=False):
    """Next free SKU for a category, e.g. DOG-015.

    Uses the highest existing number for the prefix (DOG-001 ... DOG-014 -> DOG-015), never a row count,
    so gaps or deactivated products cannot produce a duplicate. The UNIQUE constraint uq_products_sku is
    the final guarantee; `lock=True` (used when saving) makes concurrent saves wait for each other.
    """
    prefix = _category_prefix(conn, category)
    if prefix is None:
        return None
    if lock:
        _lock_sku_prefix(conn, prefix)
    row = conn.execute(
        """SELECT COALESCE(MAX(substring(sku FROM '-([0-9]{1,9})$')::int), 0) + 1 AS n
           FROM products WHERE sku ~ %s""",
        ("^" + prefix + "-[0-9]{1,9}$",),
    ).fetchone()
    return f"{prefix}-{row['n']:03d}"


def create_product(conn, user, data, ip=None):
    errors = {}
    clean = _validate_product(conn, data, errors)
    opening = parse_int(data.get("quantity_in_stock", 0), "quantity_in_stock", errors, minimum=0, maximum=1000000)
    if errors:
        raise ValidationError("Please correct the highlighted fields.", errors)
    minimum = clean["minimum_stock"]
    critical = clean.get("critical_threshold", default_critical(minimum))
    if critical > minimum:
        raise ValidationError("Critical level cannot be above the reorder threshold.",
                              {"critical_threshold": "Must not exceed reorder threshold."})
    supplier_id = clean.get("supplier_id")
    if "supplier_id" not in clean:
        # Use the supplier most often linked to this category, if any.
        row = conn.execute(
            """SELECT supplier_id FROM products WHERE category = %s AND supplier_id IS NOT NULL
               GROUP BY supplier_id ORDER BY COUNT(*) DESC, supplier_id LIMIT 1""",
            (clean["category"],),
        ).fetchone()
        supplier_id = row["supplier_id"] if row else None
    generated = "sku" not in clean
    if generated:
        clean["sku"] = next_sku(conn, clean["category"], lock=True)
    else:
        # A custom SKU that looks like a category SKU (DOG-050) takes the same lock as automatic numbering.
        if re.match(r"^[A-Z]{2,5}-[0-9]+$", clean["sku"]):
            _lock_sku_prefix(conn, clean["sku"].split("-")[0])
    try:
        product = conn.execute(
            """INSERT INTO products (sku, product_name, category, supplier_id, unit_cost, unit_price,
                                     quantity_in_stock, minimum_stock, critical_threshold, created_by, updated_by)
               VALUES (%s, %s, %s, %s, %s, %s, 0, %s, %s, %s, %s)
               RETURNING product_id, sku, product_name, category""",
            (clean["sku"], clean["product_name"], clean["category"], supplier_id, clean["unit_cost"],
             clean["unit_price"], minimum, critical, user["user_id"], user["user_id"]),
        ).fetchone()
    except pg_errors.UniqueViolation:
        raise ValidationError(f"SKU {clean['sku']} is already used by another product. Choose a different SKU, "
                              "or leave the SKU empty to generate one automatically.",
                              {"sku": f"{clean['sku']} is already in use."})
    if opening:
        apply_movement(conn, product_id=product["product_id"], change=opening, movement_type="Opening balance",
                       user_id=user["user_id"], reference_code=product["sku"], reason="Initial stock count")
    audit(conn, user, "product.create", "product", product["product_id"],
          {"sku": product["sku"], "sku_generated": generated, "opening_stock": opening}, ip)
    return {**product, "quantity_in_stock": opening, "minimum_stock": minimum, "critical_threshold": critical,
            "sku_generated": generated}


def update_product(conn, user, product_id, data, ip=None):
    """Edit master data. quantity_in_stock is deliberately NOT editable here (use adjust_stock)."""
    if "quantity_in_stock" in data:
        raise ValidationError("Stock quantities change only through stock movements.")
    current = lock_product(conn, product_id)
    errors = {}
    clean = _validate_product(conn, data, errors, partial=True, current=current)
    if errors:
        raise ValidationError("Please correct the highlighted fields.", errors)
    if not clean:
        return current
    minimum = clean.get("minimum_stock", current["minimum_stock"])
    critical = clean.get("critical_threshold", current["critical_threshold"])
    if "minimum_stock" in clean and "critical_threshold" not in clean:
        critical = min(current["critical_threshold"], default_critical(minimum)) if minimum else 0
        clean["critical_threshold"] = critical
    if critical > minimum:
        raise ValidationError("Critical level cannot be above the reorder threshold.",
                              {"critical_threshold": "Must not exceed reorder threshold."})
    sets = ", ".join(f"{col} = %({col})s" for col in clean)
    params = dict(clean, product_id=product_id, user_id=user["user_id"])
    try:
        conn.execute(f"UPDATE products SET {sets}, updated_at = NOW(), updated_by = %(user_id)s "
                     f"WHERE product_id = %(product_id)s", params)
    except pg_errors.UniqueViolation:
        raise ValidationError("That SKU is already in use.", {"sku": "That SKU is already in use."})
    changes = {k: (str(v) if isinstance(v, Decimal) else v) for k, v in clean.items()}
    audit(conn, user, "product.update", "product", product_id, {"sku": current["sku"], "changes": changes}, ip)
    return conn.execute("SELECT * FROM products WHERE product_id = %s", (product_id,)).fetchone()


def set_product_active(conn, user, product_id, active, ip=None):
    product = lock_product(conn, product_id)
    conn.execute("UPDATE products SET is_active = %s, updated_at = NOW(), updated_by = %s WHERE product_id = %s",
                 (active, user["user_id"], product_id))
    audit(conn, user, "product.activate" if active else "product.deactivate", "product", product_id,
          {"sku": product["sku"]}, ip)
    return product


def adjust_stock(conn, user, product_id, new_quantity, reason, ip=None):
    """Authorised stock correction (e.g. after a physical count). Always needs a reason."""
    errors = {}
    qty = parse_int(new_quantity, "quantity_in_stock", errors, minimum=0, maximum=1000000)
    reason = parse_text(reason, "reason", errors, 200, required=True, label="a reason for the correction")
    if errors:
        raise ValidationError("Please correct the highlighted fields.", errors)
    product = lock_product(conn, product_id)
    change = qty - product["quantity_in_stock"]
    if change == 0:
        raise ValidationError("The quantity is unchanged — nothing to adjust.",
                              {"quantity_in_stock": "Same as current stock."})
    result = apply_movement(conn, product_id=product_id, change=change, movement_type="Manual adjustment",
                            user_id=user["user_id"], reference_code="ADJ", reason=reason)
    audit(conn, user, "stock.adjust", "product", product_id,
          {"sku": product["sku"], "from": product["quantity_in_stock"], "to": qty, "reason": reason}, ip)
    return result


# --------------------------------------------------------------------------- sales / stock out

def _next_sale_number(conn):
    """Next unused SALE-0001 style reference from the sale_number_seq sequence (safe under concurrency)."""
    while True:
        number = conn.execute("SELECT 'SALE-' || lpad(nextval('sale_number_seq')::text, 4, '0') AS n").fetchone()["n"]
        if not conn.execute("SELECT 1 FROM sales WHERE sale_number = %s", (number,)).fetchone():
            return number


def record_sale(conn, user, data, ip=None):
    """Stock out / sale of one product. Returns a summary for the confirmation dialog."""
    errors = {}
    product_id = parse_int(data.get("product_id"), "product_id", errors, minimum=1, label="a product")
    quantity = parse_int(data.get("quantity"), "quantity", errors, minimum=1, maximum=100000,
                         label="a quantity of 1 or more")
    unit_price = parse_money(data.get("unit_price"), "unit_price", errors)
    payment = data.get("payment_method") or "Cash"
    if payment not in ("Cash", "GCash", "Maya", "Card"):
        errors["payment_method"] = "Choose a payment method."
    # V5.1: the sale reference (SALE-0001...) is always generated here; a value sent by the browser is ignored.
    request_id = parse_request_id(data.get("request_id"))
    if errors:
        raise ValidationError("Please correct the highlighted fields.", errors)

    if request_id:
        existing = conn.execute("SELECT sale_id FROM sales WHERE client_request_id = %s", (request_id,)).fetchone()
        if existing:
            return _sale_summary(conn, existing["sale_id"], replay=True)

    product = lock_product(conn, product_id)
    if not product["is_active"]:
        raise ValidationError("That product is deactivated.", {"product_id": "Product is not active."})
    if quantity > product["quantity_in_stock"]:
        available = product["quantity_in_stock"]
        raise InsufficientStock(
            f"Only {available} unit{'s' if available != 1 else ''} of {product['product_name']} in stock.",
            {"quantity": f"Only {available} available."})
    total = (unit_price * quantity).quantize(Decimal("0.01"))
    cost = (product["unit_cost"] * quantity).quantize(Decimal("0.01"))
    sale_number = _next_sale_number(conn)
    try:
        sale = conn.execute(
            """INSERT INTO sales (sale_number, sold_by, payment_method, total_units, total_amount, total_cost,
                                  client_request_id)
               VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING sale_id, sale_number, sold_at""",
            (sale_number, user["user_id"], payment, quantity, total, cost, request_id),
        ).fetchone()
    except pg_errors.UniqueViolation as exc:
        if exc.diag.constraint_name == "uq_sales_request":
            raise Conflict("This sale was already recorded.")
        raise                                    # cannot happen: _next_sale_number skips used numbers
    conn.execute(
        """INSERT INTO sale_items (sale_id, product_id, quantity, unit_price, unit_cost)
           VALUES (%s, %s, %s, %s, %s)""",
        (sale["sale_id"], product_id, quantity, unit_price, product["unit_cost"]),
    )
    apply_movement(conn, product_id=product_id, change=-quantity, movement_type="Sale recorded",
                   user_id=user["user_id"], reference_code=sale["sale_number"], sale_id=sale["sale_id"])
    audit(conn, user, "sale.record", "sale", sale["sale_id"],
          {"sale_number": sale["sale_number"], "sku": product["sku"], "quantity": quantity, "total": str(total)}, ip)
    return _sale_summary(conn, sale["sale_id"])


def _sale_summary(conn, sale_id, replay=False):
    row = conn.execute(
        """SELECT s.sale_id, s.sale_number, s.total_amount, s.total_units, si.quantity, si.unit_price,
                  p.product_id, p.product_name, p.sku, p.quantity_in_stock, p.stock_status
           FROM sales s JOIN sale_items si ON si.sale_id = s.sale_id JOIN products p ON p.product_id = si.product_id
           WHERE s.sale_id = %s""",
        (sale_id,),
    ).fetchone()
    return {**row, "replayed": replay}

"""
Optional demonstration dataset for a fictional Philippine pet shop.

Run through:  python scripts/manage.py seed-demo

* All people, suppliers, phone numbers and e-mail addresses are FICTIONAL
  (reserved .example domains). Supplier rows are labelled as demonstration data.
* Dates are relative to the day you run the seed (the last 60 days), so the
  dashboard and reports look current during a demonstration.
* Every stock change is written through services.inventory.apply_movement in
  chronological order, so products.quantity_in_stock always equals the sum of
  the stock_movements ledger (checked at the end with v_stock_reconciliation).
* Refuses to run if the database already has products (it never overwrites data), and
  scripts/manage.py refuses to run it at all when APP_ENV=production.
* Demo sign-in usernames: sam (Owner) and miguel (Staff).
"""
import random
import sys
from datetime import datetime, time, timedelta
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from services import inventory  # noqa: E402
from services.auth import UNUSABLE_PASSWORD  # noqa: E402
from services.common import MANILA, today_manila  # noqa: E402

DAYS = 60

SUPPLIERS = [
    # key, name, contact, phone, email, address
    ("MAB", "Mabuhay Pet Supply Trading", "Ramon Tabanao", "+63 917 555 0101", "orders@mabuhaypet.example",
     "Tibanga Highway, Iligan City, Lanao del Norte"),
    ("LAV", "Lanao Agri-Vet Distributors", "Grace Pacaña", "+63 63 555 0142", "sales@lanaoagrivet.example",
     "Pala-o, Iligan City, Lanao del Norte"),
    ("NMP", "Northern Mindanao Pet Essentials", "Kristine Sumalpong", "+63 88 555 0177", "trade@nmpetessentials.example",
     "Kauswagan, Cagayan de Oro City, Misamis Oriental"),
    ("BAY", "Bayanihan Aquatics & Birds", "Noel Cabahug", "+63 926 555 0119", "hello@bayanihanaquatics.example",
     "Poblacion, Iligan City, Lanao del Norte"),
    ("KAL", "Kalinaw Pet Accessories", "Liza Villareal", "+63 82 555 0163", "orders@kalinawpet.example",
     "Lanang, Davao City, Davao del Sur"),
]

# sku, name, category, supplier, cost, price, minimum, critical, target_final, demand (units/day)
PRODUCTS = [
    ("DOG-001", "Premium Dry Dog Food 5kg", "Dog food", "MAB", 650, 850, 10, 4, 0, 0.9),
    ("DOG-002", "Adult Dog Food Beef & Liver 1kg", "Dog food", "MAB", 115, 155, 12, 4, 31, 1.4),
    ("DOG-003", "Puppy Starter Dry Food 1.5kg", "Dog food", "MAB", 210, 285, 8, 3, 17, 0.5),
    ("DOG-004", "Adult Dog Food Lamb & Rice 20kg", "Dog food", "MAB", 1950, 2450, 3, 1, 2, 0.1),
    ("DOG-005", "Wet Dog Food Chicken Chunks 400g", "Dog food", "MAB", 62, 89, 24, 6, 52, 1.6),
    ("DOG-006", "Senior Dog Formula 3kg", "Dog food", "MAB", 520, 690, 5, 2, 9, 0.15),
    ("DOG-007", "Small Breed Adult Kibble 2kg", "Dog food", "MAB", 330, 440, 6, 2, 13, 0.3),
    ("DOG-010", "Dog Chew Bone (M)", "Treats & toys", "MAB", 70, 120, 10, 4, 5, 0.9),
    ("DOG-011", "Dental Chew Sticks (7 pcs)", "Treats & toys", "MAB", 85, 125, 12, 4, 19, 0.5),
    ("DOG-012", "Rubber Squeaky Ball", "Treats & toys", "MAB", 45, 79, 10, 4, 22, 0.3),
    ("DOG-013", "Rope Tug Toy", "Treats & toys", "MAB", 60, 99, 8, 3, 14, 0.15),
    ("DOG-014", "Chicken Jerky Treats 100g", "Treats & toys", "MAB", 95, 145, 15, 4, 3, 0.7),
    ("CAT-001", "Cat Wet Food Tuna (Can) 85g", "Cat food", "NMP", 28, 42, 24, 6, 4, 3.0),
    ("CAT-002", "Adult Cat Dry Food Ocean Fish 1.2kg", "Cat food", "NMP", 245, 320, 10, 4, 18, 0.5),
    ("CAT-003", "Kitten Dry Food Chicken 1kg", "Cat food", "NMP", 230, 310, 8, 3, 12, 0.25),
    ("CAT-004", "Cat Pouch Mackerel in Jelly 80g", "Cat food", "NMP", 25, 38, 30, 8, 47, 1.5),
    ("CAT-005", "Indoor Cat Formula 7kg", "Cat food", "NMP", 1480, 1890, 3, 1, 5, 0.05),
    ("CAT-010", "Cat Litter 10L (Lavender)", "Cat litter", "NMP", 210, 320, 15, 4, 7, 0.6),
    ("CAT-011", "Clumping Bentonite Litter 5kg", "Cat litter", "NMP", 260, 360, 8, 3, 13, 0.25),
    ("CAT-012", "Tofu Cat Litter 6L", "Cat litter", "NMP", 330, 450, 6, 2, 10, 0.18),
    ("CAT-013", "Cat Litter Tray with Rim", "Cat litter", "NMP", 180, 280, 4, 1, 7, 0.06),
    ("CAT-014", "Litter Scoop", "Cat litter", "NMP", 35, 65, 6, 2, 11, 0.1),
    ("BRD-001", "Bird Seed Mix 1kg", "Bird supplies", "LAV", 120, 180, 10, 4, 3, 0.55),
    ("BRD-002", "Lovebird Seed Mix 500g", "Bird supplies", "LAV", 75, 115, 10, 4, 15, 0.3),
    ("BRD-003", "Cockatiel Pellets 1kg", "Bird supplies", "LAV", 190, 260, 6, 2, 10, 0.12),
    ("BRD-004", "Millet Spray (5 pcs)", "Bird supplies", "LAV", 55, 85, 10, 4, 18, 0.25),
    ("BRD-005", "Cuttlebone (Pack of 3)", "Bird supplies", "LAV", 40, 65, 8, 3, 14, 0.12),
    ("BRD-006", "Mixed Bird Feeds 7kg Sack", "Bird supplies", "BAY", 520, 700, 4, 1, 7, 0.08),
    ("AQU-001", "Aquarium Fish Flakes 100g", "Aquarium", "BAY", 95, 150, 10, 4, 21, 0.5),
    ("AQU-002", "Goldfish Pellets 250g", "Aquarium", "BAY", 110, 165, 8, 3, 13, 0.3),
    ("AQU-003", "Aquarium Water Conditioner 120ml", "Aquarium", "BAY", 85, 130, 8, 3, 6, 0.2),
    ("AQU-004", "Aquarium Air Pump (Single Outlet)", "Aquarium", "BAY", 280, 420, 4, 1, 6, 0.05),
    ("AQU-005", "Glass Fish Bowl (Round, 5L)", "Aquarium", "BAY", 180, 280, 4, 1, 8, 0.08),
    ("AQU-006", "Aquarium Gravel 2kg", "Aquarium", "BAY", 70, 110, 6, 2, 16, 0.12),
    ("HLT-001", "Flea & Tick Shampoo 250ml", "Grooming", "LAV", 120, 210, 10, 4, 14, 0.35),
    ("HLT-002", "Oatmeal Pet Shampoo 500ml", "Grooming", "LAV", 150, 230, 8, 3, 5, 0.3),
    ("HLT-003", "Pet Ear Cleaner 120ml", "Grooming", "LAV", 95, 150, 6, 2, 11, 0.12),
    ("HLT-004", "Slicker Brush (M)", "Grooming", "KAL", 120, 190, 5, 2, 9, 0.07),
    ("HLT-005", "Pet Nail Clipper", "Grooming", "KAL", 85, 140, 5, 2, 8, 0.07),
    ("HLT-006", "Pet Wet Wipes (80 sheets)", "Grooming", "LAV", 65, 99, 10, 4, 18, 0.25),
    ("HLT-010", "Multivitamin Syrup for Dogs 120ml", "Pet vitamins", "LAV", 150, 230, 6, 2, 10, 0.2),
    ("HLT-011", "Cat Hairball & Vitamin Paste 100g", "Pet vitamins", "LAV", 210, 310, 4, 1, 1, 0.12),
    ("HLT-012", "Calcium Tablets for Pets (100s)", "Pet vitamins", "LAV", 180, 260, 4, 1, 7, 0.08),
    ("HLT-013", "Deworming Tablets (4 tabs)", "Pet vitamins", "LAV", 120, 180, 6, 2, 0, 0.3),
    ("HLT-014", "Probiotic Powder Sachets (10s)", "Pet vitamins", "LAV", 160, 240, 4, 1, 7, 0.06),
    ("ACC-001", "Stainless Steel Pet Bowl (M)", "Accessories", "KAL", 75, 120, 8, 3, 15, 0.2),
    ("ACC-002", "Double Pet Bowl with Stand", "Accessories", "KAL", 190, 290, 4, 1, 5, 0.05),
    ("ACC-003", "Nylon Dog Leash 1.2m", "Accessories", "KAL", 95, 150, 6, 2, 12, 0.12),
    ("ACC-004", "Adjustable Dog Collar (M)", "Accessories", "KAL", 70, 115, 6, 2, 11, 0.12),
    ("ACC-005", "Cat Collar with Bell", "Accessories", "KAL", 35, 60, 10, 4, 24, 0.25),
    ("ACC-006", "Pet Travel Carrier (Small)", "Accessories", "KAL", 650, 890, 2, 1, 4, 0.03),
    ("ACC-007", "Pet Water Bottle Dispenser", "Accessories", "KAL", 110, 170, 4, 1, 6, 0.07),
    ("ACC-008", "Cat Scratching Post 50cm", "Accessories", "KAL", 260, 380, 3, 1, 5, 0.06),
]

DEMO_OWNER, DEMO_STAFF = "sam", "miguel"          # demo sign-in usernames (V5.1)
USERS = [
    # key, name, username, email, role, status, login allowed
    ("owner", "Samantha Reyes", DEMO_OWNER, "owner@pettrack.example", "Owner", "Active", True),
    ("staff", "Miguel Dela Cruz", DEMO_STAFF, "staff@pettrack.example", "Staff", "Active", True),
    ("paolo", "Paolo Villanueva", "paolo", "paolo.villanueva@pettrack.example", "Staff", "Active", False),
    ("angela", "Angela Ramos", "angela", "angela.ramos@pettrack.example", "Staff", "Active", False),
    ("joshua", "Joshua Abad", "joshua", "joshua.abad@pettrack.example", "Staff", "Pending", False),
]

# Purchase orders: number suffix order, supplier, created_by, order day, status timeline, items, discrepancies
#   (sku, qty) items; discrepancies {sku: (damaged, missing)}; days are offsets from the first demo day.
RECEIVED_POS = [
    ("MAB", "staff", 2, 3, 6, [("DOG-002", 40), ("DOG-005", 48), ("DOG-010", 30)], {}),
    ("NMP", "paolo", 5, 6, 10, [("CAT-001", 96), ("CAT-002", 20), ("CAT-010", 20)], {"CAT-010": (2, 0)}),
    ("LAV", "staff", 9, 9, 13, [("HLT-001", 20), ("HLT-010", 12), ("BRD-001", 24), ("HLT-013", 12)], {"BRD-001": (0, 4)}),
    ("BAY", "angela", 14, 15, 18, [("AQU-001", 24), ("AQU-002", 20), ("AQU-003", 12)], {}),
    ("KAL", "staff", 17, 18, 22, [("ACC-001", 20), ("ACC-003", 12), ("ACC-005", 24), ("ACC-008", 6)], {"ACC-008": (1, 0)}),
    ("MAB", "paolo", 24, 24, 29, [("DOG-001", 30), ("DOG-003", 20), ("DOG-014", 30), ("DOG-011", 24)], {}),
    ("NMP", "staff", 30, 31, 35, [("CAT-003", 16), ("CAT-004", 60), ("CAT-011", 16), ("CAT-012", 12)], {"CAT-004": (0, 6)}),
    ("LAV", "angela", 38, 38, 43, [("HLT-002", 16), ("HLT-011", 8), ("BRD-002", 20), ("BRD-003", 12), ("HLT-012", 8)],
     {"HLT-002": (2, 0)}),
    ("MAB", "staff", 45, 46, 50, [("DOG-002", 40), ("DOG-005", 48), ("DOG-007", 12), ("DOG-012", 20)], {}),
    ("BAY", "staff", 50, 50, 54, [("AQU-004", 4), ("AQU-005", 6), ("AQU-006", 12), ("AQU-001", 12)], {}),
]
# Resolutions of delivery discrepancies: sku -> (day, type, note); missing entries stay Open.
DELIVERY_RESOLUTIONS = {
    "CAT-010": (16, "Replacement", "Supplier delivered 2 replacement bags."),
    "BRD-001": (20, "Credit", "Supplier issued a credit memo for 4 missing bags."),
    "ACC-008": (28, "WriteOff", "Broken in transit; supplier declined the claim. Written off as a confirmed loss."),
}
# Inventory incidents: day, sku, issue_type, qty, logged_by, notes, resolution (day, type, note) or None
INVENTORY_INCIDENTS = [
    (20, "HLT-010", "Expired", 2, "staff", "Two bottles past the expiry date found during the shelf check.",
     (22, "WriteOff", "Expired stock disposed of. Written off.")),
    (27, "BRD-004", "Pest Damage", 3, "paolo", "Weevils found in three packs in the storage room.",
     (29, "WriteOff", "Pest-damaged packs disposed of.")),
    (36, "AQU-005", "Broken", 1, "angela", "Bowl cracked while restocking the aquarium shelf.", None),
    (41, "ACC-004", "Missing", 2, "staff", "Two collars missing during the end-of-day count.",
     (44, "Returned to stock", "Both collars found in the back storage box and returned to the shelf.")),
    (52, "CAT-002", "Damaged in Delivery", 1, "staff", "Bag found torn at the bottom after it was shelved.", None),
    (57, "HLT-001", "Expired", 3, "staff", "Three bottles past their best-before date pulled from the shelf.", None),
]
ADJUSTMENTS = [
    (26, "CAT-014", -1, "Physical recount: one scoop fewer than recorded."),
    (47, "BRD-005", 2, "Physical recount: two packs found in back storage."),
]
DIRECT_STOCK_IN = (33, "LAV", [("HLT-006", 24)],
                   "Supplier sales agent delivered promo stock during a store visit; invoice LAV-5521 to follow.")
# Open purchase orders at the end of the demo period
OPEN_POS = [
    # supplier, created_by, order day, status, approved day, sent day, expected day, items
    ("MAB", "staff", 55, "Awaiting Delivery", 55, 56, 59, [("DOG-001", 40), ("DOG-010", 50)]),
    ("NMP", "staff", 56, "Awaiting Delivery", 56, 57, 60, [("CAT-001", 96), ("CAT-010", 20)]),
    ("LAV", "angela", 57, "Approved", 58, None, 62, [("HLT-013", 20), ("BRD-001", 24), ("HLT-011", 8)]),
    ("KAL", "staff", 58, "Pending Approval", None, None, 63, [("ACC-002", 6), ("ACC-007", 8)]),
    ("MAB", "staff", 59, "Pending Approval", None, None, 64, [("DOG-014", 30), ("DOG-004", 4)]),
]
REJECTED_PO = ("BAY", "paolo", 39, 40, [("AQU-001", 24), ("AQU-002", 12)],
               "Stock is still sufficient; items were already ordered on an earlier PO.")


class Seeder:
    def __init__(self, conn, owner_password, staff_password, hash_fn):
        self.conn = conn
        self.rng = random.Random(20261209)
        self.today = today_manila()
        self.start = self.today - timedelta(days=DAYS - 1)
        self.now = datetime.now(MANILA)
        self.owner_password = owner_password
        self.staff_password = staff_password
        self.hash = hash_fn
        self.users, self.suppliers, self.products = {}, {}, {}
        self.events = []      # (timestamp, order, callable)
        self.order = 0

    # ---- helpers -----------------------------------------------------------------
    def at(self, day, hh=10, mm=0):
        ts = datetime.combine(self.start + timedelta(days=day), time(hh, mm), tzinfo=MANILA)
        return min(ts, self.now - timedelta(minutes=5)) if day >= DAYS - 1 else ts

    def add(self, ts, fn):
        self.order += 1
        self.events.append((ts, self.order, fn))

    def x(self, sql, params=None):
        return self.conn.execute(sql, params)

    # ---- reference data -----------------------------------------------------------
    def create_users(self):
        for key, name, username, email, role, status, can_login in USERS:
            row = self.x("SELECT user_id, full_name, role FROM users WHERE email = %s OR username = %s",
                         (email, username)).fetchone()
            if row is None:
                if can_login:
                    pw_hash = self.hash(self.owner_password if role == "Owner" else self.staff_password)
                else:
                    pw_hash = UNUSABLE_PASSWORD       # historical demo staff: Owner can reset their password
                row = self.x(
                    """INSERT INTO users (full_name, username, email, password_hash, role, account_status, created_at)
                       VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING user_id, full_name, role""",
                    (name, username, email, pw_hash, role, status, self.at(0, 8) - timedelta(days=30)),
                ).fetchone()
            self.users[key] = dict(row)

    def create_suppliers(self):
        for key, name, contact, phone, email, address in SUPPLIERS:
            row = self.x(
                """INSERT INTO suppliers (supplier_name, contact_person, phone, email, address, notes, created_at)
                   VALUES (%s, %s, %s, %s, %s, 'Fictional demonstration supplier', %s) RETURNING supplier_id""",
                (name, contact, phone, email, address, self.at(0, 8)),
            ).fetchone()
            self.suppliers[key] = {"supplier_id": row["supplier_id"], "name": name}

    def create_products(self):
        for sku, name, category, sup, cost, price, minimum, critical, target, demand in PRODUCTS:
            row = self.x(
                """INSERT INTO products (sku, product_name, category, supplier_id, unit_cost, unit_price, quantity_in_stock,
                                         minimum_stock, critical_threshold, created_by, updated_by, created_at, updated_at)
                   VALUES (%s, %s, %s, %s, %s, %s, 0, %s, %s, %s, %s, %s, %s) RETURNING product_id""",
                (sku, name, category, self.suppliers[sup]["supplier_id"], Decimal(cost), Decimal(price), minimum,
                 critical, self.users["owner"]["user_id"], self.users["owner"]["user_id"], self.at(0, 7, 30),
                 self.at(0, 7, 30)),
            ).fetchone()
            self.products[sku] = {"product_id": row["product_id"], "sku": sku, "name": name, "cost": Decimal(cost),
                                  "price": Decimal(price), "target": target, "demand": demand}

    # ---- plan --------------------------------------------------------------------
    def fixed_net(self):
        """Net stock effect of all non-sale events per SKU (used to work out opening balances)."""
        net = {sku: 0 for sku in self.products}
        for *_x, items, disc in RECEIVED_POS:
            for sku, qty in items:
                d, m = disc.get(sku, (0, 0))
                net[sku] += qty - d - m
        for sku, (day, kind, note) in DELIVERY_RESOLUTIONS.items():
            if kind == "Replacement":
                for *_x, items, disc in RECEIVED_POS:
                    if sku in disc:
                        net[sku] += sum(disc[sku])
        for day, sku, itype, qty, by, notes, res in INVENTORY_INCIDENTS:
            net[sku] -= qty
            if res and res[1] == "Returned to stock":
                net[sku] += qty
        for day, sku, change, reason in ADJUSTMENTS:
            net[sku] += change
        for sku, qty in DIRECT_STOCK_IN[2]:
            net[sku] += qty
        return net

    def plan_sales(self, net):
        """Return opening balances and a list of planned sales (day, hh, mm, sku, qty, seller, payment)."""
        openings, sales = {}, []
        sellers = ["staff"] * 6 + ["paolo"] * 2 + ["angela"] + ["owner"]
        for sku, p in self.products.items():
            total = int(round(p["demand"] * (DAYS - 1)))
            opening = p["target"] + total - net[sku]
            if opening < 1:
                total += 1 - opening
                opening = 1
            openings[sku] = opening
            remaining, big = total, sku.startswith(("CAT-001", "CAT-004", "DOG-005"))
            while remaining > 0:
                qty = min(remaining, self.rng.randint(1, 6 if big else 3))
                day = self.rng.randint(1, DAYS - 1)
                sales.append([day, self.rng.randint(8, 19), self.rng.randint(0, 59), sku, qty,
                              self.rng.choice(sellers), self.rng.choices(["Cash", "GCash", "Maya"], [70, 25, 5])[0]])
                remaining -= qty
        return openings, sales

    # ---- event builders ------------------------------------------------------------
    def build(self):
        net = self.fixed_net()
        openings, sales = self.plan_sales(net)
        for sku, qty in openings.items():
            self.add(self.at(0, 7, 45), self._opening(sku, qty))
        for i, (sup, by, order_day, approve_day, recv_day, items, disc) in enumerate(RECEIVED_POS):
            self.add(self.at(order_day, 9, 10 + i), self._create_po(sup, by, order_day, items, recv_day,
                                                                     approve_day, recv_day, disc))
        for sku, (day, kind, note) in DELIVERY_RESOLUTIONS.items():
            self.add(self.at(day, 15, 30), self._resolve_delivery_issue(sku, kind, note))
        for idx, (day, sku, itype, qty, by, notes, res) in enumerate(INVENTORY_INCIDENTS):
            self.add(self.at(day, 17, 5), self._inventory_incident(idx, day, sku, itype, qty, by, notes))
            if res:
                self.add(self.at(res[0], 16, 0), self._resolve_inventory_incident(idx, *res))
        for day, sku, change, reason in ADJUSTMENTS:
            self.add(self.at(day, 18, 20), self._adjust(sku, change, reason))
        day, sup, items, reason = DIRECT_STOCK_IN
        self.add(self.at(day, 11, 15), self._direct(sup, items, reason))
        for i, (sup, by, order_day, status, a_day, s_day, e_day, items) in enumerate(OPEN_POS):
            self.add(self.at(order_day, 9, 40 + i), self._open_po(sup, by, order_day, status, a_day, s_day, e_day, items))
        sup, by, o_day, r_day, items, reason = REJECTED_PO
        self.add(self.at(o_day, 10, 5), self._rejected_po(sup, by, o_day, r_day, items, reason))
        for day, hh, mm, sku, qty, seller, payment in sales:
            self.add(self.at(day, hh, mm), self._sale(sku, qty, seller, payment))

    # ---- individual events ---------------------------------------------------------
    def _move(self, sku, change, mtype, user_key, ts, **kw):
        return inventory.apply_movement(self.conn, product_id=self.products[sku]["product_id"], change=change,
                                        movement_type=mtype, user_id=self.users[user_key]["user_id"], moved_at=ts, **kw)

    def _opening(self, sku, qty):
        def fn(ts):
            self._move(sku, qty, "Opening balance", "owner", ts, reference_code=sku, reason="Opening stock count")
        return fn

    def _sale(self, sku, qty, seller, payment, allow_defer=True):
        def fn(ts):
            p = self.products[sku]
            available = self.x("SELECT quantity_in_stock FROM products WHERE product_id = %s",
                               (p["product_id"],)).fetchone()["quantity_in_stock"]
            if available < qty:
                if allow_defer:
                    self.deferred.append((sku, qty, seller, payment))
                    return
                raise RuntimeError(f"seed plan error: not enough {sku}")
            number = inventory._next_sale_number(self.conn)
            sale = self.x(
                """INSERT INTO sales (sale_number, sold_by, payment_method, total_units, total_amount, total_cost, sold_at)
                   VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING sale_id""",
                (number, self.users[seller]["user_id"], payment, qty, p["price"] * qty, p["cost"] * qty, ts),
            ).fetchone()
            self.x("INSERT INTO sale_items (sale_id, product_id, quantity, unit_price, unit_cost) VALUES (%s, %s, %s, %s, %s)",
                   (sale["sale_id"], p["product_id"], qty, p["price"], p["cost"]))
            self._move(sku, -qty, "Sale recorded", seller, ts, reference_code=number, sale_id=sale["sale_id"])
        return fn

    def _insert_po(self, sup, by, order_day, items, expected_day, status_fields, ts):
        po = self.x(
            """INSERT INTO purchase_orders (supplier_id, status, order_date, expected_delivery_date, created_by, created_at,
                                            updated_at)
               VALUES (%s, 'Pending Approval', %s, %s, %s, %s, %s) RETURNING po_id, po_number""",
            (self.suppliers[sup]["supplier_id"], ts.date(), (self.start + timedelta(days=expected_day)),
             self.users[by]["user_id"], ts, ts),
        ).fetchone()
        for sku, qty in items:
            self.x("INSERT INTO purchase_order_items (po_id, product_id, quantity_ordered, unit_cost) VALUES (%s, %s, %s, %s)",
                   (po["po_id"], self.products[sku]["product_id"], qty, self.products[sku]["cost"]))
        self.x("UPDATE purchase_orders SET total_amount = (SELECT SUM(line_total) FROM purchase_order_items WHERE po_id = %s) "
               "WHERE po_id = %s", (po["po_id"], po["po_id"]))
        self._hist(po["po_id"], None, "Pending Approval", by, ts, f"Submitted by {self.users[by]['full_name']}")
        return po

    def _hist(self, po_id, frm, to, by, ts, note):
        self.x("INSERT INTO po_status_history (po_id, from_status, to_status, note, changed_by, changed_at) "
               "VALUES (%s, %s, %s, %s, %s, %s)", (po_id, frm, to, note, self.users[by]["user_id"], ts))

    def _approve(self, po, day, ts_hint):
        ts = self.at(day, 14, 30)
        self.x("UPDATE purchase_orders SET status = 'Approved', approved_by = %s, approved_at = %s WHERE po_id = %s",
               (self.users["owner"]["user_id"], ts, po["po_id"]))
        self._hist(po["po_id"], "Pending Approval", "Approved", "owner", ts, "Approved by Samantha Reyes")

    def _send(self, po, day, sup, expected_day):
        ts = self.at(day, 16, 10)
        self.x("UPDATE purchase_orders SET status = 'Awaiting Delivery', sent_by = %s, sent_at = %s WHERE po_id = %s",
               (self.users["owner"]["user_id"], ts, po["po_id"]))
        self._hist(po["po_id"], "Approved", "Awaiting Delivery", "owner", ts, "Sent to supplier by Samantha Reyes")
        ref = self.x("SELECT 'DR-' || to_char(%s::date, 'YYYY') || '-' || lpad(nextval('delivery_ref_seq')::text, 3, '0') AS r",
                     (ts.date(),)).fetchone()["r"]
        return self.x(
            """INSERT INTO deliveries (delivery_reference, source, po_id, supplier_id, status, expected_date, created_by, created_at)
               VALUES (%s, 'Purchase order', %s, %s, 'Pending', %s, %s, %s) RETURNING *""",
            (ref, po["po_id"], self.suppliers[sup]["supplier_id"], self.start + timedelta(days=expected_day),
             self.users["owner"]["user_id"], ts),
        ).fetchone()

    def _create_po(self, sup, by, order_day, items, expected_day, approve_day, recv_day, disc):
        def fn(ts):
            po = self._insert_po(sup, by, order_day, items, expected_day, None, ts)
            self._approve(po, approve_day, ts)
            delivery = self._send(po, approve_day, sup, expected_day)
            self.add_receive(po, delivery, sup, recv_day, items, disc)
        return fn

    def add_receive(self, po, delivery, sup, recv_day, items, disc):
        # executed later in chronological order: insert into the running event list
        ts = self.at(recv_day, 10, 20)
        self.pending_receipts = getattr(self, "pending_receipts", {})
        self.pending_receipts[po["po_number"]] = (po, delivery, sup, items, disc)
        self.receive_queue = getattr(self, "receive_queue", [])
        self.receive_queue.append((ts, po["po_number"]))

    def _rejected_po(self, sup, by, o_day, r_day, items, reason):
        def fn(ts):
            po = self._insert_po(sup, by, o_day, items, o_day + 5, None, ts)
            rts = self.at(r_day, 11, 0)
            self.x("""UPDATE purchase_orders SET status = 'Rejected', rejected_by = %s, rejected_at = %s, rejection_reason = %s
                      WHERE po_id = %s""", (self.users["owner"]["user_id"], rts, reason, po["po_id"]))
            self._hist(po["po_id"], "Pending Approval", "Rejected", "owner", rts, f"Rejected by Samantha Reyes: {reason}")
        return fn

    def _open_po(self, sup, by, order_day, status, a_day, s_day, e_day, items):
        def fn(ts):
            po = self._insert_po(sup, by, order_day, items, e_day, None, ts)
            if a_day is not None:
                self._approve(po, a_day, ts)
            if s_day is not None:
                self._send(po, s_day, sup, e_day)
        return fn

    def _receive(self, po_number, ts):
        po, delivery, sup, items, disc = self.pending_receipts[po_number]
        receipt = self.x("SELECT 'RCV-' || nextval('receipt_number_seq') AS n").fetchone()["n"]
        receiver = self.rng.choice(["staff", "staff", "paolo", "angela"])
        notes = "; ".join(
            f"{self.products[s]['name']}: {d} damaged, {m} missing" for s, (d, m) in disc.items()) or None
        self.x("""UPDATE deliveries SET status = 'Received', received_date = %s, received_at = %s, received_by = %s,
                         inspected_by = %s, inspection_notes = %s, receipt_number = %s WHERE delivery_id = %s""",
               (ts.date(), ts, self.users[receiver]["user_id"], self.users[receiver]["user_id"], notes, receipt,
                delivery["delivery_id"]))
        self.delivery_defects = getattr(self, "delivery_defects", {})
        for sku, qty in items:
            p = self.products[sku]
            d, m = disc.get(sku, (0, 0))
            item = self.x("SELECT po_item_id FROM purchase_order_items WHERE po_id = %s AND product_id = %s",
                          (po["po_id"], p["product_id"])).fetchone()
            insp = self.x(
                """INSERT INTO delivery_inspections (delivery_id, po_item_id, product_id, ordered_qty, accepted_qty,
                                                     damaged_qty, missing_qty)
                   VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING inspection_id""",
                (delivery["delivery_id"], item["po_item_id"], p["product_id"], qty, qty - d - m, d, m),
            ).fetchone()
            if qty - d - m:
                self._move(sku, qty - d - m, "Delivery received", receiver, ts, reference_code=receipt,
                           delivery_id=delivery["delivery_id"])
            for itype, n, text in (("Damaged in Delivery", d, "damaged on arrival"), ("Missing", m, "missing from the delivery")):
                if n:
                    defect = self.x(
                        """INSERT INTO defect_logs (source, delivery_id, inspection_id, product_id, issue_type, quantity,
                                                    unit_cost, issue_notes, incident_date, stock_deducted, logged_by, logged_at)
                           VALUES ('Delivery inspection', %s, %s, %s, %s, %s, %s, %s, %s, FALSE, %s, %s)
                           RETURNING defect_id""",
                        (delivery["delivery_id"], insp["inspection_id"], p["product_id"], itype, n, p["cost"],
                         f"{n} unit(s) {text} ({po['po_number']}).", ts.date(), self.users[receiver]["user_id"], ts),
                    ).fetchone()
                    self._followup(defect["defect_id"], ts, "Issue logged during receipt", receiver)
                    self._followup(defect["defect_id"], ts + timedelta(hours=2), "Supplier notified by phone", "owner")
                    self.delivery_defects[sku] = defect["defect_id"]
        self.x("UPDATE purchase_orders SET status = 'Received', received_at = %s WHERE po_id = %s", (ts, po["po_id"]))
        self._hist(po["po_id"], "Awaiting Delivery", "Received", receiver, ts, "Received and inspected")

    def _followup(self, defect_id, ts, action, by):
        self.x("INSERT INTO defect_followups (defect_id, followed_up_on, action, created_by, created_at) VALUES (%s, %s, %s, %s, %s)",
               (defect_id, ts.date(), action, self.users[by]["user_id"], ts))

    def _resolve(self, defect_id, kind, note, ts):
        if kind == "WriteOff":
            self.x("""UPDATE defect_logs SET status = 'Written Off', resolution_notes = %s, resolved_by = %s, resolved_at = %s
                      WHERE defect_id = %s""", (note, self.users["owner"]["user_id"], ts, defect_id))
            self._followup(defect_id, ts, "Written off", "owner")
            return
        row = self.x("SELECT product_id, quantity, issue_code FROM defect_logs WHERE defect_id = %s", (defect_id,)).fetchone()
        if kind in ("Replacement", "Returned to stock"):
            sku = next(s for s, p in self.products.items() if p["product_id"] == row["product_id"])
            self._move(sku, row["quantity"], "Replacement received" if kind == "Replacement" else "Returned to stock",
                       "owner", ts, reference_code=row["issue_code"], reason=note, defect_id=defect_id)
        self.x("""UPDATE defect_logs SET status = 'Resolved', resolution_type = %s, resolution_notes = %s, resolved_by = %s,
                         resolved_at = %s WHERE defect_id = %s""",
               (kind, note, self.users["owner"]["user_id"], ts, defect_id))
        self._followup(defect_id, ts, f"Resolved: {kind}", "owner")

    def _resolve_delivery_issue(self, sku, kind, note):
        def fn(ts):
            self._resolve(self.delivery_defects[sku], kind, note, ts)
        return fn

    def _inventory_incident(self, idx, day, sku, itype, qty, by, notes):
        def fn(ts):
            p = self.products[sku]
            defect = self.x(
                """INSERT INTO defect_logs (source, product_id, issue_type, quantity, unit_cost, issue_notes, incident_date,
                                            stock_deducted, logged_by, logged_at)
                   VALUES ('Existing inventory', %s, %s, %s, %s, %s, %s, TRUE, %s, %s) RETURNING defect_id, issue_code""",
                (p["product_id"], itype, qty, p["cost"], notes, ts.date(), self.users[by]["user_id"], ts),
            ).fetchone()
            self._move(sku, -qty, "Inventory defect", by, ts, reference_code=defect["issue_code"], reason=itype,
                       defect_id=defect["defect_id"])
            self._followup(defect["defect_id"], ts, "Issue logged and stock deducted", by)
            self.inventory_defects = getattr(self, "inventory_defects", {})
            self.inventory_defects[idx] = defect["defect_id"]
        return fn

    def _resolve_inventory_incident(self, idx, day, kind, note):
        def fn(ts):
            self._resolve(self.inventory_defects[idx], kind, note, ts)
        return fn

    def _adjust(self, sku, change, reason):
        def fn(ts):
            self._move(sku, change, "Manual adjustment", "owner", ts, reference_code="ADJ", reason=reason)
        return fn

    def _direct(self, sup, items, reason):
        def fn(ts):
            receipt = self.x("SELECT 'RCV-' || nextval('receipt_number_seq') AS n").fetchone()["n"]
            ref = self.x("SELECT 'DR-' || to_char(%s::date, 'YYYY') || '-' || lpad(nextval('delivery_ref_seq')::text, 3, '0') AS r",
                         (ts.date(),)).fetchone()["r"]
            delivery = self.x(
                """INSERT INTO deliveries (delivery_reference, source, supplier_id, status, received_date, received_at,
                                           received_by, inspected_by, receipt_number, direct_reason, created_by, created_at)
                   VALUES (%s, 'Direct stock in', %s, 'Received', %s, %s, %s, %s, %s, %s, %s, %s) RETURNING delivery_id""",
                (ref, self.suppliers[sup]["supplier_id"], ts.date(), ts, self.users["owner"]["user_id"],
                 self.users["owner"]["user_id"], receipt, reason, self.users["owner"]["user_id"], ts),
            ).fetchone()
            for sku, qty in items:
                self.x("""INSERT INTO delivery_inspections (delivery_id, product_id, ordered_qty, accepted_qty)
                          VALUES (%s, %s, %s, %s)""", (delivery["delivery_id"], self.products[sku]["product_id"], qty, qty))
                self._move(sku, qty, "Direct stock in", "owner", ts, reference_code=receipt,
                           delivery_id=delivery["delivery_id"])
        return fn


def seed(conn, owner_password, staff_password, hash_fn):
    if conn.execute("SELECT EXISTS (SELECT 1 FROM products) AS has").fetchone()["has"]:
        raise SystemExit("The database already contains products. Demo data was NOT added "
                         "(seed-demo only runs on an empty, freshly initialised database).")
    s = Seeder(conn, owner_password, staff_password, hash_fn)
    s.create_users()
    s.create_suppliers()
    s.create_products()
    s.build()
    # Receipts are scheduled while their PO events run, so process the timeline in two passes:
    events = sorted(s.events, key=lambda e: (e[0], e[1]))
    s.events = []
    s.deferred = []
    s.receive_queue = []
    queue = list(events)
    executed = 0
    while queue or s.receive_queue:
        candidates = []
        if queue:
            candidates.append(("event", queue[0][0], queue[0]))
        if s.receive_queue:
            s.receive_queue.sort()
            candidates.append(("receive", s.receive_queue[0][0], s.receive_queue[0]))
        kind, ts, item = min(candidates, key=lambda c: (c[1], 0 if c[0] == "receive" else 1))
        if kind == "event":
            queue.pop(0)
            item[2](item[0])
        else:
            s.receive_queue.pop(0)
            s._receive(item[1], item[0])
        executed += 1
        # A sale that had to wait for stock (customer back-order) is completed shortly after the
        # stock arrives, so it never happens before the delivery and the ledger stays in time order.
        if s.deferred and kind == "receive":
            waiting, s.deferred = s.deferred, []
            nxt = min([c[0] for c in queue[:1]] + [r[0] for r in s.receive_queue] + [s.now])
            when = ts
            for sku, qty, seller, payment in waiting:
                stock_now = s.x("SELECT quantity_in_stock FROM products WHERE sku = %s", (sku,)).fetchone()["quantity_in_stock"]
                if stock_now >= qty and when + timedelta(minutes=10) < nxt:
                    when += timedelta(minutes=s.rng.randint(3, 9))
                    s._sale(sku, qty, seller, payment, allow_defer=False)(when)
                else:
                    s.deferred.append((sku, qty, seller, payment))
    last = s.at(DAYS - 1, 8, 0)
    for sku, qty, seller, payment in s.deferred:
        last = min(last + timedelta(minutes=7), s.now - timedelta(minutes=2))
        s._sale(sku, qty, seller, payment, allow_defer=False)(last)

    bad = conn.execute("SELECT sku, difference FROM v_stock_reconciliation WHERE difference <> 0").fetchall()
    if bad:
        raise RuntimeError(f"Reconciliation failed for {bad}")
    mismatched = [
        p["sku"] for p in conn.execute("SELECT sku, quantity_in_stock FROM products").fetchall()
        if p["quantity_in_stock"] != s.products[p["sku"]]["target"]
    ]
    conn.execute(
        """INSERT INTO audit_log (actor_user_id, action, entity_type, entity_id, details)
           VALUES (%s, 'demo.seed', 'database', NULL, '{"note": "Fictional demonstration data loaded"}'::jsonb)""",
        (s.users["owner"]["user_id"],),
    )
    counts = conn.execute(
        """SELECT (SELECT COUNT(*) FROM products) AS products, (SELECT COUNT(*) FROM purchase_orders) AS purchase_orders,
                  (SELECT COUNT(*) FROM deliveries) AS deliveries, (SELECT COUNT(*) FROM sales) AS sales,
                  (SELECT COUNT(*) FROM defect_logs) AS incidents, (SELECT COUNT(*) FROM stock_movements) AS movements"""
    ).fetchone()
    return {"counts": counts, "events": executed, "target_mismatch": mismatched}

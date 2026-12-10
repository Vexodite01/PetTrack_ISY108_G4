-- =====================================================================
-- PetTrack V5 | Sam's Pet Corner Inventory & Supply Order System
-- Baseline schema (migration 0001). PostgreSQL 14+ (tested on 16).
--
-- SAFE BY DESIGN
--   * No DROP / TRUNCATE statements. This file is applied once by
--     scripts/init_db.py, which records it in schema_migrations and refuses
--     to apply it to a database that already contains PetTrack tables.
--   * Business history is append-only: stock_movements, po_status_history,
--     defect_followups and audit_log are never updated or deleted by the app
--     (the application role is only granted SELECT/INSERT on them).
--
-- INVENTORY RULE
--   products.quantity_in_stock must always equal the sum of that product's
--   stock_movements.quantity_change. All changes go through
--   services/inventory.py, which locks the product row, writes the movement
--   and updates the quantity in the same transaction. The view
--   v_stock_reconciliation reports any product where this does not hold.
--
-- Monetary values use NUMERIC(12,2). Timestamps use TIMESTAMPTZ (stored in
-- UTC, displayed in Asia/Manila). Business dates (order date, received date,
-- incident date) are DATE values in Philippine local time.
-- =====================================================================

-- ---------------------------------------------------------------------
-- 0. Migration bookkeeping
-- ---------------------------------------------------------------------
CREATE TABLE schema_migrations (
    version      VARCHAR(50)  PRIMARY KEY,
    description  VARCHAR(200) NOT NULL,
    applied_at   TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

-- ---------------------------------------------------------------------
-- 1. Sequences for human-readable reference numbers
-- ---------------------------------------------------------------------
CREATE SEQUENCE po_number_seq      START 1001;   -- PO-1001
CREATE SEQUENCE delivery_ref_seq   START 101;    -- DR-2026-101
CREATE SEQUENCE receipt_number_seq START 1001;   -- RCV-1001
CREATE SEQUENCE issue_code_seq     START 1;      -- ISS-001
CREATE SEQUENCE sale_number_seq    START 1;      -- SALE-0001

-- ---------------------------------------------------------------------
-- 2. users  (roles come from this table only, never from the browser)
-- ---------------------------------------------------------------------
CREATE TABLE users (
    user_id               INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    full_name             VARCHAR(100) NOT NULL,
    email                 VARCHAR(150) NOT NULL,
    password_hash         VARCHAR(255) NOT NULL,
    role                  VARCHAR(10)  NOT NULL,
    account_status        VARCHAR(10)  NOT NULL DEFAULT 'Active',
    must_change_password  BOOLEAN      NOT NULL DEFAULT FALSE,
    session_version       INTEGER      NOT NULL DEFAULT 1,
    last_login_at         TIMESTAMPTZ,
    created_by            INTEGER      REFERENCES users (user_id),
    created_at            TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at            TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_users_email        UNIQUE (email),
    CONSTRAINT chk_users_name        CHECK (btrim(full_name) <> ''),
    CONSTRAINT chk_users_email       CHECK (email = lower(email) AND email ~ '^[^@[:space:]]+@[^@[:space:]]+\.[^@[:space:]]+$'),
    CONSTRAINT chk_users_role        CHECK (role IN ('Owner', 'Staff')),
    CONSTRAINT chk_users_status      CHECK (account_status IN ('Pending', 'Active', 'Disabled')),
    CONSTRAINT chk_users_session_ver CHECK (session_version >= 1)
);

-- Failed / successful sign-in attempts, used for throttling.
CREATE TABLE login_attempts (
    attempt_id    BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    email         VARCHAR(150) NOT NULL,
    ip_address    VARCHAR(45)  NOT NULL,
    succeeded     BOOLEAN      NOT NULL,
    attempted_at  TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_login_attempts_email ON login_attempts (email, attempted_at DESC);
CREATE INDEX idx_login_attempts_ip    ON login_attempts (ip_address, attempted_at DESC);

-- ---------------------------------------------------------------------
-- 3. suppliers  (external participants; no supplier portal)
-- ---------------------------------------------------------------------
CREATE TABLE suppliers (
    supplier_id     INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    supplier_name   VARCHAR(120) NOT NULL,
    contact_person  VARCHAR(100),
    phone           VARCHAR(30),
    email           VARCHAR(150),
    address         VARCHAR(255),
    notes           VARCHAR(255),
    is_active       BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_suppliers_name  UNIQUE (supplier_name),
    CONSTRAINT chk_suppliers_name CHECK (btrim(supplier_name) <> '')
);

-- ---------------------------------------------------------------------
-- 4. product_categories  (reference data; drives filters and SKU prefixes)
-- ---------------------------------------------------------------------
CREATE TABLE product_categories (
    category_name  VARCHAR(40) PRIMARY KEY,
    display_group  VARCHAR(30) NOT NULL,
    sku_prefix     VARCHAR(5)  NOT NULL,
    sort_order     SMALLINT    NOT NULL DEFAULT 0,
    CONSTRAINT chk_categories_prefix CHECK (sku_prefix ~ '^[A-Z]{2,5}$')
);

INSERT INTO product_categories (category_name, display_group, sku_prefix, sort_order) VALUES
    ('Dog food',      'Dog',           'DOG', 1),
    ('Treats & toys', 'Dog',           'DOG', 2),
    ('Cat food',      'Cat',           'CAT', 3),
    ('Cat litter',    'Cat',           'CAT', 4),
    ('Bird supplies', 'Bird',          'BRD', 5),
    ('Aquarium',      'Aquatics',      'AQU', 6),
    ('Grooming',      'Health & care', 'HLT', 7),
    ('Pet vitamins',  'Health & care', 'HLT', 8),
    ('Accessories',   'Accessories',   'ACC', 9);

-- ---------------------------------------------------------------------
-- 5. products
--    stock_status is derived in ONE place (this generated column) so the
--    Products page, Dashboard, Reports and notifications always agree.
-- ---------------------------------------------------------------------
CREATE TABLE products (
    product_id          INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sku                 VARCHAR(20)   NOT NULL,
    product_name        VARCHAR(150)  NOT NULL,
    category            VARCHAR(40)   NOT NULL REFERENCES product_categories (category_name) ON UPDATE CASCADE,
    supplier_id         INTEGER       REFERENCES suppliers (supplier_id),
    unit_cost           NUMERIC(12,2) NOT NULL,
    unit_price          NUMERIC(12,2) NOT NULL,
    quantity_in_stock   INTEGER       NOT NULL DEFAULT 0,
    minimum_stock       INTEGER       NOT NULL DEFAULT 10,
    critical_threshold  INTEGER       NOT NULL DEFAULT 4,
    stock_status        VARCHAR(20) GENERATED ALWAYS AS (
        CASE
            WHEN quantity_in_stock = 0                   THEN 'Out of stock'
            WHEN quantity_in_stock <= critical_threshold THEN 'Critical'
            WHEN quantity_in_stock <  minimum_stock      THEN 'Low stock'
            ELSE 'Healthy'
        END
    ) STORED,
    is_active           BOOLEAN       NOT NULL DEFAULT TRUE,
    created_by          INTEGER       REFERENCES users (user_id),
    updated_by          INTEGER       REFERENCES users (user_id),
    created_at          TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_products_sku         UNIQUE (sku),
    CONSTRAINT chk_products_sku        CHECK (sku ~ '^[A-Z0-9][A-Z0-9-]{1,19}$'),
    CONSTRAINT chk_products_name       CHECK (btrim(product_name) <> ''),
    CONSTRAINT chk_products_cost       CHECK (unit_cost >= 0),
    CONSTRAINT chk_products_price      CHECK (unit_price >= 0),
    CONSTRAINT chk_products_stock_qty  CHECK (quantity_in_stock >= 0),
    CONSTRAINT chk_products_minimum    CHECK (minimum_stock >= 0),
    CONSTRAINT chk_products_critical   CHECK (critical_threshold >= 0 AND critical_threshold <= minimum_stock)
);
CREATE INDEX idx_products_category     ON products (category);
CREATE INDEX idx_products_stock_status ON products (stock_status);
CREATE INDEX idx_products_supplier     ON products (supplier_id);
CREATE INDEX idx_products_name_lower   ON products (lower(product_name));

-- ---------------------------------------------------------------------
-- 6. sales + sale_items  (stock out / sale; not a full POS)
-- ---------------------------------------------------------------------
CREATE TABLE sales (
    sale_id            INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sale_number        VARCHAR(20)   NOT NULL,
    sold_by            INTEGER       NOT NULL REFERENCES users (user_id),
    payment_method     VARCHAR(10)   NOT NULL DEFAULT 'Cash',
    total_units        INTEGER       NOT NULL,
    total_amount       NUMERIC(12,2) NOT NULL,
    total_cost         NUMERIC(12,2) NOT NULL,
    status             VARCHAR(10)   NOT NULL DEFAULT 'Confirmed',
    client_request_id  UUID,
    sold_at            TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_sales_number      UNIQUE (sale_number),
    CONSTRAINT uq_sales_request     UNIQUE (client_request_id),
    CONSTRAINT chk_sales_format     CHECK (sale_number ~ '^SALE-[0-9]{4,}$'),
    CONSTRAINT chk_sales_payment    CHECK (payment_method IN ('Cash', 'GCash', 'Maya', 'Card')),
    CONSTRAINT chk_sales_units      CHECK (total_units > 0),
    CONSTRAINT chk_sales_amounts    CHECK (total_amount >= 0 AND total_cost >= 0),
    CONSTRAINT chk_sales_status     CHECK (status IN ('Confirmed', 'Voided'))
);
CREATE INDEX idx_sales_sold_at ON sales (sold_at);

CREATE TABLE sale_items (
    sale_item_id  INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sale_id       INTEGER       NOT NULL REFERENCES sales (sale_id),
    product_id    INTEGER       NOT NULL REFERENCES products (product_id),
    quantity      INTEGER       NOT NULL,
    unit_price    NUMERIC(12,2) NOT NULL,
    unit_cost     NUMERIC(12,2) NOT NULL,
    line_total    NUMERIC(14,2) GENERATED ALWAYS AS (quantity * unit_price) STORED,
    CONSTRAINT uq_sale_items_sale_product UNIQUE (sale_id, product_id),
    CONSTRAINT chk_sale_items_qty         CHECK (quantity > 0),
    CONSTRAINT chk_sale_items_amounts     CHECK (unit_price >= 0 AND unit_cost >= 0)
);
CREATE INDEX idx_sale_items_product ON sale_items (product_id);

-- ---------------------------------------------------------------------
-- 7. purchase_orders
--    Lifecycle: Pending Approval -> Approved -> Awaiting Delivery -> Received
--               Pending Approval -> Rejected
--    ('Draft' and 'Cancelled' are reserved for future use.)
-- ---------------------------------------------------------------------
CREATE TABLE purchase_orders (
    po_id                   INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    po_number               VARCHAR(20)   NOT NULL DEFAULT ('PO-' || nextval('po_number_seq')),
    supplier_id             INTEGER       NOT NULL REFERENCES suppliers (supplier_id),
    status                  VARCHAR(20)   NOT NULL DEFAULT 'Pending Approval',
    order_date              DATE          NOT NULL DEFAULT ((NOW() AT TIME ZONE 'Asia/Manila')::date),
    expected_delivery_date  DATE          NOT NULL,
    total_amount            NUMERIC(14,2) NOT NULL DEFAULT 0,
    notes                   TEXT,
    created_by              INTEGER       NOT NULL REFERENCES users (user_id),
    created_at              TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
    approved_by             INTEGER       REFERENCES users (user_id),
    approved_at             TIMESTAMPTZ,
    rejected_by             INTEGER       REFERENCES users (user_id),
    rejected_at             TIMESTAMPTZ,
    rejection_reason        TEXT,
    sent_by                 INTEGER       REFERENCES users (user_id),
    sent_at                 TIMESTAMPTZ,
    received_at             TIMESTAMPTZ,
    client_request_id       UUID,
    updated_at              TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_purchase_orders_number  UNIQUE (po_number),
    CONSTRAINT uq_purchase_orders_request UNIQUE (client_request_id),
    CONSTRAINT chk_po_number_format       CHECK (po_number ~ '^PO-[0-9]{4,}$'),
    CONSTRAINT chk_po_status              CHECK (status IN ('Draft', 'Pending Approval', 'Approved', 'Awaiting Delivery', 'Received', 'Rejected', 'Cancelled')),
    CONSTRAINT chk_po_total               CHECK (total_amount >= 0),
    CONSTRAINT chk_po_dates               CHECK (expected_delivery_date >= order_date),
    CONSTRAINT chk_po_approval            CHECK (status NOT IN ('Approved', 'Awaiting Delivery', 'Received') OR (approved_by IS NOT NULL AND approved_at IS NOT NULL)),
    CONSTRAINT chk_po_rejection           CHECK (status <> 'Rejected' OR (rejected_by IS NOT NULL AND rejected_at IS NOT NULL)),
    CONSTRAINT chk_po_sent                CHECK (status <> 'Awaiting Delivery' OR (sent_by IS NOT NULL AND sent_at IS NOT NULL)),
    CONSTRAINT chk_po_received            CHECK (status <> 'Received' OR received_at IS NOT NULL)
);
CREATE INDEX idx_purchase_orders_status   ON purchase_orders (status);
CREATE INDEX idx_purchase_orders_supplier ON purchase_orders (supplier_id);
CREATE INDEX idx_purchase_orders_date     ON purchase_orders (order_date DESC);

CREATE TABLE purchase_order_items (
    po_item_id        INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    po_id             INTEGER       NOT NULL REFERENCES purchase_orders (po_id),
    product_id        INTEGER       NOT NULL REFERENCES products (product_id),
    quantity_ordered  INTEGER       NOT NULL,
    unit_cost         NUMERIC(12,2) NOT NULL,
    line_total        NUMERIC(14,2) GENERATED ALWAYS AS (quantity_ordered * unit_cost) STORED,
    CONSTRAINT uq_po_items_po_product UNIQUE (po_id, product_id),
    CONSTRAINT chk_po_items_qty       CHECK (quantity_ordered > 0),
    CONSTRAINT chk_po_items_cost      CHECK (unit_cost >= 0)
);
CREATE INDEX idx_po_items_product ON purchase_order_items (product_id);

-- Status history ("Activity" list in the review drawer)
CREATE TABLE po_status_history (
    history_id   BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    po_id        INTEGER      NOT NULL REFERENCES purchase_orders (po_id),
    from_status  VARCHAR(20),
    to_status    VARCHAR(20)  NOT NULL,
    note         VARCHAR(255),
    changed_by   INTEGER      NOT NULL REFERENCES users (user_id),
    changed_at   TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_po_history_po ON po_status_history (po_id, changed_at);

-- ---------------------------------------------------------------------
-- 8. deliveries  (one per purchase order, or a direct stock in without PO)
-- ---------------------------------------------------------------------
CREATE TABLE deliveries (
    delivery_id         INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    delivery_reference  VARCHAR(20)  NOT NULL,
    source              VARCHAR(20)  NOT NULL,
    po_id               INTEGER      REFERENCES purchase_orders (po_id),
    supplier_id         INTEGER      NOT NULL REFERENCES suppliers (supplier_id),
    status              VARCHAR(10)  NOT NULL DEFAULT 'Pending',
    expected_date       DATE,
    received_date       DATE,
    received_at         TIMESTAMPTZ,
    received_by         INTEGER      REFERENCES users (user_id),
    inspected_by        INTEGER      REFERENCES users (user_id),
    inspection_notes    TEXT,
    receipt_number      VARCHAR(20),
    direct_reason       TEXT,
    client_request_id   UUID,
    created_by          INTEGER      NOT NULL REFERENCES users (user_id),
    created_at          TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_deliveries_reference CHECK (delivery_reference ~ '^DR-[0-9]{4}-[0-9]{3,}$'),
    CONSTRAINT uq_deliveries_ref       UNIQUE (delivery_reference),
    CONSTRAINT uq_deliveries_receipt   UNIQUE (receipt_number),
    CONSTRAINT uq_deliveries_request   UNIQUE (client_request_id),
    CONSTRAINT chk_deliveries_source   CHECK (source IN ('Purchase order', 'Direct stock in')),
    CONSTRAINT chk_deliveries_po_link  CHECK ((source = 'Purchase order') = (po_id IS NOT NULL)),
    CONSTRAINT chk_deliveries_direct   CHECK (source <> 'Direct stock in' OR btrim(coalesce(direct_reason, '')) <> ''),
    CONSTRAINT chk_deliveries_status   CHECK (status IN ('Pending', 'Received')),
    CONSTRAINT chk_deliveries_receipt  CHECK (receipt_number IS NULL OR receipt_number ~ '^RCV-[0-9]{4,}$'),
    CONSTRAINT chk_deliveries_received CHECK (status <> 'Received' OR (received_at IS NOT NULL AND received_by IS NOT NULL
                                                                      AND received_date IS NOT NULL AND receipt_number IS NOT NULL))
);
-- No partial deliveries in this release: at most one delivery per purchase order.
-- Together with the Pending -> Received status check this prevents duplicate receiving.
CREATE UNIQUE INDEX uq_deliveries_one_per_po ON deliveries (po_id) WHERE po_id IS NOT NULL;
CREATE INDEX idx_deliveries_status   ON deliveries (status);
CREATE INDEX idx_deliveries_received ON deliveries (received_at DESC);

-- One row per inspected product line.
--   ordered_qty  = quantity expected on the purchase order (or counted on a direct stock in)
--   accepted_qty = good units added to available stock
--   damaged_qty  = physically received but rejected (never stocked)
--   missing_qty  = confirmed not delivered
CREATE TABLE delivery_inspections (
    inspection_id  INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    delivery_id    INTEGER  NOT NULL REFERENCES deliveries (delivery_id),
    po_item_id     INTEGER  REFERENCES purchase_order_items (po_item_id),
    product_id     INTEGER  NOT NULL REFERENCES products (product_id),
    ordered_qty    INTEGER  NOT NULL,
    accepted_qty   INTEGER  NOT NULL,
    damaged_qty    INTEGER  NOT NULL DEFAULT 0,
    missing_qty    INTEGER  NOT NULL DEFAULT 0,
    delivered_qty  INTEGER  GENERATED ALWAYS AS (accepted_qty + damaged_qty) STORED,
    line_notes     TEXT,
    CONSTRAINT uq_inspections_delivery_product UNIQUE (delivery_id, product_id),
    CONSTRAINT chk_inspections_ordered         CHECK (ordered_qty > 0),
    CONSTRAINT chk_inspections_nonnegative     CHECK (accepted_qty >= 0 AND damaged_qty >= 0 AND missing_qty >= 0),
    CONSTRAINT chk_inspections_reconcile       CHECK (accepted_qty + damaged_qty + missing_qty = ordered_qty)
);
CREATE INDEX idx_inspections_product ON delivery_inspections (product_id);

-- ---------------------------------------------------------------------
-- 9. defect_logs  (defective / missing incidents)
--    source = 'Delivery inspection': units were never stocked -> stock_deducted = FALSE
--    source = 'Existing inventory' : units were removed from stock exactly once
--                                    when the incident was logged -> stock_deducted = TRUE
-- ---------------------------------------------------------------------
CREATE TABLE defect_logs (
    defect_id          INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    issue_code         VARCHAR(20)   NOT NULL DEFAULT ('ISS-' || lpad(nextval('issue_code_seq')::text, 3, '0')),
    source             VARCHAR(20)   NOT NULL,
    delivery_id        INTEGER       REFERENCES deliveries (delivery_id),
    inspection_id      INTEGER       REFERENCES delivery_inspections (inspection_id),
    product_id         INTEGER       NOT NULL REFERENCES products (product_id),
    issue_type         VARCHAR(30)   NOT NULL,
    quantity           INTEGER       NOT NULL,
    unit_cost          NUMERIC(12,2) NOT NULL,
    issue_notes        TEXT,
    incident_date      DATE          NOT NULL,
    stock_deducted     BOOLEAN       NOT NULL,
    status             VARCHAR(15)   NOT NULL DEFAULT 'Open',
    resolution_type    VARCHAR(20),
    resolution_notes   TEXT,
    resolved_by        INTEGER       REFERENCES users (user_id),
    resolved_at        TIMESTAMPTZ,
    logged_by          INTEGER       NOT NULL REFERENCES users (user_id),
    logged_at          TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
    client_request_id  UUID,
    CONSTRAINT uq_defect_logs_code      UNIQUE (issue_code),
    CONSTRAINT uq_defect_logs_request   UNIQUE (client_request_id),
    CONSTRAINT chk_defect_code_format   CHECK (issue_code ~ '^ISS-[0-9]{3,}$'),
    CONSTRAINT chk_defect_source        CHECK (source IN ('Delivery inspection', 'Existing inventory')),
    CONSTRAINT chk_defect_delivery_link CHECK (source <> 'Delivery inspection' OR delivery_id IS NOT NULL),
    CONSTRAINT chk_defect_deduction     CHECK ((source = 'Existing inventory') = stock_deducted),
    CONSTRAINT chk_defect_type          CHECK (issue_type IN ('Damaged in Delivery', 'Missing', 'Expired', 'Pest Damage', 'Broken')),
    CONSTRAINT chk_defect_quantity      CHECK (quantity > 0),
    CONSTRAINT chk_defect_cost          CHECK (unit_cost >= 0),
    CONSTRAINT chk_defect_status        CHECK (status IN ('Open', 'Resolved', 'Written Off')),
    CONSTRAINT chk_defect_resolution    CHECK (resolution_type IS NULL OR resolution_type IN ('Replacement', 'Credit', 'Returned to stock')),
    CONSTRAINT chk_defect_return_source CHECK (resolution_type IS DISTINCT FROM 'Returned to stock' OR source = 'Existing inventory'),
    CONSTRAINT chk_defect_state         CHECK (
        (status = 'Open'        AND resolution_type IS NULL     AND resolved_by IS NULL     AND resolved_at IS NULL) OR
        (status = 'Resolved'    AND resolution_type IS NOT NULL AND resolved_by IS NOT NULL AND resolved_at IS NOT NULL) OR
        (status = 'Written Off' AND resolution_type IS NULL     AND resolved_by IS NOT NULL AND resolved_at IS NOT NULL)
    )
);
CREATE INDEX idx_defect_logs_status   ON defect_logs (status);
CREATE INDEX idx_defect_logs_delivery ON defect_logs (delivery_id);
CREATE INDEX idx_defect_logs_product  ON defect_logs (product_id);
CREATE INDEX idx_defect_logs_date     ON defect_logs (incident_date DESC);

CREATE TABLE defect_followups (
    followup_id     INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    defect_id       INTEGER      NOT NULL REFERENCES defect_logs (defect_id),
    followed_up_on  DATE         NOT NULL,
    action          VARCHAR(200) NOT NULL,
    created_by      INTEGER      NOT NULL REFERENCES users (user_id),
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_followups_action CHECK (btrim(action) <> '')
);
CREATE INDEX idx_defect_followups_defect ON defect_followups (defect_id);

-- ---------------------------------------------------------------------
-- 10. stock_movements  (append-only inventory ledger)
-- ---------------------------------------------------------------------
CREATE TABLE stock_movements (
    movement_id      BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    product_id       INTEGER      NOT NULL REFERENCES products (product_id),
    movement_type    VARCHAR(25)  NOT NULL,
    quantity_change  INTEGER      NOT NULL,
    balance_after    INTEGER      NOT NULL,
    reference_code   VARCHAR(30),
    reason           TEXT,
    sale_id          INTEGER      REFERENCES sales (sale_id),
    delivery_id      INTEGER      REFERENCES deliveries (delivery_id),
    defect_id        INTEGER      REFERENCES defect_logs (defect_id),
    created_by       INTEGER      NOT NULL REFERENCES users (user_id),
    moved_at         TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_movements_type CHECK (movement_type IN (
        'Opening balance', 'Delivery received', 'Direct stock in', 'Sale recorded',
        'Inventory defect', 'Replacement received', 'Returned to stock', 'Manual adjustment')),
    CONSTRAINT chk_movements_change   CHECK (quantity_change <> 0),
    CONSTRAINT chk_movements_balance  CHECK (balance_after >= 0),
    CONSTRAINT chk_movements_opening  CHECK (movement_type <> 'Opening balance' OR quantity_change > 0),
    CONSTRAINT chk_movements_sale     CHECK (movement_type <> 'Sale recorded' OR (sale_id IS NOT NULL AND quantity_change < 0)),
    CONSTRAINT chk_movements_receipt  CHECK (movement_type NOT IN ('Delivery received', 'Direct stock in') OR (delivery_id IS NOT NULL AND quantity_change > 0)),
    CONSTRAINT chk_movements_defect   CHECK (movement_type <> 'Inventory defect' OR (defect_id IS NOT NULL AND quantity_change < 0)),
    CONSTRAINT chk_movements_restore  CHECK (movement_type NOT IN ('Replacement received', 'Returned to stock') OR (defect_id IS NOT NULL AND quantity_change > 0)),
    CONSTRAINT chk_movements_adjust   CHECK (movement_type <> 'Manual adjustment' OR btrim(coalesce(reason, '')) <> '')
);
CREATE INDEX idx_stock_movements_product  ON stock_movements (product_id, moved_at DESC);
CREATE INDEX idx_stock_movements_moved_at ON stock_movements (moved_at DESC);
-- Duplicate-processing guards (one movement per business event):
CREATE UNIQUE INDEX uq_movements_delivery_product ON stock_movements (delivery_id, product_id) WHERE delivery_id IS NOT NULL;
CREATE UNIQUE INDEX uq_movements_sale_product     ON stock_movements (sale_id, product_id)     WHERE sale_id IS NOT NULL;
CREATE UNIQUE INDEX uq_movements_defect_type      ON stock_movements (defect_id, movement_type) WHERE defect_id IS NOT NULL;
CREATE UNIQUE INDEX uq_movements_opening          ON stock_movements (product_id) WHERE movement_type = 'Opening balance';

-- ---------------------------------------------------------------------
-- 11. audit_log  (important actions; never stores passwords or secrets)
-- ---------------------------------------------------------------------
CREATE TABLE audit_log (
    audit_id       BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    actor_user_id  INTEGER      REFERENCES users (user_id),
    action         VARCHAR(50)  NOT NULL,
    entity_type    VARCHAR(30)  NOT NULL,
    entity_id      VARCHAR(40),
    details        JSONB        NOT NULL DEFAULT '{}'::jsonb,
    ip_address     VARCHAR(45),
    created_at     TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_audit_log_entity  ON audit_log (entity_type, entity_id);
CREATE INDEX idx_audit_log_created ON audit_log (created_at DESC);

-- ---------------------------------------------------------------------
-- 12. Reconciliation view: quantity_in_stock vs. the movement ledger
-- ---------------------------------------------------------------------
CREATE VIEW v_stock_reconciliation AS
SELECT p.product_id,
       p.sku,
       p.product_name,
       p.quantity_in_stock,
       COALESCE(m.ledger_total, 0)                         AS ledger_total,
       p.quantity_in_stock - COALESCE(m.ledger_total, 0)   AS difference
FROM products p
LEFT JOIN (
    SELECT product_id, SUM(quantity_change)::int AS ledger_total
    FROM stock_movements
    GROUP BY product_id
) m ON m.product_id = p.product_id;

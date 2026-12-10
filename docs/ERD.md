# PetTrack V5.1.1 — Database ERD

The Mermaid schema below follows `database/schema.sql` and the numbered SQL migrations.
Migration `0004_profile_photos.sql` adds nullable `users.profile_photo` (`BYTEA`, 1–524,288 bytes when present).
It holds a re-encoded JPEG. Existing accounts initially have NULL and display initials. The column adds no new relationships.

The [PNG](ERD.png) and [SVG](ERD.svg) depict the V5.1 schema. Use the updated diagram below for V5.1.1.

PK = primary key · FK = foreign key · UK = unique · "generated" = computed by PostgreSQL.
To keep the picture readable, the many "who did it" links to `users` are drawn once per table with the column names on the line.

## Tables

| Table | Purpose | Key rules |
|---|---|---|
| `users` | Owner and Staff accounts | **unique lowercase `username` (sign-in, V5.1)**; unique lowercase email (records and recovery); role `Owner`/`Staff`; status `Pending`/`Active`/`Disabled`; `session_version` signs out old sessions; `profile_photo` stores an optional portrait |
| `login_attempts` | Sign-in throttling | 5 failures per **account** in 15 min → wait (the `email` column holds the account's email whether the username or the email was typed) |
| `suppliers` | External suppliers (fictional in demo data) | unique name; deactivate, never delete |
| `product_categories` | 9 reference categories → 6 display groups and SKU prefixes | reference data |
| `products` | Product master and **current** stock | unique SKU; `quantity_in_stock >= 0`; `critical_threshold <= minimum_stock`; `stock_status` generated from quantity and thresholds (single source for every screen) |
| `sales`, `sale_items` | Stock-out / sales records | NUMERIC money; cost and price frozen at time of sale; `client_request_id` prevents double submission |
| `purchase_orders`, `purchase_order_items` | Purchase orders | statuses Draft → Pending Approval → Approved → Awaiting Delivery → Received, or Rejected / Cancelled; approval, rejection reason and sent fields required by CHECKs; totals generated |
| `po_status_history` | Every PO status change, by whom and when | insert-only |
| `deliveries` | One receipt per PO, or a provisional direct stock-in | one delivery per PO (unique index); direct stock-in requires a reason; unique receipt number |
| `delivery_inspections` | Per-line inspection result | **accepted + damaged + missing = ordered**; one line per product per delivery |
| `defect_logs` | Delivery discrepancies and existing-inventory defects | `source` = Delivery inspection / Existing inventory; `stock_deducted` records whether stock was removed; issue types Damaged in Delivery / Missing / Expired / Pest Damage / Broken / **Other (V5.1, `issue_other` text required)**; statuses Open / Resolved / Written Off; resolution types Replacement / Credit / Returned to stock |
| `defect_followups` | Notes and actions on an incident | insert-only |
| `stock_movements` | **Ledger** of every stock change with `balance_after` | insert-only for the app; unique indexes stop the same sale, delivery or incident from moving stock twice |
| `audit_log` | Important actions (no passwords or secrets) | insert-only for the app |
| `schema_migrations` | Applied migrations | used by `scripts/init_db.py` |

View `v_stock_reconciliation` compares `products.quantity_in_stock` with the sum of `stock_movements` for every product
(`python scripts/manage.py check` reports any difference).

## Diagram (Mermaid source)

```mermaid
erDiagram
    users ||--o{ audit_log : "actor_user_id"
    users ||--o{ defect_followups : "created_by"
    users ||--o{ defect_logs : "logged_by / resolved_by"
    users ||--o{ deliveries : "created_by / inspected_by / received_by"
    users ||--o{ po_status_history : "changed_by"
    users ||--o{ products : "created_by / updated_by"
    users ||--o{ purchase_orders : "approved_by / created_by / rejected_by / sent_by"
    users ||--o{ sales : "sold_by"
    users ||--o{ stock_movements : "created_by"
    defect_logs ||--o{ defect_followups : "defect_id"
    deliveries ||--o{ defect_logs : "delivery_id"
    delivery_inspections ||--o{ defect_logs : "inspection_id"
    products ||--o{ defect_logs : "product_id"
    purchase_orders ||--o{ deliveries : "po_id"
    suppliers ||--o{ deliveries : "supplier_id"
    deliveries ||--o{ delivery_inspections : "delivery_id"
    purchase_order_items ||--o{ delivery_inspections : "po_item_id"
    products ||--o{ delivery_inspections : "product_id"
    purchase_orders ||--o{ po_status_history : "po_id"
    product_categories ||--o{ products : "category"
    suppliers ||--o{ products : "supplier_id"
    purchase_orders ||--o{ purchase_order_items : "po_id"
    products ||--o{ purchase_order_items : "product_id"
    suppliers ||--o{ purchase_orders : "supplier_id"
    products ||--o{ sale_items : "product_id"
    sales ||--o{ sale_items : "sale_id"
    defect_logs ||--o{ stock_movements : "defect_id"
    deliveries ||--o{ stock_movements : "delivery_id"
    products ||--o{ stock_movements : "product_id"
    sales ||--o{ stock_movements : "sale_id"
    users ||--o{ users : "created_by"
    audit_log {
        bigint audit_id PK
        int actor_user_id FK
        varchar action
        varchar entity_type
        varchar entity_id
        jsonb details
        varchar ip_address
        timestamptz created_at
    }
    defect_followups {
        int followup_id PK
        int defect_id FK
        date followed_up_on
        varchar action
        int created_by FK
        timestamptz created_at
    }
    defect_logs {
        int defect_id PK
        varchar issue_code UK
        varchar source
        int delivery_id FK
        int inspection_id FK
        int product_id FK
        varchar issue_type
        varchar issue_other "V5.1: required when issue_type = Other"
        int quantity
        numeric_12_2 unit_cost
        text issue_notes
        date incident_date
        bool stock_deducted
        varchar status
        varchar resolution_type
        text resolution_notes
        int resolved_by FK
        timestamptz resolved_at
        int logged_by FK
        timestamptz logged_at
        uuid client_request_id UK
    }
    deliveries {
        int delivery_id PK
        varchar delivery_reference UK
        varchar source
        int po_id FK
        int supplier_id FK
        varchar status
        date expected_date
        date received_date
        timestamptz received_at
        int received_by FK
        int inspected_by FK
        text inspection_notes
        varchar receipt_number UK
        text direct_reason
        uuid client_request_id UK
        int created_by FK
        timestamptz created_at
    }
    delivery_inspections {
        int inspection_id PK
        int delivery_id FK,UK
        int po_item_id FK
        int product_id FK,UK
        int ordered_qty
        int accepted_qty
        int damaged_qty
        int missing_qty
        int delivered_qty "generated"
        text line_notes
    }
    login_attempts {
        bigint attempt_id PK
        varchar email
        varchar ip_address
        bool succeeded
        timestamptz attempted_at
    }
    po_status_history {
        bigint history_id PK
        int po_id FK
        varchar from_status
        varchar to_status
        varchar note
        int changed_by FK
        timestamptz changed_at
    }
    product_categories {
        varchar category_name PK
        varchar display_group
        varchar sku_prefix
        smallint sort_order
    }
    products {
        int product_id PK
        varchar sku UK
        varchar product_name
        varchar category FK
        int supplier_id FK
        numeric_12_2 unit_cost
        numeric_12_2 unit_price
        int quantity_in_stock
        int minimum_stock
        int critical_threshold
        varchar stock_status "generated"
        bool is_active
        int created_by FK
        int updated_by FK
        timestamptz created_at
        timestamptz updated_at
    }
    purchase_order_items {
        int po_item_id PK
        int po_id FK,UK
        int product_id FK,UK
        int quantity_ordered
        numeric_12_2 unit_cost
        numeric_14_2 line_total "generated"
    }
    purchase_orders {
        int po_id PK
        varchar po_number UK
        int supplier_id FK
        varchar status
        date order_date
        date expected_delivery_date
        numeric_14_2 total_amount
        text notes
        int created_by FK
        timestamptz created_at
        int approved_by FK
        timestamptz approved_at
        int rejected_by FK
        timestamptz rejected_at
        text rejection_reason
        int sent_by FK
        timestamptz sent_at
        timestamptz received_at
        uuid client_request_id UK
        timestamptz updated_at
    }
    sale_items {
        int sale_item_id PK
        int sale_id FK,UK
        int product_id FK,UK
        int quantity
        numeric_12_2 unit_price
        numeric_12_2 unit_cost
        numeric_14_2 line_total "generated"
    }
    sales {
        int sale_id PK
        varchar sale_number UK
        int sold_by FK
        varchar payment_method
        int total_units
        numeric_12_2 total_amount
        numeric_12_2 total_cost
        varchar status
        uuid client_request_id UK
        timestamptz sold_at
    }
    schema_migrations {
        varchar version PK
        varchar description
        timestamptz applied_at
    }
    stock_movements {
        bigint movement_id PK
        int product_id FK
        varchar movement_type
        int quantity_change
        int balance_after
        varchar reference_code
        text reason
        int sale_id FK
        int delivery_id FK
        int defect_id FK
        int created_by FK
        timestamptz moved_at
    }
    suppliers {
        int supplier_id PK
        varchar supplier_name UK
        varchar contact_person
        varchar phone
        varchar email
        varchar address
        varchar notes
        bool is_active
        timestamptz created_at
        timestamptz updated_at
    }
    users {
        int user_id PK
        varchar full_name
        varchar username UK "V5.1: sign-in name"
        varchar email UK
        varchar password_hash
        varchar role
        varchar account_status
        bool must_change_password
        int session_version
        bytea profile_photo "V5.1.1: optional portrait, up to 512 KiB"
        timestamptz last_login_at
        int created_by FK
        timestamptz created_at
        timestamptz updated_at
    }
```

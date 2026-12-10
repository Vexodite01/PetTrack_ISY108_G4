"""
Role-based permissions (server-side).

This is the ONE place that decides who may do what. Routes call
`require(permission)` / `@permission_required(...)`; templates and JavaScript
only use `can()` to hide buttons, which is a convenience, not security.

The matrix follows the proposed baseline in the project brief and the selected
BPMD. Items marked PROVISIONAL still need client confirmation (see
docs/ASSUMPTIONS.md); change them here and every route follows.
"""
OWNER = "Owner"
STAFF = "Staff"
BOTH = frozenset({OWNER, STAFF})
OWNER_ONLY = frozenset({OWNER})

PERMISSIONS = {
    # Dashboard & monitoring
    "dashboard.view": BOTH,
    "products.view": BOTH,
    "inventory.monitor": BOTH,
    # Product master records
    "products.manage": OWNER_ONLY,          # add / edit / deactivate products, thresholds
    "stock.adjust": OWNER_ONLY,             # manual stock correction with a reason
    "suppliers.manage": OWNER_ONLY,
    # Purchase orders
    "po.create": BOTH,                      # prepare / submit for approval
    "po.approve": OWNER_ONLY,
    "po.reject": OWNER_ONLY,
    "po.send": OWNER_ONLY,                  # record that the approved order was sent to the supplier
    "po.document": OWNER_ONLY,              # PROVISIONAL: view / print / download the official PO document
    # Deliveries
    "deliveries.receive": BOTH,             # receive and inspect against an approved PO
    "stock.direct_in": OWNER_ONLY,          # PROVISIONAL: stock in without a purchase order
    # Stock out & incidents
    "stock.out": BOTH,
    "incidents.log": BOTH,
    "incidents.followup": BOTH,
    "incidents.resolve": OWNER_ONLY,
    "incidents.write_off": OWNER_ONLY,
    # Reports & accounts
    "reports.view": OWNER_ONLY,             # PROVISIONAL: SRS RTM-07 also mentions Staff
    "reports.export": OWNER_ONLY,
    "accounts.manage": OWNER_ONLY,
}


def can(user, permission):
    if not user:
        return False
    allowed = PERMISSIONS.get(permission)
    if allowed is None:
        raise KeyError(f"Unknown permission: {permission}")
    return user.get("role") in allowed


def permissions_for(user):
    """Dictionary of booleans sent to the browser so it can hide unavailable buttons."""
    return {name: can(user, name) for name in PERMISSIONS}

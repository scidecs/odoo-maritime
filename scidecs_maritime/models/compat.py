# -*- coding: utf-8 -*-
"""Small shims so one code base installs on Odoo 17, 18, 19 and 20."""
from odoo import models, release

ODOO_MAJOR = int(str(release.version_info[0]).split("~")[-1].split(".")[0])

# Odoo 19+ ignores ``_sql_constraints``; ``models.Constraint`` does not exist on
# Odoo 18. Both forms yield the same PostgreSQL constraint name.
HAS_CONSTRAINT = hasattr(models, "Constraint")

# ``type='json'`` is a deprecated alias of ``jsonrpc`` since Odoo 19.
JSON_ROUTE = "jsonrpc" if ODOO_MAJOR >= 19 else "json"


def sql_constraints(namespace, *specs):
    """Declare ``(key, definition, message)`` constraints in a model body."""
    if HAS_CONSTRAINT:
        for key, definition, message in specs:
            namespace["_%s" % key] = models.Constraint(definition, message)
    else:
        namespace["_sql_constraints"] = [tuple(spec) for spec in specs]


# Until 17 a stocked product had its own type.
STOCKED_DOMAIN = "[('is_storable', '=', True)]" if ODOO_MAJOR >= 18 else "[('type', '=', 'product')]"
STOCKED_VALS = {"type": "consu", "is_storable": True} if ODOO_MAJOR >= 18 else {"type": "product"}


def may_read(model):
    """``has_access`` came with Odoo 18."""
    if hasattr(model, "has_access"):
        return model.has_access("read")
    return model.check_access_rights("read", raise_exception=False)


def reversals(moves):
    """Credit notes of these entries. The field got its plural name in Odoo 18."""
    return moves["reversal_move_ids" if "reversal_move_ids" in moves._fields else "reversal_move_id"]


def has_field(env, model, field):
    return field in env[model]._fields


def move_uom_field(env):
    """``stock.move.product_uom`` became ``uom_id`` in Odoo 20."""
    return "uom_id" if "uom_id" in env["stock.move"]._fields else "product_uom"


def open_request_domain(env):
    """Maintenance requests that are still to do (Odoo 20 moved 'done' from the stage to a state)."""
    if "done" in env["maintenance.stage"]._fields:
        return [("stage_id.done", "=", False), ("archive", "=", False)]
    return [("state", "not in", ("done", "cancelled"))]


def request_is_done(request):
    if "done" in request.env["maintenance.stage"]._fields:
        return bool(request.stage_id.done)
    return request.state == "done"


def set_request_done(request):
    """Finish a maintenance request the way each version does it."""
    stages = request.env["maintenance.stage"]
    if "done" in stages._fields:
        scrap = request.env.ref("maintenance.stage_4", raise_if_not_found=False)
        request.stage_id = stages.search([("done", "=", True), ("id", "!=", scrap.id if scrap else 0)], limit=1)
    else:
        request.state = "done"

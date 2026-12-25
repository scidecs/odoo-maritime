# -*- coding: utf-8 -*-
from odoo import api, fields, models


class ResUsers(models.Model):
    _inherit = "res.users"

    ship_vessel_ids = fields.Many2many(
        "ship.vessel", "ship_vessel_user_rel", "user_id", "vessel_id", string="Assigned Vessels",
        help="Vessels an On Board or outside Ship Manager user may see. With none assigned, such a user sees no vessel.")
    ship_restricted = fields.Boolean(compute="_compute_ship_restricted", compute_sudo=True)

    @api.depends_context("uid")
    def _compute_ship_restricted(self):
        """On Board and outside Ship Manager users see their assigned vessels only, unless they are also office staff."""
        for user in self:
            user.ship_restricted = (
                user.has_group("scidecs_maritime.group_ship_onboard")
                and not user.has_group("scidecs_maritime.group_ship_office"))

    def write(self, vals):
        res = super().write(vals)
        if "ship_vessel_ids" in vals:
            self._ship_reset_rules()
        return res

    @api.model
    def _ship_reset_rules(self):
        """Record rules read the assigned vessels and are cached: apply a change at once."""
        transaction = self.env.transaction
        if hasattr(transaction, "invalidate_access_cache"):  # Odoo 20
            transaction.invalidate_access_cache()
            transaction.invalidate_ormcache()  # the evaluated rules
        else:
            self.env.registry.clear_cache()

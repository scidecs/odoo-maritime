# -*- coding: utf-8 -*-
from odoo import api, fields, models


class ShipPort(models.Model):
    _name = "ship.port"
    _description = "Port"
    _order = "name"
    _rec_names_search = ["name", "unlocode"]

    name = fields.Char(string="Port", required=True, translate=True)
    unlocode = fields.Char(string="UN/LOCODE", index=True, help="Five characters, for example SGSIN for Singapore.")
    country_id = fields.Many2one("res.country", string="Country")
    active = fields.Boolean(default=True)

    @api.depends("name", "unlocode")
    def _compute_display_name(self):
        for port in self:
            port.display_name = "%s (%s)" % (port.name, port.unlocode) if port.unlocode else port.name

# -*- coding: utf-8 -*-
"""Purchase orders for a vessel: charged to its analytic account and received into its store."""
from odoo import api, fields, models


class PurchaseOrder(models.Model):
    _inherit = "purchase.order"

    ship_vessel_id = fields.Many2one("ship.vessel", string="Vessel", check_company=True, index="btree_not_null",
                                     help="Lines are charged to this vessel and goods are received into its on-board store.")
    ship_voyage_id = fields.Many2one("ship.voyage", string="Voyage", check_company=True, domain="[('vessel_id', '=', ship_vessel_id)]")
    ship_requisition_id = fields.Many2one("ship.requisition", string="Vessel Request", readonly=True, copy=False, index="btree_not_null")

    @api.onchange("ship_vessel_id")
    def _onchange_ship_vessel_id(self):
        if self.ship_voyage_id.vessel_id != self.ship_vessel_id:
            self.ship_voyage_id = False

    def _get_destination_location(self):
        if self.ship_vessel_id and self.picking_type_id.code == "incoming":
            return self.ship_vessel_id._ship_store().id
        return super()._get_destination_location()

    def _get_final_location_record(self):
        if self.ship_vessel_id and self.picking_type_id.code == "incoming":
            return self.ship_vessel_id.sudo()._ship_store()
        return super()._get_final_location_record()

    def _prepare_invoice(self):
        vals = super()._prepare_invoice()
        if self.ship_vessel_id:
            vals.update(ship_kind="purchase", ship_vessel_id=self.ship_vessel_id.id, ship_voyage_id=self.ship_voyage_id.id)
        return vals


class PurchaseOrderLine(models.Model):
    _inherit = "purchase.order.line"

    @api.depends("order_id.ship_vessel_id", "order_id.ship_voyage_id")
    def _compute_analytic_distribution(self):
        super()._compute_analytic_distribution()
        for line in self:
            order = line.order_id
            if order.ship_vessel_id and not line.display_type:
                line.analytic_distribution = order.ship_vessel_id._ship_distribution(order.ship_voyage_id, line.analytic_distribution)

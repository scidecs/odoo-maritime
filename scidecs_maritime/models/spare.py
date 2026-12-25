# -*- coding: utf-8 -*-
"""Spares to keep on board, and requests from the vessel for more."""
from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from . import compat

UNIT = "Product Unit of Measure"


class ShipSpare(models.Model):
    _name = "ship.spare"
    _description = "Spare on Board"
    _order = "vessel_id, product_id"
    _check_company_auto = True

    vessel_id = fields.Many2one("ship.vessel", string="Vessel", required=True, ondelete="cascade", index=True, check_company=True)
    company_id = fields.Many2one(related="vessel_id.company_id", store=True, index=True)
    product_id = fields.Many2one("product.product", string="Spare", required=True, ondelete="restrict", check_company=True,
                                 domain=compat.STOCKED_DOMAIN)
    uom_id = fields.Many2one(related="product_id.uom_id", string="Unit")
    min_qty = fields.Float(string="Keep at Least", digits=UNIT)
    max_qty = fields.Float(string="Fill Up To", digits=UNIT)
    on_hand = fields.Float(string="On Board", digits=UNIT, compute="_compute_on_hand")
    shortage = fields.Float(string="To Request", digits=UNIT, compute="_compute_on_hand")

    @api.depends("vessel_id", "product_id")
    def _compute_display_name(self):
        for spare in self:
            spare.display_name = "%s, %s" % (spare.product_id.display_name or "", spare.vessel_id.name or "")

    @api.model
    def _on_board(self, vessel, product):
        """Quantity in the vessel's store. sudo: people on board have no Inventory rights."""
        store = vessel.sudo().stock_location_id
        if not store:
            return 0.0
        quants = self.env["stock.quant"].sudo().search([("location_id", "child_of", store.id), ("product_id", "=", product.id)])
        return sum(quants.mapped("quantity"))

    @api.depends("vessel_id", "product_id", "min_qty", "max_qty")
    def _compute_on_hand(self):
        for spare in self:
            spare.on_hand = self._on_board(spare.vessel_id, spare.product_id) if spare.product_id else 0.0
            spare.shortage = max(spare.max_qty, spare.min_qty) - spare.on_hand if spare.on_hand < spare.min_qty else 0.0

    @api.constrains("min_qty", "max_qty", "vessel_id", "product_id")
    def _check_spare(self):
        for spare in self:
            if min(spare.min_qty, spare.max_qty) < 0 or (spare.max_qty and spare.max_qty < spare.min_qty):
                raise ValidationError(self.env._("'Fill Up To' can't be below 'Keep at Least'."))
            if self.search_count([("id", "!=", spare.id), ("vessel_id", "=", spare.vessel_id.id), ("product_id", "=", spare.product_id.id)]):
                raise ValidationError(self.env._("%s is already on this vessel's list.", spare.product_id.display_name))

    def action_request(self):
        """One draft request per vessel for what is short."""
        requests = self.env["ship.requisition"]
        short = self.filtered(lambda s: s.shortage > 0)
        if not short:
            raise UserError(self.env._("Nothing is short here."))
        for vessel in short.vessel_id:
            requests |= requests.create({"vessel_id": vessel.id, "line_ids": [
                (0, 0, {"product_id": s.product_id.id, "quantity": s.shortage}) for s in short if s.vessel_id == vessel]})
        return self.env["ship.vessel"]._ship_open(requests)


class ShipRequisition(models.Model):
    _name = "ship.requisition"
    _description = "Vessel Purchase Request"
    _inherit = ["mail.thread", "mail.activity.mixin", "ship.mixin"]
    _order = "id desc"
    _check_company_auto = True
    _ship_sequence = "ship.requisition"
    _ship_approval = {"approved": ("scidecs_maritime.group_ship_technical",)}
    _ship_locked_states = ("approved", "ordered")
    _ship_locked_fields = ("vessel_id", "voyage_id", "line_ids")

    name = fields.Char(string="Reference", readonly=True, copy=False)
    vessel_id = fields.Many2one("ship.vessel", string="Vessel", required=True, ondelete="restrict", index=True, check_company=True)
    company_id = fields.Many2one(related="vessel_id.company_id", store=True, index=True, precompute=True)
    voyage_id = fields.Many2one("ship.voyage", string="Charge to Voyage", check_company=True, domain="[('vessel_id', '=', vessel_id)]")
    requested_by = fields.Many2one("res.users", string="Requested By", default=lambda self: self.env.user, readonly=True, copy=False)
    needed_by = fields.Date(string="Needed By")
    port_id = fields.Many2one("ship.port", string="Deliver At")
    line_ids = fields.One2many("ship.requisition.line", "requisition_id", string="Items", copy=True)
    note = fields.Text(string="Notes")
    purchase_ids = fields.One2many("purchase.order", "ship_requisition_id", string="Purchase Orders", groups="purchase.group_purchase_user")
    state = fields.Selection(
        [("draft", "Draft"), ("submitted", "To Approve"), ("approved", "Approved"), ("ordered", "Ordered"), ("cancel", "Cancelled")],
        string="Status", default="draft", required=True, readonly=True, copy=False, tracking=True)

    def action_submit(self):
        for rec in self:
            if rec.state != "draft" or not rec.line_ids:
                raise UserError(self.env._("Add at least one item to %s first.", rec.name))
        self.state = "submitted"

    def action_approve(self):
        for rec in self:
            if rec.state != "submitted":
                raise UserError(self.env._("%s is not waiting for approval.", rec.name))
            if rec.requested_by == self.env.user and not self.env.user.has_group("scidecs_maritime.group_ship_manager"):
                raise UserError(self.env._("Someone else has to approve your own request."))
        self.state = "approved"

    def action_draft(self):
        if any(rec.state == "ordered" for rec in self):
            raise UserError(self.env._("This request already has purchase orders."))
        self.state = "draft"

    def action_cancel(self):
        if any(rec.state == "ordered" for rec in self):
            raise UserError(self.env._("This request already has purchase orders. Cancel those instead."))
        self.state = "cancel"

    def action_create_rfq(self):
        """One request for quotation per supplier, delivered to the vessel's store and charged to the vessel."""
        self.ensure_one()
        if self.state != "approved":
            raise UserError(self.env._("%s must be approved first.", self.name))
        by_supplier = {}
        for line in self.line_ids:
            supplier = line.supplier_id or line.product_id.with_company(self.company_id).seller_ids[:1].partner_id
            if not supplier:
                raise UserError(self.env._("Choose a supplier for %s first.", line.product_id.display_name))
            by_supplier.setdefault(supplier, []).append(line)
        orders = self.env["purchase.order"]
        for supplier, lines in by_supplier.items():
            orders |= orders.with_company(self.company_id).create({
                "partner_id": supplier.id, "company_id": self.company_id.id, "origin": self.name,
                "ship_vessel_id": self.vessel_id.id, "ship_voyage_id": self.voyage_id.id, "ship_requisition_id": self.id,
                "order_line": [(0, 0, {"product_id": line.product_id.id, "product_qty": line.quantity}) for line in lines]})
        self.state = "ordered"
        return self._ship_open(orders)

    def action_view_orders(self):
        return self._ship_open(self.purchase_ids)


class ShipRequisitionLine(models.Model):
    _name = "ship.requisition.line"
    _description = "Vessel Purchase Request Item"

    requisition_id = fields.Many2one("ship.requisition", required=True, ondelete="cascade", index=True)
    vessel_id = fields.Many2one(related="requisition_id.vessel_id", store=True, index=True)
    company_id = fields.Many2one(related="requisition_id.company_id", store=True, index=True)
    product_id = fields.Many2one("product.product", string="Item", required=True, ondelete="restrict", domain="[('purchase_ok', '=', True)]")
    uom_id = fields.Many2one(related="product_id.uom_id", string="Unit")
    quantity = fields.Float(string="Quantity", required=True, default=1.0, digits=UNIT)
    supplier_id = fields.Many2one("res.partner", string="Supplier", help="Empty: the product's first supplier.")
    note = fields.Char(string="Remarks")

    @api.constrains("quantity")
    def _check_quantity(self):
        if any(line.quantity <= 0 for line in self):
            raise ValidationError(self.env._("Enter a quantity above zero."))

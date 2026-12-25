# -*- coding: utf-8 -*-
"""Port cost account of one call: the agent's proforma beside the final account, then the bill."""
from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError


class ShipPortCost(models.Model):
    _name = "ship.port.cost"
    _description = "Port Cost Account"
    _inherit = ["mail.thread", "mail.activity.mixin", "ship.mixin"]
    _order = "date desc, id desc"
    _ship_sequence = "ship.port.cost"
    _ship_locked_states = ("final",)
    _ship_locked_fields = ("voyage_id", "port_call_id", "agent_id", "currency_id", "line_ids")

    name = fields.Char(string="Reference", readonly=True, copy=False)
    voyage_id = fields.Many2one("ship.voyage", string="Voyage", required=True, ondelete="restrict", index=True)
    vessel_id = fields.Many2one(related="voyage_id.vessel_id", store=True, index=True)
    company_id = fields.Many2one(related="voyage_id.company_id", store=True, index=True, precompute=True)
    port_call_id = fields.Many2one("ship.port.call", string="Port Call", domain="[('voyage_id', '=', voyage_id)]")
    port_id = fields.Many2one("ship.port", string="Port", compute="_compute_port_id", store=True, readonly=False, required=True, precompute=True)
    agent_id = fields.Many2one("res.partner", string="Agent", required=True, tracking=True)
    date = fields.Date(string="Date", required=True, default=fields.Date.context_today)
    currency_id = fields.Many2one("res.currency", required=True, compute="_compute_currency_id", store=True, readonly=False, precompute=True)
    line_ids = fields.One2many("ship.port.cost.line", "account_id", string="Costs", copy=True)
    proforma_total = fields.Monetary(string="Proforma", compute="_compute_totals", store=True)
    final_total = fields.Monetary(string="Final", compute="_compute_totals", store=True, tracking=True)
    cost = fields.Monetary(string="Voyage Cost", compute="_compute_totals", store=True,
                           help="The final account once it is approved, the proforma until then.")
    state = fields.Selection([("draft", "Proforma"), ("final", "Final Approved"), ("cancel", "Cancelled")],
                             string="Status", default="draft", required=True, readonly=True, copy=False, tracking=True)
    move_ids = fields.One2many("account.move", "ship_port_cost_id", groups="account.group_account_readonly,account.group_account_invoice")
    billed = fields.Boolean(string="Billed", compute="_compute_billed", compute_sudo=True)

    @api.depends("port_call_id")
    def _compute_port_id(self):
        for rec in self:
            rec.port_id = rec.port_call_id.port_id or rec.port_id

    @api.depends("voyage_id")
    def _compute_currency_id(self):
        for rec in self:
            rec.currency_id = rec.voyage_id.currency_id or self.env.company.currency_id

    @api.depends("line_ids.proforma", "line_ids.final", "state")
    def _compute_totals(self):
        for rec in self:
            rec.proforma_total = sum(rec.line_ids.mapped("proforma"))
            rec.final_total = sum(rec.line_ids.mapped("final"))
            rec.cost = rec.final_total if rec.state == "final" else rec.proforma_total

    @api.depends("move_ids.state", "move_ids.payment_state")
    def _compute_billed(self):
        for rec in self:
            rec.billed = bool(rec._ship_active_moves(rec.move_ids))

    @api.constrains("port_call_id", "voyage_id")
    def _check_call(self):
        if any(rec.port_call_id and rec.port_call_id.voyage_id != rec.voyage_id for rec in self):
            raise ValidationError(self.env._("The port call belongs to another voyage."))

    def action_copy_proforma(self):
        for line in self.line_ids.filtered(lambda l: not l.final):
            line.final = line.proforma

    def action_final(self):
        for rec in self:
            if rec.state != "draft" or rec.currency_id.compare_amounts(rec.final_total, 0) <= 0:
                raise UserError(self.env._("Enter the final amounts of %s first.", rec.name))
        self.state = "final"

    def _check_not_billed(self):
        if any(self._ship_active_moves(rec.sudo().move_ids) for rec in self):
            raise UserError(self.env._("This port cost account is billed. Cancel or reverse the bill first."))

    def action_draft(self):
        self._check_not_billed()
        self.state = "draft"

    def action_cancel(self):
        self._check_not_billed()
        self.state = "cancel"

    def action_create_bill(self):
        moves = self.env["account.move"]
        for rec in self:
            if rec.state != "final":
                raise UserError(self.env._("Approve the final account of %s first.", rec.name))
            rec._check_not_billed()
            lines = [(line.product_id, line.name or line.product_id.name, 1.0, line.final) for line in rec.line_ids if line.final]
            moves |= rec._ship_create_move("port", "in_invoice", rec.agent_id, rec.currency_id, lines, rec.vessel_id,
                                           rec.voyage_id, {"ship_port_cost_id": rec.id})
        return self._ship_open(moves)

    def action_view_bills(self):
        return self._ship_open(self.move_ids)


class ShipPortCostLine(models.Model):
    _name = "ship.port.cost.line"
    _description = "Port Cost Line"
    _order = "id"

    account_id = fields.Many2one("ship.port.cost", required=True, ondelete="cascade", index=True)
    product_id = fields.Many2one("product.product", string="Cost", required=True, domain="[('purchase_ok', '=', True), ('type', '=', 'service')]")
    name = fields.Char(string="Description")
    proforma = fields.Monetary(string="Proforma")
    final = fields.Monetary(string="Final")
    currency_id = fields.Many2one(related="account_id.currency_id")

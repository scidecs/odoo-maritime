# -*- coding: utf-8 -*-
"""Hire statements: days x rate, less off-hire and address commission, plus other items; then invoice or bill."""
from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from .ship_mixin import copied_from


class ShipHire(models.Model):
    _name = "ship.hire"
    _description = "Hire Statement"
    _inherit = ["mail.thread", "mail.activity.mixin", "ship.mixin"]
    _order = "period_start desc, id desc"
    _ship_sequence = "ship.hire"
    _ship_locked_states = ("confirmed",)
    _ship_locked_fields = ("charter_id", "period_start", "period_end", "daily_rate", "address_commission_pct",
                           "brokerage_pct", "line_ids", "offhire_ids", "is_final")

    name = fields.Char(string="Reference", readonly=True, copy=False)
    charter_id = fields.Many2one("ship.charter", string="Charter", required=True, ondelete="restrict", index=True,
                                 domain="[('charter_type', '!=', 'voyage'), ('state', 'in', ('on_hire', 'redelivered'))]")
    direction = fields.Selection(related="charter_id.direction", store=True)
    vessel_id = fields.Many2one(related="charter_id.vessel_id", store=True, index=True)
    company_id = fields.Many2one(related="charter_id.company_id", store=True, index=True, precompute=True)
    currency_id = fields.Many2one(related="charter_id.currency_id", store=True)
    partner_id = fields.Many2one(related="charter_id.partner_id", store=True)
    period_start = fields.Datetime(string="From", required=True, tracking=True)
    period_end = fields.Datetime(string="To", required=True, tracking=True)
    is_final = fields.Boolean(string="Final Statement", readonly=True,
                              help="Settles hire up to redelivery. Hire already stated after redelivery comes back as a credit.")
    # Copied from the charter so that a later change of terms leaves old statements alone.
    daily_rate = fields.Monetary(string="Hire per Day", compute=copied_from("daily_rate", lambda r: r.charter_id.hire_rate, ["charter_id"]), store=True, readonly=False, precompute=True)
    address_commission_pct = fields.Float(string="Address Commission (%)", compute=copied_from("address_commission_pct", lambda r: r.charter_id.address_commission_pct, ["charter_id"]), store=True,
                                          readonly=False, precompute=True)
    brokerage_pct = fields.Float(string="Brokerage (%)", compute=copied_from("brokerage_pct", lambda r: r.charter_id.brokerage_pct, ["charter_id"]), store=True, readonly=False, precompute=True)
    offhire_ids = fields.One2many("ship.offhire", "statement_id", string="Off-Hire Deducted", readonly=True)
    line_ids = fields.One2many("ship.hire.line", "statement_id", string="Other Items", copy=True)

    days = fields.Float(string="Days", digits=(16, 5), compute="_compute_amounts", store=True)
    gross_hire = fields.Monetary(string="Gross Hire", compute="_compute_amounts", store=True)
    offhire_hours = fields.Float(string="Off-Hire Hours", compute="_compute_amounts", store=True)
    offhire_amount = fields.Monetary(string="Off-Hire", compute="_compute_amounts", store=True)
    commission_amount = fields.Monetary(string="Address Commission", compute="_compute_amounts", store=True)
    other_amount = fields.Monetary(string="Other Items Total", compute="_compute_amounts", store=True)
    net_hire = fields.Monetary(string="Net Hire", compute="_compute_amounts", store=True, tracking=True)
    brokerage_amount = fields.Monetary(string="Brokerage", compute="_compute_amounts", store=True)
    # For the form only: the same amounts with a minus sign, so that the column adds up to the net hire.
    offhire_shown = fields.Monetary(string="Off-Hire Deduction", compute="_compute_shown")
    commission_shown = fields.Monetary(string="Address Commission Deduction", compute="_compute_shown")

    state = fields.Selection([("draft", "Draft"), ("confirmed", "Confirmed"), ("cancel", "Cancelled")],
                             string="Status", default="draft", required=True, readonly=True, copy=False, tracking=True)
    move_ids = fields.One2many("account.move", "ship_hire_id", string="Invoices", groups="account.group_account_readonly,account.group_account_invoice")
    invoice_status = fields.Selection(
        [("no", "Not Invoiced"), ("draft", "Draft Invoice"), ("posted", "Invoiced"), ("paid", "Paid")],
        string="Invoice Status", compute="_compute_invoice_status", compute_sudo=True)
    open_offhire = fields.Boolean(compute="_compute_open_offhire")

    @api.depends("period_start", "period_end", "daily_rate", "address_commission_pct", "brokerage_pct",
                 "offhire_ids.hours", "line_ids.amount", "currency_id")
    def _compute_amounts(self):
        for rec in self:
            cur = rec.currency_id or self.env.company.currency_id
            seconds = (rec.period_end - rec.period_start).total_seconds() if rec.period_end and rec.period_start else 0
            rec.days = seconds / 86400.0
            rec.gross_hire = cur.round(seconds / 86400.0 * rec.daily_rate)
            rec.offhire_hours = sum(rec.offhire_ids.mapped("hours"))
            rec.offhire_amount = cur.round(rec.offhire_hours / 24.0 * rec.daily_rate)
            base = rec.gross_hire - rec.offhire_amount
            rec.commission_amount = cur.round(base * rec.address_commission_pct / 100.0)
            rec.brokerage_amount = cur.round(base * rec.brokerage_pct / 100.0)
            rec.other_amount = sum(rec.line_ids.mapped("amount"))
            rec.net_hire = base - rec.commission_amount + rec.other_amount

    @api.depends("offhire_amount", "commission_amount")
    def _compute_shown(self):
        for rec in self:
            rec.offhire_shown = 0.0 - rec.offhire_amount
            rec.commission_shown = 0.0 - rec.commission_amount

    @api.depends("move_ids.state", "move_ids.payment_state")
    def _compute_invoice_status(self):
        for rec in self:
            moves = rec._ship_active_moves(rec.move_ids.filtered(lambda m: m.ship_kind == "hire"))
            if not moves:
                rec.invoice_status = "no"
            elif any(m.state == "draft" for m in moves):
                rec.invoice_status = "draft"
            else:
                rec.invoice_status = "paid" if all(m.payment_state in ("paid", "in_payment") for m in moves) else "posted"

    @api.depends("charter_id.offhire_ids.end_date", "charter_id.offhire_ids.start_date", "period_end")
    def _compute_open_offhire(self):
        for rec in self:
            rec.open_offhire = any(not o.end_date and rec.period_end and o.start_date < rec.period_end
                                   for o in rec.charter_id.offhire_ids)

    @api.constrains("period_start", "period_end", "charter_id", "is_final", "state")
    def _check_period(self):
        for rec in self:
            if rec.state == "cancel":
                continue
            charter = rec.charter_id
            if charter.charter_type == "voyage":
                raise ValidationError(self.env._("A voyage charter is paid by freight, not hire."))
            if charter.delivery_date and rec.period_start < charter.delivery_date:
                raise ValidationError(self.env._("Hire starts at delivery (%s).", charter.delivery_date))
            if rec.is_final:
                continue
            if rec.period_end <= rec.period_start:
                raise ValidationError(self.env._("The hire period must end after it starts."))
            if self.search_count([("id", "!=", rec.id), ("charter_id", "=", charter.id), ("state", "!=", "cancel"),
                                  ("is_final", "=", False), ("period_start", "<", rec.period_end),
                                  ("period_end", ">", rec.period_start)]):
                raise ValidationError(self.env._("Another hire statement of %s covers part of this period.", charter.display_name))

    # ------------------------------------------------------------------ workflow
    def action_load_offhire(self):
        """Deduct finished off-hire that no statement has taken yet, late reports from earlier periods included."""
        for rec in self.filtered(lambda r: r.state == "draft"):
            rec.charter_id.offhire_ids.filtered(
                lambda o: not o.statement_id and o.end_date and (rec.is_final or o.start_date < rec.period_end)
            ).statement_id = rec
        return True

    def action_confirm(self):
        for rec in self:
            if rec.state != "draft":
                raise UserError(self.env._("%s is not a draft.", rec.name))
            if rec.currency_id.is_zero(rec.net_hire) and rec.currency_id.is_zero(rec.gross_hire):
                raise UserError(self.env._("%s has no amount. Check the hire per day and the period.", rec.name))
        self.state = "confirmed"

    def _check_no_invoice(self):
        for rec in self:
            if rec._ship_active_moves(rec.sudo().move_ids):
                raise UserError(self.env._("%s has an invoice or broker bill. Cancel or reverse it first.", rec.name))

    def action_draft(self):
        self._check_no_invoice()
        self.state = "draft"

    def action_cancel(self):
        self._check_no_invoice()
        self.state = "cancel"
        self.offhire_ids.statement_id = False

    @api.ondelete(at_uninstall=False)
    def _unlink_check_invoice(self):
        self._check_no_invoice()

    def action_create_invoice(self):
        moves = self.env["account.move"]
        for rec in self:
            if rec.state != "confirmed":
                raise UserError(self.env._("Confirm %s before you invoice it.", rec.name))
            if rec._ship_active_moves(rec.move_ids.filtered(lambda m: m.ship_kind == "hire")):
                raise UserError(self.env._("%s is already invoiced.", rec.name))
            if rec.currency_id.is_zero(rec.net_hire):
                raise UserError(self.env._("%s has nothing to invoice.", rec.name))
            out = rec.direction == "out"
            sign = 1 if rec.net_hire > 0 else -1
            product = rec._ship_product("product_hire_out" if out else "product_hire_in")
            lines = []
            if rec.gross_hire:
                label = self.env._("Hire %(vessel)s, %(start)s to %(end)s: %(days).5f days at %(rate).2f",
                                   vessel=rec.vessel_id.name, start=fields.Datetime.to_string(rec.period_start)[:16],
                                   end=fields.Datetime.to_string(rec.period_end)[:16], days=rec.days, rate=rec.daily_rate)
                lines.append((product, label, 1.0, sign * rec.gross_hire))
            if rec.offhire_amount:
                lines.append((product, self.env._("Off-hire, %.2f hours", rec.offhire_hours), 1.0, -sign * rec.offhire_amount))
            if rec.commission_amount:
                lines.append((rec._ship_product("product_address_commission"),
                              self.env._("Address commission %s%%", rec.address_commission_pct),
                              1.0, -sign * rec.commission_amount))
            for line in rec.line_ids:
                lines.append((line.product_id or product, line.name, 1.0, sign * line.amount))
            kind = {(True, 1): "out_invoice", (True, -1): "out_refund", (False, 1): "in_invoice", (False, -1): "in_refund"}
            moves |= rec._ship_create_move("hire", kind[out, sign], rec.partner_id, rec.currency_id, lines, rec.vessel_id,
                                           extra={"ship_hire_id": rec.id})
        return self._ship_open(moves)

    def action_create_broker_bill(self):
        """Brokerage on hire we receive is our cost, billed by the broker."""
        self.ensure_one()
        broker = self.charter_id.broker_id
        if self.direction != "out" or not broker or self.brokerage_amount <= 0 or self.state != "confirmed":
            raise UserError(self.env._("A broker bill needs a confirmed statement of a charter out with a broker and a brokerage %."))
        if self._ship_active_moves(self.move_ids.filtered(lambda m: m.ship_kind == "brokerage")):
            raise UserError(self.env._("The brokerage of %s is already billed.", self.name))
        label = self.env._("Brokerage %(pct)s%% on %(name)s", pct=self.brokerage_pct, name=self.name)
        return self._ship_open(self._ship_create_move(
            "brokerage", "in_invoice", broker, self.currency_id,
            [(self._ship_product("product_brokerage"), label, 1.0, self.brokerage_amount)],
            self.vessel_id, extra={"ship_hire_id": self.id}))

    def action_view_invoices(self):
        self.ensure_one()
        return self._ship_open(self.move_ids)

    # ------------------------------------------------------------------ month-end cut-off
    def _cutoff_values(self, cutoff):
        """(earned, billed) of the hire itself at ``cutoff`` (a datetime), in the statement currency."""
        self.ensure_one()
        base = self.net_hire - self.other_amount
        total = (self.period_end - self.period_start).total_seconds()
        done = min(max((cutoff - self.period_start).total_seconds(), 0), total)
        billed = base if self.move_ids.filtered(
            lambda m: m.ship_kind == "hire" and m.state == "posted" and m.payment_state != "reversed"
            and m.date < cutoff.date()) else 0.0
        return (self.currency_id.round(base * done / total) if total > 0 else base), billed


class ShipHireLine(models.Model):
    _name = "ship.hire.line"
    _description = "Hire Statement Item"
    _order = "sequence, id"

    statement_id = fields.Many2one("ship.hire", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    product_id = fields.Many2one("product.product", string="Product", help="Decides the account and tax. Empty: the hire product.")
    name = fields.Char(string="Description", required=True)
    amount = fields.Monetary(string="Amount", required=True,
                             help="Positive: added to what the charterer pays, for example bunkers on delivery. "
                                  "Negative: deducted, for example bunkers on redelivery.")
    currency_id = fields.Many2one(related="statement_id.currency_id")

    @api.onchange("product_id")
    def _onchange_product_id(self):
        if self.product_id and not self.name:
            self.name = self.product_id.name

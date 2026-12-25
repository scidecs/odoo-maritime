# -*- coding: utf-8 -*-
"""Laytime: time allowed against time counted in the statement of facts, giving demurrage or despatch."""
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from .ship_mixin import copied_from


class ShipLaytime(models.Model):
    _name = "ship.laytime"
    _description = "Laytime Calculation"
    _inherit = ["mail.thread", "mail.activity.mixin", "ship.mixin"]
    _order = "id desc"
    _ship_sequence = "ship.laytime"
    _ship_locked_states = ("submitted", "agreed")
    _ship_locked_fields = ("voyage_id", "side", "allowed_hours", "cargo_qty", "cargo_rate", "line_ids", "demurrage_rate",
                           "despatch_rate", "once_on_demurrage")

    name = fields.Char(string="Reference", readonly=True, copy=False)
    voyage_id = fields.Many2one("ship.voyage", string="Voyage", required=True, ondelete="restrict", index=True)
    vessel_id = fields.Many2one(related="voyage_id.vessel_id", store=True, index=True)
    company_id = fields.Many2one(related="voyage_id.company_id", store=True, index=True, precompute=True)
    currency_id = fields.Many2one(related="voyage_id.currency_id", store=True)
    port_call_id = fields.Many2one("ship.port.call", string="Port Call", domain="[('voyage_id', '=', voyage_id)]",
                                   help="Leave empty when one laytime allowance covers several ports.")
    side = fields.Selection([("charterer", "With the charterer"), ("owner", "With the owner we hire from")],
                            string="Claim", required=True, default="charterer", tracking=True,
                            help="With the charterer: demurrage is paid to us. With the owner: we pay it.")
    partner_id = fields.Many2one("res.partner", string="Counterparty", compute="_compute_partner_id", store=True, readonly=False, precompute=True, tracking=True)
    demurrage_rate = fields.Monetary(string="Demurrage per Day", compute=copied_from("demurrage_rate", lambda r: r._ship_charter().demurrage_rate, ["voyage_id.charter_id", "voyage_id.charter_in_id", "side"]), store=True, readonly=False, precompute=True)
    despatch_rate = fields.Monetary(string="Despatch per Day", compute=copied_from("despatch_rate", lambda r: r._ship_charter().despatch_rate, ["voyage_id.charter_id", "voyage_id.charter_in_id", "side"]), store=True, readonly=False, precompute=True)
    time_bar_days = fields.Integer(string="Time Bar (days)", compute=copied_from("time_bar_days", lambda r: r._ship_charter().time_bar_days, ["voyage_id.charter_id", "voyage_id.charter_in_id", "side"], 90), store=True, readonly=False, precompute=True)

    cargo_qty = fields.Float(string="Cargo (MT)", compute="_compute_cargo_qty", store=True, readonly=False)
    cargo_rate = fields.Float(string="Agreed Rate (MT/day)")
    allowed_hours = fields.Float(string="Time Allowed (h)", compute="_compute_allowed_hours", store=True, readonly=False)
    once_on_demurrage = fields.Boolean(string="Once on Demurrage, Always on Demurrage", default=True,
                                       help="After the allowance is used up, excluded periods count in full.")
    line_ids = fields.One2many("ship.laytime.line", "laytime_id", string="Statement of Facts", copy=True)
    counted_hours = fields.Float(string="Time Counted (h)", compute="_compute_result", store=True)
    balance_hours = fields.Float(string="Over or Saved (h)", compute="_compute_result", store=True,
                                 help="Positive: on demurrage. Negative: time saved.")
    result = fields.Selection([("demurrage", "Demurrage"), ("despatch", "Despatch"), ("none", "On Time")],
                              string="Result", compute="_compute_result", store=True)
    amount = fields.Monetary(string="Calculated Amount", compute="_compute_result", store=True)
    agreed_amount = fields.Monetary(string="Agreed Amount", compute="_compute_agreed_amount", store=True, readonly=False, tracking=True)
    time_bar_date = fields.Date(string="Claim Before", compute="_compute_time_bar_date", store=True)
    reminded = fields.Boolean(readonly=True, copy=False)
    state = fields.Selection([("draft", "Draft"), ("submitted", "Claim Sent"), ("agreed", "Agreed"), ("cancel", "Cancelled")],
                             string="Status", default="draft", required=True, readonly=True, copy=False, tracking=True)
    move_ids = fields.One2many("account.move", "ship_laytime_id", groups="account.group_account_readonly,account.group_account_invoice")
    billed = fields.Boolean(string="Invoiced", compute="_compute_billed", compute_sudo=True)

    def _ship_charter(self):
        return self.voyage_id.charter_in_id if self.side == "owner" else self.voyage_id.charter_id

    @api.depends("voyage_id.charterer_id", "voyage_id.charter_in_id", "side")
    def _compute_partner_id(self):
        """A spot voyage has no charter record: the charterer named on the voyage is the counterparty."""
        for rec in self:
            voyage = rec.voyage_id
            rec.partner_id = voyage.charter_in_id.partner_id if rec.side == "owner" else voyage.charterer_id

    @api.depends("voyage_id", "port_call_id")
    def _compute_cargo_qty(self):
        for rec in self:
            rec.cargo_qty = rec.port_call_id.cargo_qty or rec.voyage_id.bl_qty or rec.voyage_id.cargo_qty

    @api.depends("cargo_qty", "cargo_rate")
    def _compute_allowed_hours(self):
        for rec in self:
            rec.allowed_hours = rec.cargo_qty / rec.cargo_rate * 24.0 if rec.cargo_rate > 0 else rec.allowed_hours

    @api.depends("allowed_hours", "once_on_demurrage", "line_ids.start_date", "line_ids.end_date", "line_ids.count_pct",
                 "demurrage_rate", "despatch_rate")
    def _compute_result(self):
        for rec in self:
            left, over = rec.allowed_hours, 0.0
            for line in rec.line_ids.filtered(lambda l: l.start_date and l.end_date).sorted("start_date"):
                share = line.count_pct / 100.0
                if left <= 0 and rec.once_on_demurrage:
                    over += line.hours
                    continue
                counted = line.hours * share
                if counted <= left:
                    left -= counted
                elif rec.once_on_demurrage:
                    over += line.hours - left / share  # from the moment the allowance ran out, all time counts
                    left = 0.0
                else:
                    over += counted - left
                    left = 0.0
            has_facts = bool(rec.line_ids)
            rec.counted_hours = rec.allowed_hours - left + over if has_facts else 0.0
            rec.balance_hours = (over or -left) if has_facts else 0.0
            if has_facts and over > 0.0001:
                rec.result, rec.amount = "demurrage", over / 24.0 * rec.demurrage_rate
            elif has_facts and left > 0.0001:
                rec.result, rec.amount = "despatch", left / 24.0 * rec.despatch_rate
            else:
                rec.result, rec.amount = "none", 0.0

    @api.depends("amount")
    def _compute_agreed_amount(self):
        for rec in self:
            rec.agreed_amount = rec.amount

    @api.depends("time_bar_days", "port_call_id.ops_end", "voyage_id.completed", "line_ids.end_date")
    def _compute_time_bar_date(self):
        for rec in self:
            ends = [d for d in rec.line_ids.mapped("end_date") if d]
            base = rec.voyage_id.completed or rec.port_call_id.ops_end or (max(ends) if ends else False)
            rec.time_bar_date = base.date() + timedelta(days=rec.time_bar_days) if base else False

    @api.depends("move_ids.state", "move_ids.payment_state")
    def _compute_billed(self):
        for rec in self:
            rec.billed = bool(rec._ship_active_moves(rec.move_ids))

    @api.constrains("allowed_hours", "demurrage_rate", "despatch_rate", "agreed_amount", "cargo_rate", "port_call_id", "voyage_id")
    def _check_values(self):
        for rec in self:
            if min(rec.allowed_hours, rec.demurrage_rate, rec.despatch_rate, rec.agreed_amount, rec.cargo_rate) < 0:
                raise ValidationError(self.env._("Hours, rates and amounts can't be negative."))
            if rec.port_call_id and rec.port_call_id.voyage_id != rec.voyage_id:
                raise ValidationError(self.env._("The port call belongs to another voyage."))

    def _signed_amount(self):
        """Effect on our result: demurrage from the charterer is income, demurrage to an owner a cost."""
        self.ensure_one()
        sign = {"demurrage": 1, "despatch": -1}.get(self.result, 0)
        return sign * self.agreed_amount * (1 if self.side == "charterer" else -1)

    # ------------------------------------------------------------------ workflow
    def action_submit(self):
        for rec in self:
            if rec.state != "draft" or rec.result == "none" or not rec.amount:
                raise UserError(self.env._("%s has nothing to claim. Check the time allowed, the facts and the rates.", rec.name))
            if not rec.partner_id:
                raise UserError(self.env._("%s has no counterparty. Enter the charterer on the voyage, or the counterparty here.", rec.name))
        self.state = "submitted"

    def action_agree(self):
        if any(rec.state != "submitted" for rec in self):
            raise UserError(self.env._("Send the claim first."))
        self.state = "agreed"

    def action_draft(self):
        self._check_not_billed()
        self.state = "draft"

    def action_cancel(self):
        self._check_not_billed()
        self.state = "cancel"

    def _check_not_billed(self):
        if any(self._ship_active_moves(rec.sudo().move_ids) for rec in self):
            raise UserError(self.env._("This claim is invoiced. Cancel or reverse the invoice first."))

    def write(self, vals):
        if "agreed_amount" in vals and any(rec.state == "agreed" for rec in self):
            self._check_not_billed()
        return super().write(vals)

    def action_create_invoice(self):
        moves = self.env["account.move"]
        kinds = {("charterer", "demurrage"): "out_invoice", ("charterer", "despatch"): "out_refund",
                 ("owner", "demurrage"): "in_invoice", ("owner", "despatch"): "in_refund"}
        for rec in self:
            if rec.state != "agreed" or not rec.agreed_amount:
                raise UserError(self.env._("%s must be agreed, with an amount, before you invoice it.", rec.name))
            rec._check_not_billed()
            label = self.env._("%(result)s %(voyage)s, %(name)s", name=rec.name, voyage=rec.voyage_id.display_name,
                               result=dict(self._fields["result"]._description_selection(self.env))[rec.result])
            moves |= rec._ship_create_move(
                "laytime", kinds[rec.side, rec.result], rec.partner_id, rec.currency_id,
                [(rec._ship_product("product_%s" % rec.result), label, 1.0, rec.agreed_amount)],
                rec.vessel_id, rec.voyage_id, {"ship_laytime_id": rec.id})
        return self._ship_open(moves)

    def action_view_invoices(self):
        return self._ship_open(self.move_ids)

    @api.model
    def _cron_time_bar(self):
        """One to-do, two weeks before a claim that is still open would be time-barred."""
        limit = fields.Date.context_today(self) + timedelta(days=14)
        for rec in self.search([("state", "in", ("draft", "submitted")), ("reminded", "=", False), ("result", "!=", "none"),
                                ("time_bar_date", "!=", False), ("time_bar_date", "<=", limit)]):
            user = rec.create_uid if rec.create_uid.active else self.env.ref("base.user_admin")
            rec.activity_schedule("mail.mail_activity_data_todo", date_deadline=rec.time_bar_date, user_id=user.id,
                                  summary=self.env._("%s: the claim is about to be time-barred", rec.name))
            rec.reminded = True


class ShipLaytimeLine(models.Model):
    _name = "ship.laytime.line"
    _description = "Statement of Facts Line"
    _order = "start_date, id"

    laytime_id = fields.Many2one("ship.laytime", required=True, ondelete="cascade", index=True)
    start_date = fields.Datetime(string="From", required=True)
    end_date = fields.Datetime(string="To", required=True)
    name = fields.Char(string="Event", required=True)
    count_pct = fields.Float(string="Counts (%)", default=100.0, help="100: laytime runs. 0: excluded, for example rain.")
    hours = fields.Float(string="Hours", compute="_compute_hours", store=True)

    @api.depends("start_date", "end_date")
    def _compute_hours(self):
        for line in self:
            seconds = (line.end_date - line.start_date).total_seconds() if line.end_date and line.start_date else 0
            line.hours = max(seconds, 0) / 3600.0

    @api.constrains("start_date", "end_date", "count_pct", "laytime_id")
    def _check_line(self):
        for line in self:
            if line.end_date <= line.start_date:
                raise ValidationError(self.env._("Each event must end after it starts."))
            if not 0 <= line.count_pct <= 100:
                raise ValidationError(self.env._("Time counts between 0 and 100%."))
        for laytime in self.laytime_id:
            previous = None
            for line in laytime.line_ids.sorted("start_date"):
                if previous and line.start_date < previous.end_date:
                    raise ValidationError(self.env._("Two events overlap: %(one)s and %(two)s.", one=previous.name, two=line.name))
                previous = line

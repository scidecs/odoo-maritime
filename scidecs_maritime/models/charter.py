# -*- coding: utf-8 -*-
"""Charter parties, out (we let the ship) and in (we hire it), and their off-hire periods."""
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from . import compat
from .ship_mixin import default_currency


class ShipCharter(models.Model):
    _name = "ship.charter"
    _description = "Charter"
    _inherit = ["mail.thread", "mail.activity.mixin", "ship.mixin"]
    _order = "id desc"
    _check_company_auto = True
    _ship_sequence = "ship.charter"
    _ship_approval = {"fixed": ("scidecs_maritime.group_ship_manager",)}
    _ship_locked_states = ("fixed", "on_hire", "redelivered", "closed")
    _ship_locked_fields = ("direction", "charter_type", "vessel_id", "partner_id", "currency_id", "hire_rate",
                           "address_commission_pct", "brokerage_pct", "freight_basis", "freight_rate", "company_id")

    name = fields.Char(string="Reference", readonly=True, copy=False)
    direction = fields.Selection([("out", "Out: we let the vessel"), ("in", "In: we hire the vessel")],
                                 string="Direction", required=True, default="out", tracking=True)
    charter_type = fields.Selection(
        [("time", "Time Charter"), ("trip", "Trip Time Charter"), ("bareboat", "Bareboat Charter"), ("voyage", "Voyage Charter")],
        string="Type", required=True, default="time", tracking=True)
    vessel_id = fields.Many2one("ship.vessel", string="Vessel", required=True, ondelete="restrict", check_company=True, tracking=True)
    company_id = fields.Many2one(related="vessel_id.company_id", store=True, index=True, precompute=True)
    partner_id = fields.Many2one("res.partner", string="Counterparty", required=True, tracking=True,
                                 help="The charterer when we let the vessel, the owner when we hire it.")
    broker_id = fields.Many2one("res.partner", string="Broker")
    currency_id = fields.Many2one("res.currency", required=True, default=default_currency)
    charter_date = fields.Date(string="Charter Party Date", default=fields.Date.context_today)

    hire_rate = fields.Monetary(string="Hire per Day", tracking=True)
    billing_days = fields.Integer(string="Hire Paid Every (days)", default=15)
    address_commission_pct = fields.Float(string="Address Commission (%)")
    brokerage_pct = fields.Float(string="Brokerage (%)", help="Owed to the broker by the party that receives the hire or freight.")

    freight_basis = fields.Selection([("per_ton", "Per MT"), ("lumpsum", "Lump Sum")], string="Freight Basis", default="per_ton")
    freight_rate = fields.Monetary(string="Freight Rate")
    demurrage_rate = fields.Monetary(string="Demurrage per Day")
    despatch_rate = fields.Monetary(string="Despatch per Day")
    time_bar_days = fields.Integer(string="Claim Time Bar (days)", default=90)

    laycan_from = fields.Date(string="Laycan From")
    laycan_to = fields.Date(string="Laycan To")
    delivery_date = fields.Datetime(string="Delivered", tracking=True)
    redelivery_date = fields.Datetime(string="Redelivered", tracking=True)
    delivery_port_id = fields.Many2one("ship.port", string="Delivery Port")
    redelivery_port_id = fields.Many2one("ship.port", string="Redelivery Port")
    note = fields.Text(string="Terms and Notes")
    state = fields.Selection(
        [("draft", "Draft"), ("review", "To Approve"), ("fixed", "Fixed"), ("on_hire", "On Hire"),
         ("redelivered", "Redelivered"), ("closed", "Closed"), ("cancel", "Cancelled")],
        string="Status", default="draft", required=True, readonly=True, copy=False, tracking=True)

    statement_ids = fields.One2many("ship.hire", "charter_id", string="Hire Statements")
    offhire_ids = fields.One2many("ship.offhire", "charter_id", string="Off-Hire")
    voyage_ids = fields.One2many("ship.voyage", "charter_id", string="Voyages")
    hired_until = fields.Datetime(string="Hire Stated Until", compute="_compute_hired_until")
    unsettled_offhire = fields.Float(string="Off-Hire Not Yet Deducted (h)", compute="_compute_hired_until")

    @api.depends("name", "partner_id", "vessel_id")
    def _compute_display_name(self):
        for charter in self:
            charter.display_name = " - ".join(
                p for p in (charter.name, charter.vessel_id.name, charter.partner_id.name) if p)

    @api.depends("statement_ids.period_end", "statement_ids.state", "offhire_ids.hours", "offhire_ids.statement_id")
    def _compute_hired_until(self):
        for charter in self:
            ends = charter.statement_ids.filtered(lambda s: s.state != "cancel" and s.period_end).mapped("period_end")
            final = charter.statement_ids.filtered(lambda s: s.state != "cancel" and s.is_final)[:1]
            charter.hired_until = final.period_end or (max(ends) if ends else False)
            charter.unsettled_offhire = sum(charter.offhire_ids.filtered(lambda o: not o.statement_id).mapped("hours"))

    @api.constrains("address_commission_pct", "brokerage_pct", "hire_rate", "freight_rate", "billing_days",
                    "demurrage_rate", "despatch_rate")
    def _check_terms(self):
        for charter in self:
            if min(charter.address_commission_pct, charter.brokerage_pct) < 0 or \
                    charter.address_commission_pct + charter.brokerage_pct >= 100:
                raise ValidationError(self.env._("Commissions must be between 0 and 100% together."))
            if min(charter.hire_rate, charter.freight_rate, charter.demurrage_rate, charter.despatch_rate) < 0:
                raise ValidationError(self.env._("Rates can't be negative."))
            if charter.charter_type != "voyage" and charter.billing_days < 1:
                raise ValidationError(self.env._("Hire must be paid every 1 day or more."))

    @api.constrains("laycan_from", "laycan_to", "delivery_date", "redelivery_date")
    def _check_dates(self):
        for charter in self:
            if charter.laycan_from and charter.laycan_to and charter.laycan_to < charter.laycan_from:
                raise ValidationError(self.env._("The laycan can't end before it starts."))
            if charter.delivery_date and charter.redelivery_date and charter.redelivery_date <= charter.delivery_date:
                raise ValidationError(self.env._("Redelivery must be after delivery."))

    # ------------------------------------------------------------------ workflow
    def _expect(self, *states):
        for charter in self:
            if charter.state not in states:
                raise UserError(self.env._("%s is not in the right status for this step.", charter.display_name))

    def action_submit(self):
        self._expect("draft")
        for charter in self:
            if charter.charter_type != "voyage" and not charter.hire_rate:
                raise UserError(self.env._("Enter the hire per day of %s first.", charter.display_name))
        self.state = "review"

    def action_fix(self):
        self._expect("draft", "review")
        self.state = "fixed"

    def action_draft(self):
        self._expect("review", "fixed", "cancel")
        for charter in self:
            if charter.statement_ids.filtered(lambda s: s.state != "cancel"):
                raise UserError(self.env._("%s has hire statements. Cancel them first.", charter.display_name))
        self.state = "draft"

    def action_deliver(self):
        self._expect("fixed")
        for charter in self:
            if charter.charter_type == "voyage":
                raise UserError(self.env._("A voyage charter has no delivery. Follow it on its voyage."))
            charter.delivery_date = charter.delivery_date or fields.Datetime.now().replace(second=0)
        self.state = "on_hire"

    def action_redeliver(self):
        self._expect("on_hire")
        for charter in self:
            charter.redelivery_date = charter.redelivery_date or fields.Datetime.now().replace(second=0)
        self.state = "redelivered"

    def action_close(self):
        self._expect("fixed", "redelivered")
        for charter in self:
            if charter.statement_ids.filtered(lambda s: s.state == "draft") or charter.unsettled_offhire:
                raise UserError(self.env._("%s still has a draft hire statement or off-hire that was not deducted.",
                                           charter.display_name))
        self.state = "closed"

    def action_cancel(self):
        self._expect("draft", "review", "fixed")
        for charter in self:
            if charter.voyage_ids.filtered(lambda v: v.state != "cancel"):
                raise UserError(self.env._("%s has voyages. Cancel them first.", charter.display_name))
        self.state = "cancel"

    def action_next_statement(self):
        """Prepare the next hire statement, or the final one once the vessel is redelivered."""
        self.ensure_one()
        self._expect("on_hire", "redelivered")
        if self.charter_type == "voyage":
            raise UserError(self.env._("A voyage charter is paid by freight, not hire."))
        if self.statement_ids.filtered(lambda s: s.is_final and s.state != "cancel"):
            raise UserError(self.env._("The final hire statement of %s already exists.", self.display_name))
        start = self.hired_until or self.delivery_date
        end = start + timedelta(days=self.billing_days)
        final = bool(self.redelivery_date and self.state == "redelivered" and end >= self.redelivery_date)
        if final:
            # Hire already stated past redelivery gives a negative period, so a credit.
            end = self.redelivery_date
        statement = self.env["ship.hire"].create({
            "charter_id": self.id, "period_start": start, "period_end": end, "is_final": final})
        statement.action_load_offhire()
        if final and start == end and not statement.offhire_ids:
            statement.unlink()
            raise UserError(self.env._("All hire of %s is already stated.", self.display_name))
        return self._ship_open(statement)


class ShipOffhire(models.Model):
    _name = "ship.offhire"
    _description = "Off-Hire Period"
    _order = "start_date desc, id desc"

    charter_id = fields.Many2one("ship.charter", string="Charter", required=True, ondelete="cascade", index=True)
    vessel_id = fields.Many2one(related="charter_id.vessel_id", store=True, index=True)
    company_id = fields.Many2one(related="charter_id.company_id", store=True, index=True)
    reason = fields.Selection(
        [("breakdown", "Breakdown"), ("drydock", "Drydock or Repairs"), ("crew", "Crew"), ("deviation", "Deviation"),
         ("detention", "Detention"), ("other", "Other")], string="Reason", required=True, default="breakdown")
    start_date = fields.Datetime(string="From", required=True)
    end_date = fields.Datetime(string="To", help="Leave empty while the vessel is still off hire.")
    hours = fields.Float(string="Hours", compute="_compute_hours", store=True)
    note = fields.Char(string="Remarks")
    statement_id = fields.Many2one("ship.hire", string="Deducted On", readonly=True, copy=False, ondelete="set null", index=True)

    compat.sql_constraints(locals(), (
        "period", "CHECK(end_date IS NULL OR end_date > start_date)", "Off-hire must end after it starts."))

    @api.depends("start_date", "end_date")
    def _compute_hours(self):
        for event in self:
            seconds = (event.end_date - event.start_date).total_seconds() if event.end_date and event.start_date else 0
            event.hours = max(seconds, 0) / 3600.0

    @api.constrains("start_date", "end_date", "charter_id")
    def _check_overlap(self):
        for event in self:
            charter = event.charter_id
            if charter.delivery_date and event.start_date < charter.delivery_date or \
                    charter.redelivery_date and (event.end_date or event.start_date) > charter.redelivery_date:
                raise ValidationError(self.env._("Off-hire must fall between delivery and redelivery."))
            domain = [("id", "!=", event.id), ("charter_id", "=", charter.id),
                      "|", ("end_date", "=", False), ("end_date", ">", event.start_date)]
            if event.end_date:
                domain.append(("start_date", "<", event.end_date))
            if self.search_count(domain):
                raise ValidationError(self.env._("Two off-hire periods of %s overlap.", charter.display_name))

    def write(self, vals):
        if {"start_date", "end_date", "charter_id"} & set(vals):
            self._check_not_settled()
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _check_not_settled(self):
        if any(event.statement_id.state == "confirmed" for event in self):
            raise UserError(self.env._("This off-hire is already deducted on a confirmed hire statement."))

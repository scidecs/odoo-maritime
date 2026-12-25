# -*- coding: utf-8 -*-
"""Voyages and port calls. Operational figures come from the voyage's own records, posted ones from the ledger."""
from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from . import compat
from .ship_mixin import ACCOUNTING, COMMERCIAL, copied_from, default_currency


class ShipVoyage(models.Model):
    _name = "ship.voyage"
    _description = "Voyage"
    _inherit = ["mail.thread", "mail.activity.mixin", "ship.mixin"]
    _order = "commenced desc, id desc"
    _check_company_auto = True
    _ship_sequence = "ship.voyage"
    _ship_deletable = ("planned", "cancel")
    _ship_locked_states = ("closed",)
    _ship_locked_fields = ("vessel_id", "charter_id", "charterer_id", "freight_basis", "freight_rate", "cargo_qty", "bl_qty",
                           "address_commission_pct", "brokerage_pct", "currency_id", "commenced", "completed", "other_cost")

    name = fields.Char(string="Voyage", readonly=True, copy=False)
    vessel_id = fields.Many2one("ship.vessel", string="Vessel", required=True, ondelete="restrict", index=True,
                                check_company=True, tracking=True)
    company_id = fields.Many2one(related="vessel_id.company_id", store=True, index=True, precompute=True)
    company_currency_id = fields.Many2one(related="company_id.currency_id", string="Company Currency")
    currency_id = fields.Many2one("res.currency", required=True, default=default_currency)
    state = fields.Selection(
        [("planned", "Planned"), ("underway", "Underway"), ("completed", "Completed"), ("closed", "Closed"), ("cancel", "Cancelled")],
        string="Status", default="planned", required=True, readonly=True, copy=False, tracking=True)
    analytic_account_id = fields.Many2one("account.analytic.account", string="Analytic Account", readonly=True, copy=False)
    estimate_id = fields.Many2one("ship.estimate", string="Estimate", readonly=True, copy=False, groups=COMMERCIAL)
    charter_id = fields.Many2one("ship.charter", string="Charter", check_company=True, tracking=True, groups=COMMERCIAL,
                                 domain="[('vessel_id', '=', vessel_id), ('direction', '=', 'out'), ('state', '!=', 'cancel')]")
    charter_in_id = fields.Many2one("ship.charter", string="Chartered In Under", check_company=True, groups=COMMERCIAL,
                                    domain="[('vessel_id', '=', vessel_id), ('direction', '=', 'in'), ('state', '!=', 'cancel')]",
                                    help="Set it when the vessel itself is hired in, so laytime claims with the owner go to the right party.")
    charterer_id = fields.Many2one("res.partner", string="Charterer", compute=copied_from("charterer_id", lambda r: r.charter_id.partner_id, ["charter_id"]), store=True, precompute=True,
                                   readonly=False, tracking=True,
                                   help="Pays the freight. Enter it here for a spot voyage without a charter record.")
    broker_id = fields.Many2one("res.partner", string="Broker", compute=copied_from("broker_id", lambda r: r.charter_id.broker_id, ["charter_id"]), store=True, readonly=False, precompute=True,
                                groups=COMMERCIAL)

    cargo = fields.Char(string="Cargo")
    cargo_qty = fields.Float(string="Planned Quantity (MT)")
    bl_qty = fields.Float(string="Bill of Lading Quantity (MT)", help="Freight per MT uses it once entered.")
    load_port_id = fields.Many2one("ship.port", string="Load Port")
    discharge_port_id = fields.Many2one("ship.port", string="Discharge Port")
    commenced = fields.Datetime(string="Commenced", tracking=True, copy=False)
    completed = fields.Datetime(string="Completed", tracking=True, copy=False)
    expected_end = fields.Datetime(string="Expected End", tracking=True, copy=False,
                                   help="Used to split the freight by month while the voyage is open.")
    days = fields.Float(string="Days", compute="_compute_days", help="To date while the voyage is underway.")
    port_call_ids = fields.One2many("ship.port.call", "voyage_id", string="Port Calls")
    note = fields.Text(string="Notes")

    # Freight
    freight_basis = fields.Selection([("per_ton", "Per MT"), ("lumpsum", "Lump Sum")], string="Freight Basis", required=True,
                                     compute=copied_from("freight_basis", lambda r: r.charter_id.charter_type == 'voyage' and r.charter_id.freight_basis, ["charter_id"], "per_ton"), store=True, readonly=False,
                                     precompute=True, groups=COMMERCIAL)
    freight_rate = fields.Monetary(string="Freight Rate", compute=copied_from("freight_rate", lambda r: r.charter_id.charter_type == 'voyage' and r.charter_id.freight_rate, ["charter_id"]), store=True, readonly=False,
                                   precompute=True, groups=COMMERCIAL)
    address_commission_pct = fields.Float(string="Address Commission (%)", compute=copied_from("address_commission_pct", lambda r: r.charter_id.charter_type == 'voyage' and r.charter_id.address_commission_pct, ["charter_id"]), store=True,
                                          readonly=False, precompute=True, groups=COMMERCIAL)
    brokerage_pct = fields.Float(string="Brokerage (%)", compute=copied_from("brokerage_pct", lambda r: r.charter_id.charter_type == 'voyage' and r.charter_id.brokerage_pct, ["charter_id"]), store=True, readonly=False,
                                 precompute=True, groups=COMMERCIAL)
    advance_pct = fields.Float(string="First Freight Invoice (%)", default=100.0, groups=COMMERCIAL,
                               help="For example 95 to invoice 95% now and the balance with a second invoice.")
    gross_freight = fields.Monetary(string="Gross Freight", compute="_compute_freight", store=True, groups=COMMERCIAL)
    commission_amount = fields.Monetary(string="Address Commission", compute="_compute_freight", store=True, groups=COMMERCIAL)
    brokerage_amount = fields.Monetary(string="Brokerage", compute="_compute_freight", store=True, groups=COMMERCIAL)

    # Estimate carried over
    budget_result = fields.Monetary(string="Estimated Result", readonly=True, copy=False, groups=COMMERCIAL)
    budget_tce = fields.Monetary(string="Estimated TCE per Day", readonly=True, copy=False, groups=COMMERCIAL)

    # Operational result
    bunker_ids = fields.One2many("ship.bunker", "voyage_id", string="Bunkers")
    port_cost_ids = fields.One2many("ship.port.cost", "voyage_id", string="Port Costs", groups=COMMERCIAL)
    laytime_ids = fields.One2many("ship.laytime", "voyage_id", string="Laytime", groups=COMMERCIAL)
    other_cost = fields.Monetary(string="Other Voyage Costs", groups=COMMERCIAL, help="Canal dues, insurance and so on.")
    bunker_cost = fields.Monetary(string="Bunkers Used", compute="_compute_result", groups=COMMERCIAL)
    port_cost = fields.Monetary(string="Port Cost", compute="_compute_result", groups=COMMERCIAL)
    laytime_amount = fields.Monetary(string="Demurrage less Despatch", compute="_compute_result", groups=COMMERCIAL)
    result = fields.Monetary(string="Voyage Result", compute="_compute_result", groups=COMMERCIAL,
                             help="Freight less commissions and voyage costs. Hire and running costs are not included.")
    tce = fields.Monetary(string="TCE per Day", compute="_compute_result", groups=COMMERCIAL,
                          help="Time charter equivalent: voyage result divided by voyage days.")

    # For the Result tab only: the same amounts with a minus sign.
    commission_shown = fields.Monetary(string="Address Commission Deduction", compute="_compute_shown", groups=COMMERCIAL)
    brokerage_shown = fields.Monetary(string="Brokerage Deduction", compute="_compute_shown", groups=COMMERCIAL)
    bunker_cost_shown = fields.Monetary(string="Bunkers Used Deduction", compute="_compute_shown", groups=COMMERCIAL)
    port_cost_shown = fields.Monetary(string="Port Cost Deduction", compute="_compute_shown", groups=COMMERCIAL)

    # Ledger
    move_ids = fields.One2many("account.move", "ship_voyage_id", string="Accounting Documents", groups=ACCOUNTING)
    move_count = fields.Integer(compute="_compute_move_count", groups=ACCOUNTING)
    posted_revenue = fields.Monetary(string="Posted Revenue", currency_field="company_currency_id", compute="_compute_posted", groups=ACCOUNTING)
    posted_cost = fields.Monetary(string="Posted Cost", currency_field="company_currency_id", compute="_compute_posted", groups=ACCOUNTING)
    posted_result = fields.Monetary(string="Posted Result", currency_field="company_currency_id", compute="_compute_posted", groups=ACCOUNTING)

    # ------------------------------------------------------------------ computes
    @api.depends("name", "vessel_id")
    def _compute_display_name(self):
        for voyage in self:
            voyage.display_name = " - ".join(p for p in (voyage.name, voyage.vessel_id.name) if p)

    @api.depends("commenced", "completed", "state")
    def _compute_days(self):
        now = fields.Datetime.now()
        for voyage in self:
            end = voyage.completed or (now if voyage.state == "underway" else False)
            seconds = (end - voyage.commenced).total_seconds() if voyage.commenced and end else 0
            voyage.days = max(seconds, 0) / 86400.0

    @api.depends("freight_basis", "freight_rate", "cargo_qty", "bl_qty", "address_commission_pct", "brokerage_pct", "currency_id")
    def _compute_freight(self):
        for voyage in self:
            cur = voyage.currency_id or self.env.company.currency_id
            quantity = (voyage.bl_qty or voyage.cargo_qty) if voyage.freight_basis == "per_ton" else 1.0
            voyage.gross_freight = cur.round(quantity * voyage.freight_rate)
            voyage.commission_amount = cur.round(voyage.gross_freight * voyage.address_commission_pct / 100.0)
            voyage.brokerage_amount = cur.round(voyage.gross_freight * voyage.brokerage_pct / 100.0)

    def _to_voyage(self, amount, currency, date):
        """Convert an amount to the voyage currency at the rate of its own date."""
        self.ensure_one()
        return currency._convert(amount, self.currency_id, self.company_id, date or fields.Date.context_today(self))

    @api.depends("gross_freight", "commission_amount", "brokerage_amount", "other_cost", "currency_id", "commenced", "completed",
                 "state", "bunker_ids.used_value", "bunker_ids.state", "port_cost_ids.cost", "port_cost_ids.state",
                 "laytime_ids.agreed_amount", "laytime_ids.state", "laytime_ids.result")
    def _compute_result(self):
        for voyage in self:
            company_currency = voyage.company_id.currency_id
            voyage.bunker_cost = sum(
                voyage._to_voyage(log.used_value, company_currency, log.date)
                for log in voyage.bunker_ids if log.state == "confirmed" and log.kind == "use")
            voyage.port_cost = sum(
                voyage._to_voyage(da.cost, da.currency_id, da.date) for da in voyage.port_cost_ids if da.state != "cancel")
            voyage.laytime_amount = sum(lay._signed_amount() for lay in voyage.laytime_ids if lay.state == "agreed")
            voyage.result = (voyage.gross_freight - voyage.commission_amount - voyage.brokerage_amount + voyage.laytime_amount
                             - voyage.bunker_cost - voyage.port_cost - voyage.other_cost)
            voyage.tce = voyage.result / voyage.days if voyage.days else 0.0

    @api.depends("commission_amount", "brokerage_amount", "bunker_cost", "port_cost")
    def _compute_shown(self):
        for voyage in self:
            voyage.commission_shown = 0.0 - voyage.commission_amount
            voyage.brokerage_shown = 0.0 - voyage.brokerage_amount
            voyage.bunker_cost_shown = 0.0 - voyage.bunker_cost
            voyage.port_cost_shown = 0.0 - voyage.port_cost

    def _compute_posted(self):
        totals = self.env["ship.vessel"]._ship_posted_totals("analytic_plan_voyages", self.analytic_account_id)
        for voyage in self:
            revenue, cost = totals.get(voyage.analytic_account_id.id, (0.0, 0.0))
            voyage.posted_revenue, voyage.posted_cost, voyage.posted_result = revenue, cost, revenue - cost

    @api.depends("move_ids")
    def _compute_move_count(self):
        for voyage in self:
            voyage.move_count = len(voyage.move_ids)

    # ------------------------------------------------------------------ checks
    @api.constrains("commenced", "completed", "expected_end")
    def _check_dates(self):
        for voyage in self:
            if voyage.commenced and any(end and end <= voyage.commenced for end in (voyage.completed, voyage.expected_end)):
                raise ValidationError(self.env._("The voyage must end after it commenced."))

    @api.constrains("cargo_qty", "bl_qty", "freight_rate", "address_commission_pct", "brokerage_pct", "advance_pct", "other_cost")
    def _check_numbers(self):
        for voyage in self.sudo():
            if min(voyage.cargo_qty, voyage.bl_qty, voyage.freight_rate, voyage.other_cost,
                   voyage.address_commission_pct, voyage.brokerage_pct) < 0:
                raise ValidationError(self.env._("Quantities, rates, costs and commissions can't be negative."))
            if voyage.address_commission_pct + voyage.brokerage_pct >= 100 or not 0 < voyage.advance_pct <= 100:
                raise ValidationError(self.env._("Percentages must stay between 0 and 100."))

    @api.constrains("charter_id", "charter_in_id", "vessel_id")
    def _check_charter(self):
        for voyage in self.sudo():
            for charter, direction in ((voyage.charter_id, "out"), (voyage.charter_in_id, "in")):
                if charter and (charter.vessel_id != voyage.vessel_id or charter.direction != direction):
                    raise ValidationError(self.env._("%s is for another vessel or the other direction.", charter.display_name))

    @api.model_create_multi
    def create(self, vals_list):
        voyages = super().create(vals_list)
        plan = self.env["ship.vessel"]._ship_plan("analytic_plan_voyages")
        for voyage in voyages:
            voyage.analytic_account_id = self.env["account.analytic.account"].sudo().create({
                "name": voyage.display_name, "plan_id": plan.id, "company_id": voyage.company_id.id})
        return voyages

    def write(self, vals):
        if "vessel_id" in vals and any(v.vessel_id.id != vals["vessel_id"] and (v.sudo().move_ids or v.bunker_ids) for v in self):
            raise UserError(self.env._("This voyage already has bunkers or invoices, so its vessel can't change."))
        return super().write(vals)

    # ------------------------------------------------------------------ workflow
    def _expect(self, *states):
        for voyage in self:
            if voyage.state not in states:
                raise UserError(self.env._("%s is not in the right status for this step.", voyage.display_name))

    def action_commence(self):
        self._expect("planned")
        for voyage in self:
            other = self.search([("vessel_id", "=", voyage.vessel_id.id), ("state", "=", "underway")], limit=1)
            if other:
                raise UserError(self.env._("%(vessel)s is still on voyage %(voyage)s. Complete it first.",
                                           vessel=voyage.vessel_id.name, voyage=other.name))
            voyage.write({"commenced": voyage.commenced or fields.Datetime.now().replace(second=0), "state": "underway"})

    def action_complete(self):
        self._expect("underway")
        for voyage in self:
            voyage.write({"completed": voyage.completed or fields.Datetime.now().replace(second=0), "state": "completed"})

    def action_reopen(self):
        self._expect("completed", "closed", "cancel")
        for voyage in self:
            if voyage.state == "cancel":
                voyage.state = "planned"
            elif voyage.state == "closed":
                voyage.state = "completed"
            else:
                voyage.write({"state": "underway", "completed": False})

    def action_close(self):
        self._expect("completed")
        self.state = "closed"

    def action_cancel(self):
        self._expect("planned", "underway")
        for voyage in self:
            if voyage._ship_active_moves(voyage.sudo().move_ids):
                raise UserError(self.env._("%s has invoices or bills. Cancel or reverse them first.", voyage.display_name))
        self.state = "cancel"

    # ------------------------------------------------------------------ freight invoice
    def _freight_moves(self):
        return self._ship_active_moves(self.move_ids.filtered(lambda m: m.ship_kind == "freight"))

    def action_create_freight_invoice(self):
        """The first invoice covers the agreed percentage; the next one the balance, on the final quantity."""
        self.ensure_one()
        if self.state == "cancel" or not self.gross_freight:
            raise UserError(self.env._("Enter the freight rate and quantity of %s first.", self.display_name))
        done = self._freight_moves()
        already = sum(done.mapped("ship_base_amount"))
        first = not done
        base = self.currency_id.round(self.gross_freight * self.advance_pct / 100.0) if first else self.gross_freight - already
        if self.currency_id.is_zero(base):
            raise UserError(self.env._("The freight of %s is fully invoiced.", self.display_name))
        sign = 1 if base > 0 else -1
        if self.freight_basis == "per_ton":
            label = self.env._("Freight %(voyage)s: %(qty).3f MT at %(rate).2f", voyage=self.display_name,
                               qty=self.bl_qty or self.cargo_qty, rate=self.freight_rate)
        else:
            label = self.env._("Freight %s: lump sum", self.display_name)
        if first and self.advance_pct < 100:
            label = self.env._("%(label)s, %(pct)s%% now", label=label, pct=self.advance_pct)
        elif not first:
            label = self.env._("%s, balance", label)
        lines = [(self._ship_product("product_freight"), label, 1.0, abs(base))]
        commission = self.currency_id.round(abs(base) * self.address_commission_pct / 100.0)
        if commission:
            lines.append((self._ship_product("product_address_commission"),
                          self.env._("Address commission %s%%", self.address_commission_pct), 1.0, -commission))
        return self._ship_open(self._ship_create_move(
            "freight", "out_invoice" if sign > 0 else "out_refund", self.charterer_id, self.currency_id, lines,
            self.vessel_id, self, {"ship_base_amount": base}))

    def action_create_broker_bill(self):
        self.ensure_one()
        if not self.broker_id or self.brokerage_amount <= 0:
            raise UserError(self.env._("Enter a broker and a brokerage % on the voyage first."))
        if self._ship_active_moves(self.move_ids.filtered(lambda m: m.ship_kind == "brokerage")):
            raise UserError(self.env._("The brokerage of %s is already billed.", self.display_name))
        label = self.env._("Brokerage %(pct)s%% on %(name)s", pct=self.brokerage_pct, name=self.display_name)
        return self._ship_open(self._ship_create_move(
            "brokerage", "in_invoice", self.broker_id, self.currency_id,
            [(self._ship_product("product_brokerage"), label, 1.0, self.brokerage_amount)], self.vessel_id, self))

    def action_view_moves(self):
        self.ensure_one()
        return self._ship_open(self.move_ids)

    def action_view_posted(self):
        self.ensure_one()
        action = self.vessel_id.action_view_posted()
        column = self.env["ship.vessel"]._ship_plan("analytic_plan_voyages")._column_name()
        action.update(name=self.env._("%s: Profit and Loss", self.display_name),
                      domain=[(column, "=", self.analytic_account_id.id)])
        return action

    # ------------------------------------------------------------------ month-end cut-off
    def _revenue_period(self):
        """Freight is earned from the first loading to the last discharge, or over the voyage without port times."""
        self.ensure_one()
        loads = self.port_call_ids.filtered(lambda c: c.purpose == "load" and (c.ops_start or c.arrived))
        discharges = self.port_call_ids.filtered(lambda c: c.purpose == "discharge")
        start = min((c.ops_start or c.arrived for c in loads), default=self.commenced)
        ends = [c.ops_end for c in discharges]
        end = max(ends) if ends and all(ends) else (self.completed or self.expected_end)
        return start, end

    def _cutoff_values(self, cutoff):
        """(earned, billed) freight after address commission at ``cutoff`` (a datetime), in the voyage currency."""
        self.ensure_one()
        billed = 0.0
        freight = self.move_ids.filtered(lambda m: m.ship_kind == "freight")
        for move in freight | compat.reversals(freight):
            if move.state == "posted" and move.date < cutoff.date():
                sign = 1 if move.move_type == "out_invoice" else -1
                billed += self._to_voyage(sign * move.amount_untaxed, move.currency_id, move.date)
        if self.state in ("planned", "cancel"):
            return 0.0, billed
        start, end = self._revenue_period()
        if not start:
            raise UserError(self.env._("Voyage %s has no start date.", self.display_name))
        if not end:
            raise UserError(self.env._("Enter the expected end of voyage %s to split its freight.", self.display_name))
        if self.state == "underway" and end == self.expected_end and end < cutoff:
            raise UserError(self.env._("The expected end of voyage %s has passed. Update it before the cut-off.", self.display_name))
        total = (end - start).total_seconds()
        done = min(max((cutoff - start).total_seconds(), 0), total)
        share = done / total if total > 0 else 1.0
        return self.currency_id.round((self.gross_freight - self.commission_amount) * share), billed


class ShipPortCall(models.Model):
    _name = "ship.port.call"
    _description = "Port Call"
    _order = "voyage_id, sequence, id"
    _TIMELINE = ("arrived", "nor_tendered", "berthed", "ops_start", "ops_end", "departed")

    voyage_id = fields.Many2one("ship.voyage", string="Voyage", required=True, ondelete="cascade", index=True)
    vessel_id = fields.Many2one(related="voyage_id.vessel_id", store=True, index=True)
    company_id = fields.Many2one(related="voyage_id.company_id", store=True, index=True)
    sequence = fields.Integer(default=10)
    port_id = fields.Many2one("ship.port", string="Port", required=True, ondelete="restrict")
    purpose = fields.Selection([("load", "Load"), ("discharge", "Discharge"), ("bunker", "Bunkers"), ("canal", "Canal"), ("other", "Other")],
                               string="Purpose", required=True, default="load")
    eta = fields.Datetime(string="ETA")
    arrived = fields.Datetime(string="Arrived")
    nor_tendered = fields.Datetime(string="NOR Tendered")
    berthed = fields.Datetime(string="Berthed")
    ops_start = fields.Datetime(string="Cargo Started")
    ops_end = fields.Datetime(string="Cargo Finished")
    departed = fields.Datetime(string="Departed")
    cargo_qty = fields.Float(string="Cargo Handled (MT)")

    @api.depends("port_id", "purpose", "voyage_id")
    def _compute_display_name(self):
        purposes = dict(self._fields["purpose"]._description_selection(self.env))
        for call in self:
            call.display_name = "%s (%s) %s" % (call.port_id.name or "", purposes.get(call.purpose, ""), call.voyage_id.name or "")

    @api.constrains(*_TIMELINE)
    def _check_timeline(self):
        for call in self:
            start, *rest = [t for t in (call.arrived, call.berthed, call.ops_start, call.ops_end, call.departed) if t] or [None]
            for later in rest:
                if later < start:
                    raise ValidationError(self.env._(
                        "The times at %s are out of order. Arrival, berthing, cargo start, cargo end and departure must follow each other.",
                        call.port_id.name))
                start = later
            if call.nor_tendered and call.departed and call.nor_tendered > call.departed:
                raise ValidationError(self.env._("Notice of readiness can't be tendered after departure."))

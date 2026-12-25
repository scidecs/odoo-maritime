# -*- coding: utf-8 -*-
"""Bunkers per vessel and grade: lifted, used and measured, with the running quantity and average price."""
from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_round

from .ship_mixin import COMMERCIAL, default_currency

QTY = (16, 3)


class ShipBunker(models.Model):
    _name = "ship.bunker"
    _description = "Bunker Log"
    _inherit = ["mail.thread", "mail.activity.mixin", "ship.mixin"]
    _order = "date desc, id desc"
    _check_company_auto = True
    _ship_deletable = ("draft",)
    _ship_locked_states = ("confirmed",)
    _ship_locked_fields = ("vessel_id", "voyage_id", "date", "grade", "kind", "quantity", "price", "currency_id", "supplier_id")

    vessel_id = fields.Many2one("ship.vessel", string="Vessel", required=True, ondelete="restrict", index=True, check_company=True,
                                compute="_compute_vessel_id", store=True, readonly=False, precompute=True)
    voyage_id = fields.Many2one("ship.voyage", string="Voyage", ondelete="restrict", index=True, check_company=True,
                                domain="[('vessel_id', '=', vessel_id)]")
    company_id = fields.Many2one(related="vessel_id.company_id", store=True, index=True, precompute=True)
    company_currency_id = fields.Many2one(related="company_id.currency_id", string="Company Currency")
    date = fields.Datetime(string="Date", required=True, default=lambda self: fields.Datetime.now().replace(second=0))
    port_id = fields.Many2one("ship.port", string="Port")
    grade = fields.Selection([("vlsfo", "VLSFO"), ("hsfo", "HSFO"), ("ulsfo", "ULSFO"), ("mgo", "MGO / MDO"), ("lng", "LNG")],
                             string="Grade", required=True, default="vlsfo")
    kind = fields.Selection([("lift", "Lifted"), ("use", "Used"), ("survey", "Survey Difference")], string="Entry", required=True, default="use",
                            help="Survey difference: plus or minus the quantity that brings the log to the measured quantity on board.")
    quantity = fields.Float(string="Quantity (MT)", digits=QTY, required=True)
    price = fields.Monetary(string="Price per MT", groups=COMMERCIAL)
    currency_id = fields.Many2one("res.currency", required=True, default=default_currency)
    supplier_id = fields.Many2one("res.partner", string="Supplier")
    note = fields.Char(string="Remarks")
    rob_after = fields.Float(string="On Board After (MT)", digits=QTY, readonly=True, copy=False)
    used_value = fields.Monetary(string="Value", currency_field="company_currency_id", readonly=True, copy=False, groups=COMMERCIAL,
                                 help="In company currency: lifted at its price, used at the average price on board.")
    # For the screens: a survey loss with a minus sign. Stored, so that lists still sort on it; accounting uses used_value.
    shown_value = fields.Monetary(string="Value With Sign", currency_field="company_currency_id", compute="_compute_shown_value", store=True,
                                  groups=COMMERCIAL, help="In company currency: lifted at its price, used at the average price on board. "
                                                          "Fuel found missing by a survey shows a minus sign.")
    state = fields.Selection([("draft", "Draft"), ("confirmed", "Confirmed")], string="Status", default="draft",
                             required=True, readonly=True, copy=False, tracking=True)
    move_ids = fields.One2many("account.move", "ship_bunker_id", groups="account.group_account_readonly,account.group_account_invoice")
    booked = fields.Boolean(string="In Accounting", compute="_compute_booked", compute_sudo=True)

    @api.depends("vessel_id", "grade", "kind", "quantity")
    def _compute_display_name(self):
        for log in self:
            log.display_name = "%s %s %s %.3f MT" % (
                log.vessel_id.name or "", dict(self._fields["kind"].selection).get(log.kind, ""),
                dict(self._fields["grade"].selection).get(log.grade, ""), log.quantity)

    @api.depends("voyage_id")
    def _compute_vessel_id(self):
        for log in self:
            log.vessel_id = log.voyage_id.vessel_id or log.vessel_id

    @api.depends("used_value", "kind", "quantity")
    def _compute_shown_value(self):
        for log in self:
            loss = log.kind == "survey" and log.quantity < 0
            log.shown_value = 0.0 - log.used_value if loss else log.used_value

    @api.depends("move_ids.state", "move_ids.payment_state")
    def _compute_booked(self):
        for log in self:
            log.booked = bool(log._ship_active_moves(log.move_ids))

    @api.constrains("quantity", "kind", "price", "voyage_id", "vessel_id")
    def _check_values(self):
        for log in self.sudo():
            if not log.quantity or (log.quantity < 0 and log.kind != "survey"):
                raise ValidationError(self.env._("Enter a quantity above zero. Only a survey difference can be negative."))
            if log.price < 0:
                raise ValidationError(self.env._("The bunker price can't be negative."))
            if log.voyage_id and log.voyage_id.vessel_id != log.vessel_id:
                raise ValidationError(self.env._("The voyage belongs to another vessel."))

    @api.model
    def _run_ledger(self, vessel, grade, until=None):
        """Walk the confirmed logs in time order. Returns (quantity, value in company currency).

        Raises when the quantity on board would fall below zero anywhere.
        """
        quantity = value = 0.0
        logs = self.sudo().search([("vessel_id", "=", vessel.id), ("grade", "=", grade), ("state", "=", "confirmed")], order="date, id")
        for log in logs:
            average = value / quantity if quantity > 0 else 0.0
            if log.kind == "lift":
                quantity += log.quantity
                value += log._value_at_price()
            else:
                change = -log.quantity if log.kind == "use" else log.quantity
                quantity += change
                # Measured fuel without a price (an opening quantity, for example) takes the price typed on it.
                value += log._value_at_price() if change > 0 and log.price else change * average
            if float_round(quantity, precision_digits=3) < 0:
                raise ValidationError(self.env._(
                    "%(vessel)s would have %(qty).3f MT of this fuel on %(date)s. Check the quantities, or enter what was lifted first.",
                    vessel=vessel.name, qty=quantity, date=log.date))
            if log == until:
                break
        return quantity, value

    def _value_at_price(self):
        self.ensure_one()
        log = self.sudo()
        return log.currency_id._convert(log.quantity * log.price, log.company_id.currency_id, log.company_id, log.date.date())

    def action_confirm(self):
        for log in self.sorted(lambda l: (l.date, l.id)):
            if log.state != "draft":
                raise UserError(self.env._("This bunker entry is already confirmed."))
            if log.kind == "lift" and not log.sudo().price:
                raise UserError(self.env._("Enter the price per MT of the bunkers lifted. Ask the office if you can't see it."))
            log.state = "confirmed"
            log.flush_recordset()
            quantity, _value = self._run_ledger(log.vessel_id, log.grade, until=log)
            self._run_ledger(log.vessel_id, log.grade)  # later entries must still hold
            if log.kind == "lift":
                amount = log._value_at_price()
            else:
                before = quantity + log.quantity if log.kind == "use" else quantity - log.quantity
                average = _value / quantity if quantity > 0.0005 else log._average_before()
                amount = abs(log.quantity) * average if before > 0 or average else 0.0
            # Price and value belong to the office: written here for whoever keeps the log.
            log.sudo().write({"rob_after": quantity, "used_value": log.company_id.currency_id.round(amount)})

    def _average_before(self):
        """Average price just before this entry, needed when it empties the tank."""
        self.ensure_one()
        previous = self.sudo().search([
            ("vessel_id", "=", self.vessel_id.id), ("grade", "=", self.grade), ("state", "=", "confirmed"), ("id", "!=", self.id),
            "|", ("date", "<", self.date), "&", ("date", "=", self.date), ("id", "<", self.id)], order="date desc, id desc", limit=1)
        if not previous:
            return 0.0
        quantity, value = self._run_ledger(self.vessel_id, self.grade, until=previous)
        return value / quantity if quantity > 0 else 0.0

    def action_draft(self):
        for log in self:
            if log._ship_active_moves(log.sudo().move_ids):
                raise UserError(self.env._("This bunker entry is in accounting. Cancel or reverse that document first."))
        self.state = "draft"
        self.flush_recordset()
        for vessel, grade in {(log.vessel_id, log.grade) for log in self}:
            self._run_ledger(vessel, grade)
        self.sudo().write({"rob_after": 0.0, "used_value": 0.0})

    def action_create_bill(self):
        """Bill for bunkers lifted: to fuel stock when that account is set, else straight to the voyage."""
        moves = self.env["account.move"]
        for log in self:
            if log.kind != "lift" or log.state != "confirmed":
                raise UserError(self.env._("Only confirmed bunkers that were lifted can be billed."))
            if log.booked:
                raise UserError(self.env._("These bunkers are already billed."))
            label = "%s %s" % (dict(self._fields["grade"].selection)[log.grade], fields.Datetime.to_string(log.date)[:10])
            line = (log._ship_product("product_bunkers"), label, log.quantity, log.price, log.company_id.ship_bunker_account_id)
            moves |= log._ship_create_move("bunker", "in_invoice", log.supplier_id, log.currency_id, [line], log.vessel_id,
                                           log.voyage_id, {"ship_bunker_id": log.id})
        return self._ship_open(moves)

    def action_post_use(self):
        """Fuel used: from fuel stock to the voyage's cost. Only when fuel is kept in stock."""
        moves = self.env["account.move"]
        for log in self:
            company = log.company_id
            if log.kind != "use" or log.state != "confirmed" or not log.used_value:
                raise UserError(self.env._("Only confirmed fuel use with a value can be posted."))
            if log.booked:
                raise UserError(self.env._("This fuel use is already posted."))
            if not company.ship_bunker_account_id:
                raise UserError(self.env._("Set the fuel stock account in Maritime settings first. Without it, bunkers are a cost when billed."))
            product = log._ship_product("product_bunkers").with_company(company)
            expense = product.product_tmpl_id.get_product_accounts()["expense"]
            if not expense:
                raise UserError(self.env._("Set an expense account on the product %s first.", product.display_name))
            move = self.env["account.move"].with_company(company).create({
                "move_type": "entry", "journal_id": company._ship_journal().id, "date": log.date.date(), "ref": log.display_name,
                "ship_kind": "bunker", "ship_vessel_id": log.vessel_id.id, "ship_voyage_id": log.voyage_id.id, "ship_bunker_id": log.id,
                "line_ids": [
                    (0, 0, {"name": log.display_name, "account_id": expense.id, "debit": log.used_value, "credit": 0.0,
                            "analytic_distribution": log.vessel_id._ship_distribution(log.voyage_id)}),
                    (0, 0, {"name": log.display_name, "account_id": company.ship_bunker_account_id.id, "debit": 0.0, "credit": log.used_value}),
                ]})
            move._post(soft=False)
            moves |= move
        return self._ship_open(moves)

    def action_view_moves(self):
        return self._ship_open(self.move_ids)

# -*- coding: utf-8 -*-
"""Month-end revenue cut-off: what was earned up to a date against what was invoiced, reversed the next day."""
from datetime import datetime, time, timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import UserError


class ShipCutoff(models.TransientModel):
    _name = "ship.cutoff"
    _description = "Revenue Cut-Off"

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    date = fields.Date(string="Month End", required=True,
                       default=lambda self: fields.Date.context_today(self).replace(day=1) - relativedelta(days=1))
    line_ids = fields.One2many("ship.cutoff.line", "cutoff_id", string="Preview", readonly=True)
    total = fields.Monetary(string="Net Adjustment", compute="_compute_total")
    computed = fields.Boolean(readonly=True)

    @api.depends("line_ids.adjustment")
    def _compute_total(self):
        for rec in self:
            rec.total = sum(rec.line_ids.mapped("adjustment"))

    @api.onchange("date", "company_id")
    def _onchange_date(self):
        self.computed = False
        self.line_ids = [(5, 0, 0)]

    def action_compute(self):
        self.ensure_one()
        company = self.company_id
        cutoff = datetime.combine(self.date + timedelta(days=1), time.min)
        voyages = self.env["ship.voyage"].search([
            ("company_id", "=", company.id), "|", ("state", "=", "planned"),
            "&", ("state", "in", ("underway", "completed", "closed")), ("commenced", "<", cutoff)])
        hires = self.env["ship.hire"].search([
            ("company_id", "=", company.id), ("direction", "=", "out"), ("state", "=", "confirmed")])
        lines = [(5, 0, 0)]
        for record in [*voyages, *hires]:
            earned, billed = record._cutoff_values(cutoff)
            gap = record.currency_id.round(earned - billed)
            if record.currency_id.is_zero(gap):
                continue
            voyage = record if record._name == "ship.voyage" else self.env["ship.voyage"]
            lines.append((0, 0, {
                "name": record.display_name, "vessel_id": record.vessel_id.id, "voyage_id": voyage.id,
                "hire_id": record.id if record._name == "ship.hire" else False,
                "currency_id": record.currency_id.id, "earned": earned, "billed": billed, "gap": gap,
                "adjustment": record.currency_id._convert(gap, company.currency_id, company, self.date)}))
        self.write({"line_ids": lines, "computed": True})
        return self._reopen()

    def _reopen(self):
        return {"type": "ir.actions.act_window", "name": self.env._("Revenue Cut-Off"), "res_model": self._name,
                "res_id": self.id, "view_mode": "form", "target": "new"}

    def action_post(self):
        """Post one entry at the cut-off date and its reversal on the next day."""
        self.ensure_one()
        company = self.company_id
        accrued, deferred = company.ship_accrued_account_id, company.ship_deferred_account_id
        if not accrued or not deferred:
            raise UserError(self.env._("Set the accrued and deferred revenue accounts in Maritime settings first."))
        if self.env["account.move"].search_count([
                ("company_id", "=", company.id), ("ship_kind", "=", "cutoff"), ("date", "=", self.date),
                ("state", "!=", "cancel"), ("reversed_entry_id", "=", False)]):
            raise UserError(self.env._("A cut-off for %s already exists. Cancel that entry and its reversal before you post a new one.", self.date))
        self.action_compute()  # figures may have changed since the preview
        if not self.line_ids:
            raise UserError(self.env._("Nothing to adjust: everything earned up to %s is invoiced.", self.date))
        commands = []
        for line in self.line_ids:
            document = line.voyage_id or line.hire_id
            product = document._ship_product("product_freight" if line.voyage_id else "product_hire_out").with_company(company)
            income = product.product_tmpl_id.get_product_accounts()["income"]
            if not income:
                raise UserError(self.env._("Set an income account on the product %s first.", product.display_name))
            for account, sign, analytic in ((accrued if line.gap > 0 else deferred, 1, False),
                                            (income, -1, line.vessel_id._ship_distribution(line.voyage_id))):
                balance = sign * line.adjustment
                commands.append((0, 0, {
                    "name": line.name, "account_id": account.id, "currency_id": line.currency_id.id,
                    "amount_currency": sign * line.gap, "debit": max(balance, 0.0), "credit": max(-balance, 0.0),
                    "analytic_distribution": analytic}))
        move = self.env["account.move"].with_company(company).create({
            "move_type": "entry", "journal_id": company._ship_journal().id, "date": self.date, "ship_kind": "cutoff",
            "ref": self.env._("Maritime revenue cut-off %s", self.date), "line_ids": commands})
        move._post(soft=False)
        reversal = move._reverse_moves([{
            "date": self.date + timedelta(days=1), "ship_kind": "cutoff",
            "ref": self.env._("Reversal of the maritime revenue cut-off %s", self.date)}], cancel=False)
        reversal._post(soft=False)
        return self.env["ship.voyage"]._ship_open(move | reversal, self.env._("Revenue Cut-Off"))


class ShipCutoffLine(models.TransientModel):
    _name = "ship.cutoff.line"
    _description = "Revenue Cut-Off Line"

    cutoff_id = fields.Many2one("ship.cutoff", required=True, ondelete="cascade")
    name = fields.Char(string="Voyage or Hire Statement")
    vessel_id = fields.Many2one("ship.vessel", string="Vessel")
    voyage_id = fields.Many2one("ship.voyage", string="Voyage")
    hire_id = fields.Many2one("ship.hire", string="Hire Statement")
    currency_id = fields.Many2one("res.currency", string="Currency")
    company_currency_id = fields.Many2one(related="cutoff_id.company_id.currency_id", string="Company Currency")
    earned = fields.Monetary(string="Earned")
    billed = fields.Monetary(string="Invoiced")
    gap = fields.Monetary(string="Difference", help="Positive: accrue. Negative: defer.")
    adjustment = fields.Monetary(string="In Company Currency", currency_field="company_currency_id")

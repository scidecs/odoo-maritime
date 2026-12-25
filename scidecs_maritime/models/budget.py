# -*- coding: utf-8 -*-
"""Vessel running-cost budgets per day and category, against posted cost."""
from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import format_date

from . import compat
from .ship_mixin import ACCOUNTING


class ShipCostCategory(models.Model):
    _name = "ship.cost.category"
    _description = "Vessel Cost Category"
    _order = "sequence, name"

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    account_ids = fields.Many2many("account.account", string="Expense Accounts", domain="[('internal_group', '=', 'expense')]",
                                   help="Posted cost on these accounts counts as actual cost of the category.")
    active = fields.Boolean(default=True)

    @api.constrains("account_ids")
    def _check_accounts(self):
        for category in self:
            other = self.search([("id", "!=", category.id), ("account_ids", "in", category.account_ids.ids)], limit=1)
            if category.account_ids and other:
                raise ValidationError(self.env._("An account can belong to one category only. Check %s.", other.name))


class ShipBudget(models.Model):
    _name = "ship.budget"
    _description = "Vessel Budget"
    _inherit = ["mail.thread", "mail.activity.mixin", "ship.mixin"]
    _order = "date_from desc, vessel_id"
    _check_company_auto = True
    _ship_approval = {"approved": ("scidecs_maritime.group_ship_manager",)}
    _ship_locked_states = ("approved",)
    _ship_locked_fields = ("vessel_id", "date_from", "date_to", "line_ids")

    vessel_id = fields.Many2one("ship.vessel", string="Vessel", required=True, ondelete="restrict", index=True, check_company=True)
    company_id = fields.Many2one(related="vessel_id.company_id", store=True, index=True, precompute=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    date_from = fields.Date(string="From", required=True, default=lambda self: fields.Date.context_today(self).replace(month=1, day=1))
    date_to = fields.Date(string="To", required=True, default=lambda self: fields.Date.context_today(self).replace(month=12, day=31))
    days = fields.Integer(string="Days", compute="_compute_days")
    days_elapsed = fields.Integer(string="Days So Far", compute="_compute_days")
    line_ids = fields.One2many("ship.budget.line", "budget_id", string="Categories", copy=True,
                               default=lambda self: [(0, 0, {"category_id": c.id}) for c in self.env["ship.cost.category"].search([])])
    daily_total = fields.Monetary(string="Budget per Day", compute="_compute_totals")
    budget_to_date = fields.Monetary(string="Budget To Date", compute="_compute_totals")
    actual_total = fields.Monetary(string="Actual To Date", compute="_compute_totals", groups=ACCOUNTING)
    unmapped_cost = fields.Monetary(string="Cost Without Category", compute="_compute_totals", groups=ACCOUNTING,
                                    help="Posted cost of the vessel on accounts that no category lists. Voyage costs, such as fuel and "
                                         "port costs, normally show here.")
    state = fields.Selection([("draft", "Draft"), ("approved", "Approved")], string="Status", default="draft", required=True,
                             readonly=True, copy=False, tracking=True)

    @api.depends("vessel_id", "date_from", "date_to")
    @api.depends_context("lang")
    def _compute_display_name(self):
        for budget in self:
            days = [format_date(self.env, day, date_format="d MMM y") for day in (budget.date_from, budget.date_to) if day]
            budget.display_name = ", ".join(p for p in (budget.vessel_id.name, " - ".join(days)) if p)

    @api.depends("date_from", "date_to")
    def _compute_days(self):
        today = fields.Date.context_today(self)
        for budget in self:
            valid = budget.date_from and budget.date_to and budget.date_to >= budget.date_from
            budget.days = (budget.date_to - budget.date_from).days + 1 if valid else 0
            budget.days_elapsed = min(max((today - budget.date_from).days + 1, 0), budget.days) if valid else 0

    @api.depends("line_ids.daily_amount", "date_from", "date_to", "vessel_id")
    def _compute_totals(self):
        for budget in self:
            budget.daily_total = sum(budget.line_ids.mapped("daily_amount"))
            budget.budget_to_date = budget.daily_total * budget.days_elapsed
            by_account = budget._actual_by_account()
            budget.actual_total = sum(budget.line_ids.mapped("actual"))
            mapped = budget.line_ids.category_id.account_ids
            budget.unmapped_cost = sum(cost for account, cost in by_account.items() if account not in mapped)

    def _actual_by_account(self):
        """{expense account: posted cost of the vessel in the period, up to today}."""
        self.ensure_one()
        analytic = self.vessel_id.analytic_account_id
        lines = self.env["account.analytic.line"]
        if not analytic or not self.date_from or not self.date_to or not compat.may_read(lines):
            return {}
        column = self.env["ship.vessel"]._ship_plan("analytic_plan_vessels")._column_name()
        rows = lines._read_group(
            [(column, "=", analytic.id), ("date", ">=", self.date_from), ("date", "<=", min(self.date_to, fields.Date.context_today(self))),
             ("general_account_id.internal_group", "=", "expense")], ["general_account_id"], ["amount:sum"])
        return {account: -amount for account, amount in rows}

    @api.constrains("date_from", "date_to", "vessel_id")
    def _check_period(self):
        for budget in self:
            if budget.date_to < budget.date_from:
                raise ValidationError(self.env._("The budget can't end before it starts."))
            if self.search_count([("id", "!=", budget.id), ("vessel_id", "=", budget.vessel_id.id),
                                  ("date_from", "<=", budget.date_to), ("date_to", ">=", budget.date_from)]):
                raise ValidationError(self.env._("%s already has a budget in this period.", budget.vessel_id.name))

    def action_approve(self):
        self.state = "approved"

    def action_draft(self):
        self.state = "draft"


class ShipBudgetLine(models.Model):
    _name = "ship.budget.line"
    _description = "Vessel Budget Line"
    _order = "category_id"

    budget_id = fields.Many2one("ship.budget", required=True, ondelete="cascade", index=True)
    vessel_id = fields.Many2one(related="budget_id.vessel_id", store=True, index=True)
    company_id = fields.Many2one(related="budget_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="budget_id.currency_id")
    category_id = fields.Many2one("ship.cost.category", string="Category", required=True, ondelete="restrict")
    daily_amount = fields.Monetary(string="Per Day")
    budget_to_date = fields.Monetary(string="Budget To Date", compute="_compute_actual")
    actual = fields.Monetary(string="Actual To Date", compute="_compute_actual", groups=ACCOUNTING)
    variance = fields.Monetary(string="Left (Over)", compute="_compute_actual", groups=ACCOUNTING)

    @api.depends("daily_amount", "category_id.account_ids", "budget_id.date_from", "budget_id.date_to", "budget_id.vessel_id")
    def _compute_actual(self):
        for budget in self.budget_id:
            by_account = budget._actual_by_account()
            for line in self.filtered(lambda l: l.budget_id == budget):
                line.budget_to_date = line.daily_amount * budget.days_elapsed
                line.actual = sum(by_account.get(a, 0.0) for a in line.category_id.account_ids)
                line.variance = line.budget_to_date - line.actual
        for line in self.filtered(lambda l: not l.budget_id):
            line.budget_to_date = line.actual = line.variance = 0.0

    @api.constrains("daily_amount", "category_id", "budget_id")
    def _check_line(self):
        for line in self:
            if line.daily_amount < 0:
                raise ValidationError(self.env._("A budget can't be negative."))
            if len(line.budget_id.line_ids.filtered(lambda l: l.category_id == line.category_id)) > 1:
                raise ValidationError(self.env._("%s appears twice in this budget.", line.category_id.name))

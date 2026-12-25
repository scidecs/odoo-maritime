# -*- coding: utf-8 -*-
"""Vessel register. Each vessel owns one analytic account (its profit and loss) and one stock location."""
from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError

from . import compat
from .ship_mixin import ACCOUNTING, MODULE


def imo_is_valid(number):
    """Seven digits; the last one is the check digit of the first six weighted 7 to 2."""
    return (len(number) == 7 and number.isdigit()
            and sum(int(d) * w for d, w in zip(number, range(7, 1, -1))) % 10 == int(number[6]))


class ShipVessel(models.Model):
    _name = "ship.vessel"
    _description = "Vessel"
    _inherit = ["mail.thread", "mail.activity.mixin", "ship.mixin"]
    _order = "name"
    _check_company_auto = True

    name = fields.Char(string="Vessel", required=True, tracking=True)
    active = fields.Boolean(default=True)
    image_128 = fields.Image(string="Photo", max_width=256, max_height=256)
    company_id = fields.Many2one("res.company", string="Company", required=True, index=True,
                                 default=lambda self: self.env.company)
    company_currency_id = fields.Many2one(related="company_id.currency_id")
    imo_number = fields.Char(string="IMO Number", index=True, tracking=True)
    call_sign = fields.Char(string="Call Sign")
    mmsi = fields.Char(string="MMSI")
    operation = fields.Selection(
        [("owned", "Owned"), ("chartered_in", "Chartered In"), ("managed", "Managed for Others"), ("laid_up", "Laid Up")],
        string="Operation", required=True, default="owned", tracking=True)
    vessel_type = fields.Selection(
        [("bulk", "Bulk Carrier"), ("tanker", "Tanker"), ("container", "Container Ship"), ("general", "General Cargo"),
         ("gas", "Gas Carrier"), ("roro", "Ro-Ro"), ("offshore", "Offshore / Tug"), ("other", "Other")],
        string="Type", required=True, default="bulk")
    flag_id = fields.Many2one("res.country", string="Flag")
    class_society = fields.Char(string="Class Society")
    year_built = fields.Integer(string="Year Built")
    dwt = fields.Float(string="Deadweight (MT)")
    gross_tonnage = fields.Float(string="Gross Tonnage")
    net_tonnage = fields.Float(string="Net Tonnage")
    teu_capacity = fields.Integer(string="TEU")
    length_overall = fields.Float(string="Length Overall (m)")
    beam = fields.Float(string="Beam (m)")
    draft = fields.Float(string="Summer Draft (m)")
    service_speed = fields.Float(string="Service Speed (kn)")
    sea_consumption = fields.Float(string="Fuel at Sea (MT/day)")
    port_consumption = fields.Float(string="Fuel in Port (MT/day)")

    analytic_account_id = fields.Many2one(
        "account.analytic.account", string="Analytic Account", readonly=True, copy=False,
        help="Created with the vessel. Everything invoiced or purchased for the vessel is posted to it.")
    stock_location_id = fields.Many2one("stock.location", string="On-Board Store", readonly=True, copy=False)
    user_ids = fields.Many2many(
        "res.users", "ship_vessel_user_rel", "vessel_id", "user_id", string="On Board and Ship Manager Users",
        help="Users of the On Board and Ship Manager groups see only the vessels they are listed on.")

    certificate_ids = fields.One2many("ship.certificate", "vessel_id", string="Certificates")
    voyage_ids = fields.One2many("ship.voyage", "vessel_id", string="Voyages")
    current_voyage_id = fields.Many2one("ship.voyage", string="Current Voyage", compute="_compute_overview")
    certificate_alert_count = fields.Integer(string="Certificates Due", compute="_compute_overview")
    open_job_count = fields.Integer(string="Open Jobs", compute="_compute_overview")
    crew_count = fields.Integer(string="Crew On Board", compute="_compute_overview")
    spare_short_count = fields.Integer(string="Spares Short", compute="_compute_overview")

    posted_revenue = fields.Monetary(string="Posted Revenue", currency_field="company_currency_id",
                                     compute="_compute_posted", groups=ACCOUNTING)
    posted_cost = fields.Monetary(string="Posted Cost", currency_field="company_currency_id",
                                  compute="_compute_posted", groups=ACCOUNTING)
    posted_result = fields.Monetary(string="Posted Result", currency_field="company_currency_id",
                                    compute="_compute_posted", groups=ACCOUNTING)

    compat.sql_constraints(locals(), (
        "imo_company_uniq", "unique(imo_number, company_id)", "This IMO number is already used by another vessel."))

    @api.constrains("imo_number")
    def _check_imo_number(self):
        for vessel in self:
            if vessel.imo_number and not imo_is_valid(vessel.imo_number):
                raise ValidationError(self.env._(
                    "%s is not a valid IMO number. It has seven digits and the last one is a check digit.", vessel.imo_number))

    @api.constrains("year_built", "dwt", "service_speed", "sea_consumption", "port_consumption")
    def _check_particulars(self):
        for vessel in self:
            if min(vessel.year_built, vessel.dwt, vessel.service_speed, vessel.sea_consumption, vessel.port_consumption) < 0:
                raise ValidationError(self.env._("Vessel particulars can't be negative."))

    def _compute_overview(self):
        """Counts follow the reader's own access rights."""
        today = fields.Date.context_today(self)
        certificates = dict(self.env["ship.certificate"]._read_group(
            [("vessel_id", "in", self.ids), ("alert_date", "<=", today)], ["vessel_id"], ["__count"]))
        jobs = dict(self.env["maintenance.request"]._read_group(
            [("ship_vessel_id", "in", self.ids)] + compat.open_request_domain(self.env), ["ship_vessel_id"], ["__count"]))
        crew = dict(self.env["ship.crew.assignment"]._read_group(
            [("vessel_id", "in", self.ids), ("state", "=", "onboard")], ["vessel_id"], ["__count"]))
        voyages = {}
        for voyage in self.env["ship.voyage"].search([("vessel_id", "in", self.ids), ("state", "=", "underway")]):
            voyages.setdefault(voyage.vessel_id, voyage)
        spares = {}
        for spare in self.env["ship.spare"].search([("vessel_id", "in", self.ids), ("min_qty", ">", 0)]):
            if spare.shortage > 0:
                spares[spare.vessel_id] = spares.get(spare.vessel_id, 0) + 1
        for vessel in self:
            vessel.certificate_alert_count = certificates.get(vessel, 0)
            vessel.open_job_count = jobs.get(vessel, 0)
            vessel.crew_count = crew.get(vessel, 0)
            vessel.current_voyage_id = voyages.get(vessel, False)
            vessel.spare_short_count = spares.get(vessel, 0)

    def _compute_posted(self):
        totals = self.env["ship.vessel"]._ship_posted_totals("analytic_plan_vessels", self.analytic_account_id)
        for vessel in self:
            revenue, cost = totals.get(vessel.analytic_account_id.id, (0.0, 0.0))
            vessel.posted_revenue, vessel.posted_cost, vessel.posted_result = revenue, cost, revenue - cost

    @api.model
    def _ship_plan(self, xmlid):
        return self.env.ref("%s.%s" % (MODULE, xmlid)).sudo()

    @api.model
    def _ship_posted_totals(self, plan_xmlid, accounts, domain=None):
        """{analytic account id: (revenue, cost)} from posted entries, in company currency.

        Only income and expense accounts count. Analytic items exist for posted entries only.
        """
        column = self._ship_plan(plan_xmlid)._column_name()
        totals = {}
        if not accounts:
            return totals
        for account, ledger, amount in self.env["account.analytic.line"]._read_group(
                [(column, "in", accounts.ids)] + (domain or []), [column, "general_account_id"], ["amount:sum"]):
            kind = ledger.sudo().account_type or ""
            revenue, cost = totals.get(account.id, (0.0, 0.0))
            if kind.startswith("income"):
                revenue += amount
            elif kind.startswith("expense") or not ledger:
                cost -= amount
            totals[account.id] = (revenue, cost)
        return totals

    def _ship_distribution(self, voyage=None, existing=None):
        """Analytic distribution for this vessel (and voyage), keeping other plans of ``existing``."""
        plans = self._ship_plan("analytic_plan_vessels") | self._ship_plan("analytic_plan_voyages")
        own = [str(a.id) for a in (self.sudo().analytic_account_id, voyage and voyage.sudo().analytic_account_id) if a]
        result = {}
        for key, percent in (existing or {}).items():
            ids = [int(i) for i in str(key).split(",") if i.strip().isdigit()]
            kept = [str(a.id) for a in self.env["account.analytic.account"].sudo().browse(ids).exists()
                    if a.root_plan_id not in plans]
            new_key = ",".join(kept + own)
            if new_key:
                result[new_key] = result.get(new_key, 0.0) + percent
        return result or ({",".join(own): 100.0} if own else False)

    # ------------------------------------------------------------------ create / sync
    def _check_may_assign(self):
        if not self.env.su and not self.env.user.has_group("scidecs_maritime.group_ship_manager"):
            raise AccessError(self.env._("Only a Maritime manager can decide which users see a vessel."))

    @api.model_create_multi
    def create(self, vals_list):
        if any(vals.get("user_ids") for vals in vals_list):
            self._check_may_assign()
        vessels = super().create(vals_list)
        plan = self._ship_plan("analytic_plan_vessels")
        for vessel in vessels:
            # The user may create vessels but not analytic accounts: this one belongs to the vessel.
            vessel.analytic_account_id = self.env["account.analytic.account"].sudo().create({
                "name": vessel.name, "plan_id": plan.id, "company_id": vessel.company_id.id})
        return vessels

    def write(self, vals):
        if "user_ids" in vals:
            self._check_may_assign()
        if "company_id" in vals and any(v.company_id.id != vals["company_id"] for v in self):
            raise ValidationError(self.env._("A vessel can't move to another company: its accounts and stock belong to this one. "
                                             "Create it again in the other company."))
        res = super().write(vals)
        if "name" in vals:
            for vessel in self.sudo():
                vessel.analytic_account_id.name = vessel.name
                vessel.stock_location_id.name = vessel.name
        if "user_ids" in vals:
            self.env["res.users"]._ship_reset_rules()
        return res

    def _ship_store(self):
        """The vessel's own stock location, created the first time something is delivered on board."""
        self.ensure_one()
        vessel = self.sudo()
        if not vessel.stock_location_id:
            Location = self.env["stock.location"].sudo().with_company(vessel.company_id)
            parent = Location.search([("name", "=", "Vessels"), ("usage", "=", "view"), ("location_id", "=", False),
                                      ("company_id", "=", vessel.company_id.id)], limit=1)
            if not parent:
                parent = Location.create({"name": "Vessels", "usage": "view", "company_id": vessel.company_id.id})
            vessel.stock_location_id = Location.create({
                "name": vessel.name, "usage": "internal", "location_id": parent.id, "company_id": vessel.company_id.id})
        return vessel.stock_location_id

    # ------------------------------------------------------------------ buttons
    def _ship_related(self, model, name, field="vessel_id", domain=None, context=None):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window", "name": "%s: %s" % (self.name, name), "res_model": model,
            "view_mode": "list,form", "domain": [(field, "=", self.id)] + (domain or []),
            "context": {"default_%s" % field: self.id, **(context or {})},
        }

    def action_view_certificates(self):
        return self._ship_related("ship.certificate", self.env._("Certificates"))

    def action_view_voyages(self):
        return self._ship_related("ship.voyage", self.env._("Voyages"))

    def action_view_jobs(self):
        return self._ship_related("maintenance.request", self.env._("Maintenance Jobs"), field="ship_vessel_id")

    def action_view_crew(self):
        return self._ship_related("ship.crew.assignment", self.env._("Crew"))

    def action_view_spares(self):
        return self._ship_related("ship.spare", self.env._("Spares on Board"))

    def action_view_posted(self):
        self.ensure_one()
        column = self._ship_plan("analytic_plan_vessels")._column_name()
        return {
            "type": "ir.actions.act_window", "name": self.env._("%s: Profit and Loss", self.name),
            "res_model": "account.analytic.line", "view_mode": "pivot,list",
            "domain": [(column, "=", self.analytic_account_id.id)],
            "context": {"pivot_row_groupby": ["general_account_id"], "pivot_column_groupby": ["date:month"],
                        "pivot_measures": ["amount"]},
        }

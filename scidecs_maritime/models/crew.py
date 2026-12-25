# -*- coding: utf-8 -*-
"""Who sails where: ranks, assignments and sea service. No wages."""
from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError


class ShipRank(models.Model):
    _name = "ship.rank"
    _description = "Rank"
    _order = "sequence, name"

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    department = fields.Selection([("deck", "Deck"), ("engine", "Engine"), ("catering", "Catering"), ("other", "Other")],
                                  string="Department", required=True, default="deck")
    active = fields.Boolean(default=True)


class ShipCrewAssignment(models.Model):
    _name = "ship.crew.assignment"
    _description = "Crew Assignment"
    _inherit = ["mail.thread", "mail.activity.mixin", "ship.mixin"]
    _order = "sign_on desc, id desc"
    _check_company_auto = True
    _ship_deletable = ("planned", "cancel")

    employee_id = fields.Many2one("hr.employee", string="Seafarer", required=True, ondelete="restrict", index=True,
                                  check_company=True, tracking=True, groups="scidecs_maritime.group_ship_crewing")
    crew_name = fields.Char(string="Name", compute="_compute_crew_name", store=True, precompute=True)
    rank_id = fields.Many2one("ship.rank", string="Rank", required=True, ondelete="restrict", tracking=True)
    vessel_id = fields.Many2one("ship.vessel", string="Vessel", required=True, ondelete="restrict", index=True, check_company=True, tracking=True)
    company_id = fields.Many2one(related="vessel_id.company_id", store=True, index=True, precompute=True)
    sign_on = fields.Date(string="Sign On", required=True, tracking=True)
    planned_sign_off = fields.Date(string="Planned Sign Off", tracking=True)
    sign_off = fields.Date(string="Signed Off", tracking=True)
    sign_on_port_id = fields.Many2one("ship.port", string="Joined At")
    sign_off_port_id = fields.Many2one("ship.port", string="Left At")
    sea_days = fields.Integer(string="Days On Board", compute="_compute_sea_days",
                              help="First and last day included. Up to today while on board.")
    overdue = fields.Boolean(string="Relief Overdue", compute="_compute_sea_days")
    note = fields.Text(string="Notes")
    state = fields.Selection([("planned", "Planned"), ("onboard", "On Board"), ("done", "Signed Off"), ("cancel", "Cancelled")],
                             string="Status", default="planned", required=True, readonly=True, copy=False, tracking=True)

    @api.depends("crew_name", "rank_id", "vessel_id")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = " - ".join(p for p in (rec.crew_name, rec.rank_id.name, rec.vessel_id.name) if p)

    @api.depends("employee_id.name")
    def _compute_crew_name(self):
        for rec in self:
            rec.crew_name = rec.employee_id.name

    @api.depends("sign_on", "sign_off", "planned_sign_off", "state")
    def _compute_sea_days(self):
        today = fields.Date.context_today(self)
        for rec in self:
            end = rec.sign_off or (today if rec.state == "onboard" else False)
            counts = rec.state in ("onboard", "done") and rec.sign_on and end and end >= rec.sign_on
            rec.sea_days = (end - rec.sign_on).days + 1 if counts else 0
            rec.overdue = bool(rec.state == "onboard" and rec.planned_sign_off and rec.planned_sign_off < today)

    @api.constrains("sign_on", "sign_off", "planned_sign_off", "employee_id", "state")
    def _check_dates(self):
        for rec in self.sudo():
            if any(end and end < rec.sign_on for end in (rec.sign_off, rec.planned_sign_off)):
                raise ValidationError(self.env._("Sign off can't be before sign on."))
            if rec.state in ("onboard", "done"):
                domain = [("id", "!=", rec.id), ("employee_id", "=", rec.employee_id.id), ("state", "in", ("onboard", "done")),
                          "|", ("sign_off", "=", False), ("sign_off", ">", rec.sign_on)]
                if rec.sign_off:
                    domain.append(("sign_on", "<", rec.sign_off))
                other = self.sudo().search(domain, limit=1)
                if other:
                    raise ValidationError(self.env._("%(name)s is already on board %(vessel)s in this period.",
                                                     name=rec.crew_name, vessel=other.vessel_id.name))

    def action_sign_on(self):
        if any(rec.state != "planned" for rec in self):
            raise UserError(self.env._("Only a planned assignment can sign on."))
        self.state = "onboard"

    def action_sign_off(self):
        for rec in self:
            if rec.state != "onboard":
                raise UserError(self.env._("%s is not on board.", rec.crew_name))
            rec.write({"sign_off": rec.sign_off or fields.Date.context_today(self), "state": "done"})

    def action_cancel(self):
        if any(rec.state != "planned" for rec in self):
            raise UserError(self.env._("Only a planned assignment can be cancelled."))
        self.state = "cancel"

    def action_reset(self):
        for rec in self:
            rec.write({"sign_off": False, "state": "onboard"} if rec.state == "done" else {"state": "planned"})


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    ship_assignment_ids = fields.One2many("ship.crew.assignment", "employee_id", string="Sea Service", groups="scidecs_maritime.group_ship_crewing")
    ship_certificate_ids = fields.One2many("ship.certificate", "employee_id", string="Seafarer Certificates", groups="scidecs_maritime.group_ship_crewing")
    ship_sea_days = fields.Integer(string="Total Sea Days", compute="_compute_ship_sea_days", groups="scidecs_maritime.group_ship_crewing")

    def _compute_ship_sea_days(self):
        for employee in self:
            employee.ship_sea_days = sum(employee.ship_assignment_ids.mapped("sea_days"))

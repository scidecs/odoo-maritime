# -*- coding: utf-8 -*-
"""Planned maintenance on Odoo Maintenance: running hours, plans that raise jobs, and spares used on a job."""
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from . import compat


class MaintenanceEquipment(models.Model):
    _inherit = "maintenance.equipment"

    ship_vessel_id = fields.Many2one("ship.vessel", string="Vessel", index="btree_not_null", check_company=True)
    ship_reading_ids = fields.One2many("ship.running.hours", "equipment_id", string="Running Hours Log")
    ship_running_hours = fields.Float(string="Running Hours", compute="_compute_ship_running_hours", store=True)
    ship_plan_ids = fields.One2many("ship.maintenance.plan", "equipment_id", string="Maintenance Plans")

    @api.depends("ship_reading_ids.hours")
    def _compute_ship_running_hours(self):
        for equipment in self:
            equipment.ship_running_hours = max(equipment.ship_reading_ids.mapped("hours"), default=0.0)


class ShipRunningHours(models.Model):
    _name = "ship.running.hours"
    _description = "Running Hours Reading"
    _order = "date desc, id desc"

    equipment_id = fields.Many2one("maintenance.equipment", string="Equipment", required=True, ondelete="cascade", index=True,
                                   domain="[('ship_vessel_id', '!=', False)]")
    vessel_id = fields.Many2one(related="equipment_id.ship_vessel_id", store=True, index=True)
    company_id = fields.Many2one(related="vessel_id.company_id", store=True, index=True)
    date = fields.Date(required=True, default=fields.Date.context_today)
    hours = fields.Float(string="Counter Reading (h)", required=True)

    @api.depends("equipment_id", "date")
    def _compute_display_name(self):
        for reading in self:
            reading.display_name = "%s %s" % (reading.equipment_id.name or "", reading.date or "")

    @api.constrains("hours", "date", "equipment_id")
    def _check_hours(self):
        for reading in self:
            if reading.hours < 0:
                raise ValidationError(self.env._("Running hours can't be negative."))
            siblings = [("equipment_id", "=", reading.equipment_id.id), ("id", "!=", reading.id)]
            if self.search_count(siblings + ["|", "&", ("date", "<", reading.date), ("hours", ">", reading.hours),
                                             "&", ("date", ">", reading.date), ("hours", "<", reading.hours)]):
                raise ValidationError(self.env._("A running hours counter only goes up. Check the reading of %(date)s for %(name)s.",
                                                 date=reading.date, name=reading.equipment_id.name))


class ShipMaintenancePlan(models.Model):
    _name = "ship.maintenance.plan"
    _description = "Maintenance Plan"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "next_date, id"

    name = fields.Char(string="Job", required=True)
    active = fields.Boolean(default=True)
    equipment_id = fields.Many2one("maintenance.equipment", string="Equipment", required=True, ondelete="cascade", index=True,
                                   domain="[('ship_vessel_id', '!=', False)]")
    vessel_id = fields.Many2one(related="equipment_id.ship_vessel_id", store=True, index=True)
    company_id = fields.Many2one(related="vessel_id.company_id", store=True, index=True)
    interval_months = fields.Integer(string="Every (months)")
    interval_hours = fields.Float(string="Every (running hours)")
    lead_days = fields.Integer(string="Raise Job Before (days)", default=14)
    lead_hours = fields.Float(string="Raise Job Before (hours)", default=100.0)
    last_date = fields.Date(string="Last Done", default=fields.Date.context_today, required=True, tracking=True)
    last_hours = fields.Float(string="Hours When Last Done", tracking=True)
    next_date = fields.Date(string="Next Due", compute="_compute_next", store=True)
    next_hours = fields.Float(string="Due at Hours", compute="_compute_next", store=True)
    current_hours = fields.Float(related="equipment_id.ship_running_hours", string="Hours Now")
    status = fields.Selection([("ok", "On Schedule"), ("due", "Due"), ("overdue", "Overdue")], string="Status", compute="_compute_status")
    instructions = fields.Html(string="Instructions")
    request_ids = fields.One2many("maintenance.request", "ship_plan_id", string="Jobs")

    @api.depends("interval_months", "interval_hours", "last_date", "last_hours")
    def _compute_next(self):
        for plan in self:
            plan.next_date = plan.last_date + relativedelta(months=plan.interval_months) if plan.interval_months > 0 and plan.last_date else False
            plan.next_hours = plan.last_hours + plan.interval_hours if plan.interval_hours > 0 else 0.0

    @api.depends("next_date", "next_hours", "current_hours", "lead_days", "lead_hours")
    def _compute_status(self):
        today = fields.Date.context_today(self)
        for plan in self:
            by_hours = plan.interval_hours > 0
            if plan.next_date and plan.next_date < today or by_hours and plan.current_hours > plan.next_hours:
                plan.status = "overdue"
            elif (plan.next_date and plan.next_date - timedelta(days=plan.lead_days) <= today
                  or by_hours and plan.current_hours >= plan.next_hours - plan.lead_hours):
                plan.status = "due"
            else:
                plan.status = "ok"

    @api.constrains("interval_months", "interval_hours", "lead_days", "lead_hours", "last_hours", "equipment_id")
    def _check_plan(self):
        for plan in self:
            if min(plan.interval_months, plan.interval_hours, plan.lead_days, plan.lead_hours, plan.last_hours) < 0:
                raise ValidationError(self.env._("Intervals and lead times can't be negative."))
            if not plan.interval_months and not plan.interval_hours:
                raise ValidationError(self.env._("Enter an interval in months, in running hours, or both."))
            if not plan.equipment_id.ship_vessel_id:
                raise ValidationError(self.env._("Set the vessel on %s first.", plan.equipment_id.name))

    def _open_requests(self):
        self.ensure_one()
        return self.env["maintenance.request"].search([("ship_plan_id", "=", self.id)] + compat.open_request_domain(self.env))

    def action_create_job(self):
        requests = self.env["maintenance.request"]
        for plan in self:
            if plan._open_requests():
                raise UserError(self.env._("%s already has an open job.", plan.name))
            requests |= plan._create_request()
        return self.env["ship.vessel"]._ship_open(requests)

    def _create_request(self):
        self.ensure_one()
        equipment = self.equipment_id
        vals = {
            "name": "%s: %s" % (equipment.name, self.name), "equipment_id": equipment.id, "ship_plan_id": self.id,
            "company_id": self.company_id.id, "maintenance_type": "preventive", "request_date": fields.Date.context_today(self),
            "schedule_date": fields.Datetime.to_datetime(self.next_date or fields.Date.context_today(self)),
            "description": self.instructions,
        }
        # A job needs a team, and a new company has none yet.
        teams = self.env["maintenance.team"].sudo()
        team = equipment.maintenance_team_id or teams.search([("company_id", "in", (False, self.company_id.id))], limit=1) \
            or teams.create({"name": self.env._("Vessel Maintenance"), "company_id": self.company_id.id})
        vals["maintenance_team_id"] = team.id
        requests = self.env["maintenance.request"]
        # Odoo 20 dropped request_date.
        return requests.create({key: value for key, value in vals.items() if key in requests._fields})

    @api.model
    def _cron_create_jobs(self):
        for plan in self.search([("equipment_id.active", "=", True), ("vessel_id.active", "=", True)]):
            if plan.status != "ok" and not plan._open_requests():
                plan.with_company(plan.company_id)._create_request()


class MaintenanceRequest(models.Model):
    _inherit = "maintenance.request"

    ship_vessel_id = fields.Many2one("ship.vessel", string="Vessel", compute="_compute_ship_vessel_id", store=True, readonly=False,
                                     index="btree_not_null", check_company=True)
    ship_plan_id = fields.Many2one("ship.maintenance.plan", string="Maintenance Plan", readonly=True, copy=False, index="btree_not_null")
    ship_done_hours = fields.Float(string="Hours When Done", copy=False, help="Counter reading when the job was done. Empty: the latest reading.")
    ship_part_ids = fields.One2many("ship.request.part", "request_id", string="Spares Used")

    @api.depends("equipment_id")
    def _compute_ship_vessel_id(self):
        for request in self:
            request.ship_vessel_id = request.equipment_id.ship_vessel_id or request.ship_vessel_id

    def write(self, vals):
        watch = self.filtered(lambda r: r.ship_vessel_id and not compat.request_is_done(r)) if {"stage_id", "state"} & set(vals) else self.browse()
        res = super().write(vals)
        for request in watch:
            if compat.request_is_done(request):
                request._ship_done()
        return res

    def _ship_done(self):
        """Take the spares used from the vessel's store and roll the plan forward."""
        self.ensure_one()
        self.ship_part_ids._consume()
        # Who closes the job may not be allowed to edit plans: closing it is what moves the plan.
        plan = self.sudo().ship_plan_id
        if plan:
            plan.write({"last_date": self.close_date or fields.Date.context_today(self),
                        "last_hours": self.ship_done_hours or plan.current_hours})


class ShipRequestPart(models.Model):
    _name = "ship.request.part"
    _description = "Spare Used on a Job"

    request_id = fields.Many2one("maintenance.request", required=True, ondelete="cascade", index=True)
    vessel_id = fields.Many2one(related="request_id.ship_vessel_id", store=True, index=True)
    company_id = fields.Many2one(related="vessel_id.company_id", store=True, index=True)
    product_id = fields.Many2one("product.product", string="Spare", required=True, ondelete="restrict", domain=compat.STOCKED_DOMAIN)
    quantity = fields.Float(string="Quantity", required=True, default=1.0, digits="Product Unit of Measure")
    move_id = fields.Many2one("stock.move", string="Stock Move", readonly=True, copy=False)
    taken = fields.Boolean(string="Taken from Store", compute="_compute_taken", compute_sudo=True)

    @api.depends("move_id.state")
    def _compute_taken(self):
        for part in self:
            part.taken = part.move_id.state == "done"

    @api.constrains("quantity")
    def _check_quantity(self):
        if any(part.quantity <= 0 for part in self):
            raise ValidationError(self.env._("Enter how many spares were used."))

    @api.ondelete(at_uninstall=False)
    def _unlink_not_taken(self):
        if any(part.taken for part in self):
            raise UserError(self.env._("These spares already left the vessel's store."))

    def write(self, vals):
        if {"product_id", "quantity", "request_id"} & set(vals) and any(part.taken for part in self):
            raise UserError(self.env._("These spares already left the vessel's store."))
        return super().write(vals)

    def _consume(self):
        """One done stock move per spare, out of the vessel's store.

        sudo: people on board have no Inventory rights. They can only reach the store of the vessel
        whose job they may write.
        """
        for part in self.sudo():
            if part.move_id:
                continue
            store = part.vessel_id._ship_store()
            product = part.product_id.with_company(part.company_id)
            on_hand = self.env["ship.spare"]._on_board(part.vessel_id, product)
            if on_hand + 1e-6 < part.quantity:
                raise UserError(self.env._("Only %(qty)s of %(product)s are on board %(vessel)s. Correct the spares used, or receive the spare first.",
                                           qty=on_hand, product=product.display_name, vessel=part.vessel_id.name))
            vals = {
                "product_id": product.id, "product_uom_qty": part.quantity, compat.move_uom_field(self.env): product.uom_id.id,
                "location_id": store.id, "location_dest_id": product.property_stock_production.id,
                "company_id": part.company_id.id, "origin": part.request_id.name,
            }
            if "name" in self.env["stock.move"]._fields:
                vals["name"] = part.request_id.name
            move = self.env["stock.move"].sudo().create(vals)
            move._action_confirm()
            move.quantity = part.quantity
            move.picked = True
            move._action_done()
            part.move_id = move

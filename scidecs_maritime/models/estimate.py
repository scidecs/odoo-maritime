# -*- coding: utf-8 -*-
"""Voyage estimate: what a cargo would earn per day before it is fixed."""
from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from .ship_mixin import copied_from, default_currency


class ShipEstimate(models.Model):
    _name = "ship.estimate"
    _description = "Voyage Estimate"
    _inherit = ["mail.thread", "mail.activity.mixin", "ship.mixin"]
    _order = "id desc"
    _check_company_auto = True
    _ship_sequence = "ship.estimate"
    _ship_deletable = ("draft", "lost")

    name = fields.Char(string="Reference", readonly=True, copy=False)
    vessel_id = fields.Many2one("ship.vessel", string="Vessel", required=True, ondelete="restrict", check_company=True)
    company_id = fields.Many2one(related="vessel_id.company_id", store=True, index=True, precompute=True)
    charterer_id = fields.Many2one("res.partner", string="Charterer")
    currency_id = fields.Many2one("res.currency", required=True, default=default_currency)
    cargo = fields.Char(string="Cargo")
    cargo_qty = fields.Float(string="Quantity (MT)")
    load_port_id = fields.Many2one("ship.port", string="Load Port")
    discharge_port_id = fields.Many2one("ship.port", string="Discharge Port")
    freight_basis = fields.Selection([("per_ton", "Per MT"), ("lumpsum", "Lump Sum")], string="Freight Basis", required=True, default="per_ton")
    freight_rate = fields.Monetary(string="Freight Rate")
    address_commission_pct = fields.Float(string="Address Commission (%)", default=2.5)
    brokerage_pct = fields.Float(string="Brokerage (%)", default=1.25)

    ballast_distance = fields.Float(string="Ballast Distance (nm)")
    laden_distance = fields.Float(string="Laden Distance (nm)")
    speed = fields.Float(string="Speed (kn)", compute=copied_from("speed", lambda r: r.vessel_id.service_speed, ["vessel_id"]), store=True, readonly=False, precompute=True)
    weather_pct = fields.Float(string="Weather Margin (%)", default=5.0)
    load_rate = fields.Float(string="Load Rate (MT/day)")
    discharge_rate = fields.Float(string="Discharge Rate (MT/day)")
    extra_port_days = fields.Float(string="Waiting and Turn Time (days)", default=2.0)
    sea_consumption = fields.Float(string="Fuel at Sea (MT/day)", compute=copied_from("sea_consumption", lambda r: r.vessel_id.sea_consumption, ["vessel_id"]), store=True, readonly=False, precompute=True)
    port_consumption = fields.Float(string="Fuel in Port (MT/day)", compute=copied_from("port_consumption", lambda r: r.vessel_id.port_consumption, ["vessel_id"]), store=True, readonly=False, precompute=True)
    fuel_price = fields.Monetary(string="Fuel Price per MT")
    port_costs = fields.Monetary(string="Port Costs")
    canal_costs = fields.Monetary(string="Canal Dues")
    other_costs = fields.Monetary(string="Other Costs")
    daily_cost = fields.Monetary(string="Vessel Cost per Day", help="Running cost or hire paid. Compared with the TCE.")

    sea_days = fields.Float(string="Sea Days", compute="_compute_result", store=True)
    port_days = fields.Float(string="Port Days", compute="_compute_result", store=True)
    total_days = fields.Float(string="Total Days", compute="_compute_result", store=True)
    fuel_qty = fields.Float(string="Fuel (MT)", compute="_compute_result", store=True)
    fuel_cost = fields.Monetary(string="Fuel Cost", compute="_compute_result", store=True)
    gross_freight = fields.Monetary(string="Gross Freight", compute="_compute_result", store=True)
    net_freight = fields.Monetary(string="Net Freight", compute="_compute_result", store=True)
    voyage_costs = fields.Monetary(string="Voyage Costs", compute="_compute_result", store=True)
    result = fields.Monetary(string="Voyage Result", compute="_compute_result", store=True)
    tce = fields.Monetary(string="TCE per Day", compute="_compute_result", store=True, tracking=True)
    margin = fields.Monetary(string="After Vessel Cost", compute="_compute_result", store=True)
    breakeven_rate = fields.Monetary(string="Break-Even Freight", compute="_compute_result", store=True,
                                     help="Freight, on the same basis, that just covers voyage costs and vessel cost.")
    state = fields.Selection([("draft", "Draft"), ("won", "Fixed"), ("lost", "Lost")], string="Status", default="draft",
                             required=True, readonly=True, copy=False, tracking=True)
    voyage_ids = fields.One2many("ship.voyage", "estimate_id", string="Voyages")

    @api.depends("ballast_distance", "laden_distance", "speed", "weather_pct", "load_rate", "discharge_rate", "extra_port_days",
                 "sea_consumption", "port_consumption", "fuel_price", "port_costs", "canal_costs", "other_costs", "daily_cost",
                 "cargo_qty", "freight_basis", "freight_rate", "address_commission_pct", "brokerage_pct")
    def _compute_result(self):
        for rec in self:
            distance = rec.ballast_distance + rec.laden_distance
            rec.sea_days = distance / (rec.speed * 24.0) * (1 + rec.weather_pct / 100.0) if rec.speed > 0 else 0.0
            rec.port_days = rec.extra_port_days + sum(rec.cargo_qty / rate for rate in (rec.load_rate, rec.discharge_rate) if rate > 0)
            rec.total_days = rec.sea_days + rec.port_days
            rec.fuel_qty = rec.sea_days * rec.sea_consumption + rec.port_days * rec.port_consumption
            rec.fuel_cost = rec.fuel_qty * rec.fuel_price
            units = rec.cargo_qty if rec.freight_basis == "per_ton" else 1.0
            keep = 1 - (rec.address_commission_pct + rec.brokerage_pct) / 100.0
            rec.gross_freight = units * rec.freight_rate
            rec.net_freight = rec.gross_freight * keep
            rec.voyage_costs = rec.fuel_cost + rec.port_costs + rec.canal_costs + rec.other_costs
            rec.result = rec.net_freight - rec.voyage_costs
            rec.tce = rec.result / rec.total_days if rec.total_days else 0.0
            rec.margin = rec.result - rec.daily_cost * rec.total_days
            rec.breakeven_rate = (rec.voyage_costs + rec.daily_cost * rec.total_days) / (units * keep) if units and keep > 0 else 0.0

    @api.constrains("cargo_qty", "freight_rate", "ballast_distance", "laden_distance", "speed", "weather_pct", "load_rate",
                    "discharge_rate", "extra_port_days", "sea_consumption", "port_consumption", "fuel_price", "port_costs",
                    "canal_costs", "other_costs", "daily_cost", "address_commission_pct", "brokerage_pct")
    def _check_numbers(self):
        for rec in self:
            if min(rec.cargo_qty, rec.freight_rate, rec.ballast_distance, rec.laden_distance, rec.speed, rec.weather_pct,
                   rec.load_rate, rec.discharge_rate, rec.extra_port_days, rec.sea_consumption, rec.port_consumption,
                   rec.fuel_price, rec.port_costs, rec.canal_costs, rec.other_costs, rec.daily_cost,
                   rec.address_commission_pct, rec.brokerage_pct) < 0:
                raise ValidationError(self.env._("Estimate figures can't be negative."))
            if rec.address_commission_pct + rec.brokerage_pct >= 100:
                raise ValidationError(self.env._("Commissions must stay below 100% together."))

    def action_create_voyage(self):
        self.ensure_one()
        if self.state != "draft":
            raise UserError(self.env._("%s is already fixed or lost.", self.name))
        if not self.total_days:
            raise UserError(self.env._("Enter distances and speed first: the estimate has no days yet."))
        voyage = self.env["ship.voyage"].create({
            "estimate_id": self.id, "vessel_id": self.vessel_id.id, "currency_id": self.currency_id.id,
            "charterer_id": self.charterer_id.id, "cargo": self.cargo, "cargo_qty": self.cargo_qty,
            "load_port_id": self.load_port_id.id, "discharge_port_id": self.discharge_port_id.id,
            "freight_basis": self.freight_basis, "freight_rate": self.freight_rate,
            "address_commission_pct": self.address_commission_pct, "brokerage_pct": self.brokerage_pct,
            "budget_result": self.result, "budget_tce": self.tce,
            "port_call_ids": [(0, 0, {"port_id": port.id, "purpose": purpose, "sequence": sequence})
                              for port, purpose, sequence in ((self.load_port_id, "load", 10), (self.discharge_port_id, "discharge", 20))
                              if port],
        })
        self.state = "won"
        return self._ship_open(voyage)

    def action_lost(self):
        if any(rec.state != "draft" for rec in self):
            raise UserError(self.env._("Only a draft estimate can be marked lost."))
        self.state = "lost"

    def action_draft(self):
        if any(v.state != "cancel" for v in self.voyage_ids):
            raise UserError(self.env._("This estimate already has a voyage."))
        self.state = "draft"

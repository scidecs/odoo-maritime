# -*- coding: utf-8 -*-
"""Made-up demo fleet. The IMO numbers start with zeros, which no real ship has."""
from datetime import datetime, time, timedelta

from odoo import api, fields, models

from . import compat


class ShipDemo(models.AbstractModel):
    _name = "ship.demo"
    _description = "Maritime demo data"

    @api.model
    def _load(self):
        env = self.env
        ref = lambda xmlid: env.ref("scidecs_maritime.%s" % xmlid)
        today = fields.Date.context_today(self)
        at = lambda days, hour=8: datetime.combine(today + timedelta(days=days), time(hour))
        partner = lambda name: env["res.partner"].create({"name": name, "is_company": True})
        grain, metals, broker = partner("Example Grain Trading"), partner("Sample Metals Shipping"), partner("Demo Chartering Brokers")
        owner, agent, bunkers = partner("Fictional Shipowners"), partner("Specimen Port Agency"), partner("Placeholder Bunkering")
        chandler = partner("Mock Ship Chandlers")

        vessel = env["ship.vessel"]
        aurora, borealis, cirrus = vessel.create([
            {"name": "Demo Aurora", "imo_number": "0000012", "vessel_type": "bulk", "dwt": 57000, "year_built": 2012, "service_speed": 13,
             "sea_consumption": 28, "port_consumption": 3, "flag_id": env.ref("base.sg").id, "gross_tonnage": 33000, "net_tonnage": 19000},
            {"name": "Demo Borealis", "imo_number": "0000024", "vessel_type": "bulk", "dwt": 32000, "year_built": 2016, "service_speed": 12.5,
             "sea_consumption": 20, "port_consumption": 2.5, "flag_id": env.ref("base.pa").id, "gross_tonnage": 20000, "net_tonnage": 11000},
            {"name": "Demo Cirrus", "imo_number": "0000036", "vessel_type": "general", "operation": "chartered_in", "dwt": 12500,
             "year_built": 2009, "service_speed": 12, "sea_consumption": 14, "port_consumption": 2, "flag_id": env.ref("base.lr").id},
        ])

        certificates = []
        for ship, offset in ((aurora, 20), (borealis, 400), (cirrus, 210)):
            for number, left in ((1, 0), (2, offset), (3, offset + 300), (5, offset + 500), (8, 150)):
                certificates.append({"vessel_id": ship.id, "type_id": ref("certificate_type_%s" % number).id, "number": "DEMO-%s%02d" % (ship.id, number),
                                     "expiry_date": today + timedelta(days=left) if left else False})
        certificates[-1]["expiry_date"] = today - timedelta(days=4)
        env["ship.certificate"].create(certificates)

        # A time charter out, on hire, with a confirmed statement and a late off-hire report
        charter = env["ship.charter"].create({
            "direction": "out", "charter_type": "time", "vessel_id": aurora.id, "partner_id": metals.id, "broker_id": broker.id,
            "hire_rate": 14250, "address_commission_pct": 3.75, "brokerage_pct": 1.25, "delivery_date": at(-24, 6),
            "delivery_port_id": ref("port_sgsin").id})
        charter.action_submit()
        charter.action_fix()
        charter.action_deliver()
        charter.action_next_statement()
        charter.statement_ids.action_confirm()
        charter.offhire_ids = [(0, 0, {"start_date": at(-15, 2), "end_date": at(-15, 21), "reason": "breakdown", "note": "Main engine fuel pump"})]
        charter.action_next_statement()

        hired = env["ship.charter"].create({
            "direction": "in", "charter_type": "trip", "vessel_id": cirrus.id, "partner_id": owner.id, "hire_rate": 7800,
            "address_commission_pct": 2.5, "demurrage_rate": 9000, "despatch_rate": 4500, "delivery_date": at(-9, 12)})
        hired.action_submit()
        hired.action_fix()
        hired.action_deliver()

        # Estimate to voyage
        estimate = env["ship.estimate"].create({
            "vessel_id": borealis.id, "charterer_id": grain.id, "cargo": "Wheat in bulk", "cargo_qty": 30000,
            "load_port_id": ref("port_usmsy").id, "discharge_port_id": ref("port_egpsd").id, "freight_rate": 38.5,
            "ballast_distance": 900, "laden_distance": 6300, "load_rate": 10000, "discharge_rate": 6000, "fuel_price": 590,
            "port_costs": 145000, "daily_cost": 6200})
        env["ship.estimate"].create({
            "vessel_id": aurora.id, "charterer_id": metals.id, "cargo": "Iron ore fines", "cargo_qty": 55000,
            "load_port_id": ref("port_auphe").id, "discharge_port_id": ref("port_cntao").id, "freight_rate": 11.2,
            "ballast_distance": 3500, "laden_distance": 3550, "load_rate": 25000, "discharge_rate": 20000, "fuel_price": 590,
            "port_costs": 160000, "daily_cost": 6800})
        estimate.action_create_voyage()
        voyage = estimate.sudo().voyage_ids
        voyage.write({"commenced": at(-16), "expected_end": at(13), "broker_id": broker.id, "bl_qty": 29850, "advance_pct": 95})
        load = voyage.port_call_ids.filtered(lambda c: c.purpose == "load")
        load.write({"arrived": at(-13, 4), "nor_tendered": at(-13, 5), "berthed": at(-12, 10), "ops_start": at(-12, 14),
                    "ops_end": at(-7, 9), "departed": at(-7, 16), "cargo_qty": 29850})
        (voyage.port_call_ids - load).eta = at(9)
        voyage.action_commence()
        for vals in (
                {"kind": "lift", "quantity": 850, "price": 588, "date": at(-16, 9), "supplier_id": bunkers.id, "port_id": ref("port_ushou").id},
                {"kind": "use", "quantity": 61.4, "date": at(-13, 4)}, {"kind": "use", "quantity": 15.2, "date": at(-7, 16)},
                {"kind": "use", "quantity": 142.8, "date": at(-1, 12)}):
            env["ship.bunker"].create({"vessel_id": borealis.id, "voyage_id": voyage.id, **vals}).action_confirm()
        env["ship.port.cost"].create({
            "voyage_id": voyage.id, "port_call_id": load.id, "agent_id": agent.id, "line_ids": [
                (0, 0, {"product_id": ref("product_port_dues").id, "proforma": 48000, "final": 47350}),
                (0, 0, {"product_id": ref("product_pilotage").id, "proforma": 21000, "final": 23900}),
                (0, 0, {"product_id": ref("product_agency").id, "proforma": 4500, "final": 4500})]}).action_final()
        laytime = env["ship.laytime"].create({
            "voyage_id": voyage.id, "port_call_id": load.id, "cargo_rate": 10000, "demurrage_rate": 15000, "despatch_rate": 7500,
            "line_ids": [
                (0, 0, {"start_date": at(-13, 17), "end_date": at(-12, 14), "name": "Waiting for berth after notice time"}),
                (0, 0, {"start_date": at(-12, 14), "end_date": at(-10, 6), "name": "Loading"}),
                (0, 0, {"start_date": at(-10, 6), "end_date": at(-10, 22), "name": "Rain, loading stopped", "count_pct": 0}),
                (0, 0, {"start_date": at(-10, 22), "end_date": at(-7, 9), "name": "Loading to completion"})]})
        laytime.action_submit()

        # Crew
        for index, (name, rank, ship, on, off) in enumerate((
                ("Alex Demo", 1, aurora, -140, 30), ("Robin Sample", 5, aurora, -200, -5), ("Kim Example", 2, borealis, -60, 100),
                ("Sam Specimen", 1, borealis, -75, 90), ("Jo Placeholder", 9, cirrus, -9, 150))):
            employee = env["hr.employee"].create({"name": name})
            assignment = env["ship.crew.assignment"].create({
                "employee_id": employee.id, "rank_id": ref("rank_%s" % rank).id, "vessel_id": ship.id,
                "sign_on": today + timedelta(days=on), "planned_sign_off": today + timedelta(days=off)})
            assignment.action_sign_on()
            env["ship.certificate"].create({"employee_id": employee.id, "type_id": ref("certificate_type_12").id,
                                            "number": "DEMO-MED-%s" % index, "expiry_date": today + timedelta(days=45 + 70 * index)})

        # Machinery, plans, spares
        for ship, hours in ((aurora, 41250), (borealis, 28910)):
            engine, generator = env["maintenance.equipment"].create([
                {"name": "Main Engine", "ship_vessel_id": ship.id, "serial_no": "DEMO-ME-%s" % ship.id},
                {"name": "Auxiliary Generator 1", "ship_vessel_id": ship.id, "serial_no": "DEMO-AE-%s" % ship.id}])
            env["ship.running.hours"].create([
                {"equipment_id": engine.id, "date": today - timedelta(days=30), "hours": hours - 560},
                {"equipment_id": engine.id, "date": today, "hours": hours},
                {"equipment_id": generator.id, "date": today, "hours": hours / 2}])
            env["ship.maintenance.plan"].create([
                {"name": "Overhaul exhaust valves", "equipment_id": engine.id, "interval_hours": 8000, "last_hours": hours - 7950, "last_date": today - timedelta(days=420)},
                {"name": "Replace lube oil filters", "equipment_id": generator.id, "interval_hours": 2000, "last_hours": hours / 2 - 900, "last_date": today - timedelta(days=80)},
                {"name": "Test safety trips", "equipment_id": engine.id, "interval_months": 3, "last_date": today - timedelta(days=96)}])
        env["ship.maintenance.plan"]._cron_create_jobs()
        supplier = {"seller_ids": [(0, 0, {"partner_id": chandler.id, "price": 85})]}
        spares = env["product.product"].create([
            {"name": name, **compat.STOCKED_VALS, "standard_price": cost, **supplier}
            for name, cost in (("Lube Oil Filter Element", 85), ("Exhaust Valve Spindle", 1900), ("Fuel Pump Plunger", 640))])
        for ship, stock in ((aurora, (6, 1, 0)), (borealis, (12, 2, 3))):
            store = ship._ship_store()
            for product, quantity, minimum in zip(spares, stock, (8, 1, 2)):
                env["ship.spare"].create({"vessel_id": ship.id, "product_id": product.id, "min_qty": minimum, "max_qty": minimum * 2})
                if quantity:
                    env["stock.quant"]._update_available_quantity(product, store, quantity)
        env["ship.spare"].search([("vessel_id", "=", aurora.id)]).action_request()

        env["ship.budget"].create({"vessel_id": aurora.id, "line_ids": [
            (0, 0, {"category_id": ref("cost_category_%s" % number).id, "daily_amount": amount})
            for number, amount in ((1, 3100), (2, 420), (3, 510), (4, 1150), (5, 690), (6, 380))]})
        return True

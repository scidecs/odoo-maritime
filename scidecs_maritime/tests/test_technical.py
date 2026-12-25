# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from ..models import compat
from .common import ShipCommon


@tagged("post_install", "-at_install")
class TestTechnical(ShipCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["maintenance.team"].create({"name": "Fleet", "company_id": cls.company.id})
        cls.engine = cls.env["maintenance.equipment"].create({"name": "Engine", "ship_vessel_id": cls.vessel.id})
        cls.spare = cls.env["product.product"].create({
            "name": "Filter", **compat.STOCKED_VALS, "standard_price": 10,
            "seller_ids": [(0, 0, {"partner_id": cls.partner_b.id, "price": 12})]})
        cls.onboard = cls.make_user("tech_onboard", "onboard", vessels=cls.vessel)
        cls.technical = cls.make_user("tech_office", "technical")

    def _reading(self, hours, days=0):
        return self.env["ship.running.hours"].create({"equipment_id": self.engine.id, "hours": hours, "date": self.today - timedelta(days=days)})

    def _plan(self, **vals):
        return self.env["ship.maintenance.plan"].create({"name": "Job", "equipment_id": self.engine.id, **vals})

    def _jobs(self, plan):
        return self.env["maintenance.request"].search([("ship_plan_id", "=", plan.id)])

    def test_hours_plan_raises_one_job_and_rolls_forward(self):
        plan = self._plan(interval_hours=1000, lead_hours=50)
        self._reading(900)
        self.env["ship.maintenance.plan"]._cron_create_jobs()
        self.assertFalse(self._jobs(plan))
        self._reading(960)
        self.assertEqual(plan.status, "due")
        self.env["ship.maintenance.plan"]._cron_create_jobs()
        self.env["ship.maintenance.plan"]._cron_create_jobs()
        job = self._jobs(plan)
        self.assertEqual(len(job), 1)
        self.assertEqual(job.ship_vessel_id, self.vessel)
        self.assertEqual(self.vessel.open_job_count, 1)
        with self.assertRaises(UserError):
            plan.action_create_job()
        self._reading(1010)
        self.assertEqual(plan.status, "overdue")
        compat.set_request_done(job.with_user(self.onboard))
        self.assertEqual((plan.last_hours, plan.next_hours, plan.status), (1010, 2010, "ok"))
        self.assertEqual(plan.last_date, self.today)
        self.vessel.invalidate_recordset()
        self.assertEqual(self.vessel.open_job_count, 0)

    def test_month_plan(self):
        plan = self._plan(interval_months=1, last_date=self.today - timedelta(days=60))
        self.assertEqual(plan.status, "overdue")
        self.env["ship.maintenance.plan"]._cron_create_jobs()
        compat.set_request_done(self._jobs(plan))
        self.assertEqual(plan.status, "ok")

    def test_bad_input(self):
        with self.assertRaises(ValidationError):
            self._plan()
        self._reading(500, days=5)
        with self.assertRaises(ValidationError):
            self._reading(400)
        with self.assertRaises(ValidationError):
            self._plan(interval_months=1, equipment_id=self.env["maintenance.equipment"].create({"name": "Ashore"}).id)

    def test_request_to_purchase_to_store_to_job(self):
        spare = self.env["ship.spare"].create({"vessel_id": self.vessel.id, "product_id": self.spare.id, "min_qty": 4, "max_qty": 6})
        self.assertEqual((spare.on_hand, spare.shortage), (0, 6))
        self.assertEqual(self.vessel.spare_short_count, 1)
        request = self.env["ship.requisition"].with_user(self.onboard).browse(spare.with_user(self.onboard).action_request()["res_id"])
        request.action_submit()
        with self.assertRaises(AccessError):
            request.write({"state": "approved"})
        request.with_user(self.technical).action_approve()
        with self.assertRaises(UserError):
            request.sudo(False).with_user(self.env.user).line_ids = [(5, 0, 0)]
        order = self.env["purchase.order"].browse(request.with_user(self.env.user).action_create_rfq()["res_id"])
        self.assertEqual((order.partner_id, order.ship_vessel_id, order.order_line.product_qty), (self.partner_b, self.vessel, 6))
        key = next(iter(order.order_line.analytic_distribution))
        self.assertIn(str(self.vessel.analytic_account_id.id), key.split(","))
        order.button_confirm()
        moves = order.order_line.move_ids
        self.assertEqual(moves.location_dest_id, self.vessel.stock_location_id)
        moves.quantity = 6
        moves.picked = True
        moves._action_done()
        spare.invalidate_recordset()
        self.assertEqual((spare.on_hand, spare.shortage), (6, 0))

        job = self.env["maintenance.request"].with_user(self.onboard).create({"name": "Change filter", "equipment_id": self.engine.id})
        self.assertEqual(job.ship_vessel_id, self.vessel)
        job.ship_part_ids = [(0, 0, {"product_id": self.spare.id, "quantity": 7})]
        with self.assertRaises(UserError):
            compat.set_request_done(job)
        job.ship_part_ids.quantity = 2
        compat.set_request_done(job)
        self.assertTrue(job.ship_part_ids.taken)
        spare.invalidate_recordset()
        self.assertEqual(spare.on_hand, 4)
        with self.assertRaises(UserError):
            job.ship_part_ids.quantity = 1

    def test_purchase_bill_reaches_the_vessel_result(self):
        voyage = self.make_voyage()
        order = self.env["purchase.order"].create({
            "partner_id": self.partner_b.id, "ship_vessel_id": self.vessel.id, "ship_voyage_id": voyage.id,
            "order_line": [(0, 0, {"product_id": self.env.ref("scidecs_maritime.product_agency").id, "product_qty": 1, "price_unit": 300})]})
        order.button_confirm()
        bill = self.env["account.move"].browse(order.action_create_invoice()["res_id"])
        self.assertEqual((bill.ship_vessel_id, bill.ship_voyage_id), (self.vessel, voyage))
        self.post(bill)
        self.assertEqual(self.vessel.posted_cost, 300)
        self.assertEqual(voyage.posted_cost, 300)

    def test_ordinary_purchase_is_untouched(self):
        order = self.env["purchase.order"].create({
            "partner_id": self.partner_b.id, "order_line": [(0, 0, {"product_id": self.spare.id, "product_qty": 1, "price_unit": 1})]})
        self.assertFalse(order.order_line.analytic_distribution)
        order.button_confirm()
        self.assertEqual(order.order_line.move_ids.location_dest_id, order.picking_type_id.default_location_dest_id)

    def test_own_request_needs_someone_else(self):
        request = self.env["ship.requisition"].with_user(self.technical).create({
            "vessel_id": self.vessel.id, "line_ids": [(0, 0, {"product_id": self.spare.id, "quantity": 1})]})
        request.action_submit()
        with self.assertRaises(UserError):
            request.action_approve()

    def test_jobs_and_equipment_of_other_vessels_stay_hidden(self):
        other = self.env["maintenance.equipment"].create({"name": "Other engine", "ship_vessel_id": self.vessel2.id})
        job = self.env["maintenance.request"].create({"name": "Other job", "equipment_id": other.id})
        equipment = self.env["maintenance.equipment"].with_user(self.onboard).search([])
        self.assertIn(self.engine, equipment)
        self.assertNotIn(other, equipment)
        self.assertNotIn(job, self.env["maintenance.request"].with_user(self.onboard).search([]))

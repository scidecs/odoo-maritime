# -*- coding: utf-8 -*-
from datetime import timedelta

from psycopg2 import IntegrityError

from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from .common import M, ShipCommon


@tagged("post_install", "-at_install")
class TestVesselCrew(ShipCommon):

    def test_vessel_basics(self):
        self.assertTrue(self.vessel.analytic_account_id)
        self.vessel.name = "Renamed"
        self.assertEqual(self.vessel.analytic_account_id.name, "Renamed")
        for wrong in ("1234568", "123", "ABCDEFG"):
            with self.assertRaises(ValidationError):
                self.vessel2.imo_number = wrong
        with mute_logger("odoo.sql_db"), self.assertRaises(IntegrityError):
            self.vessel2.imo_number = "0000012"
            self.env.flush_all()

    def test_empty_vessel_reads_everywhere(self):
        vessel = self.vessel2
        self.assertFalse(vessel.current_voyage_id)
        self.assertEqual((vessel.certificate_alert_count, vessel.open_job_count, vessel.crew_count, vessel.spare_short_count, vessel.posted_result), (0,) * 5)
        new = self.env["ship.vessel"].new({"name": "New"})
        self.assertFalse(new.current_voyage_id)

    def test_distribution_keeps_other_plans(self):
        voyage = self.make_voyage()
        plan = self.env["account.analytic.plan"].sudo().create({"name": "Departments"})
        department = self.env["account.analytic.account"].sudo().create({"name": "Fleet", "plan_id": plan.id})
        result = self.vessel._ship_distribution(voyage, {str(department.id): 60, "%s" % self.vessel2.analytic_account_id.id: 40})
        tail = "%s,%s" % (self.vessel.analytic_account_id.id, voyage.analytic_account_id.id)
        self.assertEqual(result, {"%s,%s" % (department.id, tail): 60, tail: 40})

    def test_certificate_dates_reminder_and_renewal(self):
        kind = self.env.ref(M + "certificate_type_2")
        cert = self.env["ship.certificate"].create({"vessel_id": self.vessel.id, "type_id": kind.id, "expiry_date": self.today + timedelta(days=30)})
        later = self.env["ship.certificate"].create({"vessel_id": self.vessel.id, "type_id": kind.id, "expiry_date": self.today + timedelta(days=300)})
        gone = self.env["ship.certificate"].create({"vessel_id": self.vessel.id, "type_id": kind.id, "expiry_date": self.today - timedelta(days=1)})
        never = self.env["ship.certificate"].create({"vessel_id": self.vessel.id, "type_id": self.env.ref(M + "certificate_type_1").id})
        self.assertEqual([c.status for c in (cert, later, gone, never)], ["due", "valid", "expired", "valid"])
        Cert = self.env["ship.certificate"]
        mine = [("vessel_id", "=", self.vessel.id)]
        self.assertEqual(Cert.search(mine + [("status", "=", "valid")]), later | never)
        self.assertEqual(Cert.search(mine + [("status", "in", ["due", "expired"])]), cert | gone)
        self.assertEqual(Cert.search(mine + [("status", "!=", "expired")]), cert | later | never)
        self.assertEqual(self.vessel.certificate_alert_count, 2)
        Cert._cron_remind()
        Cert._cron_remind()
        self.assertEqual(len(cert.activity_ids), 1)
        self.assertFalse(later.activity_ids)
        cert.write({"issue_date": self.today, "expiry_date": self.today + timedelta(days=700)})
        self.assertFalse(cert.activity_ids)
        with self.assertRaises(ValidationError):
            cert.expiry_date = self.today - timedelta(days=9)
        with self.assertRaises(ValidationError):
            Cert.create({"type_id": kind.id})

    def test_crew_one_vessel_at_a_time(self):
        employee = self.env["hr.employee"].create({"name": "Seafarer"})
        rank = self.env.ref(M + "rank_1")
        Assignment = self.env["ship.crew.assignment"]
        first = Assignment.create({"employee_id": employee.id, "rank_id": rank.id, "vessel_id": self.vessel.id, "sign_on": self.today - timedelta(days=9),
                                   "planned_sign_off": self.today - timedelta(days=1)})
        first.action_sign_on()
        self.assertEqual((first.sea_days, first.overdue, self.vessel.crew_count), (10, True, 1))
        second = Assignment.create({"employee_id": employee.id, "rank_id": rank.id, "vessel_id": self.vessel2.id, "sign_on": self.today})
        with self.assertRaises(ValidationError):
            second.action_sign_on()
        first.action_sign_off()
        second.action_sign_on()
        self.assertEqual(employee.ship_sea_days, 11)
        with self.assertRaises(UserError):
            first.unlink()
        with self.assertRaises(ValidationError):
            Assignment.create({"employee_id": employee.id, "rank_id": rank.id, "vessel_id": self.vessel.id, "sign_on": self.today,
                               "sign_off": self.today - timedelta(days=1)})

    def test_budget_against_posted_cost(self):
        expense = self.company_data["default_account_expense"]
        category = self.env.ref(M + "cost_category_1")
        category.account_ids = expense
        with self.assertRaises(ValidationError):
            self.env.ref(M + "cost_category_2").account_ids = expense
        budget = self.env["ship.budget"].create({
            "vessel_id": self.vessel.id, "date_from": self.today - timedelta(days=9), "date_to": self.today + timedelta(days=10),
            "line_ids": [(0, 0, {"category_id": category.id, "daily_amount": 100})]})
        bill = self.env["account.move"].create({
            "move_type": "in_invoice", "partner_id": self.partner_b.id, "invoice_date": self.today, "invoice_line_ids": [
                (0, 0, {"name": "Crew", "quantity": 1, "price_unit": 700, "account_id": expense.id, "tax_ids": [(5, 0, 0)],
                        "analytic_distribution": self.vessel._ship_distribution()}),
                (0, 0, {"name": "Other", "quantity": 1, "price_unit": 50, "account_id": self.company_data["default_account_expense"].copy().id,
                        "tax_ids": [(5, 0, 0)], "analytic_distribution": self.vessel._ship_distribution()})]})
        self.assertEqual(budget.actual_total, 0, "Drafts don't count")
        year = self.env["ship.budget"].new({"vessel_id": self.vessel.id, "date_from": "2026-01-01", "date_to": "2026-12-31"})
        self.assertEqual(year.with_context(lang="en_US").display_name, "Test One, 1 Jan 2026 - 31 Dec 2026")
        bill.action_post()
        budget.invalidate_recordset()
        budget.line_ids.invalidate_recordset()
        self.assertEqual((budget.days, budget.budget_to_date, budget.actual_total, budget.unmapped_cost), (20, 1000, 700, 50))
        self.assertEqual(budget.line_ids.variance, 300)
        with self.assertRaises(ValidationError):
            budget.copy()
        budget.action_approve()
        with self.assertRaises(UserError):
            budget.date_to = self.today

    def test_demo_fleet_loads(self):
        self.vessel.imo_number = False
        self.env.flush_all()
        self.assertTrue(self.env["ship.demo"].sudo()._load())
        self.assertEqual(self.env["ship.vessel"].search_count([("name", "like", "Demo ")]), 3)

    def test_usage_counts_only(self):
        self.make_voyage()
        stats = self.env["ship.usage"]._stats()
        self.assertGreaterEqual(stats["vessels"], 2)
        for value in stats.values():
            self.assertTrue(isinstance(value, int) or all(isinstance(v, int) for v in value.values()))

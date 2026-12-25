# -*- coding: utf-8 -*-
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from .common import ShipCommon, dt


@tagged("post_install", "-at_install")
class TestAccess(ShipCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.onboard = cls.make_user("ship_onboard", "onboard", vessels=cls.vessel)
        cls.nobody = cls.make_user("ship_unassigned", "onboard")
        cls.external = cls.make_user("ship_external", "shipmanager", vessels=cls.vessel2)
        cls.office = cls.make_user("ship_office", "office")
        cls.chartering = cls.make_user("ship_chartering", "chartering")
        cls.finance = cls.make_user("ship_finance", "finance")
        cls.technical = cls.make_user("ship_technical", "technical")
        cls.crewing = cls.make_user("ship_crewing", "crewing")
        cls.plain = cls.make_user("ship_plain", "base.group_user")

    def test_on_board_user_sees_assigned_vessels_only(self):
        voyage, other = self.make_voyage(), self.make_voyage(vessel_id=self.vessel2.id)
        Vessel, Voyage = self.env["ship.vessel"], self.env["ship.voyage"]
        self.assertEqual(Vessel.with_user(self.onboard).search([]), self.vessel)
        self.assertEqual(Voyage.with_user(self.onboard).search([]), voyage)
        self.assertFalse(Vessel.with_user(self.nobody).search([]), "No vessel assigned means no vessel")
        self.assertEqual(Vessel.with_user(self.external).search([]), self.vessel2)
        with self.assertRaises(AccessError):
            other.with_user(self.onboard).read(["name"])
        with self.assertRaises(AccessError):
            self.env["ship.bunker"].with_user(self.onboard).create({"vessel_id": self.vessel2.id, "quantity": 1})
        self.env["ship.bunker"].with_user(self.onboard).create({"vessel_id": self.vessel.id, "voyage_id": voyage.id, "quantity": 1})

    def test_assignment_change_works_at_once(self):
        Vessel = self.env["ship.vessel"].with_user(self.nobody)
        self.assertFalse(Vessel.search([]))
        self.vessel.user_ids = [(4, self.nobody.id)]
        self.assertEqual(Vessel.search([]), self.vessel)
        self.vessel.user_ids = [(3, self.nobody.id)]
        self.assertFalse(Vessel.search([]))
        with self.assertRaises(AccessError):
            self.vessel.with_user(self.technical).user_ids = [(4, self.nobody.id)]

    def test_no_rates_on_board_or_in_the_office(self):
        voyage = self.make_voyage()
        for user in (self.onboard, self.office, self.technical):
            fields = self.env["ship.voyage"].with_user(user).fields_get()
            for name in ("freight_rate", "gross_freight", "result", "tce", "charter_id", "budget_result", "posted_revenue"):
                self.assertNotIn(name, fields)
            with self.assertRaises(AccessError):
                voyage.with_user(user).read(["freight_rate"])
            for model in ("ship.charter", "ship.hire", "ship.estimate", "ship.port.cost", "ship.laytime"):
                with self.assertRaises(AccessError):
                    self.env[model].with_user(user).search([])
            self.assertNotIn("price", self.env["ship.bunker"].with_user(user).fields_get())
        self.assertIn("freight_rate", self.env["ship.voyage"].with_user(self.chartering).fields_get())

    def test_plain_employee_sees_nothing(self):
        for model in ("ship.vessel", "ship.voyage", "ship.certificate", "ship.crew.assignment", "ship.charter"):
            with self.assertRaises(AccessError):
                self.env[model].with_user(self.plain).search([])

    def test_only_a_manager_approves_a_charter(self):
        charter = self.make_charter(deliver=False)
        charter.with_user(self.chartering).action_submit()
        with self.assertRaises(AccessError):
            charter.with_user(self.chartering).action_fix()
        with self.assertRaises(AccessError):
            charter.with_user(self.chartering).write({"state": "fixed"})
        with self.assertRaises(AccessError):
            self.env["ship.charter"].with_user(self.chartering).create({
                "vessel_id": self.vessel.id, "partner_id": self.partner_a.id, "hire_rate": 1, "state": "fixed"})
        charter.action_fix()
        self.assertEqual(charter.state, "fixed")

    def test_chartering_works_and_finance_invoices(self):
        charter = self.make_charter()
        statement = self.env["ship.hire"].browse(charter.with_user(self.chartering).action_next_statement()["res_id"])
        statement.with_user(self.chartering).action_confirm()
        with self.assertRaises(AccessError):
            statement.with_user(self.chartering).action_create_invoice()
        invoice = self.move_of(statement.with_user(self.finance).action_create_invoice())
        invoice.with_user(self.finance).invoice_date = self.today
        invoice.with_user(self.finance).action_post()
        self.assertEqual(self.vessel.with_user(self.finance).posted_revenue, 146250)
        self.assertEqual(statement.with_user(self.chartering).invoice_status, "posted")

    def test_crew_certificates_for_crewing_only(self):
        employee = self.env["hr.employee"].create({"name": "Seafarer"})
        kind = self.env.ref("scidecs_maritime.certificate_type_12")
        medical = self.env["ship.certificate"].create({"employee_id": employee.id, "type_id": kind.id})
        for user in (self.onboard, self.office, self.chartering):
            self.assertNotIn(medical, self.env["ship.certificate"].with_user(user).search([]))
        self.assertIn(medical, self.env["ship.certificate"].with_user(self.crewing).search([]))

    def test_forms_open_for_every_role(self):
        self.make_voyage()
        for user in (self.onboard, self.external, self.office, self.chartering, self.finance, self.technical, self.crewing):
            for model in ("ship.vessel", "ship.voyage", "ship.bunker", "ship.certificate", "ship.crew.assignment", "ship.requisition", "ship.spare"):
                Model = self.env[model].with_user(user)
                views = Model.get_views([(False, "tree"), (False, "search")] + ([(False, "form")] if model != "ship.spare" else []))
                shown = views["models"][model]
                shown = shown["fields"] if "fields" in shown else shown  # a plain list of names until Odoo 17
                Model.search([]).read([f for f in shown if f in Model.fields_get()])

    def test_multi_company(self):
        other = self.env["res.company"].sudo().create({"name": "Other Shipping"})
        user = self.make_user("ship_other", "manager", company=other)
        voyage, charter = self.make_voyage(), self.make_charter()
        statement = self.next_statement(charter)
        statement.line_ids = [(0, 0, {"name": "Item", "amount": 1})]
        for record in (self.vessel, voyage, charter, statement, statement.line_ids):
            Model = record.with_user(user)
            self.assertNotIn(record, Model.search([]))
            with self.assertRaises(AccessError):
                Model.read(["display_name"])
        # The same IMO number may be on file in another company, without telling anyone
        vessel = self.env["ship.vessel"].with_user(user).create({"name": "Same Ship", "imo_number": "0000012", "company_id": other.id})
        self.assertEqual(vessel.sudo().analytic_account_id.company_id, other)
        with self.assertRaises(UserError):
            self.env["ship.voyage"].sudo().create({"vessel_id": vessel.id, "charter_id": charter.id})

    def test_on_board_confirms_bunkers_without_seeing_prices(self):
        voyage = self.make_voyage()
        self.env["ship.bunker"].create({"vessel_id": self.vessel.id, "voyage_id": voyage.id, "kind": "lift", "quantity": 100, "price": 500,
                                        "currency_id": self.currency.id, "date": dt("2026-01-01 00:00")}).action_confirm()
        log = self.env["ship.bunker"].with_user(self.onboard).create({
            "vessel_id": self.vessel.id, "voyage_id": voyage.id, "kind": "use", "quantity": 10, "date": dt("2026-01-02 00:00")})
        log.action_confirm()
        self.assertEqual(log.rob_after, 90)
        self.assertEqual(log.sudo().used_value, 5000)

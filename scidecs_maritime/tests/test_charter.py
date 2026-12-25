# -*- coding: utf-8 -*-
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from .common import ShipCommon, dt


@tagged("post_install", "-at_install")
class TestCharter(ShipCommon):

    def test_hire_statement_and_invoice(self):
        charter = self.make_charter()
        self.env["ship.offhire"].create({"charter_id": charter.id, "start_date": dt("2026-01-05 00:00"), "end_date": dt("2026-01-05 12:00")})
        statement = self.next_statement(charter)
        self.assertAlmostEqual(statement.days, 15)
        self.assertEqual(statement.gross_hire, 150000)
        self.assertEqual(statement.offhire_amount, 5000)
        self.assertEqual(statement.commission_amount, 3625)
        self.assertEqual(statement.net_hire, 141375)
        self.assertEqual(statement.brokerage_amount, 1812.5)
        self.assertEqual((statement.offhire_shown, statement.commission_shown), (-5000, -3625), "Deductions show a minus sign")
        with self.assertRaises(UserError):
            statement.action_create_invoice()
        statement.action_confirm()
        invoice = self.move_of(statement.action_create_invoice())
        self.assertEqual(invoice.move_type, "out_invoice")
        self.assertEqual(invoice.partner_id, self.partner_a)
        self.assertAlmostEqual(invoice.amount_untaxed, 141375)
        with self.assertRaises(UserError):
            statement.action_create_invoice()
        with self.assertRaises(UserError):
            statement.action_cancel()
        self.post(invoice)
        self.assertEqual(statement.invoice_status, "posted")
        self.assertEqual(self.vessel.posted_revenue, 141375)
        bill = self.post(self.move_of(statement.action_create_broker_bill()))
        self.assertEqual((bill.partner_id, bill.amount_untaxed), (self.partner_b, 1812.5))
        self.vessel.invalidate_recordset()
        self.assertEqual(self.vessel.posted_cost, 1812.5)
        self.assertEqual(self.vessel.posted_result, 141375 - 1812.5)

    def test_confirmed_statement_is_locked(self):
        charter = self.make_charter()
        event = self.env["ship.offhire"].create({"charter_id": charter.id, "start_date": dt("2026-01-05 00:00"), "end_date": dt("2026-01-05 12:00")})
        statement = self.next_statement(charter)
        statement.action_confirm()
        with self.assertRaises(UserError):
            statement.daily_rate = 1
        with self.assertRaises(UserError):
            event.end_date = dt("2026-01-06 12:00")
        with self.assertRaises(UserError):
            event.unlink()
        with self.assertRaises(UserError):
            charter.hire_rate = 1
        with self.assertRaises(UserError):
            statement.unlink()

    def test_late_offhire_goes_to_next_statement(self):
        charter = self.make_charter()
        self.next_statement(charter).action_confirm()
        event = self.env["ship.offhire"].create({"charter_id": charter.id, "start_date": dt("2026-01-03 00:00"), "end_date": dt("2026-01-04 00:00")})
        self.assertEqual(charter.unsettled_offhire, 24)
        second = self.next_statement(charter)
        self.assertEqual(second.period_start, dt("2026-01-16 00:00"))
        self.assertEqual(event.statement_id, second)
        self.assertEqual(second.offhire_amount, 10000)

    def test_final_statement_gives_credit(self):
        charter = self.make_charter()
        self.next_statement(charter).action_confirm()
        charter.redelivery_date = dt("2026-01-14 00:00")
        charter.action_redeliver()
        final = self.next_statement(charter)
        self.assertTrue(final.is_final)
        self.assertEqual(final.net_hire, -19500)
        final.action_confirm()
        credit = self.move_of(final.action_create_invoice())
        self.assertEqual(credit.move_type, "out_refund")
        self.assertAlmostEqual(credit.amount_untaxed, 19500)
        with self.assertRaises(UserError):
            charter.action_next_statement()
        charter.action_close()

    def test_charter_in_makes_bills_and_items_are_added(self):
        charter = self.make_charter(direction="in")
        statement = self.next_statement(charter)
        statement.line_ids = [(0, 0, {"name": "Bunkers on delivery", "amount": 20000})]
        self.assertEqual(statement.net_hire, 150000 - 3750 + 20000)
        statement.action_confirm()
        bill = self.move_of(statement.action_create_invoice())
        self.assertEqual(bill.move_type, "in_invoice")
        self.assertAlmostEqual(bill.amount_untaxed, 166250)
        with self.assertRaises(UserError):
            statement.action_create_broker_bill()

    def test_bad_input(self):
        charter = self.make_charter()
        self.next_statement(charter)
        with self.assertRaises(ValidationError):
            self.env["ship.hire"].create({"charter_id": charter.id, "period_start": dt("2026-01-10 00:00"), "period_end": dt("2026-01-20 00:00")})
        with self.assertRaises(ValidationError):
            self.env["ship.hire"].create({"charter_id": charter.id, "period_start": dt("2026-03-10 00:00"), "period_end": dt("2026-03-01 00:00")})
        self.env["ship.offhire"].create({"charter_id": charter.id, "start_date": dt("2026-02-01 00:00")})
        with self.assertRaises(ValidationError):
            self.env["ship.offhire"].create({"charter_id": charter.id, "start_date": dt("2026-02-02 00:00"), "end_date": dt("2026-02-03 00:00")})
        with self.assertRaises(ValidationError):
            self.env["ship.offhire"].create({"charter_id": charter.id, "start_date": dt("2025-12-01 00:00"), "end_date": dt("2025-12-02 00:00")})
        with self.assertRaises(ValidationError):
            self.make_charter(deliver=False, address_commission_pct=120)
        with self.assertRaises(UserError):
            self.make_charter(deliver=False, hire_rate=0).action_submit()

    def test_cancelled_statement_frees_offhire_and_period(self):
        charter = self.make_charter()
        event = self.env["ship.offhire"].create({"charter_id": charter.id, "start_date": dt("2026-01-05 00:00"), "end_date": dt("2026-01-05 12:00")})
        self.next_statement(charter).action_cancel()
        self.assertFalse(event.statement_id)
        again = self.next_statement(charter)
        self.assertEqual(again.period_start, dt("2026-01-01 00:00"))
        self.assertEqual(event.statement_id, again)

    def test_report(self):
        charter = self.make_charter()
        self.env["ship.offhire"].create({"charter_id": charter.id, "start_date": dt("2026-01-05 00:00"), "end_date": dt("2026-01-05 12:00")})
        statement = self.next_statement(charter)
        html = self.env["ir.actions.report"]._render_qweb_html("scidecs_maritime.report_hire", statement.ids)[0].decode()
        self.assertIn("Test One", html)
        self.assertIn("141,375.00", html)

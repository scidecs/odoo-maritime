# -*- coding: utf-8 -*-
from datetime import date

from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from .common import M, ShipCommon, dt


@tagged("post_install", "-at_install")
class TestVoyage(ShipCommon):

    def test_estimate_to_voyage(self):
        estimate = self.env["ship.estimate"].create({
            "vessel_id": self.vessel.id, "charterer_id": self.partner_a.id, "currency_id": self.currency.id, "cargo_qty": 10000,
            "freight_rate": 50, "address_commission_pct": 2.5, "brokerage_pct": 2.5, "ballast_distance": 480, "laden_distance": 1920,
            "weather_pct": 0, "load_rate": 5000, "discharge_rate": 5000, "extra_port_days": 1, "fuel_price": 500, "port_costs": 60000,
            "daily_cost": 5000, "load_port_id": self.port_a.id, "discharge_port_id": self.port_b.id})
        # 2400 nm at 10 kn = 10 days; 2 + 2 + 1 = 5 days in port; fuel 10 x 20 + 5 x 2 = 210 MT = 105,000
        self.assertEqual((estimate.sea_days, estimate.port_days, estimate.fuel_cost), (10, 5, 105000))
        self.assertAlmostEqual(estimate.result, 475000 - 165000)
        self.assertAlmostEqual(estimate.tce, 310000 / 15, 1)
        self.assertAlmostEqual(estimate.breakeven_rate, (165000 + 75000) / 9500, 1)
        voyage = self.env["ship.voyage"].browse(estimate.action_create_voyage()["res_id"])
        self.assertEqual(voyage.gross_freight, 500000)
        self.assertEqual(voyage.port_call_ids.mapped("purpose"), ["load", "discharge"])
        self.assertAlmostEqual(voyage.budget_result, 310000)
        self.assertTrue(voyage.analytic_account_id)
        with self.assertRaises(UserError):
            estimate.action_create_voyage()
        with self.assertRaises(UserError):
            estimate.action_draft()

    def test_freight_in_two_invoices_then_posted_result(self):
        voyage = self.make_voyage(advance_pct=95)
        first = self.post(self.move_of(voyage.action_create_freight_invoice()))
        self.assertAlmostEqual(first.amount_untaxed, 95000 * 0.975)
        voyage.bl_qty = 990
        second = self.post(self.move_of(voyage.action_create_freight_invoice()))
        self.assertAlmostEqual(second.amount_untaxed, 4000 * 0.975)
        with self.assertRaises(UserError):
            voyage.action_create_freight_invoice()
        self.post(self.move_of(voyage.action_create_broker_bill()))
        voyage.invalidate_recordset()
        self.assertAlmostEqual(voyage.posted_revenue, 99000 * 0.975)
        self.assertAlmostEqual(voyage.posted_cost, 990)
        with self.assertRaises(UserError):
            voyage.action_cancel()

    def test_less_cargo_than_invoiced_gives_credit(self):
        voyage = self.make_voyage()
        self.post(self.move_of(voyage.action_create_freight_invoice()))
        voyage.bl_qty = 900
        credit = self.move_of(voyage.action_create_freight_invoice())
        self.assertEqual(credit.move_type, "out_refund")
        self.assertAlmostEqual(credit.amount_untaxed, 9750)

    def test_one_voyage_at_a_time_and_chronology(self):
        first, second = self.make_voyage(commenced=dt("2026-01-01 00:00")), self.make_voyage()
        first.action_commence()
        with self.assertRaises(UserError):
            second.action_commence()
        self.assertEqual(self.vessel.current_voyage_id, first)
        with self.assertRaises(ValidationError):
            first.port_call_ids = [(0, 0, {"port_id": self.port_a.id, "arrived": dt("2026-01-03 00:00"), "departed": dt("2026-01-02 00:00")})]
        with self.assertRaises(ValidationError):
            first.completed = dt("2025-12-01 00:00")

    def test_voyage_charter_passes_terms(self):
        charter = self.make_charter(deliver=False, charter_type="voyage", hire_rate=0, freight_basis="lumpsum", freight_rate=400000, demurrage_rate=9000)
        voyage = self.env["ship.voyage"].create({"vessel_id": self.vessel.id, "charter_id": charter.id, "currency_id": self.currency.id})
        self.assertEqual((voyage.charterer_id, voyage.gross_freight), (self.partner_a, 400000))
        with self.assertRaises(ValidationError):
            self.env["ship.voyage"].create({"vessel_id": self.vessel2.id, "charter_id": charter.id})

    # ------------------------------------------------------------------ bunkers
    def _bunker(self, voyage, **vals):
        log = self.env["ship.bunker"].create({"vessel_id": self.vessel.id, "voyage_id": voyage.id, "currency_id": self.currency.id, **vals})
        log.action_confirm()
        return log

    def test_bunkers_average_and_never_negative(self):
        voyage = self.make_voyage()
        self._bunker(voyage, kind="lift", quantity=100, price=500, date=dt("2026-01-01 00:00"))
        self._bunker(voyage, kind="lift", quantity=100, price=600, date=dt("2026-01-02 00:00"))
        use = self._bunker(voyage, kind="use", quantity=50, date=dt("2026-01-03 00:00"))
        self.assertEqual((use.rob_after, use.used_value), (150, 27500))
        self.assertEqual(voyage.bunker_cost, 27500)
        with self.assertRaises(ValidationError):
            self._bunker(voyage, kind="use", quantity=151, date=dt("2026-01-04 00:00"))
        with self.assertRaises(ValidationError):  # earlier use would leave too little for the one already confirmed
            self._bunker(voyage, kind="use", quantity=170, date=dt("2026-01-02 12:00"))
        rest = self._bunker(voyage, kind="use", quantity=150, date=dt("2026-01-05 00:00"))
        self.assertEqual((rest.rob_after, rest.used_value), (0, 82500))
        with self.assertRaises(UserError):
            self._bunker(voyage, kind="lift", quantity=10, date=dt("2026-01-06 00:00"))

    def test_survey_loss_shows_a_minus_and_changes_nothing_else(self):
        voyage = self.make_voyage()
        lift = self._bunker(voyage, kind="lift", quantity=100, price=500, date=dt("2026-01-01 00:00"))
        loss = self._bunker(voyage, kind="survey", quantity=-10, date=dt("2026-01-02 00:00"))
        gain = self._bunker(voyage, kind="survey", quantity=4, date=dt("2026-01-03 00:00"))
        use = self._bunker(voyage, kind="use", quantity=20, date=dt("2026-01-04 00:00"))
        self.assertEqual((lift | loss | gain | use).sorted("date").mapped("shown_value"), [50000, -5000, 2000, 10000])
        self.assertEqual((loss.used_value, loss.rob_after), (5000, 90))
        self.assertEqual((use.used_value, voyage.bunker_cost), (10000, 10000), "Average price and voyage cost stay the same")
        use.action_draft()
        loss.action_draft()
        self.assertEqual(loss.shown_value, 0)

    def test_result_tab_shows_costs_with_a_minus(self):
        voyage = self.make_voyage(other_cost=300)
        self._bunker(voyage, kind="lift", quantity=100, price=500, date=dt("2026-01-01 00:00"))
        self._bunker(voyage, kind="use", quantity=10, date=dt("2026-01-02 00:00"))
        self.env["ship.port.cost"].create({
            "voyage_id": voyage.id, "port_id": self.port_a.id, "agent_id": self.partner_b.id,
            "line_ids": [(0, 0, {"product_id": self.env.ref(M + "product_port_dues").id, "proforma": 1000})]})
        shown = (voyage.commission_shown, voyage.brokerage_shown, voyage.bunker_cost_shown, voyage.port_cost_shown)
        self.assertEqual(shown, (-2500, -1000, -5000, -1000))
        self.assertAlmostEqual(voyage.gross_freight + sum(shown) - voyage.other_cost, voyage.result)

    def test_bunker_accounting_both_ways(self):
        voyage = self.make_voyage()
        lift = self._bunker(voyage, kind="lift", quantity=100, price=500, date=dt("2026-01-01 00:00"), supplier_id=self.partner_b.id)
        use = self._bunker(voyage, kind="use", quantity=40, date=dt("2026-01-03 00:00"))
        with self.assertRaises(UserError):
            use.action_post_use()
        stock = self.company_data["default_account_assets"].copy({"account_type": "asset_current", "name": "Fuel stock"})
        self.company.sudo().ship_bunker_account_id = stock
        self.post(self.move_of(lift.action_create_bill()))
        voyage.invalidate_recordset()
        self.assertEqual(voyage.posted_cost, 0, "Fuel in stock is not a cost yet")
        use.action_post_use()
        voyage.invalidate_recordset()
        self.assertEqual(voyage.posted_cost, 20000)
        with self.assertRaises(UserError):
            use.action_post_use()
        with self.assertRaises(UserError):
            use.action_draft()

    def test_port_costs(self):
        voyage = self.make_voyage()
        cost = self.env["ship.port.cost"].create({
            "voyage_id": voyage.id, "port_id": self.port_a.id, "agent_id": self.partner_b.id,
            "line_ids": [(0, 0, {"product_id": self.env.ref(M + "product_port_dues").id, "proforma": 1000})]})
        self.assertEqual(voyage.port_cost, 1000)
        with self.assertRaises(UserError):
            cost.action_final()
        cost.line_ids.final = 1200
        cost.action_final()
        self.assertEqual(voyage.port_cost, 1200)
        with self.assertRaises(UserError):
            cost.line_ids = [(5, 0, 0)]
        self.post(self.move_of(cost.action_create_bill()))
        voyage.invalidate_recordset()
        self.assertEqual(voyage.posted_cost, 1200)
        with self.assertRaises(UserError):
            cost.action_draft()

    # ------------------------------------------------------------------ laytime
    def _laytime(self, voyage, **vals):
        return self.env["ship.laytime"].create({
            "voyage_id": voyage.id, "allowed_hours": 72, "demurrage_rate": 12000, "despatch_rate": 6000, "line_ids": [
                (0, 0, {"start_date": dt("2026-01-01 00:00"), "end_date": dt("2026-01-03 00:00"), "name": "Loading"}),
                (0, 0, {"start_date": dt("2026-01-03 00:00"), "end_date": dt("2026-01-04 00:00"), "name": "Rain", "count_pct": 0}),
                (0, 0, {"start_date": dt("2026-01-04 00:00"), "end_date": dt("2026-01-06 00:00"), "name": "Loading"}),
                (0, 0, {"start_date": dt("2026-01-06 00:00"), "end_date": dt("2026-01-06 10:00"), "name": "Rain", "count_pct": 0})], **vals})

    def test_demurrage_of_a_spot_voyage(self):
        """No charter record: the charterer named on the voyage is billed."""
        voyage = self.make_voyage()
        laytime = self._laytime(voyage)
        self.assertEqual((laytime.result, laytime.balance_hours, laytime.amount), ("demurrage", 34, 17000))
        self.assertEqual(laytime.partner_id, self.partner_a)
        laytime.action_submit()
        laytime.agreed_amount = 15000
        laytime.action_agree()
        self.assertEqual(voyage.laytime_amount, 15000)
        invoice = self.move_of(laytime.action_create_invoice())
        self.assertEqual((invoice.move_type, invoice.partner_id, invoice.amount_untaxed), ("out_invoice", self.partner_a, 15000))
        with self.assertRaises(UserError):
            laytime.action_create_invoice()
        with self.assertRaises(UserError):
            laytime.agreed_amount = 1

    def test_laytime_without_once_rule_and_despatch(self):
        voyage = self.make_voyage()
        self.assertEqual(self._laytime(voyage, once_on_demurrage=False).balance_hours, 24)
        saved = self._laytime(voyage, allowed_hours=120)
        self.assertEqual((saved.result, saved.balance_hours, saved.amount), ("despatch", -24, 6000))
        saved.action_submit()
        saved.action_agree()
        self.assertEqual(self.move_of(saved.action_create_invoice()).move_type, "out_refund")
        self.assertEqual(voyage.laytime_amount, -6000)

    def test_laytime_with_the_owner(self):
        charter = self.make_charter(direction="in", partner_id=self.partner_b.id, demurrage_rate=9000)
        voyage = self.make_voyage(charter_in_id=charter.id)
        laytime = self._laytime(voyage, side="owner")
        self.assertEqual(laytime.partner_id, self.partner_b)
        laytime.action_submit()
        laytime.action_agree()
        self.assertEqual(self.move_of(laytime.action_create_invoice()).move_type, "in_invoice")
        self.assertLess(voyage.laytime_amount, 0)

    def test_laytime_bad_input(self):
        voyage = self.make_voyage(charterer_id=False)
        laytime = self._laytime(voyage)
        with self.assertRaises(UserError):
            laytime.action_submit()
        with self.assertRaises(ValidationError):
            laytime.line_ids = [(0, 0, {"start_date": dt("2026-01-05 00:00"), "end_date": dt("2026-01-07 00:00"), "name": "Overlap"})]
        self.assertTrue(self.env["ir.actions.report"]._render_qweb_html("scidecs_maritime.report_laytime", laytime.ids)[0])

    def test_time_bar_reminder_once(self):
        laytime = self._laytime(self.make_voyage(), time_bar_days=1)
        self.env["ship.laytime"]._cron_time_bar()
        self.env["ship.laytime"]._cron_time_bar()
        self.assertEqual(len(laytime.activity_ids), 1)

    # ------------------------------------------------------------------ cut-off
    def _cutoff(self, day):
        accounts = self.company_data
        self.company.sudo().write({
            "ship_accrued_account_id": accounts["default_account_assets"].copy({"account_type": "asset_current", "name": "Accrued"}).id,
            "ship_deferred_account_id": accounts["default_account_assets"].copy({"account_type": "liability_current", "name": "Deferred"}).id})
        return self.env["ship.cutoff"].create({"date": day})

    def test_cutoff_accrues_open_voyage_and_reverses(self):
        voyage = self.make_voyage(commenced=dt("2026-01-22 00:00"), expected_end=dt("2026-02-11 00:00"))
        voyage.action_commence()
        cutoff = self._cutoff(date(2026, 1, 31))
        cutoff.action_compute()
        self.assertEqual(cutoff.line_ids.earned, 48750)  # 10 of 20 days of 97,500
        moves = self.env["account.move"].search(cutoff.action_post()["domain"], order="date")
        self.assertEqual(moves.mapped("date"), [date(2026, 1, 31), date(2026, 2, 1)])
        self.assertEqual(set(moves.mapped("state")), {"posted"})
        lines = self.env["account.analytic.line"].search([("account_id", "=", voyage.vessel_id.analytic_account_id.id)]) \
            if "account_id" in self.env["account.analytic.line"]._fields else self.env["account.analytic.line"]
        accrued = self.company.ship_accrued_account_id
        self.assertEqual(moves[0].line_ids.filtered(lambda l: l.account_id == accrued).debit, 48750)
        self.assertEqual(moves[1].line_ids.filtered(lambda l: l.account_id == accrued).credit, 48750)
        self.assertFalse(lines.filtered(lambda l: l.general_account_id == accrued))
        voyage.invalidate_recordset()
        self.assertEqual(voyage.posted_revenue, 0, "Accrual and reversal cancel out over both months")
        with self.assertRaises(UserError):
            self.env["ship.cutoff"].create({"date": date(2026, 1, 31)}).action_post()

    def test_cutoff_defers_what_is_invoiced_early(self):
        voyage = self.make_voyage(commenced=dt("2026-01-22 00:00"), expected_end=dt("2026-02-11 00:00"))
        voyage.action_commence()
        self.post(self.move_of(voyage.action_create_freight_invoice()), date(2026, 1, 25))
        charter = self.make_charter(vessel_id=self.vessel2.id, delivery_date=dt("2026-01-27 00:00"), billing_days=10)
        statement = self.next_statement(charter)
        statement.action_confirm()
        self.post(self.move_of(statement.action_create_invoice()), date(2026, 1, 27))
        cutoff = self._cutoff(date(2026, 1, 31))
        cutoff.action_compute()
        self.assertEqual(sorted(cutoff.line_ids.mapped("gap")), [-48750, -48750])
        moves = self.env["account.move"].search(cutoff.action_post()["domain"], order="date")
        deferred = self.company.ship_deferred_account_id
        self.assertEqual(sum(moves[0].line_ids.filtered(lambda l: l.account_id == deferred).mapped("credit")), 97500)

    def test_cutoff_needs_an_expected_end(self):
        voyage = self.make_voyage(commenced=dt("2026-01-22 00:00"))
        voyage.action_commence()
        cutoff = self._cutoff(date(2026, 1, 31))
        with self.assertRaises(UserError):
            cutoff.action_compute()
        voyage.expected_end = dt("2026-01-30 00:00")
        with self.assertRaises(UserError):
            cutoff.action_compute()

    def test_foreign_currency_voyage(self):
        foreign = self.env["res.currency"].sudo().with_context(active_test=False).search([("name", "=", "GBP")], limit=1)
        foreign.active = True
        self.env["res.currency.rate"].sudo().create({"currency_id": foreign.id, "name": "2026-01-01", "rate": 0.5, "company_id": self.company.id})
        voyage = self.make_voyage(currency_id=foreign.id)
        self.post(self.move_of(voyage.action_create_freight_invoice()), date(2026, 1, 25))
        voyage.invalidate_recordset()
        self.assertAlmostEqual(voyage.posted_revenue, 195000)

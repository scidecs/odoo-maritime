# -*- coding: utf-8 -*-
from datetime import datetime

from odoo import fields
from odoo.tests import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon

M = "scidecs_maritime."


def dt(text):
    return datetime.strptime(text, "%Y-%m-%d %H:%M")


def groups_field(env):
    return "group_ids" if "group_ids" in env["res.users"]._fields else "groups_id"


@tagged("post_install", "-at_install")
class ShipCommon(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        env.user.sudo().write({groups_field(env): [(4, env.ref(x).id) for x in (
            M + "group_ship_manager", "purchase.group_purchase_user", "stock.group_stock_user")]})
        cls.company = cls.company_data["company"]
        cls.currency = cls.company.currency_id
        cls.vessel = env["ship.vessel"].create({"name": "Test One", "imo_number": "0000012", "service_speed": 10,
                                                "sea_consumption": 20, "port_consumption": 2})
        cls.vessel2 = env["ship.vessel"].create({"name": "Test Two"})
        cls.port_a, cls.port_b = env.ref(M + "port_sgsin"), env.ref(M + "port_nlrtm")
        cls.today = fields.Date.today()

    @classmethod
    def make_user(cls, login, *groups, company=None, vessels=None):
        company = company or cls.company
        return cls.env["res.users"].sudo().with_context(no_reset_password=True).create({
            "name": login, "login": login, "email": login + "@example.com", "company_id": company.id, "company_ids": [(6, 0, company.ids)],
            groups_field(cls.env): [(6, 0, [cls.env.ref(g if "." in g else M + "group_ship_" + g).id for g in groups])],
            "ship_vessel_ids": [(6, 0, vessels.ids if vessels else [])]})

    def make_charter(self, deliver=True, **vals):
        charter = self.env["ship.charter"].create({
            "direction": "out", "charter_type": "time", "vessel_id": self.vessel.id, "partner_id": self.partner_a.id,
            "broker_id": self.partner_b.id, "currency_id": self.currency.id, "hire_rate": 10000, "billing_days": 15,
            "address_commission_pct": 2.5, "brokerage_pct": 1.25, "delivery_date": dt("2026-01-01 00:00"), **vals})
        if deliver:
            charter.action_submit()
            charter.action_fix()
            charter.action_deliver()
        return charter

    def next_statement(self, charter):
        return self.env["ship.hire"].browse(charter.action_next_statement()["res_id"])

    def make_voyage(self, **vals):
        return self.env["ship.voyage"].create({
            "vessel_id": self.vessel.id, "charterer_id": self.partner_a.id, "currency_id": self.currency.id, "cargo_qty": 1000,
            "freight_rate": 100, "address_commission_pct": 2.5, "brokerage_pct": 1.0, "broker_id": self.partner_b.id, **vals})

    def move_of(self, action):
        return self.env["account.move"].browse(action["res_id"])

    def post(self, move, date=None):
        if date:
            move.write({"invoice_date": date, "date": date})
        elif not move.invoice_date:
            move.invoice_date = self.today
        move.action_post()
        return move

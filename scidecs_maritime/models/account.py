# -*- coding: utf-8 -*-
"""Links from accounting documents to vessels and voyages, and the maritime settings of a company."""
from odoo import _
from odoo import fields, models
from odoo.exceptions import UserError



class AccountMove(models.Model):
    _inherit = "account.move"

    ship_kind = fields.Selection(
        [("hire", "Hire"), ("freight", "Freight"), ("brokerage", "Brokerage"), ("port", "Port Costs"), ("bunker", "Bunkers"),
         ("laytime", "Demurrage or Despatch"), ("purchase", "Purchase"), ("cutoff", "Revenue Cut-Off")],
        string="Maritime Document", readonly=True, copy=False)
    ship_vessel_id = fields.Many2one("ship.vessel", string="Vessel", readonly=True, copy=False, index="btree_not_null")
    ship_voyage_id = fields.Many2one("ship.voyage", string="Voyage", readonly=True, copy=False, index="btree_not_null")
    ship_hire_id = fields.Many2one("ship.hire", readonly=True, copy=False, index="btree_not_null", string="Hire Statement")
    ship_port_cost_id = fields.Many2one("ship.port.cost", readonly=True, copy=False, index="btree_not_null", string="Port Cost Account")
    ship_bunker_id = fields.Many2one("ship.bunker", readonly=True, copy=False, index="btree_not_null", string="Bunker Entry")
    ship_laytime_id = fields.Many2one("ship.laytime", readonly=True, copy=False, index="btree_not_null", string="Laytime")
    ship_base_amount = fields.Monetary(string="Gross Freight Invoiced", readonly=True, copy=False)


class ResCompany(models.Model):
    _inherit = "res.company"

    ship_bunker_account_id = fields.Many2one("account.account", string="Fuel Stock Account", check_company=True)
    ship_accrued_account_id = fields.Many2one("account.account", string="Accrued Revenue Account", check_company=True)
    ship_deferred_account_id = fields.Many2one("account.account", string="Deferred Revenue Account", check_company=True)
    ship_journal_id = fields.Many2one("account.journal", string="Maritime Journal", check_company=True)

    def _ship_journal(self):
        self.ensure_one()
        journal = self.ship_journal_id or self.env["account.journal"].search(
            [("type", "=", "general"), ("company_id", "=", self.id)], limit=1)
        if not journal:
            raise UserError(_("Choose a journal in Maritime settings, or install a chart of accounts first."))
        return journal


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    ship_bunker_account_id = fields.Many2one(related="company_id.ship_bunker_account_id", readonly=False,
                                             domain="[('account_type', '=', 'asset_current')]")
    ship_accrued_account_id = fields.Many2one(related="company_id.ship_accrued_account_id", readonly=False,
                                              domain="[('account_type', 'in', ('asset_current', 'asset_prepayments'))]")
    ship_deferred_account_id = fields.Many2one(related="company_id.ship_deferred_account_id", readonly=False,
                                               domain="[('account_type', '=', 'liability_current')]")
    ship_journal_id = fields.Many2one(related="company_id.ship_journal_id", readonly=False, domain="[('type', '=', 'general')]")

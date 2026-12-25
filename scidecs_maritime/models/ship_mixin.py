# -*- coding: utf-8 -*-
"""Shared behaviour of the app's documents: numbering, locking, approval rights and invoicing."""
from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

MODULE = "scidecs_maritime"
# Who may see rates, freight and costs.
COMMERCIAL = "%s.group_ship_chartering,%s.group_ship_finance" % (MODULE, MODULE)
ACCOUNTING = "account.group_account_readonly,account.group_account_invoice"


def default_currency(record):
    """Shipping is mostly priced in US dollars: use it when it is active, else the company currency."""
    usd = record.env.ref("base.USD", raise_if_not_found=False)
    return usd if usd and usd.active else record.env.company.currency_id


def copied_from(name, get_source, depends, fallback=False):
    """Compute of one field that follows ``get_source(record)`` and otherwise keeps what was typed.

    One method per field: on Odoo 20 a shared one is skipped as soon as one of its fields is given on creation.
    """
    @api.depends(*depends)
    def compute(self):
        for rec in self:
            rec[name] = get_source(rec) or rec[name] or fallback
    return compute


class ShipMixin(models.AbstractModel):
    _name = "ship.mixin"
    _description = "Maritime document"

    _ship_sequence = None          # ir.sequence code that fills ``name``
    _ship_locked_states = ()       # in these states ...
    _ship_locked_fields = ()       # ... these fields can't change any more
    _ship_approval = {}            # {state: (groups that may set it)}
    _ship_deletable = ("draft", "cancel")

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if self._ship_sequence and not vals.get("name"):
                company = self.env["res.company"].browse(vals.get("company_id")) or self.env.company
                vals["name"] = self.env["ir.sequence"].with_company(company).next_by_code(self._ship_sequence)
            if vals.get("state"):
                self._ship_check_approval(vals["state"])
        return super().create(vals_list)

    def write(self, vals):
        if vals.get("state"):
            self._ship_check_approval(vals["state"])
        blocked = set(self._ship_locked_fields) & set(vals)
        if blocked and self._ship_locked_states:
            for rec in self:
                if rec.state in self._ship_locked_states:
                    raise UserError(self.env._(
                        "%(name)s is no longer a draft, so %(fields)s can't be changed. Set it back to draft or cancel it first.",
                        name=rec.display_name, fields=", ".join(sorted(self._fields[f].string for f in blocked))))
        return super().write(vals)

    def _ship_check_approval(self, state):
        groups = self._ship_approval.get(state)
        if groups and not self.env.su and not any(self.env.user.has_group(g) for g in groups):
            raise AccessError(self.env._("You are not allowed to approve this document. Ask a Maritime manager."))

    @api.ondelete(at_uninstall=False)
    def _ship_unlink_only_draft(self):
        if "state" not in self._fields:
            return
        for rec in self:
            if rec.state not in self._ship_deletable:
                raise UserError(self.env._("%s is no longer a draft. Cancel it instead of deleting it.", rec.display_name))

    # ------------------------------------------------------------------ invoicing
    @api.model
    def _ship_product(self, xmlid):
        product = self.env.ref("%s.%s" % (MODULE, xmlid), raise_if_not_found=False)
        if not product or not product.active:
            raise UserError(self.env._(
                "The service product '%s' of this app was deleted or archived. Restore it or upgrade the app.", xmlid))
        return product

    @api.model
    def _ship_active_moves(self, moves):
        """Invoices that still count: not cancelled and not fully reversed."""
        return moves.filtered(lambda m: m.state != "cancel" and m.payment_state != "reversed")

    def _ship_create_move(self, kind, move_type, partner, currency, lines, vessel, voyage=None, extra=None):
        """Create one draft invoice or bill. ``lines``: (product, label, quantity, price[, account])."""
        self.ensure_one()
        if not partner:
            raise UserError(self.env._("%s has nobody to invoice. Fill in the customer or supplier first.", self.display_name))
        analytic = vessel._ship_distribution(voyage)
        commands = []
        for product, label, quantity, price, *account in lines:
            vals = {"product_id": product.id, "name": label, "quantity": quantity, "price_unit": price}
            if account and account[0]:  # a balance-sheet account: no vessel result yet
                vals["account_id"] = account[0].id
            else:
                vals["analytic_distribution"] = analytic
            commands.append((0, 0, vals))
        values = {
            "move_type": move_type,
            "partner_id": partner.id,
            "currency_id": currency.id,
            "company_id": self.company_id.id,
            "invoice_origin": self.display_name,
            "ship_kind": kind,
            "ship_vessel_id": vessel.id,
            "ship_voyage_id": voyage.id if voyage else False,
            "invoice_line_ids": commands,
            **(extra or {}),
        }
        if move_type in ("in_invoice", "in_refund"):
            values["invoice_date"] = fields.Date.context_today(self)
        return self.env["account.move"].with_company(self.company_id).create(values)

    def _ship_open(self, records, name=None):
        """Action that shows one record as a form, several as a list."""
        action = {
            "type": "ir.actions.act_window",
            "name": name or records._description,
            "res_model": records._name,
            "view_mode": "list,form",
            "domain": [("id", "in", records.ids)],
        }
        if len(records) == 1:
            action.update(view_mode="form", res_id=records.id)
        return action

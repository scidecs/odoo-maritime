# -*- coding: utf-8 -*-
"""Certificates of vessels and seafarers, with one reminder per expiry date."""
from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import ValidationError


class ShipCertificateType(models.Model):
    _name = "ship.certificate.type"
    _description = "Certificate Type"
    _order = "sequence, name"

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    used_for = fields.Selection([("vessel", "Vessel"), ("crew", "Seafarer")], string="For", required=True, default="vessel")
    validity_months = fields.Integer(string="Usual Validity (months)", help="Proposes the expiry date. 0: no proposal.")
    alert_days = fields.Integer(string="Remind Before (days)", default=60, required=True)
    active = fields.Boolean(default=True)

    @api.constrains("validity_months", "alert_days")
    def _check_numbers(self):
        if any(t.validity_months < 0 or t.alert_days < 0 for t in self):
            raise ValidationError(self.env._("Months and days can't be negative."))


class ShipCertificate(models.Model):
    _name = "ship.certificate"
    _description = "Certificate"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "expiry_date, id"
    _check_company_auto = True

    type_id = fields.Many2one("ship.certificate.type", string="Certificate", required=True, ondelete="restrict", tracking=True)
    number = fields.Char(string="Number", tracking=True)
    vessel_id = fields.Many2one("ship.vessel", string="Vessel", ondelete="cascade", index=True, check_company=True)
    employee_id = fields.Many2one("hr.employee", string="Seafarer", ondelete="cascade", index=True, check_company=True,
                                  groups="scidecs_maritime.group_ship_crewing")
    company_id = fields.Many2one("res.company", string="Company", required=True, index=True,
                                 compute="_compute_company_id", store=True, precompute=True)
    issuer = fields.Char(string="Issued By")
    issue_date = fields.Date(string="Issued On", tracking=True)
    expiry_date = fields.Date(string="Expires On", tracking=True, compute="_compute_expiry_date", store=True, readonly=False,
                              help="Leave empty for a certificate that doesn't expire.")
    alert_date = fields.Date(string="Remind From", compute="_compute_alert_date", store=True)
    status = fields.Selection([("valid", "Valid"), ("due", "Due Soon"), ("expired", "Expired")], string="Status",
                              compute="_compute_status", search="_search_status")
    days_left = fields.Integer(string="Days Left", compute="_compute_status")
    responsible_id = fields.Many2one("res.users", string="Responsible", default=lambda self: self.env.user,
                                     domain="[('share', '=', False)]")
    reminded_for = fields.Date(readonly=True, copy=False)
    note = fields.Text(string="Notes")
    active = fields.Boolean(default=True)

    @api.depends("type_id", "vessel_id", "number")
    def _compute_display_name(self):
        for cert in self:
            holder = cert.vessel_id.name or cert.sudo().employee_id.name
            cert.display_name = " - ".join(p for p in (cert.type_id.name, holder, cert.number) if p)

    @api.depends("vessel_id", "employee_id")
    def _compute_company_id(self):
        for cert in self:
            cert.company_id = (cert.vessel_id.company_id or cert.sudo().employee_id.company_id
                               or cert.company_id or self.env.company)

    @api.depends("issue_date", "type_id")
    def _compute_expiry_date(self):
        for cert in self:
            if cert.issue_date and cert.type_id.validity_months:
                cert.expiry_date = cert.issue_date + relativedelta(months=cert.type_id.validity_months, days=-1)
            else:
                cert.expiry_date = cert.expiry_date

    @api.depends("expiry_date", "type_id.alert_days")
    def _compute_alert_date(self):
        for cert in self:
            cert.alert_date = cert.expiry_date and cert.expiry_date - relativedelta(days=cert.type_id.alert_days)

    @api.depends("expiry_date", "alert_date")
    @api.depends_context("tz")
    def _compute_status(self):
        today = fields.Date.context_today(self)
        for cert in self:
            cert.days_left = (cert.expiry_date - today).days if cert.expiry_date else 0
            if not cert.expiry_date or cert.alert_date > today:
                cert.status = "valid"
            else:
                cert.status = "expired" if cert.expiry_date < today else "due"

    @api.model
    def _search_status(self, operator, value):
        values = [value] if isinstance(value, str) else list(value or [])
        if operator in ("!=", "not in"):
            values = [v for v in ("valid", "due", "expired") if v not in values]
        today = fields.Date.context_today(self)
        parts = {
            "valid": ["|", ("expiry_date", "=", False), ("alert_date", ">", today)],
            "due": ["&", ("alert_date", "<=", today), ("expiry_date", ">=", today)],
            "expired": [("expiry_date", "<", today)],
        }
        domains = [parts[v] for v in values if v in parts]
        if not domains:
            return [("id", "=", 0)]
        return ["|"] * (len(domains) - 1) + [leaf for domain in domains for leaf in domain]

    @api.constrains("vessel_id", "employee_id", "type_id")
    def _check_holder(self):
        for cert in self.sudo():
            if bool(cert.vessel_id) == bool(cert.employee_id):
                raise ValidationError(self.env._("A certificate belongs to one vessel or one seafarer."))

    @api.constrains("issue_date", "expiry_date")
    def _check_dates(self):
        for cert in self:
            if cert.issue_date and cert.expiry_date and cert.expiry_date < cert.issue_date:
                raise ValidationError(self.env._("A certificate can't expire before it is issued."))

    def write(self, vals):
        res = super().write(vals)
        if "expiry_date" in vals or "issue_date" in vals or vals.get("active") is False:
            # Renewed or withdrawn: the reminder this app created is no longer needed.
            self.filtered(lambda c: c.reminded_for and (not c.active or c.reminded_for != c.expiry_date))._drop_reminders()
        return res

    def _drop_reminders(self):
        kind = self.env.ref("scidecs_maritime.activity_type_certificate", raise_if_not_found=False)
        if kind:
            self.sudo().activity_ids.filtered(lambda a: a.activity_type_id == kind).unlink()

    @api.model
    def _cron_remind(self):
        """One to-do per certificate and expiry date, for the responsible person."""
        today = fields.Date.context_today(self)
        for cert in self.search([("alert_date", "<=", today)]):
            if cert.reminded_for == cert.expiry_date:
                continue
            user = cert.responsible_id if cert.responsible_id.active else cert.create_uid
            if not user.active or cert.company_id not in user.company_ids:
                user = self.env.ref("base.user_admin")
            cert.activity_schedule(
                "scidecs_maritime.activity_type_certificate", date_deadline=cert.expiry_date,
                summary=self.env._("Renew: %s", cert.display_name), user_id=user.id)
            cert.reminded_for = cert.expiry_date

#!/usr/bin/env python3
"""Write the access files of all series from the one table below, so they can't drift apart.

Odoo 18 and 19 read ir.model.access.csv and ir_rule_data.xml, Odoo 20 reads ir.access.csv.
"""
import csv, pathlib
from xml.sax.saxutils import escape
MODULE = "scidecs_maritime"
SEC = pathlib.Path(__file__).resolve().parent.parent / MODULE / "security"
G = {k: "group_ship_" + v for k, v in dict(O="onboard", S="shipmanager", F="office", C="chartering", T="technical",
                                           W="crewing", A="finance", M="manager").items()}
# Office is implied by chartering, technical, crewing and finance; manager implies all of these; ship manager implies on board.
RIGHTS = {
    "ship.port": dict(O="r", F="r", C="crud", T="crud", M="crud"),
    "ship.vessel": dict(O="r", F="r", C="cru", T="cru", M="crud"),
    "ship.certificate.type": dict(O="r", F="r", T="crud", W="crud"),
    "ship.certificate": dict(O="r", S="cru", F="r", T="crud", W="crud"),
    "ship.charter": dict(C="crud", A="r"),
    "ship.offhire": dict(C="crud", A="r"),
    "ship.hire": dict(C="crud", A="cru"),
    "ship.hire.line": dict(C="crud", A="crud"),
    "ship.estimate": dict(C="crud"),
    "ship.voyage": dict(O="r", F="r", C="crud", A="ru"),
    "ship.port.call": dict(O="cru", F="r", C="crud"),
    "ship.port.cost": dict(C="crud", A="crud"),
    "ship.port.cost.line": dict(C="crud", A="crud"),
    "ship.bunker": dict(O="crud", F="r", C="crud", T="crud", A="ru"),
    "ship.laytime": dict(C="crud", A="r"),
    "ship.laytime.line": dict(C="crud", A="r"),
    "ship.rank": dict(O="r", F="r", W="crud"),
    "ship.crew.assignment": dict(O="r", F="r", W="crud"),
    "ship.running.hours": dict(O="cru", F="r", T="crud"),
    "ship.maintenance.plan": dict(O="r", S="cru", F="r", T="crud"),
    "ship.request.part": dict(O="crud", F="r", T="crud"),
    "ship.spare": dict(O="r", S="cru", F="r", T="crud"),
    "ship.requisition": dict(O="crud", F="r", T="crud"),
    "ship.requisition.line": dict(O="crud", F="r", T="crud"),
    "ship.cost.category": dict(T="r", A="crud", M="crud"),
    "ship.budget": dict(T="r", A="crud", M="crud"),
    "ship.budget.line": dict(T="r", A="crud", M="crud"),
    "ship.cutoff": dict(A="crud"),
    "ship.cutoff.line": dict(A="crud"),
}
COMPANY = "[('%scompany_id', 'in', company_ids)]"
PARENT = {"ship.hire.line": "statement_id.", "ship.port.cost.line": "account_id.", "ship.laytime.line": "laytime_id."}
NO_COMPANY = {"ship.port", "ship.certificate.type", "ship.rank", "ship.cost.category", "ship.cutoff", "ship.cutoff.line"}
OWN = "[('%s', 'in', user.ship_vessel_ids.ids)] if user.ship_restricted else [(1, '=', 1)]"
BY_VESSEL = ["ship.voyage", "ship.port.call", "ship.bunker", "ship.crew.assignment", "ship.running.hours", "ship.maintenance.plan",
             "ship.request.part", "ship.spare", "ship.requisition", "ship.requisition.line"]
# (id, name, model, group or None, operations, domain). Without a group the rule narrows what everybody may do.
RULES = [("rule_%s_company" % m.replace(".", "_"), m + ": multi-company", m, None, "crud", COMPANY % PARENT.get(m, ""))
         for m in RIGHTS if m not in NO_COMPANY]
RULES.append(("rule_ship_vessel_own", "ship.vessel: assigned vessels", "ship.vessel", None, "crud", OWN % "id"))
RULES += [("rule_%s_own" % m.replace(".", "_"), m + ": assigned vessels", m, None, "crud", OWN % "vessel_id") for m in BY_VESSEL]
RULES += [
    ("rule_ship_certificate_own", "ship.certificate: assigned vessels, crew certificates for crewing only", "ship.certificate", None, "crud",
     "[('vessel_id', 'in', user.ship_vessel_ids.ids)] if user.ship_restricted else [(1, '=', 1)] "
     "if user.has_group('scidecs_maritime.group_ship_crewing') else [('vessel_id', '!=', False)]"),
    ("rule_equipment_own", "maintenance.equipment: assigned vessels", "maintenance.equipment", None, "crud",
     "['|', ('ship_vessel_id', '=', False), ('ship_vessel_id', 'in', user.ship_vessel_ids.ids)] if user.ship_restricted else [(1, '=', 1)]"),
    ("rule_equipment_onboard", "Maritime on board: equipment of assigned vessels", "maintenance.equipment", "O", "r",
     "[('ship_vessel_id', 'in', user.ship_vessel_ids.ids)]"),
    ("rule_equipment_office", "Maritime office: equipment of vessels", "maintenance.equipment", "F", "r", "[('ship_vessel_id', '!=', False)]"),
    ("rule_request_onboard", "Maritime on board: jobs of assigned vessels", "maintenance.request", "O", "cru",
     "[('ship_vessel_id', 'in', user.ship_vessel_ids.ids)]"),
    ("rule_request_office", "Maritime office: jobs of vessels", "maintenance.request", "F", "r", "[('ship_vessel_id', '!=', False)]"),
]
NATIVE = {"maintenance.equipment": "maintenance.model_maintenance_equipment", "maintenance.request": "maintenance.model_maintenance_request"}
USAGE = ("access_ship_usage_settings", "ship.usage.settings", "ship.usage.settings", "base.group_system", "crud")
rows = [USAGE] + [("access_%s_%s" % (m.replace(".", "_"), k.lower()), "%s %s" % (m, G[k][11:]), m, G[k], ops)
                  for m, rights in RIGHTS.items() for k, ops in rights.items()]
bit = lambda ops, letters="ruCd": [int(x.lower() in ops) for x in letters]
with (SEC / "ir.model.access.csv").open("w", newline="") as f:
    w = csv.writer(f, lineterminator="\n")
    w.writerow("id name model_id:id group_id:id perm_read perm_write perm_create perm_unlink".split())
    for i, n, m, g, ops in rows:
        w.writerow([i, n, "model_" + m.replace(".", "_"), g] + bit(ops))
with (SEC / "ir.access.csv").open("w", newline="") as f:
    w = csv.writer(f, lineterminator="\n")
    w.writerow("id name model_id group_id/id operation domain".split())
    for i, n, m, g, ops in rows:
        w.writerow([i, n, m, g, ops, ""])
    for i, n, m, g, ops, domain in RULES:
        w.writerow([i, n, m, G[g] if g else "", ops, domain])
out = ['<?xml version="1.0" encoding="utf-8"?>', "<!-- Written by scripts/make_access.py -->", "<odoo>"]
for i, n, m, g, ops, domain in RULES:
    out += ['    <record id="%s" model="ir.rule">' % i, '        <field name="name">%s</field>' % escape(n),
            '        <field name="model_id" ref="%s"/>' % NATIVE.get(m, "model_" + m.replace(".", "_")),
            '        <field name="domain_force">%s</field>' % escape(domain)]
    if g:
        out.append('        <field name="groups" eval="[(4, ref(\'%s\'))]"/>' % G[g])
        out += ['        <field name="perm_%s" eval="%s"/>' % (p, bool(v)) for p, v in zip(("read", "write", "create", "unlink"), bit(ops))]
    out.append("    </record>")
(SEC / "ir_rule_data.xml").write_text("\n".join(out + ["</odoo>"]) + "\n")
print("%d rights, %d rules" % (len(rows), len(RULES)))

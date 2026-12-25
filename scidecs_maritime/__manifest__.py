# -*- coding: utf-8 -*-
{
    "name": "Ship & Voyage Management",
    "summary": "Vessels, charters, voyages, crew and maintenance",
    "description": """
Ship & Voyage Management
========================
Vessels, charters, voyages, crew and maintenance. Free, for Odoo 17, 18, 19 and 20, Community and Enterprise.
""",
    "version": "18.0.1.0.0",
    "category": "Services",
    "author": "Scidecs",
    "maintainer": "Scidecs",
    "website": "https://www.scidecs.com/contact?source=odoo-store-maritime",
    "support": "hello@scidecs.com",
    "license": "LGPL-3",
    "depends": ["base", "mail", "analytic", "account", "purchase_stock", "maintenance", "hr"],
    "data": [
        "security/groups.xml",
        "security/ir.model.access.csv",
        "security/ir_rule_data.xml",
        "data/master_data.xml",
        "report/reports.xml",
        "views/menus.xml",
        "views/vessel_views.xml",
        "views/commercial_views.xml",
        "views/voyage_views.xml",
        "views/technical_views.xml",
        "views/crew_views.xml",
        "views/finance_views.xml",
        "views/native_views.xml",
        "data/scidecs_usage_data.xml",
    ],
    "demo": ["demo/demo.xml"],
    "images": ["static/description/cover.png"],
    "application": True,
    "installable": True,
    "auto_install": False,
}

# -*- coding: utf-8 -*-
{
    "name": "Ship & Voyage Management",
    "summary": "Vessels, charters, voyages, crew and maintenance",
    "description": """
Ship & Voyage Management
========================
Vessels, charters, voyages, crew and maintenance. Free, for Odoo 18, 19 and 20, Community and Enterprise.
""",
    "version": "19.0.1.0.0",
    "category": "Services",
    "author": "Scidecs",
    "maintainer": "Scidecs",
    "website": "https://www.scidecs.com/contact?source=odoo-store-maritime",
    "support": "hello@scidecs.com",
    "license": "LGPL-3",
    "depends": ["base", "mail", "analytic", "account", "purchase", "stock", "maintenance", "hr"],
    "data": [
        "security/ir.model.access.csv",
        "security/ir_rule_data.xml",
        "views/menus.xml",
        "data/scidecs_usage_data.xml",
    ],
    "images": ["static/description/cover.png"],
    "application": True,
    "installable": True,
    "auto_install": False,
}

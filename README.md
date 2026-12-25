# Ship & Voyage Management

Vessels, charters, voyages, crew and maintenance in one Odoo app. Free, LGPL-3, for Odoo 17, 18, 19 and 20, Community and Enterprise.
Published by [Scidecs](https://www.scidecs.com).

## What it does

| Area | In the app |
|---|---|
| Vessels | Register with one analytic account per vessel, so its profit and loss comes from posted entries |
| Certificates | For vessels and seafarers, with one to-do per expiry date |
| Charters | Time, trip, bareboat and voyage charters, out or in; hire statements with off-hire, address commission, extra items and a final settlement |
| Estimates | Sea and port days, fuel, voyage result, TCE per day and break-even freight; one click makes the voyage |
| Voyages | Port calls, freight invoices (first part and balance), result from the voyage's records beside the posted result |
| Laytime | Statement of facts, demurrage or despatch, claim to the charterer or the owner, time-bar reminder |
| Bunkers | Lifted, used and surveyed; quantity on board and average price per vessel and grade |
| Port costs | The agent's proforma beside the final account, then the bill |
| Maintenance | Plans by months, running hours or both, raised as Odoo Maintenance jobs; spares used leave the vessel's store |
| Spares and requests | Minimum quantities per vessel, requests with approval, one request for quotation per supplier |
| Crew | Assignments, days on board, one vessel at a time |
| Accounting | Budgets per vessel day against posted cost; month-end revenue cut-off with automatic reversal |

## Set-up

1. Install the app. It brings in Accounting (invoicing), Purchase, Inventory, Maintenance and Employees.
2. Give each user a role under *Settings > Users*. On Board and Outside Ship Manager users see only the vessels listed on their user form.
3. Add a vessel. A name is enough to start.
4. Check the income and expense accounts and the taxes of the products in the category *Maritime Services*. They have no taxes when installed.
5. Optional, under *Maritime > Configuration > Settings*: a fuel stock account, and the accrued and deferred revenue accounts for the cut-off.
6. For budgets, link your expense accounts to the cost categories.

## Roles

| Role | Can do |
|---|---|
| On Board | Port calls, bunkers, running hours, jobs and requests of the assigned vessels; no rates or costs |
| Outside Ship Manager | The same, plus certificates, maintenance plans and the spares list of the assigned vessels |
| Office | Read all vessels, voyages and jobs; no rates or costs |
| Chartering, Technical, Crewing, Maritime Accounting | Their own area for all vessels |
| Manager | Everything; approves charters and budgets and decides who sees which vessel |

## How some figures are worked out

- **Hire**: (to minus from) in days of 24 hours, times the daily rate. Off-hire reported late goes on the next statement.
- **Laytime**: with "once on demurrage, always on demurrage", excluded periods count in full once the time allowed is used up.
- **Fuel used**: average price on board at that moment, fixed when the entry is confirmed.
- **Revenue cut-off**: freight less address commission is spread evenly from the first loading to the last discharge, or over the voyage
  when port times are missing. Hire is spread over its period. What is earned minus what is invoiced is posted at the date and reversed
  the next day. This is one method; agree it with your auditor.

## Limits

- The cut-off covers freight and hire received. Costs, hire paid, demurrage and hire periods without a confirmed statement are not included.
- Spares are charged to the vessel when bought, not when used. Spares tracked by lot or serial number can't be taken from a job; move them in Inventory.
- A later correction of bunkers doesn't revalue fuel use that is already confirmed.
- Reversible laytime is entered by hand as one allowance for several ports.
- No crew wages, drydock projects, vessel depreciation, IFRS 16, container slots or position tracking.
- Certificates are recorded and reminded. The app does not check compliance with class, STCW, MLC or ISM rules.
- Times are stored in UTC and shown in the user's time zone; printed statements show UTC.

## Development

The source is in Odoo 19 form. `scripts/make_series.py <17|18|19|20> <dest>` writes the module for one version.
`scripts/make_access.py` writes the access files of all versions from one table; change rights there.

## Usage reporting and update alerts

After an install or upgrade from Apps, an administrator is asked once for an email or phone number for update alerts and set-up help. *Skip* sends no contact details and you are not asked again. The daily usage report is separate: see it, or turn it off, in Updates & Alerts.

The app checks once a day for updates and critical fixes and shows them in *Maritime > Updates & Alerts*. The daily report
contains an install ID, the Odoo address, company names and country, Odoo and app versions, user counts,
record counts for this app and an alert contact if you entered one. Never vessels, charterers, crew, voyages, hire rates or amounts.
Turn it off on the same screen. Each administrator gets one to-do per new version, removed after the upgrade.

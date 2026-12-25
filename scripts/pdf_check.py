"""Print the hire statement and the laytime calculation several times and check that every text is there and visible.

Runs inside "odoo-bin shell" on a database with the app installed, while an Odoo server of that database answers on web.base.url
(wkhtmltopdf loads its fonts and styles from it). The text layer must hold every text of the report. A page can look blank and still
have a text layer, so the page is also drawn and read back by OCR. Needs wkhtmltopdf, pdftotext, pdftoppm and tesseract.
"""
import os
import re
import subprocess
import sys
import tempfile

from lxml import html

PRINTS = int(os.environ.get("PDF_PRINTS", "8"))
MIN_READ = 0.9  # OCR may misread a few characters; a blank or dotted page scores near zero


def squeeze(text):
    return re.sub(r"\s+", "", text.replace("\u200b", ""))


def words(text):
    return set(re.findall(r"[A-Za-z]{4,}|\d{2,}", text))


def run(*args):
    return subprocess.run(args, capture_output=True, text=True, check=True).stdout


env["ship.demo"].with_context(tracking_disable=True)._load()  # noqa: F821 (env comes from the shell)
hire = env["ship.hire"].search([("offhire_amount", ">", 0)], limit=1)  # noqa: F821
if hire.state == "draft":
    hire.line_ids = [(0, 0, {"name": "Hold cleaning by the crew", "amount": 3200})]
laytime = env["ship.laytime"].search([], limit=1)  # noqa: F821
env.cr.commit()  # noqa: F821
reports = env["ir.actions.report"].with_context(lang="en_US")  # noqa: F821
failed = False
for name, record in (("report_hire", hire), ("report_laytime", laytime)):
    assert record, "no sample record for " + name
    page = html.fromstring(reports._render_qweb_html("scidecs_maritime." + name, record.ids)[0]).xpath(
        "//div[contains(concat(' ', @class, ' '), ' page ')]")[0]
    texts = [t.strip() for t in page.itertext() if t.strip()]
    expected = words(" ".join(texts))
    complete, lowest = 0, 1.0
    for number in range(PRINTS):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "print.pdf")
            with open(path, "wb") as out:
                out.write(reports._render_qweb_pdf("scidecs_maritime." + name, record.ids)[0])
            layer = squeeze(run("pdftotext", "-layout", path, "-"))
            missing = [t for t in texts if squeeze(t) not in layer]
            run("pdftoppm", "-r", "200", "-png", "-singlefile", path, os.path.join(folder, "print"))
            seen = words(run("tesseract", os.path.join(folder, "print.png"), "-", "--psm", "6"))
            share = len(expected & seen) / len(expected)
            lowest = min(lowest, share)
            if not missing and share >= MIN_READ:
                complete += 1
            else:
                print("PDF CHECK %s print %s: missing in the text %s, not read on the page %s" % (name, number + 1, missing, sorted(expected - seen)))
    print("PDF CHECK %s: %s of %s prints complete, %s texts each, at least %.0f%% of the words read on the page" % (
        name, complete, PRINTS, len(texts), lowest * 100))
    failed |= complete != PRINTS
sys.stdout.flush()
os._exit(1 if failed else 0)  # the shell would hide the result

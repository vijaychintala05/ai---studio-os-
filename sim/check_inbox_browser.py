"""Run with python sim/check_inbox_browser.py after installing sim/requirements.txt.
Uses system Chromium or Playwright's installed Chromium and a fresh local server.
"""
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile

from playwright.sync_api import expect, sync_playwright


def add_email(page):
    """The first sign-in asks for an email address before StudioOS opens."""
    page.locator("#myEmail").fill("person@example.com")
    page.locator("#myEmailAgain").fill("person@example.com")
    page.get_by_text("Save and continue").click()
    page.locator("#profilePhone").fill("9876543210")   # and for a phone number
    page.get_by_text("Save my profile").click()


def check(browser, url, password):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.goto(url)
    page.set_default_timeout(4500)
    page.locator("#loginUsername").fill("admin")
    page.locator('input[type=password]:visible').fill(password)
    page.get_by_text("Sign in securely").click()
    add_email(page)
    page.get_by_text("Log an expense", exact=True).first.wait_for()
    page.get_by_text("People", exact=True).first.click()
    page.locator("button:visible").filter(has_text="+").first.click()
    page.get_by_text("New client", exact=True).first.click()
    page.set_viewport_size({"width": 390, "height": 844})
    form = page.locator("#senseClientForm")
    form.locator('[name=name]').fill("Fictional Mango Villa")
    form.locator('[name=trade]').fill("Hospitality")
    form.locator('[name=shipping_address]').fill("Fictional Street")
    phone = form.locator('[name=phone]')
    phone.fill("123")
    submit = form.get_by_text("Send client for approval")
    submit.click()
    expect(phone).to_be_focused()
    assert phone.evaluate("el => el.validity.patternMismatch")
    assert "10-digit" in phone.get_attribute("title")
    phone.fill("9876543210")
    submit.dblclick()
    page.get_by_text("Open Inbox", exact=True).click()
    request = page.locator(".sense-queue-item")
    expect(request).to_have_count(1)
    expect(request).to_contain_text("Fictional Mango Villa")
    page.locator(".sense-split-right").get_by_text("Close", exact=True).click()
    hint = page.get_by_text("Select a change request", exact=True)
    hint.wait_for()
    failures = []
    if "on the left" in page.locator(".sense-split-right").inner_text():
        failures.append("Phone instructions point left despite a stacked layout")
    page.locator('[data-sense-tfilter=approved]').click()
    page.get_by_text("No matching requests").wait_for()
    if hint.is_visible():
        failures.append("Empty filter asks for a selection")
    page.locator('[data-sense-tfilter=all]').click()
    request.click()
    page.get_by_text("Approve and save", exact=True).click()
    page.get_by_text("Approve now", exact=True).click()
    expect(request).to_contain_text("Saved")
    page.reload()
    expect(request).to_have_count(1)
    expect(request).to_contain_text("Saved")
    request.click()
    expect(page.locator(".sense-split-right")).to_contain_text("9876543210")
    page.set_viewport_size({"width": 1440, "height": 900})
    # Keep the saved client selected, then use the review shortcut on another draft.
    page.locator("button:visible").filter(has_text="+").first.click()
    page.get_by_text("New supplier", exact=True).first.click()
    vendor = page.locator("#bkVendorForm")
    vendor.locator('[name=name]').fill("Fictional Slate Works")
    vendor.locator('[name=bank_account_name]').fill("Sample Stone")
    vendor.locator('[name=shipping_address]').fill("Sample Road")
    vendor.get_by_text("Send supplier for approval").click()
    page.get_by_text("Open Inbox", exact=True).click()
    expect(page.locator(".sense-split-right")).to_contain_text("Fictional Slate Works")
    page.get_by_text("Approve and save", exact=True).click()
    page.get_by_text("Approve now", exact=True).click()
    expect(page.locator(".sense-split-right")).to_contain_text("Undo save")
    page.reload()
    for name, shipping, field, value in [
        ("Fictional Mango Villa", "Fictional Street", "trade", "Hospitality"),
        ("Fictional Slate Works", "Sample Road", "bank_account_name", "Sample Stone"),
    ]:
        page.locator("#senseQuickNewBtn").click()
        page.get_by_text("Contacts directory", exact=True).first.click()
        page.locator("#mainContent").get_by_text(name, exact=True).click()
        page.get_by_text("Edit details", exact=True).click()
        edit = page.locator("#bkPartyEditForm")
        expect(edit.locator("[name=shipping_address]")).to_have_value(shipping)
        expect(edit.locator(f"[name={field}]")).to_have_value(value)
        edit.get_by_text("Cancel", exact=True).click()
    page.locator("button:visible").filter(has_text="Settings").first.click()
    page.locator("button:visible").filter(has_text="Add person").first.click()
    page.locator("#f-username").fill("fictionalviewer")
    page.locator("#f-display_name").fill("Fictional Viewer")
    page.locator("#f-password").fill(password)
    page.locator("#f-role").select_option(label="Viewer")
    page.get_by_text("Save entry", exact=True).click()
    page.get_by_text("Entry saved successfully.", exact=True).wait_for()
    viewer = browser.new_page(viewport={"width": 390, "height": 844})
    viewer.set_default_timeout(8000)
    viewer.goto(url)
    viewer.locator("#loginUsername").fill("fictionalviewer")
    viewer.locator("input[type=password]:visible").fill(password)
    viewer.get_by_text("Sign in securely").click()
    add_email(viewer)
    viewer.get_by_text("Open", exact=True).first.click()
    viewer.get_by_text("No projects yet", exact=True).wait_for()
    expect(viewer.get_by_text("New project", exact=True)).not_to_be_visible()
    expect(viewer.get_by_text("Create your first project to begin.")).not_to_be_visible()
    tabs = viewer.locator("#tabBar")
    if tabs.get_by_text("Inbox", exact=True).count():
        failures.append("Viewer has an Inbox shortcut outside the role menu")
    if tabs.get_by_text("Capture", exact=True).count():
        failures.append("Viewer is offered Capture despite read-only chat")
    viewer.locator("button:visible").filter(has_text="Tasks").first.click()
    viewer.get_by_text("No tasks yet", exact=True).wait_for()
    if viewer.get_by_text("Create a project task", exact=False).is_visible():
        failures.append("Read-only task list suggests creating a task")
    viewer.locator("button:visible").filter(has_text="Personal").first.click()
    viewer.get_by_text("No personal tasks yet", exact=True).wait_for()
    if viewer.get_by_text("Create a personal non-project task", exact=False).is_visible():
        failures.append("Viewer is directed to a missing New task button")

    # Render the real expense drawer with one fictional row, without posting money.
    page.set_viewport_size({"width": 360, "height": 800})
    page.evaluate("""() => openSenseDrawer('Expenses', '', bkExpensesHtml({
        expenses: [{id: 1, date: '2026-12-15', vendor: 'Test Lime Traders',
                    paid_through: '1000 Sample Bank', amount_paise: 45000,
                    project: 'Orchard Loft', can_reverse: true}]
    }), '', 'expenses')""")
    row = page.locator("[data-bk-exp-row]")
    row.wait_for()
    if row.locator("td").first.evaluate("""cell => {
        const range = document.createRange()
        range.selectNodeContents(cell)
        return range.getClientRects().length > 1
    }"""):
        failures.append("Expense date breaks across lines on phones")
    from walkthrough_checks import narrow_tables, review_checks, contact_format_checks
    failures.extend(narrow_tables(page))
    failures.extend(review_checks(page))
    failures.extend(contact_format_checks(page))
    assert not failures, failures


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder, socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        password = secrets.token_urlsafe(24)
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1]),
                   DATABASE_URL=f"sqlite:///{folder}/audit.db", STUDIOOS_PROVIDER="demo",
                   STUDIOOS_ADMIN_USERNAME="admin", STUDIOOS_ADMIN_PASSWORD=password,
                   STUDIOOS_SCHEDULER="off")
        with subprocess.Popen([sys.executable, "-m", "uvicorn", "studioos.main:app",
                               "--fd", str(listener.fileno()), "--no-access-log"],
                              cwd=folder, env=env, pass_fds=(listener.fileno(),)) as server:
            try:
                with sync_playwright() as pw:
                    browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
                    check(browser, f"http://127.0.0.1:{port}", password)
                    browser.close()
            finally:
                server.terminate()

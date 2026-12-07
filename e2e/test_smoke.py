"""The demo path in a real browser: sign in, find the top risk, open details, run a scenario."""

import re

from playwright.sync_api import Page, expect

from .conftest import BASE_URL, nav, sign_in


def test_project_manager_demo_path(page: Page, console_errors):
    sign_in(page, "pm")
    expect(page.get_by_role("heading", name="Knowledge hotspots")).to_be_visible()
    expect(page.get_by_text("Demo data")).to_be_visible()
    expect(page.get_by_role("heading", name="Key-person load")).to_be_visible()
    expect(page.get_by_text("Likely late", exact=True)).to_be_visible()

    # Overview -> module details in one click (the roadmap's "two clicks to any detail").
    page.locator("a.risk-row").first.click()
    dialog = page.get_by_role("dialog")
    expect(dialog.get_by_text("Who holds the knowledge")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.get_by_role("dialog")).to_have_count(0)
    expect(page.get_by_text("Risk over the last 12 months")).to_be_visible()

    nav(page, "At-risk tasks").click()
    page.locator("tbody th a").first.click()
    expect(page.get_by_role("dialog").get_by_text("Why it was flagged")).to_be_visible()
    expect(page.get_by_role("dialog").get_by_text("Simple baseline")).to_be_visible()
    expect(page.get_by_role("dialog").get_by_text("Work left and the calendar")).to_be_visible()
    page.get_by_role("link", name="Close details").click()

    nav(page, "Leaver simulator").click()
    page.get_by_role("button", name="Run scenario").click()
    expect(page.get_by_text("Suggested handover lead")).to_be_visible()

    nav(page, "Model evaluation").click()
    expect(page.get_by_text("Model card")).to_be_visible()
    expect(page.get_by_text("What drives the model")).to_be_visible()

    assert not console_errors, console_errors


def test_links_survive_a_reload(page: Page):
    sign_in(page, "pm")
    nav(page, "Modules").click()
    expect(page).to_have_url(re.compile(r"#/modules\?p="))
    page.reload()
    expect(page.get_by_role("heading", name="Modules")).to_be_visible()


def test_team_lead_has_no_administration(page: Page):
    sign_in(page, "lead")
    expect(nav(page, "Administration")).to_have_count(0)
    page.goto(f"{BASE_URL}/#/admin")
    expect(page.get_by_role("heading", name="Overview")).to_be_visible()


def test_administrator_sees_admin_tools(page: Page, console_errors):
    sign_in(page, "admin")
    nav(page, "Administration").click()
    for heading in ("Project data", "Alerts and planning", "People", "Audit log"):
        expect(page.get_by_role("heading", name=heading, exact=True)).to_be_visible()
    expect(page.get_by_label("Hours per person per day · 1–12")).to_be_visible()
    assert not console_errors, console_errors


def test_expired_tokens_refresh_once_and_keep_the_user_signed_in(page: Page):
    """Two requests fail with 401 at the same time. Only one refresh may be sent; two would
    look like a stolen token and end every session."""
    sign_in(page, "pm")
    refreshes: list[str] = []
    page.on(
        "request", lambda r: refreshes.append(r.url) if r.url.endswith("/auth/refresh") else None
    )
    broken = {"count": 0}

    def expire(route):
        if broken["count"] < 2:
            broken["count"] += 1
            route.continue_(headers={**route.request.headers, "authorization": "Bearer expired"})
        else:
            route.continue_()

    page.route(re.compile(r".*/projects/.*/modules.*"), expire)
    nav(page, "Modules").click()
    expect(page.get_by_text("Risk over the last 12 months")).to_be_visible()
    assert broken["count"] == 2
    assert len(refreshes) == 1
    page.unroute(re.compile(r".*/projects/.*/modules.*"))
    page.reload()
    expect(page.get_by_role("heading", name="Modules")).to_be_visible()


def test_two_tabs_opening_together_stay_signed_in(page: Page):
    sign_in(page, "pm")
    second = page.context.new_page()
    third = page.context.new_page()
    second.goto(f"{BASE_URL}/")
    third.goto(f"{BASE_URL}/")
    for tab in (second, third):
        expect(tab.get_by_role("heading", name="Overview")).to_be_visible()
    page.reload()
    expect(page.get_by_role("heading", name="Overview")).to_be_visible()

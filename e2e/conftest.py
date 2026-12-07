"""Browser smoke tests against a running app (Docker stack or uvicorn).

Settings come from environment variables so the same tests run locally and in CI:

    E2E_BASE_URL        default http://127.0.0.1:8000
    E2E_PASSWORD        password shared by the three e2e accounts
    E2E_ADMIN_EMAIL     default admin@example.com
    E2E_PM_EMAIL        default pm@example.com
    E2E_LEAD_EMAIL      default lead@example.com

The app must contain a demonstration project the project manager can see, with a trained
model (`python -m app.cli bootstrap-demo` prepares exactly that).
"""

import os

import pytest

BASE_URL = os.environ.get("E2E_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
PASSWORD = os.environ.get("E2E_PASSWORD", "")
ACCOUNTS = {
    "admin": os.environ.get("E2E_ADMIN_EMAIL", "admin@example.com"),
    "pm": os.environ.get("E2E_PM_EMAIL", "pm@example.com"),
    "lead": os.environ.get("E2E_LEAD_EMAIL", "lead@example.com"),
}


@pytest.fixture(scope="session")
def base_url():
    return BASE_URL


@pytest.fixture(scope="session")
def browser_context_args(browser_context_args):
    # The local Caddy certificate is self-signed.
    return {**browser_context_args, "ignore_https_errors": True}


@pytest.fixture()
def console_errors(page):
    errors: list[str] = []

    def record(msg):
        # The first page load asks for a session; "401" there just means "not signed in yet".
        if msg.type == "error" and "status of 401" not in msg.text:
            errors.append(msg.text)

    page.on("console", record)
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    return errors


def nav(page, name: str):
    """A link in the main navigation (page bodies have links with similar names)."""
    return page.get_by_role("navigation", name="Main navigation").get_by_role(
        "link", name=name, exact=True
    )


def sign_in(page, who: str):
    if not PASSWORD:
        pytest.skip("Set E2E_PASSWORD to run the browser tests.")
    page.goto(f"{BASE_URL}/")
    page.get_by_label("Email address").fill(ACCOUNTS[who])
    page.get_by_label("Password").fill(PASSWORD)
    page.get_by_role("button", name="Sign in").click()
    page.get_by_role("heading", name="Overview").wait_for()

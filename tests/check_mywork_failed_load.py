"""Browser regression for My Work request failures on a fictional account."""
from playwright.sync_api import expect
import pytest

from .check_screens_smoke import Screen, browser  # noqa: F401
from .conftest import approved_form, write
from .test_v0100_one_graph import add_user, client_for


@pytest.mark.parametrize("width", [390, 1280])
@pytest.mark.parametrize("failure", ["first_load", "switch_project"])
def test_failed_my_work_never_presents_an_unverified_list(admin, browser, width, failure):
    from studioos.mywork_routes import local_clock

    username = "fictional.walk.architect"
    actor_id = add_user(admin, username, "architect")
    projects = [
        approved_form(admin, "post", "/api/projects", {"name": f"Fictional {name}"}).json()["id"]
        for name in ("Oak", "Lime")
    ]
    for project in projects:
        assert write(admin, "put", f"/api/projects/{project}/members", {"user_ids": [actor_id]}).status_code == 200
    title = "Draw the fictional Oak section"
    approved_form(admin, "post", "/api/tasks", {
        "project_id": projects[0], "title": title, "assignee": username,
        "due_date": local_clock()[0].isoformat(),
    })
    approved_form(admin, "post", "/api/tasks", {
        "project_id": projects[1], "title": "Review the fictional Lime canopy", "assignee": username,
        "due_date": local_clock()[0].isoformat(),
    })
    phone = width < 768
    with client_for(username) as architect, browser.new_context(
        viewport={"width": width, "height": 800}, is_mobile=phone,
        has_touch=phone, service_workers="block",
    ) as context:
        page = Screen(context, architect).page
        fail = failure == "first_load"

        def intercept(route):
            if fail:
                route.fulfill(status=503, json={"detail": "Fictional service outage"})
            else:
                route.fallback()

        page.route("**/api/my-work?**", intercept)
        page.locator('[data-shell-tab="home"]' if phone else '.nav-link[data-section="home"]').click()
        page.get_by_role("button", name="Open My work", exact=True).click()
        if failure == "switch_project":
            page.locator('[data-sb-toggle="mywork"]').click()     # the project choice sits in the Filter menu
            selector = page.get_by_label("Filter by project")
            selector.select_option(str(projects[0]))
            expect(page.get_by_role("button", name=title, exact=True)).to_be_visible()
            expect(page.get_by_role("button", name="Start timer")).to_be_visible()
            fail = True
            selector.select_option(str(projects[1]))
        retry = page.get_by_role("button", name="Try again", exact=True)
        expect(retry).to_be_visible()
        expect(page.get_by_text("Nothing due today", exact=True)).to_have_count(0)
        expect(page.get_by_text(title, exact=True)).to_have_count(0)
        expect(page.get_by_role("button", name="Start timer")).to_have_count(0)
        fail = False
        retry.click()
        expect(retry).not_to_be_visible()
        if failure == "switch_project":
            expect(page.get_by_label("Filter by project")).to_have_value(str(projects[1]))
            expect(page.get_by_text(title, exact=True)).to_have_count(0)
        else:
            expect(page.get_by_role("button", name=title, exact=True)).to_be_visible()

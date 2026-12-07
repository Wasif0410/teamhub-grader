from teamhub.core import events


def projects_url(workspace, suffix=""):
    return f"/api/v1/workspaces/{workspace['id']}/projects{suffix}"


def test_create_and_get_project(api, owner, workspace):
    body = api.create_project(owner, workspace["id"], name="  Website relaunch ", key="web", description="Q2")
    assert body["name"] == "Website relaunch"
    assert body["key"] == "WEB"
    assert body["private"] is False
    assert body["archived"] is False
    assert body["created_by"]["id"] == owner.id
    assert body["created_at"] == "2026-03-02T09:00:00Z"
    assert owner.api.get(f"/api/v1/projects/{body['id']}", expect=200).get_json() == body


def test_create_project_validation_and_conflict(owner, workspace, project):
    response = owner.api.post(projects_url(workspace), {"name": "x", "key": "1"}, expect=422)
    assert set(response.get_json()["error"]["details"]["fields"]) == {"name", "key"}
    response = owner.api.post(projects_url(workspace), {"name": "Web", "key": "WEB", "color": "red"}, expect=422)
    assert response.get_json()["error"]["details"]["fields"] == {"color": "is not a recognised field"}
    response = owner.api.post(projects_url(workspace), {"name": "Again", "key": "WEB"}, expect=409)
    assert response.get_json()["error"]["code"] == "conflict"


def test_list_projects_archived_filter(owner, workspace, project):
    owner.api.post(f"/api/v1/projects/{project['id']}/archive", expect=200)
    assert owner.api.get(projects_url(workspace), expect=200).get_json()["data"] == []
    archived = owner.api.get(projects_url(workspace, "?archived=true"), expect=200).get_json()["data"]
    assert [p["archived"] for p in archived] == [True]
    assert len(owner.api.get(projects_url(workspace, "?archived=all"), expect=200).get_json()["data"]) == 1
    owner.api.get(projects_url(workspace, "?archived=maybe"), expect=422)


def test_private_projects_are_hidden_from_non_members(api, owner, workspace):
    member = api.add_member(owner, workspace["id"], "member")
    secret = api.create_project(owner, workspace["id"], name="Payroll", key="PAY", private=True)
    member.api.get(f"/api/v1/projects/{secret['id']}", expect=404)
    assert member.api.get(projects_url(workspace), expect=200).get_json()["data"] == []

    owner.api.post(f"/api/v1/projects/{secret['id']}/members", {"user_id": member.id}, expect=201)
    assert [p["key"] for p in member.api.get(projects_url(workspace)).get_json()["data"]] == ["PAY"]
    members = member.api.get(f"/api/v1/projects/{secret['id']}/members", expect=200).get_json()["data"]
    assert sorted(m["user"]["id"] for m in members) == sorted([owner.id, member.id])


def test_guest_needs_explicit_membership(api, owner, workspace, project):
    guest = api.add_member(owner, workspace["id"], "guest")
    guest.api.get(f"/api/v1/projects/{project['id']}", expect=404)
    owner.api.post(f"/api/v1/projects/{project['id']}/members", {"user_id": guest.id}, expect=201)
    guest.api.get(f"/api/v1/projects/{project['id']}", expect=200)
    guest.api.post(projects_url(workspace), {"name": "Mine", "key": "MINE"}, expect=403)
    guest.api.delete(f"/api/v1/projects/{project['id']}/members/{guest.id}", expect=204)
    guest.api.get(f"/api/v1/projects/{project['id']}", expect=404)


def test_update_project(owner, workspace, project, app):
    url = f"/api/v1/projects/{project['id']}"
    with app.app_context():
        with events.capture("project.*") as captured:
            body = owner.api.patch(url, {"name": "Site", "private": True}, expect=200).get_json()
    assert body["name"] == "Site" and body["private"] is True
    assert captured[0].data == {"changes": {"name": ["Website", "Site"], "private": [False, True]}}
    owner.api.patch(url, {"key": "toolong"}, expect=422)


def test_archive_and_unarchive(owner, workspace, project):
    url = f"/api/v1/projects/{project['id']}"
    body = owner.api.post(f"{url}/archive", expect=200).get_json()
    assert body["archived"] is True and body["archived_at"] == "2026-03-02T09:00:00Z"
    response = owner.api.patch(url, {"name": "Nope"}, expect=409)
    assert response.get_json()["error"]["details"]["reason"] == "archived"
    owner.api.post(f"{url}/archive", expect=409)
    assert owner.api.post(f"{url}/unarchive", expect=200).get_json()["archived"] is False


def test_project_limit_on_free_plan(api, owner, workspace):
    owner.api.put(f"/api/v1/workspaces/{workspace['id']}/plan", {"plan": "free"}, expect=200)
    for key in ("AA", "BB", "CC"):
        api.create_project(owner, workspace["id"], name=f"Project {key}", key=key)
    response = owner.api.post(projects_url(workspace), {"name": "Fourth", "key": "DD"}, expect=402)
    assert response.get_json()["error"]["details"]["resource"] == "projects"
    usage = owner.api.get(f"/api/v1/workspaces/{workspace['id']}/plan").get_json()["usage"]["projects"]
    assert usage == {"used": 3, "limit": 3}

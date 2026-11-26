import pytest

from control_plane.service import DomainError
from tests.stage1 import test_ledger as h


def actors(client):
    team = h.setup_team(client)
    service = client.app.state.service
    return service, team, service.authenticate(team["developer_token"]), service.authenticate(
        team["governor_token"]
    )


def authorize(service, actor, action, project_id):
    with service.database.session() as session:
        service._authorize(session, actor, action, project_id)


def test_unknown_action_is_denied_for_all_roles(client):
    service, team, developer, governor = actors(client)
    for index, actor in enumerate((developer, governor)):
        with pytest.raises(DomainError) as excinfo:
            authorize(
                service,
                actor,
                f"unregistered.action.{index}",
                team["project"]["id"],
            )
        assert excinfo.value.code == "forbidden"
        assert excinfo.value.status_code == 403

    audit = client.get(
        "/api/v1/audit",
        params={"object_type": "auth"},
        headers=h.auth(team["governor_token"]),
    )
    assert audit.status_code == 200
    denied = [
        item
        for item in audit.json()
        if item["action"] == "auth.forbidden"
        and item["payload"].get("reason") == "action is not registered"
    ]
    attempted = {item["payload"]["attempted_action"] for item in denied}
    assert {"unregistered.action.0", "unregistered.action.1"} <= attempted


def test_unknown_action_without_project_scope_is_denied(client):
    service, team, developer, _governor = actors(client)
    with pytest.raises(DomainError) as excinfo:
        authorize(service, developer, "unregistered.global", None)
    assert excinfo.value.code == "forbidden"


def test_registered_action_still_authorizes(client):
    service, team, developer, _governor = actors(client)
    authorize(service, developer, "task.read", team["project"]["id"])

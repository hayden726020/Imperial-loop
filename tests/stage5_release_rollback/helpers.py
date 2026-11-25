"""Helpers for stage 5 release/rollback tests (never named test*)."""

from tests.stage4_multimodule_ci import helpers as s4

COMMIT = "b" * 40
ARTIFACT = "a" * 64


def team(client):
    return s4.team(client)


def platform_compat():
    return {
        "web": {"status": "verified"},
        "desktop": {"status": "not_verified"},
        "mobile": {"status": "unknown"},
    }


def create_build(
    client,
    team_row,
    key,
    *,
    version_tag="v1.0.0",
    signature_status="verified",
    token=None,
):
    return s4.post(
        client,
        token or team_row["agent_token"],
        f"/api/v1/projects/{team_row['project']['id']}/release-builds",
        {
            "version_tag": version_tag,
            "git_commit_sha": COMMIT,
            "artifact_uri": f"artifact/{version_tag}.tar",
            "artifact_sha256": ARTIFACT,
            "signature_ref": f"sig/{version_tag}",
            "signature_status": signature_status,
            "platform_compat": platform_compat(),
        },
        f"{key}-build",
    )


def verify_build(client, team_row, build_id, key, *, outcome="verified", token=None):
    return s4.post(
        client,
        token or team_row["agent_token"],
        f"/api/v1/release-builds/{build_id}/verify",
        {"outcome": outcome},
        f"{key}-verify",
    )


def revoke_build(client, team_row, build_id, key, token=None):
    return s4.post(
        client,
        token or team_row["governor_token"],
        f"/api/v1/release-builds/{build_id}/revoke",
        {"reason": "revoked by governance review"},
        f"{key}-revoke",
    )


def approve_build(client, team_row, build_id, key, *, token=None):
    return s4.post(
        client,
        token or team_row["governor_token"],
        f"/api/v1/projects/{team_row['project']['id']}/release-approvals",
        {
            "build_id": build_id,
            "artifact_sha256": ARTIFACT,
            "target_env": "production",
            "approval_ref": f"owner-{key}",
        },
        f"{key}-approval",
    )


def deploy(
    client,
    team_row,
    build_id,
    key,
    *,
    level="R1",
    target_env="staging",
    token=None,
):
    return s4.post(
        client,
        token or team_row["agent_token"],
        f"/api/v1/projects/{team_row['project']['id']}/release-deployments",
        {
            "build_id": build_id,
            "target_env": target_env,
            "release_level": level,
            "deployment_ref": f"deploy/{key}",
        },
        f"{key}-deploy",
    )


def rollback(
    client,
    team_row,
    build_id,
    key,
    *,
    target_env="staging",
    token=None,
):
    return s4.post(
        client,
        token or team_row["agent_token"],
        f"/api/v1/projects/{team_row['project']['id']}/release-rollbacks",
        {
            "target_build_id": build_id,
            "target_env": target_env,
            "rollback_reason": "rollback regression to previous build",
            "rollback_ref": f"rollback/{key}",
        },
        f"{key}-rollback",
    )


def active(client, team_row, *, target_env="staging"):
    return client.get(
        f"/api/v1/projects/{team_row['project']['id']}/environment-active-release",
        params={"target_env": target_env},
        headers=s4.h.auth(team_row["tester_token"]),
    )


def get_build(client, team_row, build_id, token=None):
    return client.get(
        f"/api/v1/release-builds/{build_id}",
        headers=s4.h.auth(token or team_row["tester_token"]),
    )


def verified_build(client, team_row, key, *, version_tag="v1.0.0", token=None):
    created = create_build(
        client, team_row, key, version_tag=version_tag, token=token
    )
    assert created.status_code == 200, created.text
    build_id = created.json()["build"]["build_id"]
    checked = verify_build(client, team_row, build_id, key, token=token)
    assert checked.status_code == 200, checked.text
    return build_id
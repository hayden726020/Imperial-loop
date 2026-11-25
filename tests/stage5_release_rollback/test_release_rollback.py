import contextlib
import json
import sqlite3

from tests.stage5_bug_lifecycle import helpers as bug
from tests.stage5_release_rollback import helpers as r


def test_rel01_build_create_conflict_and_platform_validation(client):
    team = r.team(client)
    first = r.create_build(client, team, "rel1", version_tag="v1.0.0")
    assert first.status_code == 200, first.text
    assert first.json()["build"]["status"] == "created"
    duplicate = r.create_build(client, team, "rel1b", version_tag="v1.0.0")
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "version_tag_conflict"
    invalid = r.s4.post(
        client,
        team["agent_token"],
        f"/api/v1/projects/{team['project']['id']}/release-builds",
        {
            "version_tag": "v1.0.1",
            "git_commit_sha": r.COMMIT,
            "artifact_uri": "artifact/v1.0.1.tar",
            "artifact_sha256": r.ARTIFACT,
            "signature_ref": "sig/v1.0.1",
            "signature_status": "verified",
            "platform_compat": {"web": {"status": "made_up"}},
        },
        "rel1-invalid",
    )
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "platform_compat_invalid"


def test_rel02_verify_fail_and_revoke_is_terminal(client):
    team = r.team(client)
    created = r.create_build(client, team, "rel2", version_tag="v2.0.0")
    build_id = created.json()["build"]["build_id"]
    failed = r.verify_build(client, team, build_id, "rel2", outcome="failed")
    assert failed.status_code == 200, failed.text
    assert failed.json()["build"]["status"] == "failed"
    revoked = r.revoke_build(client, team, build_id, "rel2")
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["build"]["status"] == "revoked"
    again = r.revoke_build(client, team, build_id, "rel2b")
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "build_revoked"
    deploy = r.deploy(client, team, build_id, "rel2")
    assert deploy.status_code == 409
    assert deploy.json()["error"]["code"] == "release_build_revoked"


def test_rel02b_verify_persists_signature_ref(client):
    team = r.team(client)
    created = r.create_build(client, team, "rel2b", version_tag="v2.0.1")
    build_id = created.json()["build"]["build_id"]
    signature_ref = "sig/verified-v2.0.1"
    verified = r.s4.post(
        client,
        team["agent_token"],
        f"/api/v1/release-builds/{build_id}/verify",
        {"outcome": "verified", "signature_ref": signature_ref},
        "rel2b-verify",
    )
    assert verified.status_code == 200, verified.text
    assert verified.json()["build"]["signature_ref"] == signature_ref
    fetched = r.get_build(client, team, build_id)
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["build"]["signature_ref"] == signature_ref


def test_rel02c_revoke_clears_active_pointers_and_audits_reason(client, db_url):
    team = r.team(client)
    first = r.verified_build(client, team, "rel2c-a", version_tag="v2.1.0")
    second = r.verified_build(client, team, "rel2c-b", version_tag="v2.1.1")
    dev = r.deploy(client, team, first, "rel2c-dev", level="R0", target_env="dev")
    staging = r.deploy(client, team, first, "rel2c-staging", level="R1")
    assert dev.status_code == 200, dev.text
    assert staging.status_code == 200, staging.text

    revoked = r.revoke_build(client, team, first, "rel2c-revoke")
    assert revoked.status_code == 200, revoked.text
    dev_active = r.active(client, team, target_env="dev")
    staging_active = r.active(client, team, target_env="staging")
    assert dev_active.status_code == 200, dev_active.text
    assert staging_active.status_code == 200, staging_active.text
    assert dev_active.json()["active_release"] is None
    assert dev_active.json()["deployment"] is None
    assert staging_active.json()["active_release"] is None
    assert staging_active.json()["deployment"] is None

    with contextlib.closing(sqlite3.connect(r.s4.db_path(db_url))) as connection:
        payload = json.loads(
            connection.execute(
                "SELECT payload_json FROM audit_events "
                "WHERE action = 'release.build.revoked' "
                "ORDER BY created_at DESC LIMIT 1"
            ).fetchone()[0]
        )
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM environment_active_releases "
                "WHERE project_id = ? AND active_build_id = ?",
                (team["project"]["id"], first),
            ).fetchone()[0]
            == 0
        )
    assert payload["reason"] == "revoked by governance review"
    assert payload["cleared_active_environments"] == ["dev", "staging"]

    redeployed = r.deploy(client, team, second, "rel2c-redeploy", level="R1")
    assert redeployed.status_code == 200, redeployed.text
    assert redeployed.json()["deployment"]["previous_build_id"] is None


def test_rel03_r0_dev_activation(client):
    team = r.team(client)
    build_id = r.verified_build(client, team, "rel3", version_tag="v3.0.0")
    deployed = r.deploy(
        client, team, build_id, "rel3", level="R0", target_env="dev"
    )
    assert deployed.status_code == 200, deployed.text
    payload = deployed.json()
    assert payload["deployment"]["release_level"] == "R0"
    assert payload["active_release"]["active_build_id"] == build_id
    assert (
        payload["active_release"]["active_deployment_id"]
        == payload["deployment"]["deployment_id"]
    )
    active = r.active(client, team, target_env="dev")
    assert active.status_code == 200
    assert active.json()["active_release"]["active_build_id"] == build_id
    assert active.json()["deployment"]["deployment_id"] == payload["deployment"]["deployment_id"]


def test_rel04_r1_staging_does_not_touch_bug_tables(client, db_url):
    team = r.team(client)
    reported = bug.report(client, team, "rel4")
    assert reported.status_code == 200, reported.text
    case_id = reported.json()["case"]["case_id"]
    before_case = bug.get_case(client, team, case_id).json()["case"]
    before_bugs = r.s4.count(db_url, "bug_cases")
    before_retests = r.s4.count(db_url, "bug_retest_records")
    build_id = r.verified_build(client, team, "rel4", version_tag="v4.0.0")
    deployed = r.deploy(client, team, build_id, "rel4", level="R1")
    assert deployed.status_code == 200, deployed.text
    after_case = bug.get_case(client, team, case_id).json()["case"]
    assert after_case["version"] == before_case["version"]
    assert r.s4.count(db_url, "bug_cases") == before_bugs
    assert r.s4.count(db_url, "bug_retest_records") == before_retests
    active = r.active(client, team)
    assert active.json()["active_release"]["active_build_id"] == build_id
    assert active.json()["deployment"]["artifact_sha256"] == r.ARTIFACT


def test_rel05_r2_preprod_tracks_previous_build(client):
    team = r.team(client)
    first = r.verified_build(client, team, "rel5a", version_tag="v5.0.0")
    second = r.verified_build(client, team, "rel5b", version_tag="v5.1.0")
    one = r.deploy(
        client, team, first, "rel5a", level="R2", target_env="preprod"
    )
    assert one.status_code == 200, one.text
    two = r.deploy(
        client, team, second, "rel5b", level="R2", target_env="preprod"
    )
    assert two.status_code == 200, two.text
    assert two.json()["deployment"]["previous_build_id"] == first
    assert two.json()["active_release"]["active_build_id"] == second


def test_rel06_r3_approval_and_governor_deploy(client):
    team = r.team(client)
    build_id = r.verified_build(client, team, "rel6", version_tag="v6.0.0")
    approved = r.approve_build(client, team, build_id, "rel6")
    assert approved.status_code == 200, approved.text
    deployed = r.deploy(
        client,
        team,
        build_id,
        "rel6",
        level="R3",
        target_env="production",
        token=team["governor_token"],
    )
    assert deployed.status_code == 200, deployed.text
    active = deployed.json()["active_release"]
    assert active["active_build_id"] == build_id
    assert active["active_deployment_id"] == deployed.json()["deployment"]["deployment_id"]


def test_rel07_r3_missing_stale_and_governor_order(client):
    team = r.team(client)
    no_approval = r.verified_build(client, team, "rel7a", version_tag="v7.0.0")
    missing = r.deploy(
        client,
        team,
        no_approval,
        "rel7a",
        level="R3",
        target_env="production",
        token=team["governor_token"],
    )
    assert missing.status_code == 409
    assert missing.json()["error"]["code"] == "r3_approval_missing"
    approved_build = r.verified_build(client, team, "rel7b", version_tag="v7.1.0")
    approved = r.approve_build(client, team, approved_build, "rel7b")
    assert approved.status_code == 200, approved.text
    first_deploy = r.deploy(
        client,
        team,
        approved_build,
        "rel7b",
        level="R3",
        target_env="production",
        token=team["governor_token"],
    )
    assert first_deploy.status_code == 200, first_deploy.text
    other = r.verified_build(client, team, "rel7c", version_tag="v7.2.0")
    stale = r.deploy(
        client,
        team,
        other,
        "rel7c",
        level="R3",
        target_env="production",
        token=team["governor_token"],
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "r3_approval_stale"
    forbidden = r.deploy(
        client,
        team,
        other,
        "rel7d",
        level="R3",
        target_env="production",
        token=team["agent_token"],
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["error"]["code"] == "r3_requires_governor"
    no_key = r.s4.post(
        client,
        team["agent_token"],
        f"/api/v1/projects/{team['project']['id']}/release-deployments",
        {
            "build_id": other,
            "target_env": "production",
            "release_level": "R3",
            "deployment_ref": "deploy/no-key",
        },
        None,
    )
    assert no_key.status_code == 403
    assert no_key.json()["error"]["code"] == "r3_requires_governor"


def test_rel08_rollback_switches_both_pointers_and_reforwards(client):
    team = r.team(client)
    first = r.verified_build(client, team, "rel8a", version_tag="v8.0.0")
    second = r.verified_build(client, team, "rel8b", version_tag="v8.1.0")
    one = r.deploy(client, team, first, "rel8a", level="R1")
    assert one.status_code == 200, one.text
    two = r.deploy(client, team, second, "rel8b", level="R1")
    assert two.status_code == 200, two.text
    first_deployment_id = one.json()["deployment"]["deployment_id"]
    rolled = r.rollback(client, team, first, "rel8")
    assert rolled.status_code == 200, rolled.text
    active = rolled.json()["active_release"]
    assert active["active_build_id"] == first
    assert active["active_deployment_id"] == first_deployment_id
    same = r.rollback(client, team, first, "rel8b")
    assert same.status_code == 409
    assert same.json()["error"]["code"] == "rollback_same_build"
    never_deployed = r.verified_build(client, team, "rel8c", version_tag="v8.2.0")
    invalid = r.rollback(client, team, never_deployed, "rel8c")
    assert invalid.status_code == 409
    assert invalid.json()["error"]["code"] == "rollback_target_invalid"
    forward = r.deploy(client, team, second, "rel8c", level="R1")
    assert forward.status_code == 200, forward.text
    assert forward.json()["active_release"]["active_build_id"] == second


def test_rel09_platform_compat_is_ledger_only(client):
    team = r.team(client)
    build_id = r.verified_build(client, team, "rel9", version_tag="v9.0.0")
    got = r.get_build(client, team, build_id)
    assert got.status_code == 200
    compat = got.json()["build"]["platform_compat"]
    assert set(compat) >= {"web", "desktop", "mobile"}
    assert compat["web"]["status"] == "verified"
    assert compat["mobile"]["status"] == "unknown"


def test_rel10_version_distribution_does_not_close_bug(client):
    team = r.team(client)
    reported = bug.report(client, team, "rel10")
    case_id = reported.json()["case"]["case_id"]
    build_id = r.verified_build(client, team, "rel10", version_tag="v15.0.0")
    deployed = r.deploy(
        client, team, build_id, "rel10", level="R0", target_env="dev"
    )
    assert deployed.status_code == 200, deployed.text
    case = bug.get_case(client, team, case_id).json()["case"]
    assert case["status"] == "open"
    assert case["closed_at"] is None


def test_neg_rel01_roles_and_r3_agent_forbidden(client):
    team = r.team(client)
    for token in (
        team["developer_token"],
        team["tester_token"],
        team["worker_token"],
    ):
        denied = r.create_build(client, team, f"neg1-{token}", token=token)
        assert denied.status_code == 403
    build_id = r.verified_build(client, team, "neg1a", version_tag="v10.0.0")
    agent = r.deploy(
        client,
        team,
        build_id,
        "neg1a",
        level="R3",
        target_env="production",
        token=team["agent_token"],
    )
    assert agent.status_code == 403
    assert agent.json()["error"]["code"] == "r3_requires_governor"


def test_neg_rel02_unverified_and_revoked_builds(client):
    team = r.team(client)
    created = r.create_build(client, team, "neg2a", version_tag="v11.0.0")
    build_id = created.json()["build"]["build_id"]
    denied = r.deploy(client, team, build_id, "neg2a", level="R0", target_env="dev")
    assert denied.status_code == 409
    assert denied.json()["error"]["code"] == "release_build_not_verified"
    good = r.verified_build(client, team, "neg2b", version_tag="v11.1.0")
    revoked = r.revoke_build(client, team, good, "neg2b")
    assert revoked.status_code == 200
    denied_revoked = r.deploy(
        client, team, good, "neg2b", level="R0", target_env="dev"
    )
    assert denied_revoked.status_code == 409
    assert denied_revoked.json()["error"]["code"] == "release_build_revoked"


def test_neg_rel03_idempotency_rules(client):
    team = r.team(client)
    first = r.create_build(client, team, "neg3", version_tag="v12.0.0")
    assert first.status_code == 200, first.text
    build_id = first.json()["build"]["build_id"]
    replay = r.create_build(client, team, "neg3", version_tag="v12.0.0")
    assert replay.status_code == 200
    assert replay.json()["build"]["build_id"] == build_id
    conflict = r.create_build(client, team, "neg3", version_tag="v12.1.0")
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_conflict"
    missing = r.s4.post(
        client,
        team["agent_token"],
        f"/api/v1/projects/{team['project']['id']}/release-builds",
        {
            "version_tag": "v12.2.0",
            "git_commit_sha": r.COMMIT,
            "artifact_uri": "artifact/v12.2.0.tar",
            "artifact_sha256": r.ARTIFACT,
            "signature_ref": "sig/v12.2.0",
            "signature_status": "verified",
            "platform_compat": r.platform_compat(),
        },
        None,
    )
    assert missing.status_code == 422


def test_neg_rel04_cross_project_access(client):
    team = r.team(client)
    other_project = team["other_project"]["id"]
    created = r.s4.post(
        client,
        team["governor_token"],
        f"/api/v1/projects/{other_project}/release-builds",
        {
            "version_tag": "v13.0.0",
            "git_commit_sha": r.COMMIT,
            "artifact_uri": "artifact/v13.0.0.tar",
            "artifact_sha256": r.ARTIFACT,
            "signature_ref": "sig/v13.0.0",
            "signature_status": "verified",
            "platform_compat": r.platform_compat(),
        },
        "neg4-build",
    )
    assert created.status_code == 200, created.text
    build_id = created.json()["build"]["build_id"]
    cross = r.get_build(client, team, build_id)
    assert cross.status_code == 404
    denied = r.s4.post(
        client,
        team["agent_token"],
        f"/api/v1/projects/{other_project}/release-deployments",
        {
            "build_id": build_id,
            "target_env": "dev",
            "release_level": "R0",
            "deployment_ref": "deploy/neg4",
        },
        "neg4-deploy",
    )
    assert denied.status_code == 404
    assert denied.json()["error"]["code"] == "not_found"
    listed = client.get(
        f"/api/v1/projects/{other_project}/release-builds",
        headers=r.s4.h.auth(team["tester_token"]),
    )
    assert listed.status_code == 404
    assert listed.json()["error"]["code"] == "not_found"
    deployments = client.get(
        f"/api/v1/projects/{other_project}/release-deployments",
        headers=r.s4.h.auth(team["tester_token"]),
    )
    assert deployments.status_code == 404
    active = client.get(
        f"/api/v1/projects/{other_project}/environment-active-release",
        params={"target_env": "production"},
        headers=r.s4.h.auth(team["tester_token"]),
    )
    assert active.status_code == 404
    rollbacks = client.get(
        f"/api/v1/projects/{other_project}/release-rollbacks",
        headers=r.s4.h.auth(team["tester_token"]),
    )
    assert rollbacks.status_code == 404
    cross_rollback = r.s4.post(
        client,
        team["agent_token"],
        f"/api/v1/projects/{other_project}/release-rollbacks",
        {
            "target_build_id": build_id,
            "target_env": "production",
            "rollback_reason": "cross project rollback must be hidden",
            "rollback_ref": "rollback/neg4",
        },
        "neg4-rollback",
    )
    assert cross_rollback.status_code == 404
    assert cross_rollback.json()["error"]["code"] == "not_found"


def test_neg_rel05_stale_pointer_cas(client, db_url, monkeypatch):
    from control_plane import release as release_kernel

    team = r.team(client)
    build_id = r.verified_build(client, team, "neg5s", version_tag="v16.0.0")
    deployed = r.deploy(client, team, build_id, "neg5s", level="R1")
    assert deployed.status_code == 200, deployed.text
    original = release_kernel._active_release

    def stale(session, project_id, target_env):
        active, deployment = original(session, project_id, target_env)
        if active is not None:
            session.expunge(active)
            active.version += 100
        return active, deployment

    monkeypatch.setattr(release_kernel, "_active_release", stale)
    conflict = r.deploy(client, team, build_id, "neg5s2", level="R1")
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "stale_version"
    with contextlib.closing(sqlite3.connect(r.s4.db_path(db_url))) as connection:
        assert (
            connection.execute("SELECT COUNT(*) FROM release_deployments").fetchone()[0]
            == 1
        )


def test_neg_rel05_append_only_triggers(client, db_url):
    team = r.team(client)
    build_id = r.verified_build(client, team, "neg5", version_tag="v14.0.0")
    deployed = r.deploy(client, team, build_id, "neg5", level="R1")
    assert deployed.status_code == 200, deployed.text
    deploy_id = deployed.json()["deployment"]["deployment_id"]
    with contextlib.closing(sqlite3.connect(r.s4.db_path(db_url))) as connection:
        try:
            connection.execute(
                "UPDATE release_deployments SET deployment_ref='x' WHERE id=?",
                (deploy_id,),
            )
        except sqlite3.IntegrityError:
            pass
        else:
            raise AssertionError("release_deployments append-only trigger missing")
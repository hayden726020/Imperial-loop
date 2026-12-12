"""Release build, R0-R3 deployment, and rollback kernel for CORE-010."""

from __future__ import annotations

import re

from sqlalchemy import delete, select, update

from .models import (
    EnvironmentActiveRelease,
    MergeRecord,
    Project,
    ProjectMembership,
    ReleaseApproval,
    ReleaseBuild,
    ReleaseBuildEvent,
    ReleaseDeployment,
    ReleaseRollback,
)
from .service import SUPREME, ActorContext, DomainError, new_id, now

LEVEL_ENV = {"R0": "dev", "R1": "staging", "R2": "preprod", "R3": "production"}
PLATFORM_KEYS = ("web", "desktop", "mobile")
PLATFORM_STATUS = {"unknown", "not_verified", "verified", "not_applicable"}


def _sha40(value: str, field: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{40}", value):
        raise DomainError("validation_error", f"{field} must be 40 lowercase hex", 422)
    return value


def _sha256(value: str, field: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise DomainError(
            "validation_error", f"{field} must be 64 lowercase hex", 422
        )
    return value


def _validate_platform(value) -> dict:
    if not isinstance(value, dict):
        raise DomainError("platform_compat_invalid", "platform_compat must be an object", 422)
    for key in PLATFORM_KEYS:
        item = value.get(key)
        if not isinstance(item, dict) or item.get("status") not in PLATFORM_STATUS:
            raise DomainError(
                "platform_compat_invalid", "platform compat status is invalid", 422
            )
        note = item.get("note", "")
        if not isinstance(note, str):
            raise DomainError("platform_compat_invalid", "platform note is invalid", 422)
    return value


def _build_view(row: ReleaseBuild) -> dict:
    return {
        "build_id": row.id,
        "project_id": row.project_id,
        "version_tag": row.version_tag,
        "git_commit_sha": row.git_commit_sha,
        "merge_record_id": row.merge_record_id,
        "artifact_uri": row.artifact_uri,
        "artifact_sha256": row.artifact_sha256,
        "signature_ref": row.signature_ref,
        "signature_status": row.signature_status,
        "platform_compat": row.platform_compat,
        "status": row.status,
        "created_by": row.created_by,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "version": row.version,
    }


def _deployment_view(row: ReleaseDeployment) -> dict:
    return {
        "deployment_id": row.id,
        "project_id": row.project_id,
        "build_id": row.build_id,
        "target_env": row.target_env,
        "release_level": row.release_level,
        "artifact_sha256": row.artifact_sha256,
        "previous_build_id": row.previous_build_id,
        "deployed_by": row.deployed_by,
        "deployment_ref": row.deployment_ref,
        "deployed_at": row.deployed_at,
    }


def _approval_view(row: ReleaseApproval) -> dict:
    return {
        "approval_id": row.id,
        "project_id": row.project_id,
        "build_id": row.build_id,
        "artifact_sha256": row.artifact_sha256,
        "target_env": row.target_env,
        "release_level": row.release_level,
        "approved_by": row.approved_by,
        "approval_ref": row.approval_ref,
        "created_at": row.created_at,
    }


def _rollback_view(row: ReleaseRollback) -> dict:
    return {
        "rollback_id": row.id,
        "project_id": row.project_id,
        "target_env": row.target_env,
        "from_build_id": row.from_build_id,
        "target_build_id": row.target_build_id,
        "rollback_reason": row.rollback_reason,
        "rolled_back_by": row.rolled_back_by,
        "rollback_ref": row.rollback_ref,
        "created_at": row.created_at,
    }


def _active_view(row: EnvironmentActiveRelease) -> dict:
    return {
        "project_id": row.project_id,
        "target_env": row.target_env,
        "active_build_id": row.active_build_id,
        "active_deployment_id": row.active_deployment_id,
        "updated_at": row.updated_at,
        "version": row.version,
    }


def _member_or_404(service, session, actor: ActorContext, project_id: str) -> None:
    if actor.actor_type == SUPREME:
        return
    membership = session.execute(
        select(ProjectMembership).where(
            ProjectMembership.project_id == project_id,
            ProjectMembership.actor_id == actor.actor_id,
        )
    ).scalar_one_or_none()
    if membership is None:
        raise DomainError("not_found", "object not found", 404)


def _event(
    service,
    session,
    actor: ActorContext,
    build: ReleaseBuild,
    event_type: str,
    frm: str,
    to: str,
    *,
    details: dict | None = None,
) -> None:
    session.add(
        ReleaseBuildEvent(
            id=new_id("RELEVT"),
            project_id=build.project_id,
            build_id=build.id,
            event_type=event_type,
            from_status=frm,
            to_status=to,
            actor_id=actor.actor_id,
            created_at=now(),
        )
    )
    service._audit(
        session,
        actor_type=actor.actor_type,
        actor_id=actor.actor_id,
        action=f"release.build.{event_type}",
        object_type="release_build",
        object_id=build.id,
        project_id=build.project_id,
        payload={"from_status": frm, "to_status": to, **(details or {})},
    )


def _require_build(service, session, actor: ActorContext, build_id: str) -> ReleaseBuild:
    build = session.get(ReleaseBuild, build_id)
    if build is None:
        raise DomainError("not_found", "release build not found", 404)
    _member_or_404(service, session, actor, build.project_id)
    return build


def _active_release(
    session, project_id: str, target_env: str
) -> tuple[EnvironmentActiveRelease | None, ReleaseDeployment | None]:
    active = session.execute(
        select(EnvironmentActiveRelease).where(
            EnvironmentActiveRelease.project_id == project_id,
            EnvironmentActiveRelease.target_env == target_env,
        )
    ).scalar_one_or_none()
    if active is None:
        return None, None
    deployment = session.get(ReleaseDeployment, active.active_deployment_id)
    return active, deployment


def _check_env_level(level: str, target_env: str) -> None:
    if level not in LEVEL_ENV:
        raise DomainError("invalid_release_level", "release level is invalid", 422)
    if LEVEL_ENV[level] != target_env:
        raise DomainError(
            "target_env_mismatch", "target env does not match release level", 409
        )


def verify_release_signature(build: ReleaseBuild) -> None:
    """§4.3.1：签名必须 `verified` 且未被撤销；未验证签名不得部署。"""
    if build.signature_status == "revoked":
        raise DomainError("release_build_revoked", "build signature is revoked", 409)
    if build.signature_status != "verified":
        raise DomainError("signature_not_verified", "signature is not verified", 409)


def _require_deployable_in_tx(build: ReleaseBuild) -> None:
    if build.status == "revoked" or build.signature_status == "revoked":
        raise DomainError("release_build_revoked", "build is revoked", 409)
    if build.status != "verified":
        raise DomainError("release_build_not_verified", "build is not verified", 409)
    verify_release_signature(build)


def _require_deployable(build: ReleaseBuild) -> None:
    _require_deployable_in_tx(build)


def _r3_approval(service, session, build: ReleaseBuild, target_env: str) -> ReleaseApproval:
    exact = session.execute(
        select(ReleaseApproval).where(
            ReleaseApproval.project_id == build.project_id,
            ReleaseApproval.build_id == build.id,
            ReleaseApproval.artifact_sha256 == build.artifact_sha256,
            ReleaseApproval.target_env == target_env,
            ReleaseApproval.release_level == "R3",
        )
    ).scalar_one_or_none()
    if exact is not None:
        return exact
    stale = session.execute(
        select(ReleaseApproval.id)
        .where(
            ReleaseApproval.project_id == build.project_id,
            ReleaseApproval.target_env == target_env,
            ReleaseApproval.release_level == "R3",
        )
        .limit(1)
    ).scalars().first()
    if stale is not None:
        raise DomainError("r3_approval_stale", "R3 approval is stale", 409)
    raise DomainError("r3_approval_missing", "R3 approval is missing", 409)


def _require_r3_approval_in_tx(
    service, session, build: ReleaseBuild, target_env: str
) -> ReleaseApproval:
    return _r3_approval(service, session, build, target_env)


def create_build(
    service, actor: ActorContext, project_id: str, *, payload: dict, idempotency_key: str | None
) -> dict:
    with service.database.session() as session, session.begin():
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, "release.build.create", project_id)
        request = {"project_id": project_id, "actor_id": actor.actor_id, "payload": payload}

        def action():
            commit_sha = _sha40(payload["git_commit_sha"], "git_commit_sha")
            artifact_sha = _sha256(payload["artifact_sha256"], "artifact_sha256")
            platform = _validate_platform(payload["platform_compat"])
            merge_record_id = payload.get("merge_record_id")
            if merge_record_id is not None:
                merge = session.get(MergeRecord, merge_record_id)
                if merge is None or merge.project_id != project_id:
                    raise DomainError(
                        "merge_record_mismatch", "merge record is not in this project", 409
                    )
            duplicate = session.execute(
                select(ReleaseBuild.id).where(
                    ReleaseBuild.project_id == project_id,
                    ReleaseBuild.version_tag == payload["version_tag"],
                )
            ).scalars().first()
            if duplicate is not None:
                raise DomainError("version_tag_conflict", "version_tag already exists", 409)
            build = ReleaseBuild(
                id=new_id("RELB"),
                project_id=project_id,
                version_tag=payload["version_tag"].strip(),
                git_commit_sha=commit_sha,
                merge_record_id=merge_record_id,
                artifact_uri=payload["artifact_uri"].strip(),
                artifact_sha256=artifact_sha,
                signature_ref=payload["signature_ref"].strip(),
                signature_status=payload["signature_status"],
                platform_compat=platform,
                status="created",
                created_by=actor.actor_id,
                created_at=now(),
                updated_at=now(),
                version=1,
            )
            session.add(build)
            session.flush()
            _event(service, session, actor, build, "created", "none", "created")
            return {"build": _build_view(build)}

        return service._idempotent(
            session,
            f"release.build.create:{project_id}:{actor.actor_id}",
            idempotency_key,
            request,
            action,
        )


def list_builds(
    service, actor: ActorContext, project_id: str, *, status: str | None, limit: int, offset: int
) -> dict:
    with service.database.session() as session:
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, "release.read", project_id)
        query = select(ReleaseBuild).where(ReleaseBuild.project_id == project_id)
        if status is not None:
            query = query.where(ReleaseBuild.status == status)
        rows = session.execute(
            query.order_by(ReleaseBuild.created_at.desc(), ReleaseBuild.id.desc())
            .offset(offset)
            .limit(limit)
        ).scalars().all()
        return {"items": [_build_view(row) for row in rows]}


def get_build(service, actor: ActorContext, build_id: str) -> dict:
    with service.database.session() as session:
        build = _require_build(service, session, actor, build_id)
        service._authorize(session, actor, "release.read", build.project_id)
        return {"build": _build_view(build)}


def verify_build(
    service, actor: ActorContext, build_id: str, *, payload: dict, idempotency_key: str | None
) -> dict:
    with service.database.session() as session, session.begin():
        build = _require_build(service, session, actor, build_id)
        service._authorize(session, actor, "release.build.verify", build.project_id)
        request = {"build_id": build_id, "actor_id": actor.actor_id, "payload": payload}

        def action():
            if build.status == "revoked":
                raise DomainError("build_revoked", "build is revoked", 409)
            if build.status != "created":
                raise DomainError("build_status_invalid", "build status is invalid", 409)
            outcome = payload["outcome"]
            if outcome == "verified" and build.signature_status != "verified":
                raise DomainError(
                    "signature_not_verified", "signature is not verified", 409
                )
            signature_ref = (payload.get("signature_ref") or "").strip()
            values = {
                "status": outcome,
                "updated_at": now(),
                "version": ReleaseBuild.version + 1,
            }
            if signature_ref:
                values["signature_ref"] = signature_ref
            result = session.execute(
                update(ReleaseBuild)
                .where(ReleaseBuild.id == build.id, ReleaseBuild.version == build.version)
                .values(**values)
            )
            if result.rowcount != 1:
                raise DomainError("stale_version", "build changed before request", 409)
            session.refresh(build)
            details = {"signature_ref": signature_ref} if signature_ref else None
            _event(
                service,
                session,
                actor,
                build,
                outcome,
                "created",
                outcome,
                details=details,
            )
            return {"build": _build_view(build)}

        return service._idempotent(
            session,
            f"release.build.verify:{build_id}:{actor.actor_id}",
            idempotency_key,
            request,
            action,
        )


def revoke_build(
    service, actor: ActorContext, build_id: str, *, payload: dict, idempotency_key: str | None
) -> dict:
    with service.database.session() as session, session.begin():
        build = _require_build(service, session, actor, build_id)
        service._authorize(session, actor, "release.build.revoke", build.project_id)
        request = {"build_id": build_id, "actor_id": actor.actor_id, "payload": payload}

        def action():
            if build.status == "revoked":
                raise DomainError("build_revoked", "build is already revoked", 409)
            if build.status not in ("created", "verified", "failed"):
                raise DomainError("build_status_invalid", "build status is invalid", 409)
            previous = build.status
            result = session.execute(
                update(ReleaseBuild)
                .where(ReleaseBuild.id == build.id, ReleaseBuild.version == build.version)
                .values(
                    status="revoked",
                    signature_status="revoked",
                    updated_at=now(),
                    version=ReleaseBuild.version + 1,
                )
            )
            if result.rowcount != 1:
                raise DomainError("stale_version", "build changed before request", 409)
            active_rows = session.execute(
                select(EnvironmentActiveRelease).where(
                    EnvironmentActiveRelease.project_id == build.project_id,
                    EnvironmentActiveRelease.active_build_id == build.id,
                )
            ).scalars().all()
            cleared_environments = sorted(row.target_env for row in active_rows)
            if active_rows:
                session.execute(
                    delete(EnvironmentActiveRelease).where(
                        EnvironmentActiveRelease.project_id == build.project_id,
                        EnvironmentActiveRelease.active_build_id == build.id,
                    )
                )
            session.refresh(build)
            _event(
                service,
                session,
                actor,
                build,
                "revoked",
                previous,
                "revoked",
                details={
                    "reason": payload["reason"],
                    "cleared_active_environments": cleared_environments,
                },
            )
            return {"build": _build_view(build)}

        return service._idempotent(
            session,
            f"release.build.revoke:{build_id}:{actor.actor_id}",
            idempotency_key,
            request,
            action,
        )


def create_approval(
    service, actor: ActorContext, project_id: str, *, payload: dict, idempotency_key: str | None
) -> dict:
    with service.database.session() as session, session.begin():
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, "release.approval.create", project_id)
        request = {"project_id": project_id, "actor_id": actor.actor_id, "payload": payload}

        def action():
            build = session.get(ReleaseBuild, payload["build_id"])
            if build is None or build.project_id != project_id:
                raise DomainError("not_found", "release build not found", 404)
            _require_deployable(build)
            artifact_sha = _sha256(payload["artifact_sha256"], "artifact_sha256")
            if artifact_sha != build.artifact_sha256:
                raise DomainError("artifact_mismatch", "artifact hash mismatch", 409)
            duplicate = session.execute(
                select(ReleaseApproval.id).where(
                    ReleaseApproval.project_id == project_id,
                    ReleaseApproval.build_id == build.id,
                    ReleaseApproval.artifact_sha256 == artifact_sha,
                    ReleaseApproval.target_env == payload["target_env"],
                    ReleaseApproval.release_level == "R3",
                )
            ).scalars().first()
            if duplicate is not None:
                raise DomainError(
                    "duplicate_r3_approval", "R3 approval already exists", 409
                )
            approval = ReleaseApproval(
                id=new_id("RELAPP"),
                project_id=project_id,
                build_id=build.id,
                artifact_sha256=artifact_sha,
                target_env=payload["target_env"],
                release_level="R3",
                approved_by=actor.actor_id,
                approval_ref=payload["approval_ref"].strip(),
                created_at=now(),
            )
            session.add(approval)
            session.flush()
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="release.r3_approved",
                object_type="release_approval",
                object_id=approval.id,
                project_id=project_id,
                payload={
                    "build_id": build.id,
                    "artifact_sha256": artifact_sha,
                    "target_env": approval.target_env,
                },
            )
            return {"approval": _approval_view(approval)}

        return service._idempotent(
            session,
            f"release.approval:{project_id}:{actor.actor_id}",
            idempotency_key,
            request,
            action,
        )


def list_approvals(service, actor: ActorContext, build_id: str) -> dict:
    with service.database.session() as session:
        build = _require_build(service, session, actor, build_id)
        service._authorize(session, actor, "release.read", build.project_id)
        rows = session.execute(
            select(ReleaseApproval)
            .where(ReleaseApproval.build_id == build.id)
            .order_by(ReleaseApproval.created_at.asc())
        ).scalars().all()
        return {"items": [_approval_view(row) for row in rows]}


def deploy(
    service, actor: ActorContext, project_id: str, *, payload: dict, idempotency_key: str | None
) -> dict:
    with service.database.session() as session, session.begin():
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, "release.deploy", project_id)
        level = payload["release_level"]
        target_env = payload["target_env"]
        if level == "R3" and actor.actor_type != SUPREME:
            raise DomainError(
                "r3_requires_governor", "R3 release requires governor", 403
            )
        request = {"project_id": project_id, "actor_id": actor.actor_id, "payload": payload}

        def action():
            _check_env_level(level, target_env)
            build = session.get(ReleaseBuild, payload["build_id"])
            if build is None or build.project_id != project_id:
                raise DomainError("not_found", "release build not found", 404)
            _require_deployable(build)
            if level == "R3":
                _r3_approval(service, session, build, target_env)
            active, _deployment = _active_release(session, project_id, target_env)
            previous_build_id = active.active_build_id if active is not None else None
            deployment = ReleaseDeployment(
                id=new_id("RELDEP"),
                project_id=project_id,
                build_id=build.id,
                target_env=target_env,
                release_level=level,
                artifact_sha256=build.artifact_sha256,
                previous_build_id=previous_build_id,
                deployed_by=actor.actor_id,
                deployment_ref=payload["deployment_ref"].strip(),
                idempotency_key=idempotency_key or "",
                deployed_at=now(),
            )
            session.add(deployment)
            session.flush()
            if active is None:
                active = EnvironmentActiveRelease(
                    id=new_id("RELACT"),
                    project_id=project_id,
                    target_env=target_env,
                    active_build_id=build.id,
                    active_deployment_id=deployment.id,
                    updated_at=now(),
                    version=1,
                )
                session.add(active)
                session.flush()
            else:
                result = session.execute(
                    update(EnvironmentActiveRelease)
                    .where(
                        EnvironmentActiveRelease.id == active.id,
                        EnvironmentActiveRelease.version == active.version,
                    )
                    .values(
                        active_build_id=build.id,
                        active_deployment_id=deployment.id,
                        updated_at=now(),
                        version=EnvironmentActiveRelease.version + 1,
                    )
                )
                if result.rowcount != 1:
                    raise DomainError(
                        "stale_version", "active release changed before request", 409
                    )
                session.refresh(active)
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="release.deployed",
                object_type="release_deployment",
                object_id=deployment.id,
                project_id=project_id,
                payload={
                    "build_id": build.id,
                    "target_env": target_env,
                    "release_level": level,
                    "previous_build_id": previous_build_id,
                },
            )
            return {
                "deployment": _deployment_view(deployment),
                "active_release": _active_view(active),
            }

        return service._idempotent(
            session,
            f"release.deploy:{project_id}:{actor.actor_id}",
            idempotency_key,
            request,
            action,
        )


def list_deployments(
    service,
    actor: ActorContext,
    project_id: str,
    *,
    target_env: str | None,
    limit: int,
    offset: int,
) -> dict:
    with service.database.session() as session:
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, "release.read", project_id)
        query = select(ReleaseDeployment).where(ReleaseDeployment.project_id == project_id)
        if target_env is not None:
            query = query.where(ReleaseDeployment.target_env == target_env)
        rows = session.execute(
            query.order_by(ReleaseDeployment.deployed_at.desc(), ReleaseDeployment.id.desc())
            .offset(offset)
            .limit(limit)
        ).scalars().all()
        return {"items": [_deployment_view(row) for row in rows]}


def get_active_release(
    service, actor: ActorContext, project_id: str, *, target_env: str
) -> dict:
    with service.database.session() as session:
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, "release.read", project_id)
        active, deployment = _active_release(session, project_id, target_env)
        return {
            "target_env": target_env,
            "active_release": _active_view(active) if active is not None else None,
            "deployment": _deployment_view(deployment) if deployment is not None else None,
        }


def rollback(
    service, actor: ActorContext, project_id: str, *, payload: dict, idempotency_key: str | None
) -> dict:
    with service.database.session() as session, session.begin():
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, "release.rollback", project_id)
        target_env = payload["target_env"]
        active, active_deployment = _active_release(session, project_id, target_env)
        if (
            active_deployment is not None
            and active_deployment.release_level == "R3"
            and actor.actor_type != SUPREME
        ):
            raise DomainError(
                "r3_requires_governor", "R3 rollback requires governor", 403
            )
        request = {"project_id": project_id, "actor_id": actor.actor_id, "payload": payload}

        def action():
            active, active_deployment = _active_release(session, project_id, target_env)
            if active is None or active_deployment is None:
                raise DomainError(
                    "active_release_missing", "target env has no active release", 409
                )
            if active_deployment.release_level == "R3" and actor.actor_type != SUPREME:
                raise DomainError(
                    "r3_requires_governor", "R3 rollback requires governor", 403
                )
            target = session.get(ReleaseBuild, payload["target_build_id"])
            if target is None or target.project_id != project_id:
                raise DomainError("not_found", "target build not found", 404)
            if target.id == active.active_build_id:
                raise DomainError(
                    "rollback_same_build", "cannot rollback to the active build", 409
                )
            _require_deployable(target)
            prior = session.execute(
                select(ReleaseDeployment)
                .where(
                    ReleaseDeployment.project_id == project_id,
                    ReleaseDeployment.target_env == target_env,
                    ReleaseDeployment.build_id == target.id,
                )
                .order_by(
                    ReleaseDeployment.deployed_at.desc(), ReleaseDeployment.id.desc()
                )
                .limit(1)
            ).scalar_one_or_none()
            if prior is None:
                raise DomainError(
                    "rollback_target_invalid",
                    "target build was never deployed in this environment",
                    409,
                )
            row = ReleaseRollback(
                id=new_id("RELRB"),
                project_id=project_id,
                target_env=target_env,
                from_build_id=active.active_build_id,
                target_build_id=target.id,
                rollback_reason=payload["rollback_reason"].strip(),
                rolled_back_by=actor.actor_id,
                rollback_ref=payload["rollback_ref"].strip(),
                idempotency_key=idempotency_key or "",
                created_at=now(),
            )
            session.add(row)
            session.flush()
            result = session.execute(
                update(EnvironmentActiveRelease)
                .where(
                    EnvironmentActiveRelease.id == active.id,
                    EnvironmentActiveRelease.version == active.version,
                )
                .values(
                    active_build_id=target.id,
                    active_deployment_id=prior.id,
                    updated_at=now(),
                    version=EnvironmentActiveRelease.version + 1,
                )
            )
            if result.rowcount != 1:
                raise DomainError(
                    "stale_version", "active release changed before request", 409
                )
            session.refresh(active)
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="release.rolled_back",
                object_type="release_rollback",
                object_id=row.id,
                project_id=project_id,
                payload={
                    "target_env": target_env,
                    "from_build_id": row.from_build_id,
                    "target_build_id": row.target_build_id,
                },
            )
            return {
                "rollback": _rollback_view(row),
                "active_release": _active_view(active),
            }

        return service._idempotent(
            session,
            f"release.rollback:{project_id}:{actor.actor_id}",
            idempotency_key,
            request,
            action,
        )


def list_rollbacks(
    service,
    actor: ActorContext,
    project_id: str,
    *,
    target_env: str | None,
    limit: int,
    offset: int,
) -> dict:
    with service.database.session() as session:
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, "release.read", project_id)
        query = select(ReleaseRollback).where(ReleaseRollback.project_id == project_id)
        if target_env is not None:
            query = query.where(ReleaseRollback.target_env == target_env)
        rows = session.execute(
            query.order_by(ReleaseRollback.created_at.desc(), ReleaseRollback.id.desc())
            .offset(offset)
            .limit(limit)
        ).scalars().all()
        return {"items": [_rollback_view(row) for row in rows]}
"""Phase 6 P6-S2: trusted Git/CI evidence and read-only Merge Gate (CORE-007/008).

Internal core module per ADR-08 §5.2: no ``Protocol``/``ABC``/``ABCMeta`` and no
nested write transaction.  Rejection audits stay outside the write lock; the
trusted merge gate itself is strictly read-only.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from . import git_adapter, xingbu
from .models import (
    AcceptanceReview,
    BranchProtectionEvidence,
    GitDelivery,
    MergeApproval,
    Project,
    ProjectMembership,
    RemoteCiEvidence,
    Task,
    TaskRevision,
)
from .service import (
    ACTION_ROLES,
    PROJECT_ROLE_CAP,
    ActorContext,
    DomainError,
    SUPREME,
    evaluate_multimodule_requirements,
    latest_delivery_for_revision,
    m3_approval_reasons,
    module_gate_reasons,
    new_id,
    now,
)

SHA40_RE = re.compile(r"^[0-9a-f]{40}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

CI_PROVIDERS = {"github_actions", "gitea_actions", "gitlab_ci", "local_deterministic"}
REAL_CI_PROVIDERS = {"github_actions", "gitea_actions", "gitlab_ci"}
CI_CONCLUSIONS = {"success", "failure", "neutral", "cancelled", "skipped"}
BRANCH_PROVIDERS = {"github", "gitea", "gitlab"}
BRANCH_VERDICTS = {"protected", "unprotected", "unverifiable", "blocked"}

MESSAGES = {
    "stale_revision": "expected revision is not the current revision",
    "task_blocked": "task is not in a mergeable lifecycle state",
    "missing_xingbu_acceptance": "current revision has no xingbu acceptance review",
    "latest_review_not_passed": "latest xingbu acceptance review is not passed",
    "self_acceptance_forbidden": "reviewer must be independent from the developer side",
    "base_sha_mismatch": "base_sha does not match the delivery",
    "head_sha_mismatch": "head_sha does not match the delivery",
    "acceptance_sha_mismatch": "acceptance review sha does not match the delivery",
    "delivery_mismatch": "delivery is missing for the current revision",
    "module_ci_missing": "required module CI check has no passing record",
    "module_ci_failed": "required module CI check failed",
    "review_layer_missing": "required review layer has not passed",
    "review_layer_failed": "required review layer failed",
    "m3_requires_governor": "M3 merge requires supreme governor",
    "m3_approval_missing": "effective M3 merge requires a supreme governor approval",
    "m3_approval_stale": "M3 approval is bound to a stale delivery or head",
    "remote_ci_evidence_required": "real remote CI evidence is required",
    "ci_evidence_forged": "local deterministic CI evidence cannot satisfy a real remote gate",
    "branch_protection_unverified": "branch protection has not been verified",
    "branch_protection_unprotected": "target branch is not protected",
}

_STATUS_403 = {
    "self_acceptance_forbidden",
    "m3_requires_governor",
    "ci_evidence_forged",
}


def _status_for(code: str) -> int:
    return 403 if code in _STATUS_403 else 409


def _sha40(value, field: str) -> str:
    if not isinstance(value, str) or not SHA40_RE.fullmatch(value):
        raise DomainError(
            "validation_error", f"{field} must be 40 lowercase hex characters", 422
        )
    return value


def _sha256(value, field: str) -> str:
    if not isinstance(value, str) or not SHA256_RE.fullmatch(value):
        raise DomainError(
            "validation_error", f"{field} must be 64 lowercase hex characters", 422
        )
    return value


def _text(value, field: str, maximum: int) -> str:
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= maximum:
        raise DomainError("validation_error", f"{field} is invalid", 422)
    return value.strip()


def _home_root() -> Path | None:
    try:
        return Path.home().resolve()
    except (OSError, RuntimeError):
        return None


def _reject_worktree(message: str):
    raise DomainError("invalid_worktree_ref", message, 422)


def validate_worktree_ref(value) -> str:
    """Reject non-isolated worktree refs (``invalid_worktree_ref`` 422)."""

    if not isinstance(value, str) or not value.strip():
        _reject_worktree("worktree_ref is invalid")
    raw = value.strip()
    if raw in {".", "./", ".\\"} or raw.startswith("~"):
        _reject_worktree("worktree_ref must point at an isolated worktree")
    path = Path(raw)
    home = _home_root()
    if path.is_absolute():
        try:
            git_adapter._validate_repo(path)
        except git_adapter.GitAdapterError as exc:
            raise DomainError(
                "invalid_worktree_ref",
                "worktree_ref must point at an isolated git worktree",
                422,
            ) from exc
        resolved = path.resolve()
        if home is not None and git_adapter._is_within(resolved, home):
            _reject_worktree("worktree_ref must not point at a user home directory")
        return raw
    if raw.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", raw):
        _reject_worktree("worktree_ref must be relative")
    parts = [part for part in re.split(r"[\\/]+", raw) if part]
    if not parts or any(part in {"..", "."} for part in parts):
        _reject_worktree("worktree_ref must stay inside the workspace")
    host = git_adapter._host_root().resolve()
    isolated = (host / ".runtime" / "worktrees").resolve()
    resolved = (host / raw).resolve()
    if not git_adapter._is_within(resolved, isolated):
        _reject_worktree("worktree_ref must point at the isolated worktree root")
    if home is not None and git_adapter._is_within(resolved, home):
        _reject_worktree("worktree_ref must not point at a user home directory")
    for root in git_adapter._forbidden_roots():
        plan = (Path(root) / "Plan").resolve()
        if git_adapter._is_within(resolved, plan):
            _reject_worktree("worktree_ref must not point at protected assets")
    return raw


def _membership(session, actor: ActorContext, project_id: str):
    return session.execute(
        select(ProjectMembership).where(
            ProjectMembership.project_id == project_id,
            ProjectMembership.actor_id == actor.actor_id,
        )
    ).scalar_one_or_none()


def _require_delivery(session, actor: ActorContext, delivery_id: str) -> GitDelivery:
    delivery = session.get(GitDelivery, delivery_id)
    if delivery is None:
        raise DomainError("not_found", "delivery not found", 404)
    if session.get(Task, delivery.task_id) is None:
        raise DomainError("not_found", "task not found", 404)
    if actor.actor_type != SUPREME and _membership(session, actor, delivery.project_id) is None:
        raise DomainError("not_found", "delivery not found", 404)
    return delivery


CI_PAYLOAD_KEYS = {
    "head_sha",
    "provider",
    "run_id",
    "check_name",
    "conclusion",
    "exit_code",
    "pr_number",
    "evidence_url",
    "evidence_sha256",
}

BP_PAYLOAD_KEYS = {
    "provider",
    "repo_ref",
    "branch",
    "protected",
    "required_checks",
    "ruleset_ref",
    "http_status",
    "verdict",
    "evidence_ref",
    "evidence_sha256",
}


def _require_payload_object(payload, allowed: set[str]) -> dict:
    if not isinstance(payload, dict):
        raise DomainError("validation_error", "payload must be an object", 422)
    if set(payload) - allowed:
        raise DomainError("validation_error", "payload contains unknown fields", 422)
    return payload


def _normalize_ci_payload(payload: dict) -> dict:
    payload = _require_payload_object(payload, CI_PAYLOAD_KEYS)
    head_sha = _sha40(payload.get("head_sha"), "head_sha")
    provider = payload.get("provider")
    if provider not in CI_PROVIDERS:
        raise DomainError("validation_error", "provider is invalid", 422)
    run_id = _text(payload.get("run_id"), "run_id", 200)
    check_name = _text(payload.get("check_name"), "check_name", 200)
    conclusion = payload.get("conclusion")
    if conclusion not in CI_CONCLUSIONS:
        raise DomainError("validation_error", "conclusion is invalid", 422)
    exit_code = payload.get("exit_code")
    if exit_code is not None:
        if isinstance(exit_code, bool) or not isinstance(exit_code, int) or not 0 <= exit_code <= 255:
            raise DomainError("validation_error", "exit_code is invalid", 422)
    pr_number = payload.get("pr_number")
    if pr_number is not None:
        if isinstance(pr_number, bool) or not isinstance(pr_number, int) or pr_number < 1:
            raise DomainError("validation_error", "pr_number is invalid", 422)
    evidence_url = _text(payload.get("evidence_url"), "evidence_url", 1000)
    evidence_sha256 = _sha256(payload.get("evidence_sha256"), "evidence_sha256")
    if conclusion == "success" and exit_code != 0:
        raise DomainError(
            "validation_error", "success requires exit_code=0", 422
        )
    if conclusion in {"failure", "cancelled"} and (exit_code is None or exit_code == 0):
        raise DomainError(
            "validation_error", "failure/cancelled requires a non-zero exit_code", 422
        )
    return {
        "head_sha": head_sha,
        "provider": provider,
        "run_id": run_id,
        "check_name": check_name,
        "conclusion": conclusion,
        "exit_code": exit_code,
        "pr_number": pr_number,
        "evidence_url": evidence_url,
        "evidence_sha256": evidence_sha256,
    }


def _normalize_bp_payload(payload: dict) -> dict:
    payload = _require_payload_object(payload, BP_PAYLOAD_KEYS)
    provider = payload.get("provider")
    if provider not in BRANCH_PROVIDERS:
        raise DomainError("validation_error", "provider is invalid", 422)
    repo_ref = _text(payload.get("repo_ref"), "repo_ref", 200)
    branch = _text(payload.get("branch"), "branch", 200)
    protected = payload.get("protected")
    if not isinstance(protected, bool):
        raise DomainError("validation_error", "protected must be a boolean", 422)
    required_checks = payload.get("required_checks")
    if not isinstance(required_checks, list) or len(required_checks) > 64:
        raise DomainError("validation_error", "required_checks is invalid", 422)
    for item in required_checks:
        _text(item, "required_checks[]", 200)
    ruleset_ref = payload.get("ruleset_ref")
    if ruleset_ref is not None:
        ruleset_ref = _text(ruleset_ref, "ruleset_ref", 500)
    http_status = payload.get("http_status")
    if http_status is not None:
        if (
            isinstance(http_status, bool)
            or not isinstance(http_status, int)
            or not 100 <= http_status <= 599
        ):
            raise DomainError("validation_error", "http_status is invalid", 422)
    verdict = payload.get("verdict")
    if verdict not in BRANCH_VERDICTS:
        raise DomainError("validation_error", "verdict is invalid", 422)
    evidence_ref = _text(payload.get("evidence_ref"), "evidence_ref", 1000)
    evidence_sha256 = _sha256(payload.get("evidence_sha256"), "evidence_sha256")

    expected = None
    if http_status == 200:
        expected = "protected" if protected else "unprotected"
    elif http_status in (401, 403, 404):
        expected = "unverifiable" if not protected else None
    elif http_status is None or http_status == 429 or 500 <= http_status <= 599:
        expected = "blocked" if not protected else None
    if expected is None or verdict != expected:
        raise DomainError(
            "validation_error",
            "verdict must match the provider http_status/protected mapping",
            422,
        )
    return {
        "provider": provider,
        "repo_ref": repo_ref,
        "branch": branch,
        "protected": 1 if protected else 0,
        "required_checks_json": json.dumps(required_checks, ensure_ascii=False),
        "ruleset_ref": ruleset_ref,
        "http_status": http_status,
        "verdict": verdict,
        "evidence_ref": evidence_ref,
        "evidence_sha256": evidence_sha256,
    }


def _ci_view(row: RemoteCiEvidence) -> dict:
    return {
        "evidence_id": row.id,
        "project_id": row.project_id,
        "task_id": row.task_id,
        "delivery_id": row.delivery_id,
        "head_sha": row.head_sha,
        "provider": row.provider,
        "run_id": row.run_id,
        "check_name": row.check_name,
        "conclusion": row.conclusion,
        "exit_code": row.exit_code,
        "pr_number": row.pr_number,
        "evidence_url": row.evidence_url,
        "evidence_sha256": row.evidence_sha256,
        "recorded_by": row.recorded_by,
        "created_at": row.created_at,
    }


def _bp_view(row: BranchProtectionEvidence) -> dict:
    return {
        "evidence_id": row.id,
        "project_id": row.project_id,
        "provider": row.provider,
        "repo_ref": row.repo_ref,
        "branch": row.branch,
        "protected": bool(row.protected),
        "required_checks": json.loads(row.required_checks_json or "[]"),
        "ruleset_ref": row.ruleset_ref,
        "http_status": row.http_status,
        "verdict": row.verdict,
        "evidence_ref": row.evidence_ref,
        "evidence_sha256": row.evidence_sha256,
        "recorded_by": row.recorded_by,
        "verified_at": row.verified_at,
    }


def record_remote_ci_evidence(
    service, actor: ActorContext, delivery_id: str, *, payload: dict, idempotency_key: str | None
) -> dict:
    service._precheck_actor_type(actor, "ci.remote.record")
    normalized = _normalize_ci_payload(payload)
    if not isinstance(idempotency_key, str) or not idempotency_key.strip():
        raise DomainError("idempotency_key_required", "Idempotency-Key is required", 422)
    with service.database.session() as session, session.begin():
        delivery = _require_delivery(session, actor, delivery_id)
        service._authorize(session, actor, "ci.remote.record", delivery.project_id)
        scope = (
            f"ci.remote.evidence:{delivery.project_id}:{actor.actor_id}:{delivery.id}"
        )

        def action():
            validate_worktree_ref(delivery.worktree_ref)
            if normalized["head_sha"] != delivery.head_sha:
                raise DomainError(
                    "ci_evidence_head_mismatch",
                    "head_sha does not match the delivery",
                    409,
                )
            row = RemoteCiEvidence(
                id=new_id("RCI"),
                project_id=delivery.project_id,
                task_id=delivery.task_id,
                delivery_id=delivery.id,
                recorded_by=actor.actor_id,
                created_at=now(),
                **normalized,
            )
            session.add(row)
            try:
                session.flush()
            except IntegrityError as exc:
                raise DomainError(
                    "ci_evidence_conflict",
                    "the same CI run/check/head already exists",
                    409,
                ) from exc
            return {"evidence": _ci_view(row)}

        return service._idempotent(session, scope, idempotency_key, payload, action)


def list_remote_ci_evidence(
    service, actor: ActorContext, delivery_id: str, *, limit: int, offset: int
) -> dict:
    service._precheck_actor_type(actor, "ci.remote.read")
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 200:
        raise DomainError("validation_error", "limit is invalid", 422)
    if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
        raise DomainError("validation_error", "offset is invalid", 422)
    with service.database.session() as session:
        delivery = _require_delivery(session, actor, delivery_id)
        service._authorize(session, actor, "ci.remote.read", delivery.project_id)
        rows = session.execute(
            select(RemoteCiEvidence)
            .where(RemoteCiEvidence.delivery_id == delivery.id)
            .order_by(RemoteCiEvidence.created_at.desc(), RemoteCiEvidence.id.desc())
            .offset(offset)
            .limit(limit)
        ).scalars().all()
        return {"items": [_ci_view(row) for row in rows], "limit": limit, "offset": offset}


def record_branch_protection_evidence(
    service, actor: ActorContext, project_id: str, *, payload: dict, idempotency_key: str | None
) -> dict:
    service._precheck_actor_type(actor, "branch.protection.record")
    normalized = _normalize_bp_payload(payload)
    if not isinstance(idempotency_key, str) or not idempotency_key.strip():
        raise DomainError("idempotency_key_required", "Idempotency-Key is required", 422)
    with service.database.session() as session, session.begin():
        if session.get(Project, project_id) is None:
            raise DomainError("not_found", "project not found", 404)
        service._authorize(session, actor, "branch.protection.record", project_id)
        scope = f"branch.protection.evidence:{project_id}:{actor.actor_id}"

        def action():
            row = BranchProtectionEvidence(
                id=new_id("BPE"),
                project_id=project_id,
                recorded_by=actor.actor_id,
                verified_at=now(),
                **normalized,
            )
            session.add(row)
            session.flush()
            return {"evidence": _bp_view(row)}

        return service._idempotent(session, scope, idempotency_key, payload, action)


def list_branch_protection_evidence(
    service,
    actor: ActorContext,
    project_id: str,
    *,
    branch: str | None,
    limit: int,
    offset: int,
) -> dict:
    service._precheck_actor_type(actor, "branch.protection.read")
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 200:
        raise DomainError("validation_error", "limit is invalid", 422)
    if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
        raise DomainError("validation_error", "offset is invalid", 422)
    with service.database.session() as session:
        if session.get(Project, project_id) is None:
            raise DomainError("not_found", "project not found", 404)
        if actor.actor_type != SUPREME and _membership(session, actor, project_id) is None:
            raise DomainError("not_found", "project not found", 404)
        service._authorize(session, actor, "branch.protection.read", project_id)
        statement = select(BranchProtectionEvidence).where(
            BranchProtectionEvidence.project_id == project_id
        )
        if branch is not None:
            statement = statement.where(BranchProtectionEvidence.branch == branch)
        rows = session.execute(
            statement.order_by(
                BranchProtectionEvidence.verified_at.desc(),
                BranchProtectionEvidence.id.desc(),
            )
            .offset(offset)
            .limit(limit)
        ).scalars().all()
        return {"items": [_bp_view(row) for row in rows], "limit": limit, "offset": offset}


def _trusted_ci_evidence_in_tx(session, delivery: GitDelivery) -> str | None:
    real = session.execute(
        select(RemoteCiEvidence.id).where(
            RemoteCiEvidence.delivery_id == delivery.id,
            RemoteCiEvidence.head_sha == delivery.head_sha,
            RemoteCiEvidence.conclusion == "success",
            RemoteCiEvidence.provider.in_(sorted(REAL_CI_PROVIDERS)),
        )
    ).scalars().first()
    if real is not None:
        return None
    local = session.execute(
        select(RemoteCiEvidence.id).where(
            RemoteCiEvidence.delivery_id == delivery.id,
            RemoteCiEvidence.head_sha == delivery.head_sha,
            RemoteCiEvidence.conclusion == "success",
            RemoteCiEvidence.provider == "local_deterministic",
        )
    ).scalars().first()
    if local is not None:
        return "ci_evidence_forged"
    return "remote_ci_evidence_required"


def _branch_protection_ok_in_tx(
    session, project_id: str, *, branch: str = "main"
) -> str | None:
    row = session.execute(
        select(BranchProtectionEvidence)
        .where(
            BranchProtectionEvidence.project_id == project_id,
            BranchProtectionEvidence.branch == branch,
        )
        .order_by(
            BranchProtectionEvidence.verified_at.desc(),
            text("rowid DESC"),
        )
        .limit(1)
    ).scalar_one_or_none()
    if row is None or row.verdict in {"unverifiable", "blocked"}:
        return "branch_protection_unverified"
    if row.verdict == "unprotected":
        return "branch_protection_unprotected"
    return None


def enforce_merge_evidence_in_tx(
    session,
    delivery: GitDelivery,
    *,
    require_remote_ci: bool = True,
    require_branch_protection: bool = True,
    branch: str = "main",
) -> None:
    if require_remote_ci:
        code = _trusted_ci_evidence_in_tx(session, delivery)
        if code is not None:
            raise DomainError(code, MESSAGES[code], _status_for(code))
    if require_branch_protection:
        code = _branch_protection_ok_in_tx(
            session, delivery.project_id, branch=branch
        )
        if code is not None:
            raise DomainError(code, MESSAGES[code], _status_for(code))


def _authorize_readonly(
    session, actor: ActorContext, action: str, project_id: str, *, label: str
) -> None:
    """Read-only equivalent of ``service._authorize``: never writes an audit row."""

    allowed = ACTION_ROLES.get(action)
    if allowed is None or actor.actor_type not in allowed:
        raise DomainError(
            "forbidden", "actor is not permitted for this operation", 403
        )
    if project_id is not None and actor.actor_type != SUPREME:
        membership = _membership(session, actor, project_id)
        if membership is None:
            raise DomainError("not_found", f"{label} not found", 404)
        project_cap = PROJECT_ROLE_CAP.get(
            membership.project_role, membership.project_role
        )
        if project_cap not in allowed:
            raise DomainError(
                "forbidden", "actor is not permitted for this operation", 403
            )


def _latest_review(session, task_id: str, revision_id: str) -> AcceptanceReview | None:
    return session.execute(
        select(AcceptanceReview)
        .where(
            AcceptanceReview.task_id == task_id,
            AcceptanceReview.revision_id == revision_id,
        )
        .order_by(AcceptanceReview.created_at.desc(), AcceptanceReview.id.desc())
        .limit(1)
    ).scalar_one_or_none()


def check_trusted_merge_gate(
    service,
    actor: ActorContext,
    task_id: str,
    *,
    expected_revision_no: int,
    base_sha: str,
    head_sha: str,
    require_remote_ci: bool = True,
    require_branch_protection: bool = True,
) -> dict:
    service._precheck_actor_type(actor, "merge.trusted.check")
    if (
        isinstance(expected_revision_no, bool)
        or not isinstance(expected_revision_no, int)
        or expected_revision_no < 1
    ):
        raise DomainError("validation_error", "expected_revision_no is invalid", 422)
    _sha40(base_sha, "base_sha")
    _sha40(head_sha, "head_sha")
    if not isinstance(require_remote_ci, bool) or not isinstance(
        require_branch_protection, bool
    ):
        raise DomainError("validation_error", "requirement flags are invalid", 422)

    with service.database.session() as session:
        task = session.get(Task, task_id)
        if task is None:
            raise DomainError("not_found", "task not found", 404)
        _authorize_readonly(
            session, actor, "merge.trusted.check", task.project_id, label="task"
        )

        reasons: list[str] = []
        revision = None
        if not task.current_revision_id:
            reasons.append("stale_revision")
        else:
            revision = session.get(TaskRevision, task.current_revision_id)
            if revision is None:
                reasons.append("stale_revision")
        if (
            expected_revision_no != task.current_revision_no
            and "stale_revision" not in reasons
        ):
            reasons.append("stale_revision")
        if task.lifecycle_status != "test_passed":
            reasons.append("task_blocked")

        review = (
            _latest_review(session, task.id, revision.id) if revision is not None else None
        )
        delivery = (
            latest_delivery_for_revision(session, task.id, revision.id)
            if revision is not None
            else None
        )
        approval_ref = None
        if review is None:
            reasons.append("missing_xingbu_acceptance")
        elif review.verdict != "passed":
            reasons.append("latest_review_not_passed")
        if review is not None and review.verdict == "passed":
            if delivery is None:
                reasons.append("delivery_mismatch")
            else:
                if base_sha != delivery.base_sha:
                    reasons.append("base_sha_mismatch")
                if head_sha != delivery.head_sha:
                    reasons.append("head_sha_mismatch")
                if (
                    review.base_sha != delivery.base_sha
                    or review.head_sha != delivery.head_sha
                ):
                    reasons.append("acceptance_sha_mismatch")
                if xingbu._gate_self_violation(service, session, task, review) or (
                    delivery.submitted_by == review.reviewer_actor_id
                ):
                    reasons.append("self_acceptance_forbidden")
                requirements = evaluate_multimodule_requirements(session, delivery)
                reasons.extend(module_gate_reasons(session, delivery, review.id))
                if task.target_merge_risk == "M3" or (
                    requirements["min_merge_tier"] == "M3"
                    and requirements["matched_modules"]
                ):
                    if actor.actor_type != SUPREME:
                        reasons.append("m3_requires_governor")
                    else:
                        m3_reasons = m3_approval_reasons(
                            session, delivery, task.current_revision_no
                        )
                        reasons.extend(m3_reasons)
                        if not m3_reasons:
                            approval = session.execute(
                                select(MergeApproval)
                                .where(
                                    MergeApproval.task_id == task.id,
                                    MergeApproval.delivery_id == delivery.id,
                                    MergeApproval.head_sha == delivery.head_sha,
                                    MergeApproval.revision_no
                                    == task.current_revision_no,
                                )
                                .order_by(
                                    MergeApproval.created_at.desc(),
                                    MergeApproval.id.desc(),
                                )
                                .limit(1)
                            ).scalar_one_or_none()
                            if approval is not None:
                                approval_ref = approval.approval_ref
                if require_remote_ci:
                    ci_code = _trusted_ci_evidence_in_tx(session, delivery)
                    if ci_code is not None:
                        reasons.append(ci_code)
                if require_branch_protection:
                    bp_code = _branch_protection_ok_in_tx(
                        session, task.project_id, branch="main"
                    )
                    if bp_code is not None:
                        reasons.append(bp_code)

        reasons = list(dict.fromkeys(reasons))
        allowed = not reasons
        primary = reasons[0] if reasons else None
        return {
            "allowed": allowed,
            "decision": "allowed" if allowed else "denied",
            "code": "trusted_merge_gate_allowed" if allowed else "trusted_merge_gate_denied",
            "task_id": task_id,
            "revision_no": expected_revision_no,
            "review_id": review.id if review is not None else None,
            "m3_approval_ref": approval_ref,
            "status_code": _status_for(primary) if primary is not None else 200,
            "reasons": [
                {
                    "code": code,
                    "message": MESSAGES.get(code, code),
                    "status_code": _status_for(code),
                }
                for code in reasons
            ],
            "required": {
                "remote_ci": require_remote_ci,
                "branch_protection": require_branch_protection,
            },
            "checked_at": now(),
        }
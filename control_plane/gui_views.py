"""P7-S2 只读聚合投影（gui_views 工作台部分）。

实现冻结契约 §3.2.5 ``get_workbench_dashboard``：只读、零审计、零写事务、
零密钥/凭据/路径回显；非成员或项目不存在统一 404 ``project_not_found``。
受限测试员不返回普通工作台会话，仅收窄视图。遵循 ADR-08 §5.2 内部核心模块约束。
"""
from __future__ import annotations

from sqlalchemy import select

from .models import Project, Task, WorkbenchConversation
from .service import SUPREME, ActorContext, DomainError
from .team_chat import _conv, _membership_role, _restricted_tester


def get_workbench_dashboard(service, actor: ActorContext, project_id: str) -> dict:
    with service.database.session() as session:
        role = _membership_role(session, actor, project_id)
        restricted = _restricted_tester(actor, role)
        project = session.get(Project, project_id)
        member_ok = actor.actor_type == SUPREME or role is not None
        project_missing = project is None or not member_ok
    if project_missing:
        raise DomainError("project_not_found", "project not found", 404)
    if restricted:
        return {
            "project_id": project_id,
            "conversations": [],
            "summary": {"restricted_scope": True, "conversation_count": 0},
        }

    with service.database.session() as session:
        service._authorize(session, actor, "gui.workbench.read", project_id)
        stmt = select(WorkbenchConversation).where(
            WorkbenchConversation.project_id == project_id)
        if actor.actor_type != SUPREME:
            stmt = stmt.where(WorkbenchConversation.owner_actor_id == actor.actor_id)
        conv_rows = session.execute(
            stmt.order_by(WorkbenchConversation.updated_at.desc()).limit(20)
        ).scalars().all()
        task_rows = session.execute(
            select(Task).where(Task.project_id == project_id).limit(200)
        ).scalars().all()

    conversations = [_conv(row) for row in conv_rows]
    open_tasks = sum(
        1 for task in task_rows
        if getattr(task, "lifecycle_status", None) not in ("accepted", "cancelled")
    )
    return {
        "project_id": project_id,
        "conversations": conversations,
        "summary": {
            "conversation_count": len(conversations),
            "total_task_count": len(task_rows),
            "open_task_count": open_tasks,
        },
    }

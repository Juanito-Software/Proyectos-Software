"""Casos de uso de planificación, ejecución, revisión y conciliación."""

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Literal
from uuid import uuid4

from . import agents, scene
from .domain import Decision, Evidence, Provider, Run, State, Task, UltraCodeError, now
from .planning import Catalog, digest, parse_proposal
from .storage import GlobalPreferences, Store, git_checkpoint, inside


def selection(state: State, provider: Provider | None = None, model: str | None = None):
    settings = GlobalPreferences().read()
    chosen = provider or state.project.provider or settings.provider
    return chosen, model or state.project.models.get(chosen) or settings.models.get(chosen)


def task_status(state: State, task: Task) -> str:
    if task.status != "pending":
        return task.status
    parents = [state.tasks[key].status for key in task.dependencies]
    hito = state.milestones[task.milestone]
    if hito.status == "blocked" or any(
        value in {"failed", "blocked", "interrupted", "cancelled"} for value in parents
    ):
        return "blocked"
    if hito.status == "active" and all(status == "completed" for status in parents):
        return "ready"
    return "pending"


def _activate(state: State, milestone: str, reason: str) -> None:
    item = state.milestones.get(milestone)
    if item is None:
        raise UltraCodeError("Hito desconocido.")
    if item.status == "active":
        return
    if item.status != "pending":
        raise UltraCodeError("Solo se puede activar un hito pendiente.")
    if any(other.status in {"active", "awaiting_approval", "blocked"} for other in state.milestones.values()):
        raise UltraCodeError("Hay un hito activo, bloqueado o pendiente de aceptación.")
    if any(state.milestones[key].status != "accepted" for key in item.dependencies):
        raise UltraCodeError("Antes hay que aceptar los hitos de los que depende.")
    if not any(task.milestone == milestone for task in state.tasks.values()):
        raise UltraCodeError("El hito no contiene tareas.")
    item.checkpoint = git_checkpoint(Path(state.project.path))
    item.status = "active"
    state.decisions.append(Decision(category="activation", target=milestone, accepted=True, note=reason))


def _update_milestone(state: State, milestone: str) -> None:
    item = state.milestones[milestone]
    if item.status in {"pending", "accepted"}:
        return
    statuses = {task.status for task in state.tasks.values() if task.milestone == milestone}
    if statuses & {"failed", "blocked", "interrupted", "cancelled"}:
        item.status = "blocked"
    elif statuses == {"completed"}:
        item.status = "awaiting_approval"
    else:
        item.status = "active"


def activate(store: Store, milestone: str, reason: str) -> None:
    with store.lock():
        state = store.read()
        _activate(state, milestone, reason)
        store.write(state)


def approve(store: Store, milestone: str, reason: str) -> None:
    with store.lock():
        state = store.read()
        item = state.milestones.get(milestone)
        if item is None or item.status != "awaiting_approval":
            raise UltraCodeError("El hito aún no tiene todas las tareas revisadas y completadas.")
        if any(
            issue.status == "open" and issue.priority == 0 and state.tasks[issue.task].milestone == milestone
            for issue in state.issues.values()
        ):
            raise UltraCodeError("Resuelve los defectos P0 abiertos antes de aceptar el hito.")
        item.status = "accepted"
        item.final_checkpoint = git_checkpoint(store.project)
        state.decisions.append(Decision(category="approval", target=milestone, accepted=True, note=reason))
        store.write(state)


def _ensure_reconciled(state: State) -> None:
    if any(task.status in {"running", "interrupted"} for task in state.tasks.values()):
        raise UltraCodeError("Hay una ejecución pendiente de conciliación. Usa resume después de verificarla.")
    for task in state.tasks.values():
        application = _latest_application(state, task.id)
        if application and not application.accepted and application.applied_file:
            raise UltraCodeError(f"La integración de {task.id} necesita conciliación con resume.")


def _execute_task(
    store: Store, state: State, task: Task, provider: Provider, model: str | None,
    seconds: float, binary: Path | None,
) -> Run:
    attempt = 1 + sum(run.task == task.id for run in state.runs.values())
    if attempt > state.project.limits.max_attempts:
        raise UltraCodeError(f"{task.id} ya alcanzó el límite de intentos.")
    if task.mode == "inspect" and provider != "codex":
        raise UltraCodeError("La lectura de escena verificada requiere --provider codex.")
    run_id = "run-" + uuid4().hex
    prompt = Catalog().build(state, task, attempt, run_id)
    run = Run(
        id=run_id, task=task.id, provider=provider, model=model,
        prompt_hash=digest(scene.PROMPT) if task.mode == "inspect" else prompt.digest,
        prompt_sources=["consulta cerrada de escena 2.3.0"] if task.mode == "inspect" else prompt.sources,
    )
    state.runs[run.id] = run
    task.status = "running"
    task.latest_run = run.id
    store.write(state)
    kind: Literal["unity_scene", "provider_text"]
    try:
        if task.mode == "inspect":
            deadline = time.monotonic() + seconds
            path = agents.executable("codex", binary)
            run.provider_version = agents.version("codex", path)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise UltraCodeError("El límite de tiempo terminó antes de iniciar la consulta.")
            scene_result = scene.read_active_scene(store.project, path, timeout=remaining, model=model)
            content = json.dumps(scene_result.__dict__, ensure_ascii=False, indent=2)
            kind = "unity_scene"
        else:
            outcome = agents.execute(provider, prompt.content, model, seconds,
                                     state.project.limits.output_bytes, binary)
            run.provider_version = outcome.version
            run.usage = outcome.usage
            content = outcome.text
            kind = "provider_text"
            if task.mode == "proposal":
                run.proposal = parse_proposal(content)
        if len(content) > 160_000:
            raise UltraCodeError("El resultado excede el tamaño de evidencia admitido.")
        run.evidence = Evidence(content=content, digest=digest(content), kind=kind)
        task.status = "awaiting_review"
        run.status = "success_process"
        run.exit_code = 0
    except KeyboardInterrupt:
        task.status = "interrupted"
        run.status = "interrupted"
        run.failure = "Interrupción manual. Verifica los procesos y efectos antes de reintentar."
        raise
    except (UltraCodeError, scene.SceneReadError) as error:
        uncertain = (isinstance(error, agents.AgentError) and error.uncertain) or (
            isinstance(error, scene.SceneReadError) and "excedió" in str(error)
        )
        task.status = "interrupted" if uncertain else "failed"
        run.status = "unknown_outcome" if uncertain else "failed"
        run.failure = str(error)
        if isinstance(error, agents.AgentError):
            run.exit_code = error.exit_code
    finally:
        if run.status != "started":
            run.end = now()
            _update_milestone(state, task.milestone)
            store.write(state)
    return run


def run_scope(
    store: Store, *, task_id: str | None, milestone_id: str | None,
    provider: Provider | None, model: str | None, binary: Path | None,
) -> list[Run]:
    with store.lock():
        state = store.read()
        _ensure_reconciled(state)
        if task_id is not None and task_id not in state.tasks:
            raise UltraCodeError("Tarea desconocida.")
        if milestone_id is not None and milestone_id not in state.milestones:
            raise UltraCodeError("Hito desconocido.")
        chosen, resolved_model = selection(state, provider, model)
        items = sorted(
            (task for task in state.tasks.values()
             if (task.id == task_id if task_id is not None else task.milestone == milestone_id)
             and task_status(state, task) == "ready"),
            key=lambda task: (task.priority, task.id),
        )
        if not items:
            raise UltraCodeError("No hay tareas listas. Comprueba activación, dependencias y revisiones.")
        deadline = time.monotonic() + state.project.limits.session_seconds
        runs = []
        for task in items[:state.project.limits.max_tasks]:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            run = _execute_task(
                store, state, task, chosen, resolved_model,
                min(state.project.limits.task_seconds, remaining), binary,
            )
            runs.append(run)
            if run.status != "success_process":
                break
        return runs


def _latest_application(state: State, task_id: str) -> Decision | None:
    return next(
        (decision for decision in reversed(state.decisions)
         if decision.category == "application" and decision.target == task_id),
        None,
    )


def _reviewable(state: State, task_id: str, sha: str) -> tuple[Task, Run]:
    task = state.tasks.get(task_id)
    if task is None or task.status != "awaiting_review" or not task.latest_run:
        raise UltraCodeError("La tarea no tiene una ejecución pendiente de revisión.")
    run = state.runs[task.latest_run]
    if not run.evidence or sha != run.evidence.digest or sha != digest(run.evidence.content):
        raise UltraCodeError("El hash no coincide con la evidencia de esta ejecución.")
    return task, run


def review(store: Store, task_id: str, sha: str, criteria: list[str], note: str, accepted: bool) -> None:
    with store.lock():
        state = store.read()
        _ensure_reconciled(state)
        task, run = _reviewable(state, task_id, sha)
        criterion_ids = {criterion.id for criterion in task.criteria}
        required = {criterion.id for criterion in task.criteria if criterion.required}
        if set(criteria) - criterion_ids or (accepted and required - set(criteria)):
            raise UltraCodeError("La revisión debe identificar cada criterio obligatorio comprobado.")
        if accepted and run.proposal:
            application = _latest_application(state, task_id)
            if not application or not application.accepted or application.evidence_digest != sha:
                raise UltraCodeError("La propuesta todavía no se integró mediante apply.")
            if not application.applied_file or _applied_digest(store, application) != digest(run.proposal.content):
                raise UltraCodeError("El archivo integrado ya no coincide con la propuesta revisada.")
        task.status = "completed" if accepted else "failed"
        state.decisions.append(Decision(
            category="review", target=task_id, accepted=accepted, note=note,
            evidence_digest=sha, criteria=criteria,
        ))
        _update_milestone(state, task.milestone)
        store.write(state)


def _applied_digest(store: Store, application: Decision) -> str | None:
    if not application.applied_file:
        return None
    target = inside(store.project, application.applied_file)
    return digest(target.read_bytes().decode("utf-8")) if target.is_file() else None


def apply_proposal(store: Store, task_id: str, sha: str, note: str) -> str:
    with store.lock():
        state = store.read()
        _ensure_reconciled(state)
        task, run = _reviewable(state, task_id, sha)
        if not run.proposal or not run.proposal.filename:
            raise UltraCodeError("Esta ejecución no contiene una propuesta C#.")
        path = f"Assets/UltraCode/{run.proposal.filename}"
        target = inside(store.project, path)
        if target.exists() or inside(store.project, path + ".meta").exists():
            raise UltraCodeError("El destino o su metadato de Unity ya existe. No se sobrescribirá.")
        event = Decision(category="application", target=task.id, accepted=False, note=note,
                         evidence_digest=sha, applied_file=path)
        state.decisions.append(event)
        store.write(state)
        target.parent.mkdir(exist_ok=True)
        target = inside(store.project, path)
        with tempfile.NamedTemporaryFile(dir=target.parent, suffix=".tmp~", delete=False) as handle:
            temporary = Path(handle.name)
            try:
                handle.write(run.proposal.content.encode())
                handle.flush()
                os.fsync(handle.fileno())
                handle.close()
                if os.name == "nt":
                    # Windows rename fails atomically if the destination already exists.
                    os.rename(temporary, target)
                else:
                    os.link(temporary, target)
            finally:
                temporary.unlink(missing_ok=True)
        state.decisions.append(event.model_copy(update={"accepted": True, "date": now()}))
        store.write(state)
        return path


def resume(store: Store, task_id: str, action: str, note: str) -> None:
    with store.lock():
        state = store.read()
        task = state.tasks.get(task_id)
        if task is None:
            raise UltraCodeError("Tarea desconocida.")
        run = state.runs.get(task.latest_run or "")
        application = _latest_application(state, task_id)
        if application and not application.accepted and application.applied_file:
            if action != "reconcile" or not run or not run.proposal:
                raise UltraCodeError("Para comprobar el destino de la integración usa --action reconcile.")
            installed = _applied_digest(store, application)
            if installed is not None and installed != digest(run.proposal.content):
                raise UltraCodeError("El archivo actual difiere de lo aprobado. Conserva el trabajo y revisa manualmente.")
            state.decisions.append(application.model_copy(update={
                "accepted": installed is not None, "note": note, "date": now(),
                "applied_file": application.applied_file if installed is not None else None,
            }))
        elif action == "retry":
            if task.status not in {"running", "interrupted", "failed", "blocked", "cancelled"} or not run:
                raise UltraCodeError("El estado de la tarea no admite reintento.")
            if application and application.accepted:
                raise UltraCodeError("La tarea ya integró un archivo. Planifica una nueva corrección.")
            if sum(item.task == task.id for item in state.runs.values()) >= state.project.limits.max_attempts:
                raise UltraCodeError("La tarea agotó los intentos configurados.")
            if run.status == "started":
                run.status, run.end = "unknown_outcome", now()
            task.status = "pending"
        elif action == "block":
            if task.status not in {"running", "interrupted", "failed", "pending"}:
                raise UltraCodeError("La tarea no admite bloqueo operativo en este estado.")
            if run and run.status == "started":
                run.status, run.end = "unknown_outcome", now()
            task.status = "blocked"
        else:
            raise UltraCodeError("No hay una integración inconclusa que conciliar.")
        state.decisions.append(Decision(category="reconciliation", target=task_id, accepted=True, note=note))
        _update_milestone(state, task.milestone)
        store.write(state)

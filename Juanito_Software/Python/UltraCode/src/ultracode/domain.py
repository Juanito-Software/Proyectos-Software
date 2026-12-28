"""Contratos del registro operativo local."""

from datetime import UTC, datetime
from graphlib import CycleError, TopologicalSorter
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Provider = Literal["opencode", "codex", "claude-code"]
Mode = Literal["design", "inspect", "proposal"]
Identifier = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")]
Text = Annotated[str, Field(min_length=1, max_length=16_000)]
ModelId = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,159}$")]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
TaskStatus = Literal["pending", "running", "awaiting_review", "completed",
                     "failed", "blocked", "interrupted", "cancelled"]


def now() -> datetime:
    return datetime.now(UTC)


class UltraCodeError(Exception):
    """Error que se puede mostrar al propietario."""


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


class Limits(Contract):
    max_tasks: int = Field(default=2, ge=1, le=20)
    max_attempts: int = Field(default=2, ge=1, le=10)
    task_seconds: int = Field(default=120, ge=10, le=3600)
    session_seconds: int = Field(default=300, ge=10, le=7200)
    context_chars: int = Field(default=28_000, ge=8000, le=160_000)
    output_bytes: int = Field(default=256_000, ge=16_000, le=4_000_000)


class Preferences(Contract):
    provider: Provider = "opencode"
    models: dict[Provider, ModelId] = Field(default_factory=dict)


class Brief(Contract):
    idea: Text | None = None
    player: Text | None = None
    loop: Text | None = None
    camera: Text | None = None
    platform: Text | None = None
    input: Text | None = None
    pipeline: Text | None = None
    art: Text | None = None
    audio: Text | None = None
    prototype: Text | None = None


class Project(Contract):
    id: Identifier
    path: str
    name: Text
    dimension: Literal["3D"] = "3D"
    vision: str = Field(default="", max_length=16_000)
    constraints: list[Text] = Field(default_factory=list, max_length=20)
    goal: Text = "prototipo"
    language: Text = "es"
    quality_profile: Text = "prototipo"
    created_at: datetime = Field(default_factory=now)
    provider: Provider | None = None
    models: dict[Provider, ModelId] = Field(default_factory=dict)
    limits: Limits = Field(default_factory=Limits)
    brief: Brief = Field(default_factory=Brief)


class Checkpoint(Contract):
    head: str | None = None
    branch: str | None = None
    tracked_dirty: bool = False
    untracked: bool = False
    source: Literal["git", "json"] = "json"
    created_at: datetime = Field(default_factory=now)


class Milestone(Contract):
    id: Identifier
    title: Text
    dependencies: list[Identifier] = Field(default_factory=list)
    status: Literal["pending", "active", "awaiting_approval", "accepted", "blocked"] = "pending"
    checkpoint: Checkpoint | None = None
    final_checkpoint: Checkpoint | None = None


class Criterion(Contract):
    id: Identifier
    description: Text
    required: bool = True


class Task(Contract):
    id: Identifier
    milestone: Identifier
    title: Text
    role: Identifier
    workflow: Identifier
    mode: Mode = "design"
    scope: Text
    priority: int = Field(default=2, ge=0, le=4)
    dependencies: list[Identifier] = Field(default_factory=list)
    criteria: list[Criterion] = Field(min_length=1, max_length=20)
    status: TaskStatus = "pending"
    latest_run: Identifier | None = None


class Proposal(Contract):
    title: Text
    content: Annotated[str, Field(min_length=1, max_length=80_000)]
    filename: Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,79}\.cs$")] | None = None


class Evidence(Contract):
    digest: Digest
    content: str = Field(min_length=1, max_length=160_000)
    kind: Literal["provider_text", "unity_scene"]


class Run(Contract):
    id: Identifier
    task: Identifier
    provider: Provider
    model: ModelId | None = None
    provider_version: str | None = None
    prompt_hash: Digest
    prompt_sources: list[str] = Field(default_factory=list)
    start: datetime = Field(default_factory=now)
    end: datetime | None = None
    status: Literal["started", "success_process", "failed", "interrupted",
                    "cancelled", "unknown_outcome"] = "started"
    evidence: Evidence | None = None
    usage: dict[str, int] = Field(default_factory=dict)
    failure: str | None = None
    exit_code: int | None = None
    proposal: Proposal | None = None


class Decision(Contract):
    category: Literal["activation", "review", "approval", "reconciliation", "application", "clarification"]
    target: Identifier
    date: datetime = Field(default_factory=now)
    accepted: bool
    note: Text
    evidence_digest: Digest | None = None
    criteria: list[Identifier] = Field(default_factory=list)
    applied_file: str | None = None


class Issue(Contract):
    id: Identifier
    task: Identifier
    priority: int = Field(ge=0, le=4)
    observed: Text
    expected: Text
    steps: Text
    evidence_digest: Digest | None = None
    status: Literal["open", "resolved"] = "open"
    resolution: Text | None = None


def _graph(nodes: dict[str, list[str]]) -> None:
    for key, dependencies in nodes.items():
        if len(set(dependencies)) != len(dependencies):
            raise ValueError(f"{key} tiene dependencias repetidas")
        if set(dependencies) - nodes.keys():
            raise ValueError(f"{key} refiere dependencias desconocidas")
    try:
        tuple(TopologicalSorter(nodes).static_order())
    except CycleError as error:
        raise ValueError("El plan contiene un ciclo de dependencias") from error


class State(Contract):
    schema_version: Literal[1] = 1
    generation: int = Field(default=0, ge=0)
    project: Project
    milestones: dict[Identifier, Milestone] = Field(default_factory=dict)
    tasks: dict[Identifier, Task] = Field(default_factory=dict)
    runs: dict[Identifier, Run] = Field(default_factory=dict)
    decisions: list[Decision] = Field(default_factory=list)
    issues: dict[Identifier, Issue] = Field(default_factory=dict)

    @model_validator(mode="after")
    def references(self) -> "State":
        for collection in (self.milestones, self.tasks, self.runs, self.issues):
            if any(key != record.id for key, record in collection.items()):
                raise ValueError("Hay IDs que no coinciden con su clave")
        _graph({key: value.dependencies for key, value in self.milestones.items()})
        _graph({key: value.dependencies for key, value in self.tasks.items()})
        ancestry: dict[str, set[str]] = {}
        for key in TopologicalSorter(
            {key: item.dependencies for key, item in self.milestones.items()}
        ).static_order():
            direct = self.milestones[key].dependencies
            ancestry[key] = set(direct).union(*(ancestry[parent] for parent in direct))
        for task in self.tasks.values():
            if task.milestone not in self.milestones:
                raise ValueError(f"{task.id} refiere un hito desconocido")
            criteria = [criterion.id for criterion in task.criteria]
            if len(set(criteria)) != len(criteria):
                raise ValueError(f"Criterios repetidos en {task.id}")
            allowed = ancestry[task.milestone] | {task.milestone}
            if any(self.tasks[parent].milestone not in allowed for parent in task.dependencies):
                raise ValueError(f"{task.id} depende de una tarea en un hito sin dependencia previa")
            if task.latest_run and (
                task.latest_run not in self.runs or self.runs[task.latest_run].task != task.id
            ):
                raise ValueError(f"Ejecución incoherente en {task.id}")
        if any(run.task not in self.tasks for run in self.runs.values()):
            raise ValueError("Existe una ejecución sin tarea")
        for issue in self.issues.values():
            if issue.task not in self.tasks or (issue.evidence_digest and not any(
                run.task == issue.task and run.evidence and run.evidence.digest == issue.evidence_digest
                for run in self.runs.values()
            )):
                raise ValueError(f"{issue.id} refiere una tarea o evidencia desconocida")
        return self

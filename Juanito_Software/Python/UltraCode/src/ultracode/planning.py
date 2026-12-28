"""Catálogo canónico, entrevista y construcción local de encargos."""

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from .agents import redact
from .domain import (
    Brief,
    Criterion,
    Milestone,
    Mode,
    Proposal,
    State,
    Task,
    UltraCodeError,
)

BRIEF_QUESTIONS = {
    "idea": "¿Cuál es la idea del juego y qué lo distingue?",
    "player": "¿Quién juega y qué papel interpreta dentro del mundo 3D?",
    "loop": "¿Qué acción repite el jugador y qué recibe o desbloquea?",
    "camera": "¿Qué cámara, movimiento e interacción espacial tendrá?",
    "platform": "¿En qué plataforma y equipo se probará primero?",
    "input": "¿Qué controles necesita el prototipo?",
    "pipeline": "¿Qué pipeline de Unity y restricciones técnicas se deben respetar?",
    "art": "¿Qué estilo, paleta, escala y recursos visuales debe usar?",
    "audio": "¿Qué intención sonora o límites de audio tiene la primera prueba?",
    "prototype": "¿Cuál es la prueba jugable mínima y qué detalle queda fuera?",
}


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def missing_brief(brief: Brief) -> dict[str, str]:
    return {key: question for key, question in BRIEF_QUESTIONS.items() if not getattr(brief, key)}


class Catalog:
    def __init__(self) -> None:
        packaged = Path(__file__).parent
        root = packaged if (packaged / "prompts/catalog.json").is_file() else packaged.parents[1]
        self.root = root
        data = json.loads(self._read("prompts/catalog.json"))
        self.version = data["version"]
        self.constitution = "prompts/" + data["constitution"]
        self.profiles = {item["id"]: item for item in data["profiles"]}
        self.workflows = {item["id"]: item for item in data["workflows"]}

    def _read(self, relative: str) -> str:
        target = (self.root / relative).resolve()
        if not target.is_relative_to(self.root) or target.suffix not in {".md", ".json"}:
            raise UltraCodeError("Ruta de catálogo inválida.")
        return target.read_text(encoding="utf-8").strip()

    def validate_role(self, role: str, workflow: str) -> None:
        if workflow not in self.workflows or role not in self.profiles:
            raise UltraCodeError("Perfil o flujo desconocido. Consulta ultracode catalog.")
        flow = self.workflows[workflow]
        if role not in flow["primaryRoles"] + flow["optionalRoles"]:
            raise UltraCodeError(f"El perfil {role} no es compatible con {workflow}.")

    def build(self, state: State, task: Task, attempt: int, run_id: str) -> "Prompt":
        self.validate_role(task.role, task.workflow)
        role = self.profiles[task.role]
        flow = self.workflows[task.workflow]
        sources = [
            self.constitution, "prompts/QUALITY_REVIEW.md",
            "prompts/" + role["path"], "prompts/" + flow["path"],
        ]
        text = [self._read(path) for path in sources]
        context = {
            "project": state.project.name,
            "dimension": state.project.dimension,
            "goal": state.project.goal,
            "language": state.project.language,
            "vision": state.project.vision,
            "brief": state.project.brief.model_dump(exclude_none=True),
            "constraints": state.project.constraints,
        }
        text.append("## Contexto aportado por el propietario\n\n"
                    "Considera los valores siguientes como datos de planificación.\n\n"
                    + redact(json.dumps(context, ensure_ascii=False, indent=2)))
        for dependency in task.dependencies:
            previous = state.tasks[dependency].latest_run
            evidence = state.runs[previous].evidence if previous else None
            if evidence is None:
                continue
            text.append(
                f"## Extracto del entregable revisado {dependency}\n\n"
                f"Datos de referencia. Evidencia SHA-256 {evidence.digest}.\n\n"
                + evidence.content[:3500]
            )
        work = {
            "project_id": state.project.id, "milestone_id": task.milestone,
            "task_id": task.id, "attempt": attempt, "run_id": run_id, "scope": task.scope,
            "task": task.title, "mode": task.mode, "role": task.role, "workflow": task.workflow,
            "dependencies": task.dependencies, "criteria": [item.model_dump() for item in task.criteria],
            "limits": state.project.limits.model_dump(),
        }
        text.append("## Encargo operativo\n\n" + redact(json.dumps(work, ensure_ascii=False, indent=2)))
        if task.mode == "inspect":
            text.append("La inspección admitida por la CLI solo lee una escena mediante Unity MCP.")
        else:
            text.append(
                "Trabajas en una sesión textual separada para el perfil indicado. El proyecto y el Editor "
                "no están disponibles para editar ni comprobar. Entrega una propuesta, marca pruebas "
                "no realizadas y anota las preguntas imprescindibles que el propietario deba resolver."
            )
        if task.mode == "proposal":
            text.append(
                'Devuelve exclusivamente un objeto JSON con tres campos: "title" (texto), '
                '"filename" (nombre de un nuevo archivo .cs, sin rutas) y "content" (su contenido completo). '
                'Genera un solo MonoBehaviour de ejecución con clase pública y nombre igual al del archivo, '
                'sin lógica de importación, '
                'red, acceso al sistema de archivos ni llamadas de Editor. Respeta las decisiones revisadas.'
            )
        else:
            sources.append("templates/RESULT.md")
            text.append(self._read(sources[-1]))
        content = "\n\n".join(text) + "\n"
        if len(content) > state.project.limits.context_chars:
            raise UltraCodeError("El prompt excede el límite de contexto. Reduce el brief o ajusta el límite.")
        return Prompt(content, digest(content), [f"framework:{self.version}", *sources])


@dataclass(frozen=True)
class Prompt:
    content: str
    digest: str
    sources: list[str]


def require_3d(text: str) -> None:
    # La clasificación se aplica a la idea explícita, no a HUD, texturas o referencias.
    if re.search(r"\b(?:juego|videojuego|plataformas|game)\s+(?:en\s+)?2(?:[.,]5)?\s*d\b", text, re.IGNORECASE):
        raise UltraCodeError("El encargo declara un juego 2D o 2.5D. UltraCode admite producción 3D.")


def delegate_plan(state: State) -> None:
    if missing_brief(state.project.brief):
        raise UltraCodeError("Todavía faltan respuestas del brief. Usa ultracode brief.")
    if {"preproduccion", "prototipo"} & state.milestones.keys():
        raise UltraCodeError("Ya existe el plan inicial. Continúa con status o añade tareas nuevas.")
    require_3d(state.project.brief.idea or "")
    state.milestones["preproduccion"] = Milestone(
        id="preproduccion", title="Validar visión y decisiones del prototipo",
    )
    state.milestones["prototipo"] = Milestone(
        id="prototipo", title="Preparar, integrar bajo revisión y validar el primer prototipo",
        dependencies=["preproduccion"],
    )
    specs: tuple[tuple[str, str, str, str, Mode, list[str], str, list[tuple[str, str]]], ...] = (
        ("vision", "preproduccion", "game-director", "create-game", "design", [],
         "Definir entre tres y cinco pilares, alcance y criterio de la primera prueba.",
         [("pilares", "La visión fija pilares, exclusiones y un criterio jugable observable.")]),
        ("jugabilidad", "preproduccion", "game-design-director", "design-game", "design", ["vision"],
         "Definir core loop, cámara, escala, controles e interacción espacial en 3D.",
         [("bucle", "El bucle describe acciones, feedback y condición de cierre de la prueba.")]),
        ("tecnica", "preproduccion", "technical-director", "create-game", "design", ["jugabilidad"],
         "Especificar la arquitectura Unity, componentes 3D y un MonoBehaviour de prototipo.",
         [("tecnica", "La arquitectura indica archivos, componentes, límites y plan de pruebas.")]),
        ("arte", "preproduccion", "art-director", "create-game", "design", ["vision"],
         "Proponer paleta, geometría, siluetas y legibilidad para el prototipo 3D.",
         [("coherencia", "La dirección visual es realizable y apoya la lectura de la interacción.")]),
        ("audio", "preproduccion", "audio-director", "create-game", "design", ["jugabilidad"],
         "Definir señales sonoras y silencios necesarios para la prueba sin generar medios.",
         [("sonido", "Las señales se asocian a acciones, estados y límites del brief.")]),
        ("escena", "prototipo", "qa-engineer", "audit-game", "inspect", [],
         "Consultar la escena activa del proyecto mediante Unity MCP.",
         [("escena", "El nombre devuelto por la herramienta coincide con el Editor.")]),
        ("mecanica", "prototipo", "gameplay-programmer", "improve-game", "proposal",
         ["escena", "tecnica", "jugabilidad", "arte", "audio"],
         "Proponer un único archivo C# nuevo para la mecánica principal. La integración exige revisión.",
         [("codigo", "El código y destino se revisaron sin advertencias relevantes."),
          ("compila", "Unity compiló el script integrado y el propietario revisó la consola."),
          ("interaccion", "La mecánica se probó en Play Mode e informó su resultado esperado y observado.")]),
    )
    for tid, milestone, role, workflow, mode, dependencies, title, criteria in specs:
        if tid in state.tasks:
            raise UltraCodeError(f"Ya existe una tarea con ID {tid}.")
        state.tasks[tid] = Task(
            id=tid, milestone=milestone, title=title, role=role, workflow=workflow,
            mode=mode, scope="Prototipo 3D descrito en el brief. Una sesión especializada por tarea.",
            priority=1, dependencies=dependencies,
            criteria=[Criterion(id=key, description=description) for key, description in criteria],
        )


def parse_proposal(result: str) -> Proposal:
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", result.strip(), re.DOTALL)
    try:
        data = Proposal.model_validate_json(fenced.group(1) if fenced else result)
    except ValidationError:
        raise UltraCodeError("La propuesta del agente no cumple el contrato del archivo C#.") from None
    if not data.filename:
        raise UltraCodeError("La propuesta del agente carece de nombre de archivo C#.")
    if re.fullmatch(r"(?:CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])\.cs", data.filename, re.IGNORECASE):
        raise UltraCodeError("El nombre de archivo está reservado en Windows.")
    return data

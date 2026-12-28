"""Comandos y menú de UltraCode 0.2."""

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4

from pydantic import TypeAdapter, ValidationError

from . import agents, production, scene, studio
from .domain import (
    Brief,
    Criterion,
    Decision,
    Issue,
    Limits,
    Milestone,
    ModelId,
    Project,
    State,
    Task,
    UltraCodeError,
)
from .planning import BRIEF_QUESTIONS, Catalog, delegate_plan, missing_brief, require_3d
from .storage import GlobalPreferences, Store, inside

MODEL_ID = TypeAdapter(ModelId)
TASK_SHORTCUTS = {
    "chat": ("design-game", "game-director", "design"),
    "audit": ("audit-game", "qa-engineer", "inspect"),
    "polish": ("polish-game", "art-director", "design"),
    "repair": ("repair-game", "technical-director", "design"),
    "optimize": ("optimize-game", "performance-engineer", "design"),
    "test": ("validate-game", "qa-engineer", "design"),
}


def _arguments() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ultracode", description="Producción de videojuegos 3D en Unity")
    commands = parser.add_subparsers(dest="command")

    def command(name, help, *, project=True):
        value = commands.add_parser(name, help=help)
        if project:
            value.add_argument("--project", required=True, type=Path)
        value.add_argument("--json", action="store_true", help="Salida estructurada")
        return value

    init = command("init", "Registrar un proyecto existente")
    init.add_argument("--dimension", default="3D", choices=["3D"])
    init.add_argument("--name")
    init.add_argument("--idea")
    init.add_argument("--goal", default="prototipo")
    init.add_argument("--language", default="es")
    init.add_argument("--constraint", action="append", default=[])
    brief = command("brief", "Completar el encargo y preguntar por los datos pendientes")
    brief.add_argument("--set", dest="fields", action="append", default=[], metavar="CAMPO=VALOR")
    brief.add_argument("--interactive", action="store_true")
    brief.add_argument("--clarify", action="append", default=[], metavar="RESPUESTA")
    guided = command("studio", "Dirigir e implementar un juego en una sesión de Codex con subagentes")
    start = guided.add_mutually_exclusive_group()
    start.add_argument("--idea", help="Idea inicial en una frase")
    start.add_argument("--brief", type=Path, help="Encargo inicial desde un archivo UTF-8")
    start.add_argument("--resume", action="store_true", help="Elegir una sesión anterior de este proyecto")
    guided.add_argument("--preview", action="store_true", help="Mostrar el encargo sin conectar con Codex")
    guided.add_argument("--model")
    guided.add_argument("--agent-bin", "--codex-bin", dest="agent_bin", type=Path)
    guided.add_argument("--allow-unknown-cost", action="store_true")
    command("catalog", "Mostrar perfiles y flujos", project=False)
    doctor = command("doctor", "Detectar clientes, proyecto y evidencia Unity", project=False)
    doctor.add_argument("--project", type=Path)
    doctor.add_argument("--provider", choices=agents.PROVIDERS)
    doctor.add_argument("--agent-bin", type=Path)
    provider = command("provider", "Elegir el cliente de agentes", project=False)
    provider.add_argument("action", choices=["list", "use"])
    provider.add_argument("value", nargs="?", choices=agents.PROVIDERS)
    provider.add_argument("--project", type=Path)
    model = command("model", "Mostrar o seleccionar un modelo por cliente", project=False)
    model.add_argument("action", choices=["show", "use"])
    model.add_argument("value", nargs="?")
    model.add_argument("--project", type=Path)
    model.add_argument("--provider", choices=agents.PROVIDERS)
    for name in ("plan", "create"):
        plan = command(name, "Consultar o crear el plan delegado a partir del brief")
        plan.add_argument("--from-brief", action="store_true")
    for name in ("status", "continue"):
        command(name, "Mostrar progreso, tareas y bloqueos")
    hito = command("milestone", "Crear, activar o listar hitos")
    hito.add_argument("action", choices=["add", "start", "list"])
    hito.add_argument("--id")
    hito.add_argument("--title")
    hito.add_argument("--depends", action="append", default=[])
    hito.add_argument("--note")
    task = command("task", "Añadir tareas y consultar sus evidencias")
    task.add_argument("action", choices=["add", "list", "show"])
    task.add_argument("--id")
    task.add_argument("--milestone")
    task.add_argument("--title")
    task.add_argument("--workflow", default="design-game")
    task.add_argument("--role", default="game-design-director")
    task.add_argument("--mode", choices=["design", "inspect", "proposal"], default="design")
    task.add_argument("--scope")
    task.add_argument("--depends", action="append", default=[])
    task.add_argument("--criterion", action="append", default=[], metavar="ID=DESCRIPCIÓN")
    task.add_argument("--priority", type=int, default=2)
    for shortcut in TASK_SHORTCUTS:
        action = command(shortcut, "Preparar una tarea especializada dentro de un hito pendiente")
        action.add_argument("--id", required=True)
        action.add_argument("--milestone", required=True)
        action.add_argument("--title", required=True)
        action.add_argument("--scope", required=True)
        action.add_argument("--depends", action="append", default=[])
        action.add_argument("--criterion", action="append", required=True, metavar="ID=DESCRIPCIÓN")
        action.add_argument("--priority", type=int, default=2)
    issue = command("issue", "Registrar o resolver defectos con trazabilidad")
    issue.add_argument("action", choices=["add", "list", "resolve"])
    issue.add_argument("--id")
    issue.add_argument("--task")
    issue.add_argument("--priority", type=int, default=2)
    issue.add_argument("--observed")
    issue.add_argument("--expected")
    issue.add_argument("--steps")
    issue.add_argument("--sha")
    issue.add_argument("--note")
    prompt = command("prompt", "Previsualizar el encargo de una tarea sin inferencia")
    prompt.add_argument("--task", required=True)
    run = command("run", "Previsualizar o ejecutar uno o más encargos autorizados")
    scope = run.add_mutually_exclusive_group(required=True)
    scope.add_argument("--task")
    scope.add_argument("--milestone")
    run.add_argument("--provider", choices=agents.PROVIDERS)
    run.add_argument("--model")
    run.add_argument("--agent-bin", "--codex-bin", dest="agent_bin", type=Path)
    run.add_argument("--confirm", action="store_true")
    run.add_argument("--allow-unknown-cost", action="store_true")
    review = command("review", "Aceptar o rechazar evidencia y criterios de una tarea")
    review.add_argument("--task", required=True)
    review.add_argument("--sha", required=True)
    review.add_argument("--note", required=True)
    review.add_argument("--pass-criterion", action="append", default=[])
    review.add_argument("--reject", action="store_true")
    apply = command("apply", "Integrar un archivo C# nuevo de una propuesta revisada por el propietario")
    apply.add_argument("--task", required=True)
    apply.add_argument("--sha", required=True)
    apply.add_argument("--note", required=True)
    apply.add_argument("--confirm-write", action="store_true", required=True)
    approve = command("approve", "Aceptar un hito tras completar sus criterios")
    approve.add_argument("--milestone", required=True)
    approve.add_argument("--note", required=True)
    resume = command("resume", "Conciliar una ejecución o una integración inconclusa")
    resume.add_argument("--task", required=True)
    resume.add_argument("--action", required=True, choices=["retry", "block", "reconcile"])
    resume.add_argument("--note", required=True)
    recover = command("recover-state", "Restaurar una copia válida tras verificar la sesión anterior")
    recover.add_argument("--confirm", action="store_true", required=True)
    recover.add_argument("--processes-stopped", action="store_true", required=True)
    budget = command("budget", "Consultar o modificar límites operativos")
    for key in Limits.model_fields:
        budget.add_argument("--" + key.replace("_", "-"), type=int)
    return parser


def _output(value, structured: bool) -> None:
    if isinstance(value, str) and not structured:
        print(value)
    else:
        print(json.dumps(value, ensure_ascii=True, indent=2))


def _assignments(values: list[str], names=None) -> dict[str, str]:
    result = {}
    for field in values:
        name, delimiter, value = field.partition("=")
        if not delimiter or not name.strip() or not value.strip() or (names is not None and name not in names):
            raise UltraCodeError(f"Se esperaba CAMPO=VALOR. Campos admitidos: {', '.join(names or [])}.")
        if name in result:
            raise UltraCodeError(f"El campo {name} está repetido.")
        result[name] = agents.redact(value.strip())
    return result


def _managed_run(args, store: Store) -> int:
    # Mantiene el comando de diagnóstico que ya funcionaba antes de registrar el proyecto.
    if args.task == "active-scene":
        if args.provider not in (None, "codex"):
            raise UltraCodeError("active-scene usa Codex.")
        if not args.allow_unknown_cost:
            raise UltraCodeError("Confirma el posible consumo con --allow-unknown-cost.")
        if store.path.is_file():
            with store.lock():
                state = store.read()
                production._ensure_reconciled(state)
                result = scene.read_active_scene(store.project, args.agent_bin)
        else:
            result = scene.read_active_scene(store.project, args.agent_bin)
        if args.json:
            _output(asdict(result), True)
        else:
            print(f"Escena activa: {result.scene_name}")
            if result.scene_path:
                print(f"Ruta de escena: {result.scene_path}")
        return 0
    requested_model = MODEL_ID.validate_python(args.model) if args.model is not None else None
    state = store.read()
    if not args.confirm:
        provider, model = production.selection(state, args.provider, requested_model)
        tasks = [task for task in state.tasks.values()
                 if task.id == args.task or task.milestone == args.milestone]
        if not tasks:
            raise UltraCodeError("El ámbito indicado no contiene tareas.")
        _output({
            "preview": True, "provider": provider, "model": model, "cost": "desconocido",
            "limits": state.project.limits.model_dump(), "tasks": [
                {"id": task.id, "role": task.role, "scope": task.scope, "mode": task.mode,
                 "status": production.task_status(state, task),
                 "criteria": [item.model_dump() for item in task.criteria]} for task in tasks
            ],
        }, args.json)
        return 0
    if not args.allow_unknown_cost:
        raise UltraCodeError("Confirma el posible consumo con --allow-unknown-cost.")
    runs = production.run_scope(
        store, task_id=args.task, milestone_id=args.milestone, provider=args.provider,
        model=requested_model, binary=args.agent_bin,
    )
    _output([{
        "id": run.id, "task": run.task, "status": run.status, "failure": run.failure,
        "sha256": run.evidence.digest if run.evidence else None,
    } for run in runs], args.json)
    return int(any(run.status != "success_process" for run in runs))


def _settings(args, store: Store | None) -> None:
    if args.command == "provider" and args.action == "list":
        prefs = GlobalPreferences().read()
        selected = store.read().project.provider if store else None
        _output({"providers": agents.PROVIDERS, "selected": selected or prefs.provider}, args.json)
        return
    if args.command == "model" and args.action == "show":
        prefs = GlobalPreferences().read()
        local = store.read().project.models if store else {}
        models = prefs.models | local
        _output({"models": models, "selected": models.get(args.provider) if args.provider else None}, args.json)
        return
    if not args.value:
        raise UltraCodeError("Indica el proveedor o el identificador de modelo.")
    model = MODEL_ID.validate_python(args.value) if args.command == "model" else None
    provider = args.value if args.command == "provider" else args.provider
    if store is None:
        _output(GlobalPreferences().change(provider=provider, model=model).model_dump(), args.json)
        return
    with store.lock():
        state = store.read()
        if model is not None:
            provider = provider or production.selection(state)[0]
            state.project.models[provider] = model
        else:
            state.project.provider = provider
        store.write(state)
    _output({"provider": provider, "model": model}, args.json)


def _doctor(args) -> None:
    project = None
    if args.project:
        store = Store(args.project)
        project = {
            "root": str(store.project), "registered": store.path.is_file(),
            "mcp_config_detected": inside(store.project, ".codex/config.toml").is_file()
                                   or inside(store.project, ".mcp.json").is_file(),
            "unity_mcp": "sin prueba registrada",
            "metadata": {
                "version": inside(store.project, "ProjectSettings/ProjectVersion.txt").read_text(
                    encoding="utf-8-sig"
                ).splitlines()[:1],
            },
        }
        if store.path.is_file():
            state = store.read()
            if any(run.evidence and run.evidence.kind == "unity_scene" for run in state.runs.values()):
                project["unity_mcp"] = "consulta previa verificada por Codex"
    availability = []
    for provider in ([args.provider] if args.provider else agents.PROVIDERS):
        try:
            binary = agents.executable(provider, args.agent_bin)
            availability.append({
                "provider": provider, "status": "detectado", "version": agents.version(provider, binary),
                "capabilities": ["texto", "lectura de escena Unity"] if provider == "codex" else ["texto"],
            })
        except agents.AgentError as error:
            availability.append({"provider": provider, "status": "no verificado", "detail": str(error)})
    _output({"project": project, "providers": availability, "blender_mcp": "sin prueba registrada"}, args.json)


def _read_actions(args, store: Store) -> None:
    state = store.read()
    if args.command in {"plan", "status", "continue"}:
        provider, model = production.selection(state)
        total = len(state.tasks)
        complete = sum(task.status == "completed" for task in state.tasks.values())
        _output({
            "project": state.project.name, "provider": provider, "model": model,
            "progress": {"completed": complete, "total": total},
            "missing_brief": list(missing_brief(state.project.brief)),
            "milestones": [m.model_dump(mode="json") for m in state.milestones.values()],
            "tasks": [task.model_dump(mode="json") | {"status": production.task_status(state, task)}
                      for task in state.tasks.values()],
            "evidence_store": str(store.path),
        }, args.json)
    elif args.command == "milestone":
        _output([item.model_dump(mode="json") for item in state.milestones.values()], args.json)
    elif args.command == "task" and args.action == "list":
        _output([task.model_dump(mode="json") | {"status": production.task_status(state, task)}
                 for task in state.tasks.values()], args.json)
    else:
        task = state.tasks.get(args.task if args.command == "prompt" else args.id)
        if task is None:
            raise UltraCodeError("Tarea desconocida.")
        if args.command == "prompt":
            if task.mode == "inspect":
                _output(scene.PROMPT, args.json)
                return
            attempt = 1 + sum(run.task == task.id for run in state.runs.values())
            prompt = Catalog().build(state, task, attempt, "preview")
            _output(asdict(prompt) if args.json else prompt.content, args.json)
        else:
            run = state.runs.get(task.latest_run or "")
            _output({
                "task": task.model_dump(mode="json") | {"status": production.task_status(state, task)},
                "run": run.model_dump(mode="json") if run else None,
            }, args.json)


def _edit_plan(args, store: Store) -> None:
    interactive_values = {}
    if args.command == "brief" and args.interactive:
        if not sys.stdin.isatty():
            raise UltraCodeError("El modo interactivo necesita terminal. Usa --set CAMPO=VALOR.")
        supplied = _assignments(args.fields, BRIEF_QUESTIONS)
        brief = Brief.model_validate(store.read().project.brief.model_dump() | supplied)
        for key, question in missing_brief(brief).items():
            answer = input(question + " ").strip()
            if answer:
                interactive_values[key] = agents.redact(answer)
    with store.lock():
        state = store.read()
        production._ensure_reconciled(state)
        if args.command == "brief":
            answers = _assignments(args.fields, BRIEF_QUESTIONS) | interactive_values
            if not answers and not args.clarify:
                _output({"brief": state.project.brief.model_dump(),
                         "missing": missing_brief(state.project.brief)}, args.json)
                return
            if answers and any(item.status != "pending" for item in state.milestones.values()):
                raise UltraCodeError("Hay hitos iniciados. Registra cambios de alcance en una tarea nueva.")
            brief = Brief.model_validate(state.project.brief.model_dump() | answers)
            if brief.idea:
                require_3d(brief.idea)
                state.project.vision = brief.idea
            for clarification in args.clarify:
                note = agents.redact(clarification)
                state.project.constraints.append(note)
                state.decisions.append(Decision(
                    category="clarification", target=state.project.id, accepted=True, note=note,
                ))
            state.project.brief = brief
            result = {"brief": brief.model_dump(), "missing": missing_brief(brief),
                      "constraints": state.project.constraints}
        elif args.command in {"plan", "create"}:
            delegate_plan(state)
            result = {"milestones": list(state.milestones), "delegated_tasks": list(state.tasks)}
        elif args.command == "budget":
            changes = {key: getattr(args, key) for key in Limits.model_fields if getattr(args, key) is not None}
            result = state.project.limits.model_dump() | changes
            state.project.limits = Limits.model_validate(result)
            result = {**result, "cost": "desconocido si el proveedor no lo informa"}
            if not changes:
                _output(result, args.json)
                return
        elif args.command == "milestone":
            if not args.id or not args.title or args.id in state.milestones:
                raise UltraCodeError("Usa --id nuevo y --title para crear un hito.")
            item = Milestone(id=args.id, title=agents.redact(args.title), dependencies=args.depends)
            state.milestones[item.id] = item
            result = item.model_dump(mode="json")
        elif args.command == "issue":
            if args.action == "list":
                _output([item.model_dump(mode="json") for item in state.issues.values()], args.json)
                return
            issue: Issue | None
            if args.action == "add":
                if not all((args.id, args.task, args.observed, args.expected, args.steps)) or args.id in state.issues:
                    raise UltraCodeError("Indica un --id nuevo, --task, --observed, --expected y --steps.")
                issue = Issue(
                    id=args.id, task=args.task, priority=args.priority, observed=agents.redact(args.observed),
                    expected=agents.redact(args.expected), steps=agents.redact(args.steps), evidence_digest=args.sha,
                )
                state.issues[issue.id] = issue
            else:
                issue = state.issues.get(args.id)
                if issue is None or not args.note:
                    raise UltraCodeError("Indica el --id del defecto y describe la resolución en --note.")
                issue.status = "resolved"
                issue.resolution = agents.redact(args.note)
            result = issue.model_dump(mode="json")
        else:
            if args.command in TASK_SHORTCUTS:
                args.workflow, args.role, args.mode = TASK_SHORTCUTS[args.command]
            if not all((args.id, args.milestone, args.title, args.scope)) or args.id in state.tasks:
                raise UltraCodeError("Usa --id nuevo, --milestone, --title, --scope y --criterion.")
            milestone = state.milestones.get(args.milestone)
            if milestone is None or milestone.status != "pending":
                raise UltraCodeError("Solo se pueden añadir tareas a un hito pendiente.")
            Catalog().validate_role(args.role, args.workflow)
            require_3d(args.title)
            require_3d(args.scope)
            criteria = [Criterion(id=key, description=text)
                        for key, text in _assignments(args.criterion).items()]
            task = Task(
                id=args.id, milestone=args.milestone, title=agents.redact(args.title),
                role=args.role, workflow=args.workflow, mode=args.mode, scope=agents.redact(args.scope),
                priority=args.priority, dependencies=args.depends, criteria=criteria,
            )
            state.tasks[task.id] = task
            result = task.model_dump(mode="json")
        store.write(state)
    _output(result, args.json)


def _dispatch(args) -> int:
    command = args.command
    if command == "catalog":
        catalog = Catalog()
        _output({"version": catalog.version, "profiles": list(catalog.profiles.values()),
                 "workflows": list(catalog.workflows.values())}, args.json)
        return 0
    if command == "doctor":
        _doctor(args)
        return 0
    path = args.project
    store = Store(path) if path else None
    if command in {"provider", "model"}:
        _settings(args, store)
        return 0
    assert store is not None
    if command == "studio":
        if args.preview and args.resume:
            raise UltraCodeError("La reanudación abre una sesión existente; no tiene encargo inicial.")
        if args.json and not args.preview:
            raise UltraCodeError("Usa --json con --preview; Codex usa la terminal en modo interactivo.")
        brief = studio.load_brief(args.brief, args.idea)
        if args.preview:
            state = store.read() if store.path.is_file() else None
            prompt = studio.build_prompt(store.project, brief, state)
            _output({"prompt": prompt} if args.json else prompt, args.json)
            return 0
        model = MODEL_ID.validate_python(args.model) if args.model is not None else None
        return studio.run(store, brief=brief, resume=args.resume, model=model,
                          binary=args.agent_bin, allow_unknown_cost=args.allow_unknown_cost)
    if command == "init":
        idea = agents.redact(args.idea or "").strip()
        require_3d(idea)
        state = State(project=Project(
            id="project-" + uuid4().hex, path=str(store.project), dimension=args.dimension,
            name=args.name or store.project.name, vision=idea, goal=args.goal, language=args.language,
            constraints=[agents.redact(value) for value in args.constraint], brief=Brief(idea=idea or None),
        ))
        with store.lock(initialize=True):
            store.write(state, initialize=True)
        _output({"registered": str(store.project), "state": str(store.path)}, args.json)
    elif command == "run":
        return _managed_run(args, store)
    elif command == "milestone" and args.action == "start":
        if not args.id or not args.note:
            raise UltraCodeError("Para activar el hito indica --id y --note con la autorización de alcance.")
        production.activate(store, args.id, agents.redact(args.note))
        _output({"milestone": args.id, "status": "active"}, args.json)
    elif command == "review":
        production.review(store, args.task, args.sha, args.pass_criterion, agents.redact(args.note), not args.reject)
        _output({"task": args.task, "accepted": not args.reject}, args.json)
    elif command == "apply":
        path = production.apply_proposal(store, args.task, args.sha, agents.redact(args.note))
        _output({"created": path, "compiled": "NOT_RUN", "requires_review": True}, args.json)
    elif command == "approve":
        production.approve(store, args.milestone, agents.redact(args.note))
        _output({"milestone": args.milestone, "status": "accepted"}, args.json)
    elif command == "resume":
        production.resume(store, args.task, args.action, agents.redact(args.note))
        _output({"task": args.task, "reconciliation": args.action}, args.json)
    elif command == "recover-state":
        with store.lock():
            preserved = store.restore()
        _output({"restored": True, "preserved_corrupt_copy": preserved or None}, args.json)
    elif (command in {"brief", "budget", "create", "issue"} | TASK_SHORTCUTS.keys()
          or command == "plan" and args.from_brief
          or command in {"task", "milestone"} and args.action == "add"):
        _edit_plan(args, store)
    else:
        _read_actions(args, store)
    return 0


def _menu() -> int:
    path = input("Ruta del proyecto Unity: ").strip().strip('"')
    if not path:
        return 0
    project = ["--project", path]
    actions = {
        "1": ["init"], "2": ["brief", "--interactive"], "3": ["plan", "--from-brief"],
        "4": ["status"], "5": ["task", "list"], "6": ["provider", "list"],
        "7": ["doctor"], "8": ["budget"],
    }
    while True:
        print("\n1. Registrar  2. Idea y preguntas  3. Crear plan  4. Progreso"
              "\n5. Tareas  6. Proveedores  7. Diagnóstico  8. Límites"
              "\n9. Previsualizar o ejecutar  10. Seleccionar proveedor y modelo"
              "\n11. Studio con Codex y subagentes  0. Salir")
        option = input("> ").strip()
        if option in {"0", ""}:
            return 0
        if option == "9":
            task = input("ID de la tarea: ").strip()
            if not task:
                continue
            request = ["run", "--task", task, *project]
            if main(request) == 0 and input(
                "¿Ejecutar ahora la tarea aprobada con consumo desconocido? [s/N] "
            ).strip().lower() == "s":
                main([*request, "--confirm", "--allow-unknown-cost"])
        elif option == "10":
            provider = input("Cliente (opencode, codex o claude-code): ").strip()
            if provider in agents.PROVIDERS:
                main(["provider", "use", provider, *project])
                model = input("ID del modelo (vacío usa el actual): ").strip()
                if model:
                    main(["model", "use", model, "--provider", provider, *project])
        elif option == "11":
            if input("¿Abrir Codex con subagentes y consumo desconocido? [s/N] ").strip().lower() == "s":
                main(["studio", "--allow-unknown-cost", *project])
        elif option in actions:
            main([*actions[option], *project])


def main(argv: list[str] | None = None) -> int:
    parser = _arguments()
    args = parser.parse_args(argv)
    try:
        if args.command is None:
            if sys.stdin.isatty() and sys.stdout.isatty():
                return _menu()
            parser.print_help(file=sys.stderr)
            return 2
        return _dispatch(args)
    except ValidationError as error:
        first = error.errors(include_input=False, include_context=False)[0]
        print(f"UltraCode: dato inválido en {'.'.join(map(str, first['loc'])) or 'el encargo'}.", file=sys.stderr)
        return 1
    except (UltraCodeError, scene.SceneReadError) as error:
        print(f"UltraCode: {error}", file=sys.stderr)
        return 1
    except (OSError, EOFError):
        print("UltraCode: no se pudo completar una operación local de archivos o terminal.", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("UltraCode: operación interrumpida.", file=sys.stderr)
        return 130

"""
OmniForge — punto de entrada.

Uso:
  python main.py "tu tarea"            # Planner multi-agente (por defecto)
  python main.py --solo "tu tarea"     # Agente único con todas las tools
  python main.py                       # Modo interactivo (Planner)
  python main.py --solo                # Modo interactivo (agente único)
"""
import os
import sqlite3
import sys
import time
from contextlib import chdir, nullcontext
from dataclasses import replace
from pathlib import Path
from uuid import uuid4
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver

from config import CONFIG
from core.projects import resolve_project, skill_policy_for

# Configurar la salida de consola para admitir Unicode.
for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8", errors="replace")

def _init_memory():
    if not CONFIG.memory.enabled:
        return None
    from core.memory import MemoryStore
    return MemoryStore(
        path=CONFIG.memory.path,
        max_entries=CONFIG.memory.max_entries,
        max_context_chars=CONFIG.memory.max_context_chars,
        n_recent=CONFIG.memory.n_recent,
        max_facts=CONFIG.memory.max_facts,
        semantic_threshold=CONFIG.memory.semantic_threshold,
        embedding_model=CONFIG.memory.embedding_model,
        embedding_base_url=CONFIG.memory.embedding_base_url,
    )


def _init_evaluator():
    if not CONFIG.evaluator.enabled:
        return None
    from core.evaluator import Evaluator
    return Evaluator(eval_dir=CONFIG.evaluator.eval_dir)


def _init_logger():
    if not CONFIG.logging.enabled:
        return None
    from core.logger import OmniForgeLogger
    logger = OmniForgeLogger(CONFIG.logging.log_dir)
    if CONFIG.logging.langsmith_project and os.getenv("LANGCHAIN_API_KEY"):
        os.environ.setdefault("LANGCHAIN_TRACING_V2", "true")
        os.environ.setdefault("LANGCHAIN_PROJECT", CONFIG.logging.langsmith_project)
    return logger


def _init_graph(solo: bool, memory, evaluator, profile="general", *, checkpointer=None):
    """Construye un grafo reutilizable. Cada tarea tiene su propio hilo."""
    if solo:
        from core.graph import build_graph
        return build_graph(CONFIG, profile=profile, checkpointer=checkpointer)
    else:
        from core.planner import build_planner_graph
        return build_planner_graph(CONFIG, memory=memory, evaluator=evaluator,
                                   checkpointer=checkpointer)


def _build_planner_initial_state(task: str) -> dict:
    return {
        "messages": [],
        "task": task,
        "plan": [],
        "plan_step": 0,
        "results": [],
        "status": None,
        "iteration": 0,
    }


def _build_agent_initial_state(task: str, memory=None) -> dict:
    content = task
    if memory:
        ctx = memory.get_context(task)
        if ctx:
            content = (
                ctx
                + "\n\n════ CURRENT TASK (ignore history above, do THIS now) ════\n"
                + task
            )
    return {
        "messages": [HumanMessage(content=content)],
        "last_tool_result": None,
        "iteration": 0,
        "task": task,
        "status": None,
        "error_count": 0,
    }


def run(task: str, *, solo: bool, graph, memory, evaluator, logger, skill_policy="auto",
        execution_id=None) -> str:
    response, _ = _run_task(task, solo=solo, graph=graph, memory=memory, logger=logger,
                            skill_policy=skill_policy, execution_id=execution_id)
    return response


def _run_task(task, *, solo, graph, memory, logger, skill_policy, execution_id=None,
              resume=False, conversation=None):
    """
    Ejecuta una tarea y devuelve la respuesta final.
    Recibe los objetos ya inicializados — no los crea internamente.
    """
    from core.file_rollback import track_task
    from core.procedures import handle_admin_task
    from core.skill_intents import admin_request
    from core.task_control import before_effect, check_cancelled

    check_cancelled()
    if not resume and admin_request(task):
        before_effect()
    admin = None if resume else handle_admin_task(CONFIG,task)
    if admin is not None:
        return admin, "error" if admin.startswith("Error:") else "done"
    mode = "solo" if solo else "planner"
    if execution_id is None:
        execution_id = uuid4().hex
        print(f"[Tarea] {execution_id}", flush=True)

    if logger:
        logger.session_start(task, mode)

    if CONFIG.agent.verbose:
        print(f"\n[OmniForge] Tarea ({mode}): {task}\n{'─' * 60}")

    def build_initial(request):
        state = _build_agent_initial_state(request, memory) if solo else _build_planner_initial_state(request)
        if conversation is not None:
            state["conversation"] = list(conversation)
        return state

    initial_state = None if resume else build_initial(task)

    callbacks = [logger] if logger else []
    t0 = time.monotonic()
    try:
        from core.procedures import run_with_skills
        runtime = RunnableConfig(callbacks=callbacks, recursion_limit=4 * CONFIG.agent.max_iterations + 10)

        def force_skill(steps, request):
            state = build_initial(request)
            initial_state.update(state, procedure_tools=steps, procedure_required=steps)

        def invoke_graph():
            if isinstance(getattr(graph, "checkpointer", None), BaseCheckpointSaver):
                print(f"[Checkpoint] {execution_id}", flush=True)
                return graph.invoke(
                    initial_state, config={**runtime, "configurable": {"thread_id": execution_id}},
                    durability="sync",
                )
            return graph.invoke(initial_state, config=runtime)

        with track_task(CONFIG, execution_id):
            final_state = invoke_graph() if resume else run_with_skills(
                task, mode, invoke_graph, CONFIG, runtime, skill_policy,
                guide=lambda steps: initial_state.update(procedure_tools=steps), execution_id=execution_id,
                force_guide=force_skill,
            )
    except Exception as exc:
        final_state = {"status": "error", "messages": [AIMessage(content=f"Error: {type(exc).__name__}: {exc}")]}
    elapsed_ms = int((time.monotonic() - t0) * 1000)

    response, final_status = _response(final_state)
    if logger:
        logger.session_end(response, elapsed_ms, status=final_status)

    if memory:
        # Only an explicitly verified execution may enter successful memory.
        task_succeeded = final_status == "done" and not response.startswith("Error:")
        if task_succeeded:
            agents_used = (
                ["solo"] if solo
                else list({s["agent"] for s in final_state.get("plan", [])})
            )
            memory.add(task, response, agents_used)
            if CONFIG.agent.verbose:
                print(f"[Memory] Tarea guardada. Total: {len(memory)} tareas, {len(memory.facts)} hechos.")
        elif CONFIG.agent.verbose:
            print("[Memory] Tarea no guardada (fallo detectado).")

    if CONFIG.agent.verbose:
        print(f"\n{'─' * 60}")

    return response, final_status


def _response(state):
    messages = state.get("messages", [])
    if not messages:
        return "Error: el agente no produjo respuesta.", "error"
    last_message = messages[-1]
    response = getattr(last_message, "content", str(last_message))
    if not isinstance(response, str) or not response.strip():
        return "Error: el agente terminó sin respuesta final válida.", "error"
    return response, state.get("status") or "unverified"


def _checkpoint_result(checkpoint):
    if checkpoint is not None:
        values = checkpoint.checkpoint["channel_values"]
        if values.get("status") in ("done", "error", "unverified"):
            return _response(values)
    return None


def _finished_workflow(entry):
    if entry["state"] == "completed":
        return f"Flujo verificado: {len(entry['steps'])} pasos registrados en el diario.", "done"
    return None


def _read_finished_job(job):
    from core.agent_checkpoints import open_checkpoints
    from core.run_journal import journal_for

    with open_checkpoints(CONFIG) as saver:
        checkpoint = saver.get_tuple({"configurable": {"thread_id": job.id}})
    if checkpoint is not None:
        return _checkpoint_result(checkpoint)
    journal = journal_for(CONFIG)
    return _finished_workflow(journal.inspect(job.id)) if journal.contains(job.id) else None


def _reconcile_job(saver, job, get_graph):
    """Reconcilia un resultado final o determina si puede continuar la inferencia."""
    runtime = {"configurable": {"thread_id": job.id}}
    checkpoint = saver.get_tuple(runtime)
    if checkpoint is None:
        from core.run_journal import journal_for

        journal = journal_for(CONFIG)
        if journal.contains(job.id):
            entry = journal.inspect(job.id)
            finished = _finished_workflow(entry)
            if finished:
                return finished
            if entry["state"] == "running":
                journal.finish(job.id, "interrupted", "WorkerRestart")
            return f"Flujo interrumpido o fallido. Revisa los pasos del diario {job.id}.", "review"
        return "No hay checkpoint del agente. Comprueba los efectos y el diario de skills.", "review"
    finished = _checkpoint_result(checkpoint)
    if finished:
        return finished

    state = get_graph(job).get_state(runtime)
    if state.values.get("status") in ("done", "error", "unverified") and not state.next:
        return _response(state.values)
    safe_nodes = {"reason", "compress", "remind"} if job.solo else {"plan"}
    if (state.next and set(state.next) <= safe_nodes
            and not any(step.get("dispatched") for step in state.values.get("action_trace", []))):
        return None
    return "Paso incierto: " + (", ".join(state.next) or "desconocido") + ". Comprueba sus efectos.", "review"


def _execute_queued_job(job, recover):
    """Ejecuta un trabajo dentro de su proceso y devuelve su resultado."""
    from core.agent_checkpoints import open_checkpoints
    from core.browser_contract import select_profile
    from core.task_control import check_cancelled
    from tools.browser import close_browser_session

    try:
        check_cancelled()
        memory, evaluator, logger = _init_memory(), _init_evaluator(), _init_logger()
        with open_checkpoints(CONFIG) as saver, chdir(job.workspace) if job.workspace else nullcontext():
            graph = None

            def get_graph(job):
                nonlocal graph
                if graph is None:
                    profile = select_profile(job.task) if job.solo else "general"
                    graph = _init_graph(job.solo, memory, evaluator, profile, checkpointer=saver)
                return graph

            result = _reconcile_job(saver, job, get_graph) if recover else None
            if result is not None:
                return result
            return _run_task(job.task, solo=job.solo, graph=get_graph(job), memory=memory, logger=logger,
                             skill_policy=skill_policy_for(CONFIG, job.skill_policy), execution_id=job.id, resume=recover)
    except Exception as exc:
        return f"Error: {type(exc).__name__}: {exc}", "review" if recover else "error"
    finally:
        close_browser_session()


def work_queue(queue, *, limit=None, execute=_execute_queued_job, supervised=True):
    """Consume trabajos y reintenta los avisos pendientes al arrancar."""
    from core.task_notices import deliver
    from core.task_supervision import supervise

    processed = 0
    with queue.worker():
        queue.heartbeat("idle")

        def process(job, recover=False):
            finished = _read_finished_job(job) if recover and supervised else None
            if finished:
                response, outcome = finished
                state = "failed" if outcome == "error" else "completed"
            elif supervised:
                state, response, outcome = supervise(queue, job, CONFIG, execute, recover=recover)
            else:
                response, outcome = execute(job, recover)
                state = {"error": "failed", "review": "review"}.get(outcome, "completed")
            if state == "review":
                from core.run_journal import journal_for

                journal_for(CONFIG).interrupt_if_running(job.id, outcome)
            queue.finish(job.id, state, response, outcome)
            queue.heartbeat("idle")
            deliver(queue)

        try:
            deliver(queue)
            for job in queue.running():
                process(job, recover=True)
                processed += 1
            while (limit is None or processed < limit) and (job := queue.claim()) is not None:
                process(job)
                processed += 1
        finally:
            queue.heartbeat("stopped")
    return processed


def _queue_command(args):
    import argparse
    import json

    from core.task_notices import deliver, list_notices
    from core.task_queue import DEFAULT_TIMEOUT, queue_for

    parser = argparse.ArgumentParser(description="Cola persistente de OmniForge")
    commands = parser.add_mutually_exclusive_group(required=True)
    commands.add_argument("--encolar", metavar="TAREA", nargs="+")
    commands.add_argument("--trabajar-cola", action="store_true")
    commands.add_argument("--listar-tareas", action="store_true")
    commands.add_argument("--ver-tarea", metavar="ID")
    commands.add_argument("--cancelar-tarea", metavar="ID")
    commands.add_argument("--estado-trabajador", action="store_true")
    commands.add_argument("--listar-avisos", action="store_true")
    commands.add_argument("--entregar-avisos", action="store_true")
    parser.add_argument("--solo", action="store_true")
    parser.add_argument("--prioridad", type=int)
    parser.add_argument("--plazo", type=int, metavar="SEGUNDOS")
    skills = parser.add_mutually_exclusive_group()
    skills.add_argument("--sin-skills", action="store_const", const="off", dest="policy")
    skills.add_argument("--validar-skill", action="store_const", const="validate", dest="policy")
    options = parser.parse_args(args)
    if not options.encolar and (options.solo or options.policy or
                                any(value is not None for value in (options.prioridad, options.plazo))):
        parser.error("--solo, --prioridad, --plazo y las opciones de skills requieren --encolar.")

    queue = queue_for(CONFIG)
    if options.encolar:
        print(queue.enqueue(" ".join(options.encolar), solo=options.solo,
                            skill_policy=skill_policy_for(CONFIG, options.policy), priority=options.prioridad or 0,
                            timeout_seconds=DEFAULT_TIMEOUT if options.plazo is None else options.plazo))
    elif options.trabajar_cola:
        print(f"Tareas procesadas: {work_queue(queue)}")
    elif options.listar_tareas:
        print(json.dumps(queue.recent(), ensure_ascii=False, indent=2))
    elif options.ver_tarea:
        print(json.dumps(queue.inspect(options.ver_tarea), ensure_ascii=False, indent=2))
    elif options.estado_trabajador:
        print(json.dumps(queue.worker_status(), ensure_ascii=False, indent=2))
    elif options.listar_avisos:
        print(json.dumps(list_notices(queue), ensure_ascii=False, indent=2))
    elif options.entregar_avisos:
        print(f"Avisos entregados: {deliver(queue)}")
    else:
        print(queue.cancel(options.cancelar_tarea))


def _scheduler_command(args):
    import argparse
    import json
    from datetime import datetime

    from core.scheduler import Scheduler
    from core.task_queue import DEFAULT_TIMEOUT, WorkerBusy, queue_for

    parser = argparse.ArgumentParser(description="Programaciones persistentes de OmniForge")
    commands = parser.add_mutually_exclusive_group(required=True)
    commands.add_argument("--programar", metavar="TAREA", nargs="+")
    commands.add_argument("--listar-programaciones", action="store_true")
    commands.add_argument("--ver-programacion", metavar="ID")
    commands.add_argument("--pausar-programacion", metavar="ID")
    commands.add_argument("--reanudar-programacion", metavar="ID")
    commands.add_argument("--cancelar-programacion", metavar="ID")
    commands.add_argument("--tick-scheduler", action="store_true")
    commands.add_argument("--scheduler", action="store_true")
    schedule_time = parser.add_mutually_exclusive_group()
    schedule_time.add_argument("--en", metavar="FECHA_ISO")
    schedule_time.add_argument("--a-las", metavar="HH:MM")
    parser.add_argument("--zona", metavar="ZONA_IANA")
    parser.add_argument("--dias", metavar="DÍAS_ISO", help="Dígitos del 1 (lunes) al 7 (domingo).")
    parser.add_argument("--cada", type=int, metavar="SEGUNDOS")
    parser.add_argument("--prioridad", type=int)
    parser.add_argument("--plazo", type=int, metavar="SEGUNDOS")
    parser.add_argument("--solo", action="store_true")
    skills = parser.add_mutually_exclusive_group()
    skills.add_argument("--sin-skills", action="store_const", const="off", dest="policy")
    skills.add_argument("--validar-skill", action="store_const", const="validate", dest="policy")
    options = parser.parse_args(args)
    if options.programar and not (options.en or options.a_las):
        parser.error("--programar requiere --en o --a-las con --zona.")
    if options.a_las and (not options.zona or options.cada is not None):
        parser.error("--a-las requiere --zona y es incompatible con --cada.")
    if not options.a_las and (options.zona is not None or options.dias is not None):
        parser.error("--zona y --dias requieren --a-las.")
    if not options.programar and (options.solo or options.policy or
                                  any(value is not None for value in (
                                      options.en, options.a_las, options.cada, options.prioridad, options.plazo,
                                  ))):
        parser.error("Las opciones de programación requieren --programar.")

    queue = queue_for(CONFIG)
    scheduler = Scheduler(queue)
    if options.programar:
        schedule_id = scheduler.create(
            " ".join(options.programar), datetime.fromisoformat(options.en) if options.en else None,
            interval=options.cada, local_time=options.a_las, zone=options.zona, weekdays=options.dias or "1234567",
            solo=options.solo, skill_policy=skill_policy_for(CONFIG, options.policy), priority=options.prioridad or 0,
            timeout_seconds=DEFAULT_TIMEOUT if options.plazo is None else options.plazo,
        )
        print(schedule_id)
    elif options.listar_programaciones:
        print(json.dumps(scheduler.recent(), ensure_ascii=False, indent=2))
    elif options.ver_programacion:
        print(json.dumps(scheduler.inspect(options.ver_programacion), ensure_ascii=False, indent=2))
    elif options.tick_scheduler:
        print(json.dumps(scheduler.tick()))
    elif options.scheduler:
        try:
            while True:
                for job_id in scheduler.tick():
                    print(f"[Programación] Tarea encolada {job_id}", flush=True)
                try:
                    if work_queue(queue, limit=1):
                        continue
                except WorkerBusy:
                    pass
                time.sleep(5)
        except KeyboardInterrupt:
            print("\nScheduler detenido.")
    else:
        key, state = next((key, state) for key, state in (
            (options.pausar_programacion, "paused"),
            (options.reanudar_programacion, "active"),
            (options.cancelar_programacion, "cancelled"),
        ) if key)
        scheduler.change(key, state)
        print(state)


def interactive(solo: bool = False, skill_policy="auto", *, session_id=None, single_task=None,
                base_config=None):
    from core.agent_checkpoints import open_checkpoints
    from core.sessions import SessionStore

    store = SessionStore(CONFIG)
    if session_id is None:
        with open_checkpoints(CONFIG) as saver:
            _interactive(solo, skill_policy, saver, store)
        return
    session = store.get(session_id)
    workspace = Path(session["workspace"])
    if (workspace.resolve(strict=True) != workspace or
            (CONFIG.project and not workspace.is_relative_to(CONFIG.project.root))):
        raise ValueError("El directorio guardado ya no pertenece al proyecto.")
    if base_config is not None and resolve_project(base_config, workspace).project != CONFIG.project:
        raise ValueError("El directorio guardado ahora corresponde a otro perfil de proyecto.")
    if CONFIG.llm.provider != session["provider"]:
        raise ValueError("El proveedor configurado difiere del que se usó al iniciar la sesión.")
    original_model = CONFIG.llm
    CONFIG.llm = replace(CONFIG.llm, model=session["model"])
    try:
        with chdir(workspace), open_checkpoints(CONFIG) as saver:
            _interactive(bool(session["solo"]), skill_policy_for(CONFIG, session["skill_policy"]),
                         saver, store, session_id, single_task)
    finally:
        CONFIG.llm = original_model


def _prompt_tool_approval(request):
    import json

    details = {"herramienta": request["tool"], "argumentos": request["args"]}
    if "resolved_path" in request:
        details["ruta"] = request["resolved_path"]
    print(f"\n[Aprobación {request['id']}]")
    print(json.dumps(details, indent=2), flush=True)
    while True:
        try:
            answer = input("¿Aprobar esta llamada? [s/N] > ").strip().casefold()
        except (KeyboardInterrupt, EOFError):
            return None
        if answer in ("s", "sí", "si"):
            return True
        if answer in ("", "n", "no"):
            return False
        print("Escribe «s» para aprobar o «n» para rechazar.")


def _interactive(solo, skill_policy, saver, store, session_id=None, single_task=None):
    """
    Bucle interactivo — escribe 'exit' para salir.
    Memory, evaluator, logger y graph se inicializan UNA sola vez.
    """
    from core.tool_policy import interactive_approvals

    mode = "agente único" if solo else "planner multi-agente"
    if single_task is None:
        print(f"OmniForge — modo interactivo ({mode}). Escribe 'exit' para salir.\n")
        if session_id:
            print(f"[Sesión] {session_id}")

    memory = _init_memory()
    evaluator = _init_evaluator()
    logger = _init_logger()
    graphs = {}

    # Registrar skill names en el logger para que las identifique en consola
    if logger:
        from core.skills import load_skills
        skill_map = load_skills()
        if skill_map:
            skill_names = {t.name for tools in skill_map.values() for t in tools}
            logger.register_skills(skill_names)

    def run_turn(task):
        nonlocal session_id
        if session_id is None:
            session_id = store.create(task, str(Path.cwd()), solo=solo, skill_policy=skill_policy)["id"]
            print(f"[Sesión] {session_id}", flush=True)

        def execute(history, turn_id):
            from core.browser_contract import select_profile
            from core.procedures import handle_admin_task

            admin = handle_admin_task(CONFIG, task)
            if admin is not None:
                return admin, "error" if admin.startswith("Error:") else "done"
            profile = select_profile(task) if solo else "general"
            if profile not in graphs:
                graphs[profile] = _init_graph(solo, memory, evaluator, profile, checkpointer=saver)
            conversation = [message for question, answer in history
                            for message in (HumanMessage(content=question), AIMessage(content=answer))]
            return _run_task(task, solo=solo, graph=graphs[profile], memory=memory, logger=logger,
                             skill_policy=skill_policy, execution_id=turn_id, conversation=conversation)

        return store.run_turn(session_id, task, execute)

    if single_task is not None:
        print(run_turn(single_task))
        return

    while True:
        try:
            task = input("Tarea > ").strip()
        except (KeyboardInterrupt, EOFError):
            print("\nSaliendo.")
            break

        if task.lower() in ("exit", "quit", "q"):
            break

        if not task:
            continue

        try:
            with interactive_approvals(_prompt_tool_approval):
                response = run_turn(task)
            print(f"\nRespuesta:\n{response}\n")
        except ValueError as exc:
            print(f"Error: {exc}")


def _session_command(args, base_config):
    import argparse
    import json
    from core.sessions import SessionStore

    parser = argparse.ArgumentParser(description="Sesiones del proyecto activo")
    commands = parser.add_mutually_exclusive_group(required=True)
    commands.add_argument("--nueva-sesion", action="store_true")
    commands.add_argument("--reanudar-sesion", nargs="+", metavar="ID [TEXTO]")
    commands.add_argument("--listar-sesiones", action="store_true")
    commands.add_argument("--buscar-sesiones", nargs="+", metavar="TEXTO")
    commands.add_argument("--ver-sesion", metavar="ID")
    commands.add_argument("--exportar-sesion", metavar="ID")
    parser.add_argument("--titulo")
    parser.add_argument("--solo", action="store_true")
    skills = parser.add_mutually_exclusive_group()
    skills.add_argument("--sin-skills", action="store_const", const="off", dest="policy")
    skills.add_argument("--validar-skill", action="store_const", const="validate", dest="policy")
    options = parser.parse_args(args)
    if not options.nueva_sesion and (options.solo or options.titulo is not None or options.policy):
        parser.error("--titulo, --solo y las opciones de skills requieren --nueva-sesion.")
    if options.reanudar_sesion:
        from tools.browser import close_browser_session

        session_id, *text = options.reanudar_sesion
        try:
            interactive(session_id=session_id, single_task=" ".join(text) if text else None,
                        base_config=base_config)
        finally:
            close_browser_session()
        return
    store = SessionStore(CONFIG)
    if options.nueva_sesion:
        result = store.create(options.titulo or "Sesión", str(Path.cwd()), solo=options.solo,
                              skill_policy=skill_policy_for(CONFIG, options.policy))
    elif options.listar_sesiones:
        result = store.list()
    elif options.buscar_sesiones:
        result = store.search(" ".join(options.buscar_sesiones))
    elif options.ver_sesion:
        result = store.view(options.ver_sesion)
    else:
        result = store.export(options.exportar_sesion)
    print(json.dumps(result, ensure_ascii=False, indent=2))


def _approval_command(args):
    import json
    from core.tool_policy import store_for

    option = args[0]
    listings = ("--listar-aprobaciones", "--ver-auditoria-herramientas")
    if len(args) != (1 if option in listings else 2):
        raise ValueError(f"Uso: python main.py {option}" + ("" if option in listings else " ID"))
    store = store_for(CONFIG)
    if option == "--listar-aprobaciones":
        result = store.recent()
    elif option == "--ver-auditoria-herramientas":
        result = store.audit_history()
    elif option == "--ver-aprobacion":
        result = store.inspect(args[1])
    else:
        result = {"id": args[1], "state": store.decide(args[1], option == "--aprobar-herramienta")}
    print(json.dumps(result, ensure_ascii=False, indent=2))


def _rollback_command(args):
    import json
    from core.file_rollback import list_changes, preview, restore

    commands = {"--listar-cambios": list_changes, "--ver-cambio": preview, "--restaurar-archivo": restore}
    if len(args) != 2:
        raise ValueError(f"Uso: python main.py {args[0]} ID")
    print(json.dumps(commands[args[0]](CONFIG, args[1]), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = sys.argv[1:]
    base_config = replace(CONFIG, tools=replace(CONFIG.tools, restrict_outside_installation=True))
    try:
        vars(CONFIG).update(vars(resolve_project(base_config)))
    except (ValueError, OSError) as exc:
        sys.exit(f"No se pudo cargar el perfil de proyecto: {exc}")
    if args and args[0] in ("--nueva-sesion", "--reanudar-sesion", "--listar-sesiones",
                            "--buscar-sesiones", "--ver-sesion", "--exportar-sesion"):
        try:
            _session_command(args, base_config)
        except (ValueError, OSError, sqlite3.Error) as exc:
            sys.exit(str(exc))
        sys.exit(0)
    if args and args[0] in ("--listar-cambios", "--ver-cambio", "--restaurar-archivo"):
        try:
            _rollback_command(args)
        except (ValueError, OSError, sqlite3.Error) as exc:
            sys.exit(str(exc))
        sys.exit(0)
    if args and args[0] in ("--listar-aprobaciones", "--ver-auditoria-herramientas", "--ver-aprobacion",
                            "--aprobar-herramienta", "--rechazar-herramienta"):
        try:
            _approval_command(args)
        except (ValueError, OSError, sqlite3.Error) as exc:
            sys.exit(str(exc))
        sys.exit(0)
    if args and args[0] in ("--programar", "--listar-programaciones", "--ver-programacion",
                            "--pausar-programacion", "--reanudar-programacion",
                            "--cancelar-programacion", "--tick-scheduler", "--scheduler"):
        try:
            _scheduler_command(args)
        except (ValueError, OSError, sqlite3.Error) as exc:
            sys.exit(str(exc))
        sys.exit(0)
    if args and args[0] in ("--encolar", "--trabajar-cola", "--listar-tareas",
                            "--ver-tarea", "--cancelar-tarea", "--estado-trabajador",
                            "--listar-avisos", "--entregar-avisos"):
        try:
            _queue_command(args)
        except (ValueError, OSError, sqlite3.Error) as exc:
            sys.exit(str(exc))
        sys.exit(0)
    solo = "--solo" in args
    keep_browser = "--keep-browser-open" in args
    for option in ("--ver-skill","--confirmar-skill","--eliminar-skill","--renombrar-skill",
                   "--privatizar-skill","--compartir-skill"):
        if option in args:
            from core import procedures

            command = {
                "--ver-skill": procedures.inspect_skill,
                "--confirmar-skill": procedures.confirm_skill,
                "--eliminar-skill": procedures.delete_skill,
                "--renombrar-skill": procedures.rename_skill,
                "--privatizar-skill": procedures.privatize_skill,
                "--compartir-skill": procedures.share_skill,
            }[option]
            argc = 3 if option=="--renombrar-skill" else 2
            if len(args)!=argc or args[0]!=option:
                sys.exit(f"Uso: python main.py {option} IDENTIFICADOR" + (" NOMBRE" if argc==3 else ""))
            try:
                command(CONFIG,*args[1:])
            except (ValueError,OSError,sqlite3.Error) as exc:
                sys.exit(str(exc))
            sys.exit(0)
    if "--diagnostico-ollama" in args:
        if args!=["--diagnostico-ollama"]:
            sys.exit("Uso: python main.py --diagnostico-ollama")
        from core.ollama_diagnostics import report
        sys.exit(report(CONFIG))
    if "--ver-checkpoint" in args:
        from core.agent_checkpoints import inspect_checkpoint
        if len(args) != 2 or args[0] != "--ver-checkpoint":
            sys.exit("Uso: python main.py --ver-checkpoint ID")
        try:
            inspect_checkpoint(CONFIG, args[1])
        except (ValueError, OSError, sqlite3.Error) as exc:
            sys.exit(str(exc))
        sys.exit(0)
    if "--listar-ejecuciones" in args or "--ver-ejecucion" in args:
        from core.run_journal import list_runs, inspect_run
        try:
            if args==["--listar-ejecuciones"]:
                list_runs(CONFIG)
            elif len(args)==2 and args[0]=="--ver-ejecucion":
                inspect_run(CONFIG,args[1])
            else:
                sys.exit("Uso: python main.py --listar-ejecuciones o --ver-ejecucion ID")
        except (ValueError,OSError,sqlite3.Error) as exc:
            sys.exit(str(exc))
        sys.exit(0)
    if "--listar-skills" in args:
        from core.procedures import list_skills
        list_skills(CONFIG)
        sys.exit(0)
    if "--sin-skills" in args and "--validar-skill" in args:
        sys.exit("Elige --sin-skills o --validar-skill.")
    skill_policy = skill_policy_for(CONFIG, "off" if "--sin-skills" in args else
                                    "validate" if "--validar-skill" in args else None)
    task_parts = [a for a in args if a not in ("--solo", "--keep-browser-open",
                                               "--sin-skills", "--validar-skill")]

    if task_parts:
        task = " ".join(task_parts)
        from core.procedures import handle_admin_task
        admin = handle_admin_task(CONFIG,task)
        if admin is not None:
            print(admin)
            sys.exit(1 if admin.startswith("Error:") else 0)
        memory = _init_memory()
        evaluator = _init_evaluator()
        logger = _init_logger()
        from core.browser_contract import select_profile
        from core.agent_checkpoints import open_checkpoints
        if logger:
            from core.skills import load_skills
            skill_map = load_skills()
            if skill_map:
                skill_names = {t.name for tools in skill_map.values() for t in tools}
                logger.register_skills(skill_names)
        with open_checkpoints(CONFIG) as saver:
            graph = _init_graph(solo, memory, evaluator, select_profile(task) if solo else "general",
                                checkpointer=saver)
            result = run(task, solo=solo, graph=graph, memory=memory,
                         evaluator=evaluator, logger=logger, skill_policy=skill_policy)
        print(result)
        from tools.browser import browser_session_active, close_browser_session
        if browser_session_active():
            try:
                if keep_browser:
                    input("Navegador abierto. Pulsa Enter para cerrarlo y salir...")
            except (EOFError, KeyboardInterrupt):
                pass
            finally:
                close_browser_session()
    else:
        try:
            interactive(solo=solo, skill_policy=skill_policy)
        finally:
            from tools.browser import close_browser_session
            close_browser_session()

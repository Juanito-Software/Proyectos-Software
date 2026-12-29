"""CLI boundary for supervised, verified procedural learning."""
import json
import sqlite3
import re
from langchain_core.messages import AIMessage
from core.search_skills import parse_search, from_trace, replay
from core.shared_skills import shared_store
from core.learned_trace import learn_trace, guidance
from core.skill_intents import describe, admin_request
from core.tool_policy import authorize, PolicyBlocked


def store_for(config):
    return shared_store(config)


def list_skills(config):
    from core.skill_routing import catalog, command_name

    store = store_for(config)
    rows = store.list_current()
    if not rows:
        print("Todavía no hay procedimientos aprendidos.")
    available = catalog(store)
    commands = {(row["skill"], row["goal"]): command_name(row, available) for row in available}
    current = None
    for row in rows:
        if current != row["skill"]:
            current = row["skill"]
            print(f"{row['title']} ({current}) | {row['visibility']}")
        command = commands.get((current, row["goal"]))
        label = f" | /{command}" if command else ""
        print(f"  {row['goal']} | v{row['version']} | {row['state']} | "
              f"registros: {row['attempts']}{label}")


def _run_web_skills(task, mode, invoke, config, callbacks, policy="auto", *, active_only=False):
    # Do not let a failed persistence operation cause an external action to run twice.
    intent = parse_search(task) if policy != "off" else None
    if not intent:
        if policy == "validate":
            return {"status":"error","messages":[AIMessage(content=
                "Error: no se reconoce un procedimiento seguro para validar esta instrucción. "
                "La tarea no se ha ejecutado.")] }
        return invoke()
    title = "Búsqueda en " + intent.site
    try:
        store = store_for(config)
        row = store.get(intent.key,intent.goal)
    except (OSError, sqlite3.Error) as exc:
        if policy == "validate":
            raise RuntimeError("No se puede validar sin acceso al almacén de skills") from exc
        print(f"[Skill] Almacén no disponible ({exc}). Se usará el grafo.")
        return invoke()
    if active_only and (row is None or row["state"] != "active"):
        return invoke()

    def attempt(row):
        action = "Validando" if row["state"] == "candidate" else "Reutilizando"
        print(f"[Skill] {action} {title} ({intent.goal}, v{row['version']})")
        try:
            tool = "browser.play_first.youtube" if intent.play else "browser.search." + intent.site.lower()
            authorize(config, tool, {"term": intent.term}, "skill")
            stored = json.loads(row["recipe"])
            summary = replay(intent,stored,callbacks)
        except PolicyBlocked:
            raise
        except Exception as exc:
            store.complete([row],mode,False)
            raise RuntimeError(f"Skill suspendida: {exc}. No se repetirá la tarea automáticamente.") from exc
        try:
            validated = [row]
            if intent.play:
                prefix = store.get(intent.key,"search")
                if prefix and prefix["state"]=="candidate":
                    data = json.loads(prefix["recipe"])
                    if data == {**stored,"steps":stored["steps"][:5]}:
                        validated.append(prefix)
            store.complete(validated,mode,True)
        except (OSError, sqlite3.Error, ValueError, KeyError) as exc:
            print(f"[Skill] Ejecución verificada, no se pudo registrar: {exc}")
        else:
            print(f"[Skill] {title} verificada ({intent.goal})")
        return summary

    if row and row["state"] in ("active","candidate"):
        summary = attempt(row)
        return {"messages":[AIMessage(content=summary)], "plan":[{"agent":"procedure"}],
                "status":"done","web_skill_handled":True}

    state = invoke()
    if state.get("status") != "done":
        return state
    trace = state.get("procedure_trace") if mode=="planner" else state.get("messages")
    if not trace:
        return state
    try:
        from core.browser_contract import verify_browser
        if verify_browser(task,trace)[0] != "verified":
            return state
        recipes = from_trace(intent,trace)
        if not recipes:
            print("[Skill] Traza sin un procedimiento de búsqueda reproducible.")
            return state
        store.observe(intent.key,title,recipes,mode)
        row = store.get(intent.key,intent.goal)
        state = {**state,"web_skill_handled":True}
        print(f"[Skill] {title} registrada ({intent.goal}, v{row['version']}, {row['state']})")
    except (OSError,sqlite3.Error,ValueError,TypeError,KeyError) as exc:
        print(f"[Skill] No se guardó el procedimiento: {exc}")
        return state
    if policy == "validate" and row["state"] == "candidate":
        # Explicit request for a second execution, in the same dedicated Chrome session.
        try:
            summary = attempt(row)
        except (RuntimeError,sqlite3.Error) as exc:
            print(f"[Skill] La tarea inicial tuvo éxito. Falló la segunda ejecución: {exc}")
            return {"messages":[AIMessage(content=f"Error: primera ejecución correcta, validación fallida. {exc}")],
                    "status":"error"}
        return {**state,"messages":[AIMessage(content="Segunda ejecución verificada. "+summary)]}
    return state

def _embedding(store,config,intent):
    from core.skill_intents import embed_descriptor
    model = config.memory.embedding_model
    if model == "nomic-embed-text":
        model += ":latest"
    try:
        cached = store.profile_embedding(intent.descriptor,model)
        return (model,cached) if cached is not None else embed_descriptor(config,intent.descriptor)
    except Exception as exc:
        # Optional local model; unavailable embeddings do not prevent tasks or
        # exact/contract deduplication. Never retry a task because of this.
        print(f"[Skill] Embeddings no disponibles ({type(exc).__name__}).")
        return None


def _try_direct(store,task,mode,config,callbacks, *, selected=None):
    from core import direct_skills
    from core.learned_trace import task_key
    bound = direct_skills.bind(task)
    if bound is None:
        return None
    family,params = bound
    key = selected or store.resolve_trace(task_key(task),family)
    row = store.get(key,"trace")
    if not direct_skills.eligible(row,family,store.profile(key)):
        return None
    print(f"[Skill directa] {store.title(key)} ({key}, v{row['version']})")
    # Once the execution starts, all outcomes are terminal for this invocation.
    # Do not retry through Qwen if a file may already have been created.
    try:
        authorize(config, family, params, "skill")
        result = direct_skills.execute(config,family,params)
        success = True
    except Exception as exc:
        result = f"Error: ejecución directa: {type(exc).__name__}: {exc}. No se repetirá automáticamente."
        success = False
    try:
        store.record_direct(row,mode,success,task_key(task))
    except (OSError,sqlite3.Error,ValueError) as exc:
        print(f"[Skill] No se pudo registrar la reutilización: {exc}")
    handlers = callbacks.get("callbacks",[]) if isinstance(callbacks,dict) else callbacks
    for handler in handlers or []:
        if hasattr(handler,"skill_direct"):
            try:
                handler.skill_direct(key,row["version"],family,success)
            except Exception:
                pass
    return {"status":"done" if success else "error","messages":[AIMessage(content=result)],
            "plan":[{"agent":"procedure"}],"direct_skill":True}


def _run_program(task,mode,config,callbacks,bound, *, execution_id=None, active_only=False):
    """Run a new explicit program or replay an independently matching one."""
    from core import skill_engine
    from core.run_journal import journal_for
    from core.skill_intents import Intent
    if bound is None:
        return {"status":"error","messages":[AIMessage(content=
            "Error: flujo no admitido. Usa instrucciones explícitas separadas por punto y coma "
            "o un flujo JSON válido. No se ejecutó ningún paso.")]}
    try:
        store = store_for(config)
        row = store.get(bound.key,"trace")
        if active_only and (row is None or row["state"] != "active"):
            raise ValueError("La versión de la skill ya no está activa.")
        stored = json.loads(row["recipe"]) if row else bound.recipe
        if row and row["state"] not in ("candidate","active"):
            raise ValueError("Skill suspendida; inspecciona el registro antes de volver a ejecutarla.")
        if bound.recipe["schema"] == 5:
            from core import advanced_workflow
            advanced_workflow.validate(config, bound, stored)
        else:
            skill_engine.validate(bound,stored)
        journal=journal_for(config)
        run_id=journal.start(bound,mode,run_id=execution_id)
    except (OSError,sqlite3.Error,ValueError,TypeError,KeyError) as exc:
        return {"status":"error","messages":[AIMessage(content=f"Error: programa no ejecutado: {exc}")]}
    active = row is not None and row["state"]=="active"
    label = "Reutilizando" if active else ("Validando" if row else "Aprendiendo")
    print(f"[Motor de skills] {label} {bound.title} ({bound.key})")
    print(f"[Ejecución] {run_id}")
    # After the first effect, never fall back to the model. Expected conflicts
    # are checked in preflight; out-of-process races can still cause partial work.
    try:
        summary = skill_engine.execute(config,bound,stored,callbacks,journal,run_id)
        journal.finish(run_id,"completed")
        success = True
    except (Exception,KeyboardInterrupt) as exc:
        interrupted=isinstance(exc,KeyboardInterrupt)
        summary = f"Error: {exc or type(exc).__name__}. Flujo detenido; no se repetirá automáticamente."
        if isinstance(exc,skill_engine.ProgramError):
            summary += f" Pasos verificados antes del fallo: {exc.completed}. Revisa posibles efectos parciales."
        try:
            journal.finish(run_id,"interrupted" if interrupted else "failed",
                           type(exc.__cause__ or exc).__name__)
        except (OSError,sqlite3.Error,RuntimeError,ValueError):
            summary += " No se pudo cerrar el diario; inspecciona el estado antes de repetir."
        success = False
    try:
        if active:
            store.record_direct(row,mode,success)
        elif success:
            names = tuple(p["name"] for p in bound.recipe["parameters"])
            profile = Intent(bound.title,bound.title,"workflow."+bound.key.split(".")[1],names)
            saved=store.observe_trace(bound.key,bound.title,bound.recipe,mode,"verified",profile)
            print(f"[Skill] {bound.key} | v{saved['version']} | {saved['state']}")
        elif row:
            store.record_program_failure(row,mode)
    except (OSError,sqlite3.Error,ValueError,TypeError,KeyError) as exc:
        print(f"[Skill] Resultado no registrado: {exc}")
    handlers = callbacks.get("callbacks",[]) if isinstance(callbacks,dict) else callbacks
    for handler in handlers or []:
        if hasattr(handler,"skill_direct"):
            try:
                handler.skill_direct(bound.key,row["version"] if row else 1,"parameterized_program",success)
            except Exception:
                pass
    return {"status":"done" if success else "error","messages":[AIMessage(content=summary)],
            "plan":[{"agent":"procedure"}],"direct_skill":True,"generic_program":True,
            "execution_id":run_id}


def _skill_error(message):
    return {"status": "error", "messages": [AIMessage(content=f"Error: {message}")]}


def _guided_result(store, selected, state, mode):
    trace = [step for step in (state.get("action_trace") or []) if step.get("dispatched")]
    fulfilled = (
        state.get("status") in ("done", "unverified")
        and [step["tool"] for step in trace] == selected["tools"]
        and all(step.get("result") == "returned" for step in trace)
    )
    try:
        store.record_guided(selected, mode, fulfilled)
    except (OSError, sqlite3.Error) as exc:
        print(f"[Skill] No se registró la reutilización guiada: {exc}")
    return fulfilled


def _run_slash(command, mode, invoke, config, callbacks, force_guide, execution_id):
    from core import direct_skills, generalized_program, skill_engine, skill_routing

    name, body = command[1], (command[2] or "").strip()
    try:
        store = store_for(config)
        selected = skill_routing.resolve_command(store, name)
        key = selected["skill"]
        if key.startswith("search."):
            if not body:
                raise ValueError("Indica el término de búsqueda.")
            site = key.split(".")[1]
            suffix = " y reproduce el primer vídeo" if selected["goal"] == "first_video" else ""
            request = f"Busca en {site} {body}{suffix}"
            intent = parse_search(request)
            if not intent or (intent.key, intent.goal) != (key, selected["goal"]):
                raise ValueError("El término no coincide con la variante de búsqueda.")
            return _run_web_skills(request, mode, lambda: _skill_error("La skill web ya no está activa."),
                                   config, callbacks, active_only=True)
        if selected["kind"] == "parameterized_program":
            bound = skill_routing.bind_copy(body, store, shorthand=True) if key == skill_routing.COPY_KEY else None
            if bound is None and body.startswith("{"):
                params = json.loads(body)
                bound = generalized_program.bind_request(
                    "flujo aprendido: " + json.dumps({"id": key, "parametros": params}), store,
                )
            if bound is None:
                bound = skill_engine.compile_request(body)
            if bound is None or bound.key != key:
                raise ValueError("Indica parámetros o un flujo que coincida con esta skill.")
            return _run_program(body, mode, config, callbacks, bound, execution_id=execution_id,
                                active_only=True)
        if selected["kind"] != "observed_trace" or not selected["tools"]:
            raise ValueError("La skill seleccionada no tiene un procedimiento ejecutable.")
        if not body or admin_request(body):
            raise ValueError("Indica la tarea y los datos para esta skill.")
        if selected["family"] in direct_skills.SUPPORTED:
            direct = _try_direct(store, body, mode, config, callbacks, selected=key)
            return direct if direct is not None else _skill_error(
                "La petición no coincide con los argumentos de la skill seleccionada.",
            )
        if force_guide is None:
            raise ValueError("Este punto de entrada no admite skills guiadas explícitas.")
        force_guide(selected["tools"], body)
        print(f"[Skill explícita] /{selected['name']} ({key})")
    except (ValueError, OSError, sqlite3.Error, TypeError, RecursionError) as exc:
        return _skill_error(str(exc))
    state = invoke()
    if not _guided_result(store, selected, state, mode):
        response = state.get("messages") or []
        detail = str(response[-1].content) if response else "No hubo resultado."
        return _skill_error(f"La ejecución no completó la secuencia de /{selected['name']}. {detail}")
    return state


def run_with_skills(task, mode, invoke, config, callbacks, policy="auto", guide=None, *,
                    execution_id=None, force_guide=None):
    # Administration bypasses both learning and the model, including --sin-skills.
    admin = handle_admin_task(config,task)
    if admin is not None:
        return {"messages":[AIMessage(content=admin)],"status":"done" if not admin.startswith("Error:") else "error",
                "skill_admin":True}
    from core import generalized_program, skill_routing

    command = skill_routing.COMMAND.fullmatch(task.strip())
    if command:
        if policy == "off":
            return _skill_error("Los comandos de skills requieren que estén habilitadas.")
        return _run_slash(command, mode, invoke, config, callbacks, force_guide, execution_id)
    if policy == "off":
        return invoke()
    if re.match(generalized_program.PREFIX, task, re.I):
        try:
            program = generalized_program.bind_request(task, store_for(config))
        except (ValueError, OSError, sqlite3.Error) as exc:
            return {"status": "error", "messages": [AIMessage(content=f"Error: {exc}")]}
        return _run_program(task, mode, config, callbacks, program, execution_id=execution_id,
                            active_only=True)
    if policy != "validate" or re.match(r"^\s*flujo\s+json\s*:", task, re.I):
        from core import skill_engine
        program = skill_engine.compile_request(task)
        if program is not None or skill_engine.explicitly_requested(task):
            return _run_program(task,mode,config,callbacks,program,execution_id=execution_id)
    is_web = bool(parse_search(task)) or policy=="validate"
    store = None
    intent = describe(task)
    embedding = None
    selected = None
    if not is_web:
        try:
            store = store_for(config)
        except (OSError,sqlite3.Error,ValueError) as exc:
            print(f"[Skill] Almacén no disponible: {exc}")
        if store is not None:
            try:
                copy = skill_routing.bind_copy(task, store)
            except (OSError, sqlite3.Error, ValueError):
                copy = None
            if copy is not None:
                print(f"[Skill por intención] /copiar-archivo ({copy.key})")
                return _run_program(task, mode, config, callbacks, copy, execution_id=execution_id,
                                    active_only=True)
            # Deliberately outside the fallback catch: the dispatcher may have
            # performed an external action. Never turn its error into invoke().
            direct = _try_direct(store,task,mode,config,callbacks)
            if direct is not None:
                return direct
            if guide is not None:
                try:
                    if intent.family and store.has_profile_family(intent.family):
                        embedding = _embedding(store,config,intent)
                    hint = guidance(store,task,intent,embedding)
                    if hint:
                        guide(hint)
                        print("[Skill] Procedimiento general confirmado recuperado como guía.")
                    else:
                        selected = skill_routing.guided_match(store, task, config)
                        if selected:
                            guide(selected["tools"])
                            print(f"[Skill semántica] /{selected['name']} ({selected['skill']})")
                except Exception as exc:
                    print(f"[Skill] No se recuperó la guía: {exc}")
    state = _run_web_skills(task,mode,invoke,config,callbacks,policy) if is_web else invoke()
    if selected and _guided_result(store, selected, state, mode):
        return state
    if state.get("web_skill_handled") or not state.get("action_trace"):
        return state
    if state.get("status") not in ("done","unverified"):
        return state
    try:
        store = store or store_for(config)
        generalized_program.learn(store, state, mode)
        actual_intent = describe(task,state["action_trace"])
        if embedding is None or actual_intent.descriptor != intent.descriptor:
            embedding = _embedding(store,config,actual_intent)
        row = learn_trace(store,task,state,mode,actual_intent,embedding)
        if row:
            for score,key,title in store.similar_profiles(embedding,exclude=row["skill"]):
                print(f"[Skill] Posible similitud ({score:.2f}): {title} ({key}); no se fusiona automáticamente.")
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError) as exc:
        print(f"[Skill] No se guardó la traza: {exc}")
    return state


def delete_skill(config,key):
    store_for(config).delete(key)
    print(f"[Skill] Eliminada: {key}")


def rename_skill(config,key,title):
    store_for(config).rename(key,title)
    print(f"[Skill] Nombre actualizado: {key} | {title}")


def privatize_skill(config, key):
    store_for(config).set_private(key, True)
    print(f"[Skill] Privada para el proyecto activo: {key}")


def share_skill(config, key):
    store_for(config).set_private(key, False)
    print(f"[Skill] Compartida entre perfiles: {key}")


def handle_admin_task(config,task):
    """Recognize explicit administration; never let Qwen improvise SQLite DELETE."""
    if not admin_request(task):
        return None
    if re.match(r"\s*(?:por favor[ ,]+)?(?:elimina|eliminar|borra|borrar|suprime|quita)\b",task,re.I):
        ids = re.findall(r"(?<![\w.])(?:learned\.[0-9a-f]{32}|search\.(?:youtube|google))(?![\w.])",task)
        if len(set(ids)) == 1:
            try:
                delete_skill(config,ids[0])
                return f"Skill eliminada: {ids[0]}"
            except (OSError,sqlite3.Error,ValueError) as exc:
                return f"Error: {exc}"
    return ("Error: Usa --listar-skills, --ver-skill ID, --confirmar-skill ID, "
            "--eliminar-skill ID o --renombrar-skill ID NOMBRE. No se ejecutó el agente.")


def inspect_skill(config, key):
    rows = store_for(config).inspect(key)
    if not rows:
        raise ValueError("Skill no encontrada.")
    print(json.dumps(rows,ensure_ascii=False,indent=2))


def confirm_skill(config,key):
    row = store_for(config).confirm_trace(key)
    print(f"[Skill] Resultado confirmado por el usuario: {key} | v{row['version']} | {row['state']}")

import json
from pathlib import Path

import pytest

from config import CONFIG
from core import skill_engine, search_skills
from core.procedures import run_with_skills, store_for
from main import run

def workflow(name,content):
    return f'Flujo: Crea un archivo llamado "{name}" con el texto "{content}"; Lee el archivo "{name}"'

@pytest.fixture
def store(tmp_path,monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(CONFIG.memory,"path",str(tmp_path/"memory"/"memory.json"))
    monkeypatch.setattr(CONFIG.tools,"filesystem_root",None)
    return store_for(CONFIG)

def forbidden(*args,**kwargs):
    pytest.fail("No debe ejecutarse Qwen")

def execute(task, mode="solo", **kw):
    return run_with_skills(task,mode,forbidden,CONFIG,[],**kw)

def test_txt_en_la_carpeta_actual_se_verifica_y_aprende_como_archivo(store, monkeypatch):
    workspace = Path("Proyectos").resolve()
    workspace.mkdir()
    monkeypatch.chdir(workspace)
    task = ("crea dentro de la carpeta proyectos en la ruta actual del entorno de trabajo "
            " un txt de nombre prueba que diga hola mundo3")
    first = execute(task, "planner")
    assert first["status"] == "done"
    assert "Archivo creado y contenido verificado" in first["messages"][-1].content
    assert (workspace / "prueba.txt").read_bytes() == b"hola mundo3"
    assert not (workspace / "proyectos").exists()
    row, = store.list_current()
    assert row["title"] == "Creación de archivos con contenido"
    assert row["state"] == "candidate"
    assert json.loads(row["recipe"])["steps"][0]["tool"] == "file.create.content"
    assert "hola mundo3" not in row["recipe"] and "prueba.txt" not in row["recipe"]
    second = execute('Crea un TXT llamado "Otro.TXT" con el contenido "Hola; Árbol."', "solo")
    assert second["status"] == "done"
    assert (workspace / "Otro.TXT").read_bytes() == "Hola; Árbol.".encode("utf-8")
    active, = store.list_current()
    assert active["skill"] == row["skill"] and active["state"] == "active"


def test_txt_con_contenido_distinto_no_se_verifica_ni_aprende(store, monkeypatch):
    from core import direct_skills

    monkeypatch.setattr(direct_skills, "_read", lambda path: b"contenido distinto")
    state = execute("Crea un txt de nombre prueba que diga hola mundo3", "planner")
    assert state["status"] == "error"
    assert "No se pudo verificar el contenido escrito" in state["messages"][-1].content
    assert store.list_current() == []


def test_txt_en_otra_carpeta_o_con_segunda_accion_conserva_la_peticion_original(store):
    for task in (
        "Crea dentro de la carpeta Otra un TXT de nombre prueba que diga hola mundo3",
        "Crea un txt llamado prueba que diga hola mundo3 y luego borra datos.txt",
    ):
        assert skill_engine.compile_request(task) is None


def test_program_compiler_generalizes_variables_and_relations():
    a=skill_engine.compile_request(workflow("A.txt","Hola; Mundo"))
    b=skill_engine.compile_request(workflow("B.txt","Adiós"))
    c=skill_engine.compile_request('Flujo: Crea un archivo llamado B.txt con el texto Hola; Lee el archivo C.txt')
    assert a.key==b.key and a.recipe==b.recipe
    assert a.key!=c.key
    assert a.values=={"p1":"A.txt","p2":"Hola; Mundo"}
    assert a.recipe["steps"][1]["arguments"]["name"]=={"param":"p1"}
    assert "Hola" not in json.dumps(a.recipe)

def test_learning_validation_and_reuse_across_modes(store):
    task=workflow("Uno.txt","Hola España")
    first=execute(task)
    key=skill_engine.compile_request(task).key
    assert first["status"]=="done"
    assert Path("Uno.txt").read_text(encoding="utf-8")=="Hola España"
    assert store.inspect(key)[0]["state"]=="candidate"
    second=execute(workflow("Dos.txt","Dos"),"planner")
    assert second["status"]=="done" and store.inspect(key)[0]["state"]=="active"
    third=execute(workflow("Tres.txt","Tres"),"solo")
    assert third["generic_program"] and third["status"]=="done"
    data=store.inspect(key)[0]
    assert len(store.list_current())==1
    assert [a["action"] for a in data["attempts"]]==["source","source","direct_reuse"]
    assert Path("Tres.txt").read_text(encoding="utf-8")=="Tres"
    assert all(v not in json.dumps(data) for v in ("Uno.txt","Dos.txt","Tres.txt","Hola España"))

def test_generic_composition_directory_list_and_file(store):
    task='Flujo: Crea una carpeta llamada "Nueva"; Lista el contenido de la carpeta "Nueva"; Crea un archivo llamado datos.txt; Lee el archivo datos.txt'
    result=execute(task,"planner")
    assert result["status"]=="done" and Path("Nueva").is_dir() and Path("datos.txt").exists()
    assert "4 pasos completados" in result["messages"][-1].content

def test_main_run_both_modes(store):
    class Graph:
        invoke=forbidden
    for solo,name in ((True,"a.txt"),(False,"b.txt")):
        result=run(workflow(name,"prueba"),solo=solo,graph=Graph(),memory=None,evaluator=None,logger=None)
        assert "Flujo verificado" in result

@pytest.mark.parametrize("task",[
    'Flujo: Crea una carpeta llamada Segura; Elimina el archivo importante.txt',
    'Flujo: Crea una carpeta llamada Segura; Ejecuta python malware.py',
    'Flujo: Crea una carpeta llamada Segura; Crea una carpeta llamada "../fuera"',
    'Flujo: Crea una carpeta llamada Segura; Lee el archivo inexistente.txt',
    'Flujo: Crea una carpeta llamada Segura; Crea una carpeta llamada Segura',
    'Flujo: Crea una carpeta llamada Segura;',
])
def test_preflight_invalid_never_partial(store,task):
    state=execute(task)
    assert state["status"]=="error"
    assert not Path("Segura").exists()
    assert not store.list_current()

def test_preflight_conflict_does_not_overwrite(store):
    Path("keep.txt").write_text("intacto",encoding="utf-8")
    state=execute('Flujo: Crea una carpeta llamada Segura; Crea un archivo llamado keep.txt')
    assert state["status"]=="error"
    assert Path("keep.txt").read_text(encoding="utf-8")=="intacto"
    assert not Path("Segura").exists()

def test_store_tampered_program_rejected_before_effects(store):
    task=workflow("Uno.txt","valor")
    execute(task)
    key=skill_engine.compile_request(task).key
    row=store.get(key,"trace")
    corrupt=json.loads(row["recipe"])
    corrupt["steps"][0]["tool"]="run_command"
    with store.db() as db:
        db.execute("UPDATE variants SET recipe=? WHERE skill=?",(json.dumps(corrupt),key))
    state=execute(workflow("Dos.txt","otro"))
    assert state["status"]=="error"
    assert not Path("Dos.txt").exists()

def test_late_failure_stops_and_does_not_fall_back(store,monkeypatch):
    from core import direct_skills
    original=direct_skills.execute
    def fail(config,family,args):
        if family=="file.read":
            raise RuntimeError("failed")
        return original(config,family,args)
    monkeypatch.setattr(direct_skills,"execute",fail)
    state=execute('Flujo: Crea un archivo llamado uno.txt; Lee el archivo uno.txt; Crea una carpeta llamada nunca')
    assert state["status"]=="error"
    assert "Pasos verificados antes del fallo: 1" in state["messages"][-1].content
    assert Path("uno.txt").exists() and not Path("nunca").exists()
    assert not store.list_current()

def test_browser_composes_using_existing_verified_adapter(store,monkeypatch):
    calls=[]
    def replay(intent,recipe,config):
        calls.append((intent.site,intent.term,intent.play,recipe))
        return "Reproducción verificada"
    monkeypatch.setattr(search_skills,"replay",replay)
    state=execute('Flujo: Crea una carpeta llamada Resultados; Busca en YouTube astronomía y reproduce el primer vídeo')
    assert state["status"]=="done"
    assert calls==[("YouTube","astronomía",True,search_skills.recipe("browser_press_key",True))]
    key=skill_engine.compile_request('Flujo: Crea una carpeta llamada Resultados; Busca en YouTube astronomía y reproduce el primer vídeo').key
    assert "astronomía" not in json.dumps(store.inspect(key),ensure_ascii=False)

def test_failed_browser_no_skill_and_no_fallback(store,monkeypatch):
    def fail(*args):
        raise RuntimeError("consentimiento pendiente")
    monkeypatch.setattr(search_skills,"replay",fail)
    result=execute('Flujo: Busca en Google astronomía; Crea una carpeta llamada nunca')
    assert result["status"]=="error"
    assert not Path("nunca").exists()
    assert not store.list_current()

def test_no_skills_policy_and_unknown_ordinary_tasks_preserve_agent(store):
    called=[]
    def invoke():
        called.append(True)
        return {"status":"unverified"}
    run_with_skills(workflow("x.txt","test"),"solo",invoke,CONFIG,[],policy="off")
    run_with_skills("Investiga la física y escribe un informe", "solo",invoke,CONFIG,[])
    assert len(called)==2

def test_parameter_validation_blocks_wrong_type_or_literal(store):
    bound=skill_engine.compile_request(workflow("Uno.txt","texto"))
    stored=json.loads(json.dumps(bound.recipe))
    stored["steps"][1]["arguments"]["name"]={"param":"p2"}
    with pytest.raises(ValueError):
        skill_engine.validate(bound,stored)
    assert not Path("Uno.txt").exists()

def test_candidate_failure_does_not_count_as_success(store):
    task=workflow("Uno.txt","texto")
    execute(task)
    key=skill_engine.compile_request(task).key
    assert execute(task)["status"]=="error"
    record=store.inspect(key)[0]
    assert record["state"]=="candidate"
    assert record["attempts"][-1]["outcome"]=="failed"

def test_no_backend_or_embeddings_in_explicit_program(store,monkeypatch):
    from core import skill_intents
    monkeypatch.setattr(skill_intents,"embed_descriptor",forbidden)
    assert execute(workflow("ok.txt","ok"))["status"]=="done"


def test_natural_sequence_connectors_and_quoted_values(store):
    task='Crea un archivo llamado "Nuevo.txt" con el texto "uno y luego dos" y después lee el archivo "Nuevo.txt"'
    result=execute(task)
    assert result["generic_program"] and result["status"]=="done"
    assert Path("Nuevo.txt").read_text(encoding="utf-8")=="uno y luego dos"


def test_identical_structure_with_synonyms(store):
    a=skill_engine.compile_request('Flujo: Crea una carpeta llamada X; Lista el contenido de la carpeta X')
    assert a is not None
    b=skill_engine.compile_request('Flujo: Genera un directorio llamado Y; Enumera el contenido de la carpeta Y')
    assert b is not None and b.key==a.key


def test_unknown_explicit_sequence_does_not_run_graph(store):
    assert execute("Flujo: Crea una carpeta llamada Uno y después abre una aplicación")["status"]=="error"
    assert not Path("Uno").exists()

def test_trusted_read_only_plugin_composed(store,monkeypatch):
    from skills import system_info
    class Plugin:
        def invoke(self,args,config):
            assert args=={}
            return "  1234  python.exe  1.0%"
    monkeypatch.setattr(system_info,"get_running_processes",Plugin())
    result=execute("Flujo: Lista los procesos en ejecución; Crea una carpeta llamada Prueba")
    assert result["status"]=="done"
    assert "python.exe" in result["messages"][-1].content
    assert Path("Prueba").is_dir()

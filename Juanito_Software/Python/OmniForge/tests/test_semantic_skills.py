import json
import sqlite3

import pytest
from langchain_core.messages import AIMessage

from config import CONFIG
from core import skill_intents
from core.learned_trace import capture_step, task_key, guidance
from core.procedures import run_with_skills, store_for, handle_admin_task, rename_skill
from core.skill_store import SkillStore
from main import run

TASKS = ["Crea una carpeta llamada Documentos.",
         "Crea un directorio llamado Proyectos.",
         "Crea una carpeta llamada Fotografías."]


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(CONFIG.memory, "path", str(tmp_path / "memory.json"))
    monkeypatch.setattr(skill_intents, "embed_descriptor",
                        lambda config, descriptor: ("nomic-embed-text:latest", [1., .01]))
    return store_for(CONFIG)


def execute(task, mode="solo", status="unverified"):
    return run_with_skills(task, mode,
        lambda: {"status":status,"messages":[AIMessage(content="Terminado")],
                 "action_trace":[capture_step("run_command",{"command":"mkdir PRIVATE"}, "OK")]},
        CONFIG, [], guide=lambda steps: None)


def test_same_contract_three_names_one_skill(store):
    execute(TASKS[0])
    key = task_key(TASKS[0])
    store.confirm_trace(key)
    execute(TASKS[1], "planner")
    store.confirm_trace(key)
    execute(TASKS[2])
    rows = store.list_current()
    assert len(rows)==1 and rows[0]["attempts"]==3
    assert rows[0]["state"]=="active"
    data = store.inspect(key)[0]
    assert data["title"]=="Creación de directorios"
    assert data["semantic"]["parameters"]==["nombre"]
    assert guidance(store,TASKS[2])==["run_command"]
    text = json.dumps(data,ensure_ascii=False)
    assert all(n not in text for n in ("Documentos","Proyectos","Fotografías","PRIVATE"))


def test_opposite_and_more_complex_tasks_not_merged_even_identical_embeddings(store):
    execute(TASKS[0])
    other = ["Elimina el archivo Documentos", "Crea un archivo llamado Documentos.",
             "Crea una carpeta llamada Documentos en el escritorio",
             "Crea una carpeta llamada Documentos y elimina Proyectos",
             "No crees una carpeta llamada Documentos"]
    for task in other:
        execute(task)
    assert len(store.list_current())==1+len(other)
    assert all(store.resolve_trace(task_key(t),skill_intents.describe(t).family)==task_key(t)
               for t in other)


def test_offline_definitive_contracts_still_group(store,monkeypatch):
    def offline(*args):
        raise ConnectionError("offline")
    monkeypatch.setattr(skill_intents,"embed_descriptor",offline)
    for task in TASKS:
        execute(task)
    assert len(store.list_current())==1
    assert store.list_current()[0]["attempts"]==3


def test_embedding_actual_adapter_model_config_and_privacy(monkeypatch):
    import langchain_ollama
    captured = {}
    class Fake:
        def __init__(self,**kw):
            captured.update(kw)
        def embed_query(self,text):
            captured["text"] = text
            return [1.,2.]
    monkeypatch.setattr(langchain_ollama,"OllamaEmbeddings",Fake)
    intent = skill_intents.describe(TASKS[0])
    model, vec = skill_intents.embed_descriptor(CONFIG,intent.descriptor)
    assert model=="nomic-embed-text:latest"
    assert vec==[1.,2.]
    assert captured["client_kwargs"]["timeout"]==5
    assert "Documentos" not in captured["text"]
    assert captured["base_url"]==CONFIG.memory.embedding_base_url


def test_cosine_rejects_bad_vectors():
    assert skill_intents.cosine([1.,0.],[1.,0.])==1
    assert skill_intents.cosine([1.],[1.,2.]) is None
    assert skill_intents.cosine([float("nan")],[1.]) is None
    assert skill_intents.cosine([0.],[1.]) is None


def test_admin_delete_exact_and_no_learning(store):
    execute(TASKS[0])
    execute(TASKS[1])
    other = "Crea un archivo llamado prueba.txt"
    execute(other)
    key = task_key(TASKS[0])
    task = f"elimina esta skill:Procedimiento: mkdir ({key})\n  trace | v1 | candidate"
    def forbidden(*args, **kwargs):
        pytest.fail("No debe ejecutar el grafo")
    state = run_with_skills(task,"solo",forbidden,CONFIG,[])
    assert state["status"]=="done"
    assert not store.inspect(key)
    assert len(store.list_current())==1
    assert store.inspect(task_key(other))
    with store.db() as db:
        for table in ("attempts","variants","skill_aliases","skill_profiles"):
            assert db.execute(f"SELECT count(*) FROM {table} WHERE skill=?",(key,)).fetchone()[0]==0
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
    assert run(task,solo=False,graph=None,memory=None,evaluator=None,logger=None).startswith("Error:")
    assert len(store.list_current())==1


def test_admin_ambiguous_never_runs_model(store):
    execute(TASKS[0])
    execute("Crea un archivo llamado prueba.txt")
    keys = [r["skill"] for r in store.list_current()]
    result = handle_admin_task(CONFIG,"elimina las skills " + " ".join(keys))
    assert result.startswith("Error:")
    assert len(store.list_current())==2


def test_legacy_record_survives_upgrade_and_can_be_named(store):
    key = task_key(TASKS[0])
    recipe={"kind":"observed_trace","schema":2,"steps":[]}
    store.observe_trace(key,"Procedimiento: run_command",recipe,"solo","unverified")
    rename_skill(CONFIG,key,"Mi nombre elegido")
    execute(TASKS[0])
    assert store.title(key)=="Mi nombre elegido"
    execute(TASKS[1])
    assert len(store.list_current())==1
    assert store.inspect(key)[0]["semantic"]["family"]=="directory.create"


def test_profile_upgrade_preserves_prior_values(store):
    key = task_key(TASKS[0])
    store.observe_trace(key,"Procedimiento: run_command",{},"solo","unverified")
    execute(TASKS[0])
    assert store.title(key)=="Creación de directorios"
    assert len(store.inspect(key))==2


def test_nomic_ranks_legacy_compatible_profiles(store):
    # Two pre-existing exact skills are preserved; only compatible profiles
    # are eligible for ranking a new task. Embedding cannot select the opposite operation.
    from core.skill_intents import describe
    recipe={"kind":"observed_trace","schema":2,"steps":[]}
    key1,key2=(task_key(t) for t in TASKS[:2])
    for key in (key1,key2):
        store.observe_trace(key,"Procedimiento: antiguo",recipe,"solo","verified")
    store.observe_trace(key1,"Creación de directorios",recipe,"solo","verified",
                        describe(TASKS[0]),("nomic-embed-text:latest",[1.,0.]))
    store.observe_trace(key2,"Creación de directorios",recipe,"solo","verified",
                        describe(TASKS[1]),("nomic-embed-text:latest",[0.,1.]))
    other="Elimina el archivo ejemplo.txt"
    store.observe_trace(task_key(other),"Eliminación",recipe,"solo","verified",
                        describe(other),("nomic-embed-text:latest",[0.,1.]))
    assert store.resolve_trace(task_key(TASKS[2]),"directory.create",
                               ("nomic-embed-text:latest",[0.,1.]))==key2


def test_free_form_semantic_suggestions_do_not_merge(store,capsys):
    execute("Investiga la historia de Cantabria y crea un informe")
    execute("Investiga la astronomía y crea un informe")
    assert len(store.list_current())==2
    assert "Posible similitud" in capsys.readouterr().out
    for row in store.list_current():
        profile=store.inspect(row["skill"])[0]["semantic"]
        assert profile["family"] is None
        assert "Cantabria" not in profile["descriptor"]
        assert "astronomía" not in profile["descriptor"]


def test_cleanup_legacy_orphan_for_exact_id_only(store):
    execute(TASKS[0])
    key = task_key(TASKS[0])
    with sqlite3.connect(store.path) as db:
        db.execute("PRAGMA foreign_keys=OFF")
        db.execute("DELETE FROM skills WHERE id=?",(key,))
    store.delete(key)
    with store.db() as db:
        assert not db.execute("PRAGMA foreign_key_check").fetchall()

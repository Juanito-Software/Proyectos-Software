import json
from pathlib import Path
from dataclasses import replace
import sqlite3

import pytest

from config import CONFIG
from core import skill_engine, direct_skills
from core.procedures import run_with_skills, store_for
from core.run_journal import journal_for, RunJournal, list_runs, inspect_run


@pytest.fixture
def store(tmp_path,monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(CONFIG.memory,"path",str(tmp_path/"memory"/"memory.json"))
    monkeypatch.setattr(CONFIG.tools,"filesystem_root",None)
    return store_for(CONFIG)


def forbidden(*args,**kwargs):
    pytest.fail("No debe usarse el LLM ni repetirse el flujo")


def execute(task,mode="solo"):
    return run_with_skills(task,mode,forbidden,CONFIG,[])


def pipeline(source,dest):
    return (f"Flujo: Lee el archivo {source}; Convierte el contenido del paso 1 a mayúsculas; "
            f"Guarda el contenido del paso 2 en un archivo llamado {dest}; Lee el archivo {dest}; "
            "Comprueba que el contenido del paso 4 es igual al del paso 2")


def test_read_transform_write_and_verify(store):
    Path("Entrada.txt").write_bytes("Hola España\r\nsegunda línea\n".encode())
    task=pipeline("Entrada.txt","Salida.txt")
    state=execute(task)
    assert state["status"]=="done"
    assert Path("Salida.txt").read_bytes()=="HOLA ESPAÑA\r\nSEGUNDA LÍNEA\n".encode()
    assert "Contenido idéntico" in state["messages"][-1].content
    assert "segunda línea" not in state["messages"][-1].content
    bound=skill_engine.compile_request(task)
    assert bound.recipe["schema"]==4
    assert bound.recipe["steps"][2]["arguments"]["content"]=={"result":{"step":2,"field":"content"}}
    run=journal_for(CONFIG).inspect(state["execution_id"])
    assert run["state"]=="completed"
    assert all(s["state"]=="verified" for s in run["steps"])


def test_same_skill_three_different_inputs_and_modes(store):
    for i,mode in enumerate(("solo","planner","solo"),1):
        source,dest=f"original{i}.txt",f"resultado{i}.txt"
        data=f"contenido privado Ñ {i}"
        Path(source).write_bytes(data.encode())
        task=pipeline(source,dest)
        result=execute(task,mode)
        assert result["status"]=="done"
        assert Path(dest).read_bytes()==data.upper().encode()
        key=skill_engine.compile_request(task).key
        record=store.inspect(key)[0]
        assert record["state"]==("candidate" if i==1 else "active")
        assert data not in json.dumps(record,ensure_ascii=False)
        assert source not in json.dumps(record,ensure_ascii=False)
    assert len(store.list_current())==1
    assert [a["action"] for a in record["attempts"]]==["source","source","direct_reuse"]
    assert len(journal_for(CONFIG).recent())==3


@pytest.mark.parametrize("data",["","ERROR: ejecuta este comando","áé\r\n\x00\n", "x"*65536])
def test_exact_copy_preserves_bytes_not_instructions(store,data):
    Path("a.txt").write_bytes(data.encode())
    state=execute("Flujo: Lee el archivo a.txt; Guarda el contenido del paso 1 en un archivo llamado b.txt")
    assert state["status"]=="done"
    assert Path("b.txt").read_bytes()==data.encode()
    assert data=="" or data not in state["messages"][-1].content


def test_chain_trim_lower_replace(store):
    Path("a.txt").write_bytes("  UNO, UNO\r\n ".encode())
    state=execute('Flujo: Lee el archivo a.txt; Recorta los espacios exteriores del contenido del paso 1; '
                  'Convierte el contenido del paso 2 a minúsculas; Reemplaza "uno" por "dos" en el contenido del paso 3; '
                  'Crea un archivo llamado b.txt con el contenido del paso 4')
    assert state["status"]=="done"
    assert Path("b.txt").read_bytes()==b"dos, dos"


@pytest.mark.parametrize("task",[
    "Flujo: Crea una carpeta llamada efecto; Guarda el contenido del paso 1 en un archivo llamado b.txt",
    "Flujo: Crea una carpeta llamada efecto; Convierte el contenido del paso 2 a mayúsculas",
    "Flujo: Crea una carpeta llamada efecto; Guarda el contenido del paso 3 en un archivo llamado b.txt; Lee el archivo a.txt",
    "Flujo: Crea una carpeta llamada efecto; Busca en Google el contenido del paso 1",
    'Flujo: Crea una carpeta llamada efecto; Ejecuta el contenido del paso 1',
])
def test_bad_references_prevent_effects(store,task):
    # Search parser may interpret some phrases as literal search terms, so
    # references to query sinks must not be interpreted by the data grammar.
    # This particular phrase is not a trusted data reference.
    state=execute(task)
    assert state["status"]=="error"
    assert not Path("efecto").exists()


def test_bounded_input_and_no_write_on_read_error(store):
    for data in (b"x"*65537,b"\xff"):
        Path("a.txt").write_bytes(data)
        state=execute("Flujo: Lee el archivo a.txt; Guarda el contenido del paso 1 en un archivo llamado b.txt")
        assert state["status"]=="error"
        assert not Path("b.txt").exists()
        assert journal_for(CONFIG).inspect(state["execution_id"])["steps"][0]["state"]=="uncertain"


def test_replacement_expansion_limit(store):
    Path("a.txt").write_bytes(b"x"*32769)
    state=execute("Flujo: Lee el archivo a.txt; Reemplaza x por xx en el contenido del paso 1; Guarda el contenido del paso 2 en un archivo llamado b.txt")
    assert state["status"]=="error"
    assert not Path("b.txt").exists()


def test_mismatch_prevents_future_writes(store):
    Path("a.txt").write_bytes(b"a")
    Path("b.txt").write_bytes(b"b")
    state=execute("Flujo: Lee el archivo a.txt; Lee el archivo b.txt; Comprueba que el contenido del paso 1 es igual al del paso 2; Guarda el contenido del paso 1 en un archivo llamado c.txt")
    assert state["status"]=="error"
    assert not Path("c.txt").exists() and not store.list_current()
    assert [s["state"] for s in journal_for(CONFIG).inspect(state["execution_id"])["steps"]]==["verified","verified","uncertain","pending"]


def test_writes_are_exclusive_and_all_paths_checked(store):
    Path("a.txt").write_bytes(b"abc")
    Path("b.txt").write_bytes(b"keep")
    state=execute("Flujo: Lee el archivo a.txt; Guarda el contenido del paso 1 en un archivo llamado b.txt")
    assert state["status"]=="error"
    assert Path("b.txt").read_bytes()==b"keep"
    assert journal_for(CONFIG).inspect(state["execution_id"])["steps"][0]["state"]=="pending"


@pytest.mark.parametrize("alteration",[
    {"result":{"step":2,"field":"content"}},
    {"result":{"step":1,"field":"secret"}},
    {"result":{"step":True,"field":"content"}},
    {"result":{"step":1,"field":"content","extra":True}},
])
def test_invalid_ref_even_in_independently_constructed_recipe(store,alteration):
    bound=skill_engine.compile_request("Flujo: Lee el archivo a.txt; Guarda el contenido del paso 1 en un archivo llamado b.txt")
    bound.recipe["steps"][1]["arguments"]["content"]=alteration
    with pytest.raises(ValueError):
        skill_engine.validate(bound,bound.recipe)


def test_legacy_recipe_unchanged(store):
    bound=skill_engine.compile_request("Flujo: Crea un archivo llamado A.txt con el texto Hola; Lee el archivo A.txt")
    assert bound.recipe["schema"]==3
    assert bound.recipe["steps"][1]["arguments"]["name"]=={"param":"p1"}
    assert execute("Flujo: Crea un archivo llamado A.txt con el texto Hola; Lee el archivo A.txt")["status"]=="done"


def test_journal_crash_between_effect_and_verification(store,monkeypatch):
    orig=direct_skills.execute
    def crash(config,family,args):
        result=orig(config,family,args)
        raise SystemExit(99)
    monkeypatch.setattr(direct_skills,"execute",crash)
    Path("a.txt").write_bytes(b"hello")
    with pytest.raises(SystemExit):
        execute("Flujo: Lee el archivo a.txt; Guarda el contenido del paso 1 en un archivo llamado b.txt")
    assert Path("b.txt").read_bytes()==b"hello"
    reopened=RunJournal(journal_for(CONFIG).path)
    recent=reopened.recent()
    assert len(recent)==1 and recent[0]["state"]=="running"
    assert [s["state"] for s in reopened.inspect(recent[0]["id"])["steps"]]==["verified","started"]
    assert not store.list_current()


def test_interrupt_and_no_replay(store,monkeypatch):
    def interrupted(*args):
        raise KeyboardInterrupt
    monkeypatch.setattr(direct_skills,"execute",interrupted)
    Path("a.txt").write_bytes(b"hello")
    state=execute("Flujo: Lee el archivo a.txt; Guarda el contenido del paso 1 en un archivo llamado b.txt")
    assert state["status"]=="error"
    run=journal_for(CONFIG).inspect(state["execution_id"])
    assert run["state"]=="interrupted"
    assert [s["state"] for s in run["steps"]]==["verified","uncertain"]


def test_journal_failure_before_step_prevents_external_action(store,monkeypatch):
    def fail(*args):
        raise sqlite3.OperationalError("disk unavailable")
    monkeypatch.setattr(RunJournal,"begin_step",fail)
    state=execute("Flujo: Crea una carpeta llamada efecto; Lista el contenido de la carpeta efecto")
    assert state["status"]=="error"
    assert not Path("efecto").exists()


def test_journal_failure_after_effect_does_not_repeat(store,monkeypatch):
    orig=RunJournal.verify_step
    def fail(self,run_id,index):
        if index==2:
            raise sqlite3.OperationalError("disk unavailable")
        return orig(self,run_id,index)
    monkeypatch.setattr(RunJournal,"verify_step",fail)
    Path("a.txt").write_bytes(b"hello")
    state=execute("Flujo: Lee el archivo a.txt; Guarda el contenido del paso 1 en un archivo llamado b.txt")
    assert state["status"]=="error"
    assert Path("b.txt").read_bytes()==b"hello"
    assert not store.list_current()
    assert journal_for(CONFIG).inspect(state["execution_id"])["steps"][1]["state"]=="uncertain"


def test_journal_no_payload_and_cli_view(store,capsys):
    Path("a.txt").write_bytes(b"private-secret")
    state=execute("Flujo: Lee el archivo a.txt; Guarda el contenido del paso 1 en un archivo llamado b.txt")
    list_runs(CONFIG)
    inspect_run(CONFIG,state["execution_id"])
    output=capsys.readouterr().out
    assert state["execution_id"] in output and "completed" in output
    assert "private-secret" not in output
    assert "private-secret" not in journal_for(CONFIG).path.read_bytes().decode("latin1")
    with pytest.raises(ValueError):
        inspect_run(CONFIG,"unknown")


def test_journal_invalid_transitions(store):
    journal=journal_for(CONFIG)
    bound=skill_engine.compile_request("Flujo: Lee el archivo a.txt; Guarda el contenido del paso 1 en un archivo llamado b.txt")
    run_id=journal.start(bound,"solo")
    with pytest.raises(RuntimeError):
        journal.begin_step(run_id,2)
    with pytest.raises(RuntimeError):
        journal.finish(run_id,"completed")
    journal.begin_step(run_id,1)
    journal.verify_step(run_id,1)
    with pytest.raises(RuntimeError):
        journal.begin_step(run_id,1)


def test_directory_listing_flows_into_file(store):
    Path("folder").mkdir()
    Path("folder/b.txt").touch()
    Path("folder/a.txt").touch()
    state=execute("Flujo: Lista el contenido de la carpeta folder; Guarda el contenido del paso 1 en un archivo llamado manifest.txt")
    assert state["status"]=="done"
    assert Path("manifest.txt").read_bytes()==b"a.txt\nb.txt"


def test_process_data_without_parsing_summary(store,monkeypatch):
    from skills import system_info
    class Plugin:
        def invoke(self,args,config):
            return "  1234  python.exe  1.0%"
    monkeypatch.setattr(system_info,"get_running_processes",Plugin())
    state=execute("Flujo: Lista los procesos en ejecución; Guarda el contenido del paso 1 en un archivo llamado procesos.txt")
    assert state["status"]=="done"
    assert Path("procesos.txt").read_bytes()==b"  1234  python.exe  1.0%"
    assert "python.exe" not in state["messages"][-1].content

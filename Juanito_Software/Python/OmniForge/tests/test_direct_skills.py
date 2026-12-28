import os
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage

from config import CONFIG
from core import direct_skills, skill_intents
from core.learned_trace import capture_step, learn_trace, task_key
from core.procedures import run_with_skills, store_for
from main import run

SEED = "Crea una carpeta llamada Primera."


@pytest.fixture
def store(tmp_path,monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(CONFIG.memory,"path",str(tmp_path/"memory"/"memory.json"))
    monkeypatch.setattr(CONFIG.tools,"filesystem_root",None)
    monkeypatch.setattr(skill_intents,"embed_descriptor",lambda *a:("nomic-embed-text:latest",[1.,0.]))
    return store_for(CONFIG)


def activate(store,task=SEED,tool="run_command",times=2):
    state={"status":"done","messages":[AIMessage(content="Verificado")],
           "action_trace":[capture_step(tool,{"command":"NEVER EXECUTE THIS"},"OK")]}
    for _ in range(times):
        learn_trace(store,task,state,"solo")
    return task_key(task)


def forbidden(*args,**kwargs):
    pytest.fail("No debe ejecutarse Qwen")


@pytest.mark.parametrize("solo",[True,False])
def test_direct_new_directory_both_modes(store,solo):
    key=activate(store)
    class Graph:
        invoke=forbidden
    output=run('Crea un directorio llamado "Fotografías JULIO".',solo=solo,
               graph=Graph(),memory=None,evaluator=None,logger=None)
    assert "creado y verificado" in output
    assert Path("Fotografías JULIO").is_dir()
    assert len(store.list_current())==1
    assert store.inspect(key)[0]["attempts"][-1]["action"]=="direct_reuse"


def test_direct_uses_fresh_case_sensitive_values_and_content(store):
    task='Crea un archivo llamado Seed.txt con el texto "Inicial"'
    key=activate(store,task,"write_file")
    result=run_with_skills('Crea un archivo llamado Nuevo.TXT con el texto "Hola ÁRBOL."', "solo",forbidden,CONFIG,[])
    assert result["status"]=="done"
    assert Path("Nuevo.TXT").read_bytes()=="Hola ÁRBOL.".encode()
    assert not Path("Seed.txt").exists()
    assert store.inspect(key)[0]["attempts"][-1]["outcome"]=="verified"


def test_existing_file_never_overwritten_and_no_retry(store):
    key=activate(store,"Crea un archivo llamado seed.txt","write_file")
    Path("keep.txt").write_text("intact",encoding="utf-8")
    result=run_with_skills("Crea un archivo llamado keep.txt","solo",forbidden,CONFIG,[])
    assert result["status"]=="error"
    assert Path("keep.txt").read_text()=="intact"
    assert store.inspect(key)[0]["attempts"][-1]["outcome"]=="failed"


def test_candidate_and_off_use_graph(store):
    activate(store,times=1)
    called=[]
    def invoke():
        called.append(True)
        return {"messages":[AIMessage(content="sin pasos")],"status":"unverified"}
    task="Crea una carpeta llamada Nueva"
    run_with_skills(task,"solo",invoke,CONFIG,[])
    activate(store,times=1)
    run_with_skills(task,"solo",invoke,CONFIG,[],policy="off")
    assert len(called)==2 and not Path("Nueva").exists()


@pytest.mark.parametrize("name",["../escape","a/b","NUL.txt","C:foo",".env","foo ","a\\b"])
def test_direct_rejects_unsafe_names(store,name):
    activate(store)
    result=run_with_skills(f'Crea una carpeta llamada "{name}"',"solo",forbidden,CONFIG,[])
    assert result["status"]=="error"


def test_symlink_and_root_denied(store,monkeypatch,tmp_path):
    activate(store,"Lee el archivo seed.txt","read_file")
    Path("secret.txt").write_text("secret")
    try:
        Path("alias.txt").symlink_to("secret.txt")
    except (OSError,NotImplementedError):
        pytest.skip("No se permiten symlinks en este entorno.")
    assert run_with_skills("Lee el archivo alias.txt","solo",forbidden,CONFIG,[])["status"]=="error"
    outside=tmp_path/"other"
    outside.mkdir()
    monkeypatch.setattr(CONFIG.tools,"filesystem_root",str(outside))
    assert run_with_skills("Lee el archivo secret.txt","solo",forbidden,CONFIG,[])["status"]=="error"


def test_read_and_list_real(store):
    activate(store,"Lee el archivo seed.txt","read_file")
    activate(store,"Lista el contenido de la carpeta seed","list_dir")
    Path("Folder").mkdir()
    Path("Folder/item.txt").touch()
    Path("Data.txt").write_text("Información", encoding="utf-8")
    read=run_with_skills("Lee el archivo Data.txt","solo",forbidden,CONFIG,[])
    listed=run_with_skills("Lista el contenido de la carpeta Folder","planner",forbidden,CONFIG,[])
    assert "Información" in read["messages"][-1].content
    assert "item.txt" in listed["messages"][-1].content


def test_destructive_and_compound_never_direct(store):
    activate(store,"Elimina el archivo seed.txt","run_command")
    activate(store)
    called=[]
    def invoke():
        called.append(True)
        return {"status":"unverified","messages":[AIMessage(content="No ejecutado")]}
    for task in ("Elimina el archivo important.txt","Crea una carpeta llamada Nueva y elimina Proyectos"):
        run_with_skills(task,"solo",invoke,CONFIG,[])
    assert len(called)==2


def test_persistence_failure_after_action_does_not_repeat(store,monkeypatch):
    key=activate(store)
    def fail(*args,**kwargs):
        raise OSError("storage failure")
    monkeypatch.setattr(type(store),"record_direct",fail)
    result=run_with_skills("Crea una carpeta llamada Nueva","solo",forbidden,CONFIG,[])
    assert result["status"]=="done"
    assert Path("Nueva").is_dir()


def test_no_fallback_after_partial_effect(store,monkeypatch):
    activate(store)
    def partial(*args):
        Path("Nueva").mkdir()
        raise RuntimeError("verification failed")
    monkeypatch.setattr(direct_skills,"execute",partial)
    result=run_with_skills("Crea una carpeta llamada Nueva","solo",forbidden,CONFIG,[])
    assert result["status"]=="error" and Path("Nueva").is_dir()


def test_no_model_or_embeddings_on_direct_route(store,monkeypatch):
    activate(store)
    monkeypatch.setattr(skill_intents,"embed_descriptor",forbidden)
    result=run_with_skills("Crea una carpeta llamada Nueva","planner",forbidden,CONFIG,[])
    assert result["direct_skill"]


def test_environment_overrides_are_read(tmp_path,monkeypatch):
    import subprocess,sys
    base=Path(__file__).resolve().parents[1]
    env=os.environ.copy()
    env.update(OMNIFORGE_MODEL="test-model",OMNIFORGE_NUM_CTX="4096",
               OMNIFORGE_OLLAMA_URL="http://127.0.0.1:12345",
               OMNIFORGE_EMBEDDING_MODEL="test-embed",OMNIFORGE_CHROME_PATH="custom.exe")
    p=subprocess.run([sys.executable,"-c",
        "from config import CONFIG as c; print(c.llm.model,c.llm.num_ctx,c.memory.embedding_base_url,c.vision.base_url,c.memory.embedding_model,c.tools.browser_executable_path)"],
        cwd=base,env=env,capture_output=True,text=True,check=True)
    assert p.stdout.strip()=="test-model 4096 http://127.0.0.1:12345 http://127.0.0.1:12345 test-embed custom.exe"

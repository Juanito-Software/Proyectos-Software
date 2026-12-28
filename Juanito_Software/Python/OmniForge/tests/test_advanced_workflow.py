import json

import pytest

from config import CONFIG
from core.procedures import run_with_skills
from core.run_journal import journal_for


@pytest.fixture(autouse=True)
def workspace(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(CONFIG.memory, "path", str(tmp_path / "memory" / "memory.json"))
    monkeypatch.setattr(CONFIG.tools, "filesystem_root", str(tmp_path))


def ejecutar(pasos):
    def modelo():
        pytest.fail("El flujo explícito debe usar el motor determinista.")

    return run_with_skills("flujo json: " + json.dumps({"pasos": pasos}),
                           "solo", modelo, CONFIG, [])


def test_condicion_y_coleccion_ejecutan_solo_las_ramas_validas(tmp_path):
    state = ejecutar([
        {"tool": "path.exists", "args": {"name": "a.txt"}, "guardar": "existe"},
        {"si": {"igual": [{"var": "existe"}, False]}, "entonces": [
            {"para_cada": {"en": ["a.txt", "b.txt"], "como": "nombre"}, "hacer": [
                {"tool": "file.create.content", "args": {"name": {"var": "nombre"}, "content": "dato"}},
            ]},
        ], "si_no": [{"tool": "file.create", "args": {"name": "omitido.txt"}}]},
    ])
    assert state["status"] == "done"
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "dato"
    assert (tmp_path / "b.txt").read_text(encoding="utf-8") == "dato"
    assert not (tmp_path / "omitido.txt").exists()
    steps = journal_for(CONFIG).inspect(state["execution_id"])["steps"]
    assert [step["tool"] for step in steps] == ["path.exists", "file.create.content", "file.create.content"]
    assert all(step["state"] == "verified" for step in steps)


def test_adaptadores_de_coleccion_encadenan_una_salida_verificada(tmp_path):
    (tmp_path / "carpeta").mkdir()
    (tmp_path / "carpeta" / "x.txt").touch()
    state = ejecutar([
        {"tool": "directory.entries", "args": {"name": "carpeta"}, "guardar": "entradas"},
        {"para_cada": {"en": {"var": "entradas"}, "como": "nombre"}, "hacer": [
            {"tool": "file.create", "args": {"name": {"var": "nombre"}}},
        ]},
    ])
    assert state["status"] == "done"
    assert (tmp_path / "x.txt").is_file()


@pytest.mark.parametrize("paso", [
    {"tool": "run_command", "args": {"command": "echo x"}},
    {"tool": "file.create", "args": {"name": {"var": "desconocida"}}},
    {"para_cada": {"en": [str(i) for i in range(9)], "como": "x"},
     "hacer": [{"tool": "path.exists", "args": {"name": {"var": "x"}}}]},
])
def test_flujo_invalido_se_rechaza_antes_del_primer_efecto(tmp_path, paso):
    state = ejecutar([{"tool": "file.create", "args": {"name": "primero.txt"}}, paso])
    assert state["status"] == "error"
    assert not (tmp_path / "primero.txt").exists()

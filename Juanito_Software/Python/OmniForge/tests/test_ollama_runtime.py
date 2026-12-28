import os
import subprocess
import sys
from pathlib import Path

import pytest

from config import OmniForgeConfig
from core.llm import build_llm, build_llm_list
from core import ollama_diagnostics


def test_runtime_options_and_unchanged_model_selection():
    config=OmniForgeConfig()
    config.llm.model="qwen3.5:9b"
    config.llm.fallback_providers=[{"provider":"ollama","model":"qwen2.5:7b"}]
    config.llm.keep_alive=-1
    config.llm.request_timeout=42.0
    config.llm.reasoning=True
    config.llm.max_tokens=5000
    models=build_llm_list(config)
    assert models[0].model=="qwen3.5:9b"
    assert models[0].keep_alive==-1 and models[0].num_predict==5000
    assert models[0].client_kwargs["timeout"]==42.0
    assert models[0].reasoning is True
    assert models[1].model=="qwen2.5:7b"


def test_default_reasoning_transmitted_to_actual_installed_class():
    model=build_llm(OmniForgeConfig())
    assert model.reasoning is False
    assert model.keep_alive is None


def test_unsupported_setting_not_silently_ignored(monkeypatch):
    import langchain_ollama
    class Old:
        model_fields={}
    monkeypatch.setattr(langchain_ollama,"ChatOllama",Old)
    config=OmniForgeConfig()
    config.llm.keep_alive=-1
    with pytest.raises(ValueError,match="keep_alive"):
        build_llm(config)


@pytest.mark.parametrize("env,value",[
    ("OMNIFORGE_KEEP_ALIVE","nonsense"),
    ("OMNIFORGE_OLLAMA_TIMEOUT_SECONDS","nan"),
    ("OMNIFORGE_MAX_TOKENS","0"),
    ("OMNIFORGE_THINK","maybe"),
])
def test_environment_rejects_bad_values(env,value,tmp_path):
    root=Path(__file__).resolve().parents[1]
    result=subprocess.run([sys.executable,"-c","import config"],cwd=tmp_path,
                          env={**os.environ,"PYTHONPATH":str(root)+os.pathsep+os.environ.get("PYTHONPATH",""),env:value},
                          capture_output=True,text=True,encoding="utf-8")
    assert result.returncode!=0 and env in result.stderr


def test_environment_accepts_options(tmp_path):
    root=Path(__file__).resolve().parents[1]
    result=subprocess.run([sys.executable,"-c","from config import CONFIG; print(CONFIG.llm.keep_alive, CONFIG.llm.max_tokens, CONFIG.llm.request_timeout, CONFIG.llm.reasoning)"],
                         cwd=tmp_path,env={**os.environ,"PYTHONPATH":str(root)+os.pathsep+os.environ.get("PYTHONPATH",""),
                         "OMNIFORGE_KEEP_ALIVE":"10m","OMNIFORGE_MAX_TOKENS":"5000","OMNIFORGE_OLLAMA_TIMEOUT_SECONDS":"120","OMNIFORGE_THINK":"true"},
                         capture_output=True,text=True,encoding="utf-8")
    assert result.returncode==0 and "10m 5000 120.0 True" in result.stdout


def test_diagnostic_reports_presence_without_loading_models(monkeypatch,capsys):
    config=OmniForgeConfig()
    config.llm.provider="ollama"
    config.llm.model="qwen3:8b"
    config.llm.fallback_providers=[{"provider":"ollama","model":"qwen2.5:7b"}]
    config.memory.embedding_model="nomic-embed-text"
    config.memory.embedding_base_url=config.llm.base_url
    config.vision.engine="ollama"
    config.vision.model="llava:7b"
    config.vision.base_url=config.llm.base_url
    monkeypatch.setattr(ollama_diagnostics,"installed_models",
                        lambda cfg:["qwen3:8b","qwen2.5:7b","nomic-embed-text:latest","llava:7b"])
    assert ollama_diagnostics.report(config)==0
    assert "Embeddings: nomic-embed-text | instalado" in capsys.readouterr().out


def test_diagnostic_missing_models(monkeypatch,capsys):
    monkeypatch.setattr(ollama_diagnostics,"installed_models",lambda cfg:[])
    config=OmniForgeConfig()
    config.llm.provider="ollama"
    assert ollama_diagnostics.report(config)==2
    assert "NO instalado" in capsys.readouterr().out


def test_diagnostic_server_unavailable(monkeypatch,capsys):
    def fail(cfg):
        raise ConnectionError("secret")
    monkeypatch.setattr(ollama_diagnostics,"installed_models",fail)
    assert ollama_diagnostics.report(OmniForgeConfig())==1
    output=capsys.readouterr().out
    assert "ConnectionError" in output and "secret" not in output


def test_diagnostic_client_list_only(monkeypatch):
    import ollama
    class Fake:
        def __init__(self,host,timeout):
            assert host=="http://localhost:11434" and timeout==10
        def list(self):
            return {"models":[{"model":"qwen3:8b"},{"name":"nomic-embed-text:latest"}]}
    monkeypatch.setattr(ollama,"Client",Fake)
    config=OmniForgeConfig()
    config.llm.base_url="http://localhost:11434"
    assert ollama_diagnostics.installed_models(config)==["nomic-embed-text:latest","qwen3:8b"]

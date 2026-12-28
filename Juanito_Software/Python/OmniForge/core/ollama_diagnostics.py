"""Read-only local service and installed-model diagnostics; no generation."""
from importlib.metadata import version, PackageNotFoundError


def _tag(name):
    # Ollama defaults untagged names to latest. Registry ports are not tags.
    return name if ":" in name.rsplit("/",1)[-1] else name+":latest"


def installed_models(config):
    from ollama import Client
    client=Client(host=config.llm.base_url,timeout=10)
    response=client.list()
    # Accommodate dict-based clients as well as typed ListResponse.
    models=response.get("models",[]) if isinstance(response,dict) else response.models
    result=[]
    for item in models:
        if isinstance(item,dict):
            name=item.get("model") or item.get("name")
        else:
            name=getattr(item,"model",None) or getattr(item,"name",None)
        if isinstance(name,str) and name:
            result.append(name)
    return sorted(set(result))


def report(config):
    print("Diagnóstico de Ollama (solo consulta; no carga ni descarga modelos).")
    for package in ("langchain-ollama","ollama"):
        try:
            print(f"{package}: {version(package)}")
        except PackageNotFoundError:
            print(f"{package}: no instalado")
    print(f"Contexto: {config.llm.num_ctx}; salida máxima: {config.llm.max_tokens}")
    print(f"keep_alive: {config.llm.keep_alive}; timeout: {config.llm.request_timeout}; thinking: {config.llm.reasoning}")
    try:
        models=installed_models(config)
    except Exception as exc:
        # Keep endpoint credentials and raw HTTP bodies out of the report.
        print(f"No se pudo consultar Ollama ({type(exc).__name__}). Comprueba el servicio y su dirección.")
        return 1
    print("Modelos instalados: "+(", ".join(models) if models else "(ninguno)"))
    installed={_tag(name) for name in models}
    expected=[]
    if config.llm.provider=="ollama":
        expected.append(("Principal",config.llm.model))
    for fb in config.llm.fallback_providers:
        if fb.get("provider",config.llm.provider)=="ollama":
            expected.append(("Fallback",fb.get("model",config.llm.model)))
    # Memory and vision can be configured against a distinct URL: don't
    # incorrectly report them absent from another server.
    if config.memory.embedding_base_url==config.llm.base_url:
        expected.append(("Embeddings",config.memory.embedding_model))
    if config.vision.engine=="ollama" and config.vision.base_url==config.llm.base_url:
        expected.append(("Visión",config.vision.model))
    missing=False
    for role,model in expected:
        present=_tag(model) in installed
        print(f"{role}: {model} | {'instalado' if present else 'NO instalado'}")
        missing |= not present
    return 2 if missing else 0

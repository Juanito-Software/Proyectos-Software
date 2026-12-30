"""
OmniForge — configuración central.
Cambiar modelo, timeouts o rutas aquí sin tocar lógica del agente.
"""
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional
from dotenv import load_dotenv
import os

load_dotenv()   # carga .env si existe — las vars de entorno tienen prioridad


@dataclass
class LLMConfig:
    keep_alive: int | str | None = field(default=None, kw_only=True)  # None: valor por defecto de Ollama
    request_timeout: float | None = field(default=None, kw_only=True)  # segundos por operación de red; no plazo total
    reasoning: bool = field(default=False, kw_only=True)

    provider: str = "ollama"          # ollama | anthropic | openai | google
    model: str = "qwen3.5:9b"
    base_url: Optional[str] = "http://localhost:11434"
    temperature: float = 0.0
    max_tokens: int = 4096
    num_ctx: int = 8192  # ventana de contexto de Ollama, ajustable según RAM/VRAM
    api_key: Optional[str] = field(default_factory=lambda: os.getenv("ANTHROPIC_API_KEY")
                                                          or os.getenv("OPENAI_API_KEY")
                                                          or os.getenv("GOOGLE_API_KEY"))
    # Cadena de fallback si el provider primario falla (timeout, sobrecarga, error).
    fallback_providers: list = field(default_factory=list)


@dataclass
class ToolConfig:
    terminal_timeout: int = 60        # segundos máx por comando
    browser_headless: bool = False   # visible dedicated browser
    browser_channel: str = "chrome"
    browser_executable_path: Optional[str] = None
    browser_timeout_ms: int = 15000
    filesystem_root: Optional[str] = None   # None = sin restricción
    policy_path: Optional[str] = field(default_factory=lambda: os.getenv("OMNIFORGE_TOOL_POLICY"))
    restrict_outside_installation: bool = False


@dataclass
class ScreenConfig:
    screenshot_dir: str = "screenshots"     # carpeta donde se guardan capturas
    failsafe: bool = True                   # mover ratón a esquina top-left = parada de emergencia
    action_pause: float = 0.1              # pausa entre acciones de pyautogui (segundos)
    max_screenshots: int = 50              # rotar capturas antiguas al superar este límite (0 = sin límite)


@dataclass
class AgentConfig:
    max_iterations: int = 20
    max_retries: int = 3
    verbose: bool = True


@dataclass
class VisionConfig:
    engine: str = "ollama"                   # ocr | ollama | anthropic | openai
    model: str = "llava:7b"                  # modelo de visión (ollama) o gpt-4o
    base_url: str = "http://localhost:11434" # base_url para ollama
    api_key: Optional[str] = None           # None → hereda la clave de LLMConfig
    # Ruta al ejecutable de Tesseract. None = detección automática.
    # Windows: suele ser r"C:\Program Files\Tesseract-OCR\tesseract.exe"
    tesseract_cmd: Optional[str] = field(default_factory=lambda: os.getenv("TESSERACT_CMD"))


@dataclass
class EvaluatorConfig:
    enabled: bool = True
    eval_dir: str = field(default_factory=lambda: str(Path(__file__).parent / "evaluations"))
    analyze_every: int = 10    # analizar patrones cada N tareas completadas


@dataclass
class LoggingConfig:
    enabled: bool = True
    log_dir: str = field(default_factory=lambda: str(Path(__file__).parent / "logs"))
    # LangSmith: pon LANGCHAIN_API_KEY en .env y langsmith_project aquí para activarlo.
    # LANGCHAIN_TRACING_V2=true se activa automáticamente si hay clave + proyecto.
    langsmith_project: Optional[str] = None


@dataclass
class MemoryConfig:
    enabled: bool = True
    path: str = field(default_factory=lambda: str(Path(__file__).parent / "memory" / "memory.json"))
    max_entries: int = 1000
    max_context_chars: int = 2000
    n_recent: int = 8                  # cuántas memorias recientes inyectar al LLM
    max_facts: int = 50                # límite de hechos estructurados acumulados
    extract_facts: bool = True         # extrae hechos durables con LLM al final de cada tarea
    semantic_threshold: int = 500      # activar búsqueda semántica a partir de este nº de tareas
    # Modelo de embeddings vía Ollama. Requiere: ollama pull nomic-embed-text
    embedding_model: str = "nomic-embed-text"
    embedding_base_url: str = "http://localhost:11434"


@dataclass
class ProjectConfig:
    root: Path
    state_root: Path
    manifest: Path
    skills: str
    retention_days: int
    export_sessions: bool


@dataclass
class OmniForgeConfig:
    llm: LLMConfig = field(default_factory=LLMConfig)
    tools: ToolConfig = field(default_factory=ToolConfig)
    screen: ScreenConfig = field(default_factory=ScreenConfig)
    agent: AgentConfig = field(default_factory=AgentConfig)
    vision: VisionConfig = field(default_factory=VisionConfig)
    evaluator: EvaluatorConfig = field(default_factory=EvaluatorConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)
    memory: MemoryConfig = field(default_factory=MemoryConfig)
    project: ProjectConfig | None = None


# Instancia global — importar desde aquí
CONFIG = OmniForgeConfig()

# Optional portable overrides. With no environment variables the user's
# configured models and other defaults remain unchanged.
CONFIG.llm.model = os.getenv("OMNIFORGE_MODEL", CONFIG.llm.model)
CONFIG.llm.base_url = os.getenv("OMNIFORGE_OLLAMA_URL", CONFIG.llm.base_url)
CONFIG.memory.embedding_base_url = os.getenv("OMNIFORGE_OLLAMA_URL", CONFIG.memory.embedding_base_url)
CONFIG.vision.base_url = os.getenv("OMNIFORGE_OLLAMA_URL", CONFIG.vision.base_url)
CONFIG.memory.embedding_model = os.getenv("OMNIFORGE_EMBEDDING_MODEL", CONFIG.memory.embedding_model)
CONFIG.vision.model = os.getenv("OMNIFORGE_VISION_MODEL", CONFIG.vision.model)
CONFIG.tools.browser_executable_path = os.getenv("OMNIFORGE_CHROME_PATH", CONFIG.tools.browser_executable_path)
if os.getenv("OMNIFORGE_NUM_CTX"):
    CONFIG.llm.num_ctx = int(os.environ["OMNIFORGE_NUM_CTX"])
    if CONFIG.llm.num_ctx < 1:
        raise ValueError("OMNIFORGE_NUM_CTX debe ser un entero positivo.")

# Configuración opcional de inferencia. No descarga modelos ni cambia el fallback.
if os.getenv("OMNIFORGE_MAX_TOKENS"):
    CONFIG.llm.max_tokens = int(os.environ["OMNIFORGE_MAX_TOKENS"])
    if CONFIG.llm.max_tokens < 1:
        raise ValueError("OMNIFORGE_MAX_TOKENS debe ser un entero positivo.")
if os.getenv("OMNIFORGE_KEEP_ALIVE"):
    import re
    value = os.environ["OMNIFORGE_KEEP_ALIVE"].strip()
    if re.fullmatch(r"-1|[0-9]+",value):
        CONFIG.llm.keep_alive = int(value)
    elif re.fullmatch(r"[0-9]+(?:ms|s|m|h)",value):
        CONFIG.llm.keep_alive = value
    else:
        raise ValueError("OMNIFORGE_KEEP_ALIVE: usa -1, segundos enteros o una duración como 10m.")
if os.getenv("OMNIFORGE_OLLAMA_TIMEOUT_SECONDS"):
    import math
    CONFIG.llm.request_timeout = float(os.environ["OMNIFORGE_OLLAMA_TIMEOUT_SECONDS"])
    if not math.isfinite(CONFIG.llm.request_timeout) or CONFIG.llm.request_timeout <= 0:
        raise ValueError("OMNIFORGE_OLLAMA_TIMEOUT_SECONDS debe ser un número positivo finito.")
if os.getenv("OMNIFORGE_THINK"):
    value=os.environ["OMNIFORGE_THINK"].strip().lower()
    if value not in ("true","false","1","0"):
        raise ValueError("OMNIFORGE_THINK debe ser true o false.")
    CONFIG.llm.reasoning=value in ("true","1")

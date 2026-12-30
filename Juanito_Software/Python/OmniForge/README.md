# OmniForge

Agente IA autónomo que controla un PC completo: ejecuta código, navega la web y maneja el ratón, teclado y pantalla.

OmniForge funciona en dos modos:
- **Planner multi-agente (por defecto)**: un orquestador descompone la tarea en pasos y los reparte entre agentes especializados (`coder`, `researcher`, `pc_controller`).
- **Agente único (`--solo`)**: un solo agente con herramientas seleccionadas según el perfil de tarea (web, escritorio, código o general).

Las próximas entregas del proyecto se registran en el [roadmap de OmniForge](../../../MAINTENANCE.md#omniforge-siguientes-entregas).

---

## Índice

1. [Requisitos](#requisitos)
2. [Instalación](#instalación)
3. [Configuración](#configuración)
4. [Uso](#uso)
5. [Herramientas disponibles](#herramientas-disponibles)
6. [Arquitectura](#arquitectura)
7. [Skills (plugins de herramientas)](#skills-plugins-de-herramientas)
8. [Memoria persistente](#memoria-persistente) y [sesiones por proyecto](#sesiones-y-perfiles-por-proyecto)
9. [Cola, recuperación y scheduler](#cola-recuperación-y-scheduler)
10. [Cambiar de modelo LLM](#cambiar-de-modelo-llm)
11. [Añadir herramientas propias](#añadir-herramientas-propias)
12. [Tests](#tests)
13. [Solución de problemas](#solución-de-problemas)

---

## Requisitos

- Python 3.11 o superior
- [Ollama](https://ollama.com) instalado y corriendo (para el proveedor por defecto)
- Windows 10/11 (las herramientas de pantalla usan pyautogui, que funciona en todos los SO pero está probado en Windows)

---

## Instalación

```bash
# 1. Clonar o descargar el proyecto
cd OmniForge

# 2. Instalar dependencias
python -m pip install -r requirements.txt

# 3. Instalar los navegadores de Playwright (para el módulo browser)
python -m playwright install chromium

# 4. Descargar el modelo local (con Ollama)
ollama pull qwen3:8b
```

Si quieres usar Claude, GPT o Gemini en lugar de Ollama, ve a la sección [Cambiar de modelo LLM](#cambiar-de-modelo-llm).

---

## Configuración

### Política común de herramientas

Para activar la política, guarda un JSON en una ubicación de confianza y
establece `OMNIFORGE_TOOL_POLICY` con su ruta absoluta. Con el perfil activado,
el agente, el planificador, los flujos y la reproducción de skills consultan
la política antes del despacho. `--sin-skills` también conserva este control.

```json
{
  "default": "proyecto",
  "profiles": {
    "proyecto": {
      "roots": ["D:/Trabajo/Proyecto"],
      "network": "deny",
      "terminal": "deny",
      "desktop": "deny",
      "plugins": "deny",
      "approval_ttl_seconds": 300,
      "rules": {"file.write": "approval", "file.delete": "approval"}
    }
  },
  "projects": {"D:/Trabajo/Proyecto": "proyecto"}
}
```

Los valores de permiso son `allow`, `deny` y `approval`. La asignación de
proyecto más específica se elige por el directorio de trabajo. Las raíces
relativas se interpretan desde el proyecto asignado o, en el perfil
predeterminado, desde la carpeta del JSON. Puedes usar `file.read`,
`file.write`, `file.delete`, `directory.create`, `directory.list`, `system`
y `text` en `rules`. Las escrituras del grafo y la creación dentro de un
flujo comparten la regla `file.write`. La política protege también el código
ejecutable, la configuración privada y el estado de OmniForge frente a
escrituras desde herramientas.

En una sesión interactiva, OmniForge muestra la herramienta, sus argumentos
y la ruta resuelta cuando corresponda. En `¿Aprobar esta llamada? [s/N] >`,
escribe `s` para continuar la misma tarea, o `n` para rechazar la llamada.
Pulsar Enter equivale a rechazar.

Para una tarea lanzada con un comando puntual o desde la cola, revisa y
decide desde PowerShell. Después vuelve a enviar la tarea con los mismos
valores si corresponde.

```powershell
python main.py --listar-aprobaciones
python main.py --ver-aprobacion ID
python main.py --aprobar-herramienta ID
python main.py --rechazar-herramienta ID
python main.py --ver-auditoria-herramientas
```

La aprobación se consume una vez y queda vinculada a la herramienta, sus
argumentos, el directorio, el punto de despacho y la versión de la política.
El registro general audita decisiones sin incluir valores de argumentos.
Los argumentos exactos de las solicitudes se guardan en la base local para
que el operador pueda revisarlos. Los flujos lineales comprueban primero sus
aprobaciones estáticas. En los pasos con datos dinámicos se solicita la
aprobación cuando se conocen sus argumentos. El diario conserva los pasos
finalizados si una autorización posterior detiene el flujo.

Los perfiles con raíces, red o reglas de operación restringidas bloquean
terminal, escritorio y plugins de efectos opacos. Un perfil de host de
confianza usa `roots: []`, prescinde de `filesystem_root` y de reglas
restrictivas, y configura `network: "allow"` junto con el permiso del dominio.
Los proveedores de modelos y los plugins instalados
forman parte del entorno de confianza. Desde la carpeta de instalación,
la CLI sin perfil ni política configurados usa el comportamiento local
general. Desde otra carpeta, la CLI aplica el límite de la carpeta de
trabajo y sus subcarpetas. Ese límite se combina con las raíces del perfil
y de cualquier política configurada.

#### Aislamiento en Windows

La política controla el despacho de OmniForge. El trabajador supervisado
usa Job Objects en Windows para agrupar y terminar el árbol de procesos.
El aislamiento de archivos y red requiere además un entorno con permisos
y acceso a red acotados. El perfil restringido mantiene deshabilitadas
las herramientas opacas mientras ese entorno esté pendiente. [Job Objects de Windows](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects)

### Variables de entorno (`.env`)

Crea un archivo `.env` en la raíz del proyecto. Es ignorado por git y cargado automáticamente al arrancar.

```env
# Descomenta la que uses
# ANTHROPIC_API_KEY=sk-ant-...
# OPENAI_API_KEY=sk-...
# GOOGLE_API_KEY=...
# TESSERACT_CMD=C:\Program Files\Tesseract-OCR\tesseract.exe   # OCR (opcional)
# OMNIFORGE_PROJECTS=D:/Configuracion/omniforge-projects.json
```

### `config.py` — ajustes globales

Todos los parámetros del agente viven en `config.py`, agrupados por sección en dataclasses. Puedes editarlo directamente o reemplazar la instancia global `CONFIG` desde tu propio script antes de llamar a `run()`.

| Sección | Campo | Por defecto | Descripción |
|---|---|---|---|
| `llm` | `provider` | `"ollama"` | Proveedor LLM: `ollama`, `anthropic`, `openai`, `google` |
| `llm` | `model` | `"qwen3:8b"` | Nombre del modelo |
| `llm` | `temperature` | `0.0` | 0 = determinista, 1 = creativo |
| `llm` | `max_tokens` | `4096` | Tokens máximos por respuesta |
| `llm` | `fallback_providers` | `[ollama qwen2.5:7b]` | Cadena de respaldo si el primario falla |
| `tools` | `terminal_timeout` | `60` | Segundos máximos por comando de terminal |
| `tools` | `browser_headless` | `True` | `False` para ver el navegador durante la ejecución |
| `screen` | `failsafe` | `True` | Mover el ratón a la esquina superior-izquierda detiene el agente |
| `screen` | `action_pause` | `0.1` | Pausa en segundos entre acciones de ratón/teclado |
| `screen` | `max_screenshots` | `50` | Rotar capturas antiguas al superar este límite |
| `agent` | `max_iterations` | `20` | Iteraciones máximas antes de parar |
| `agent` | `max_retries` | `3` | Reintentos por error de herramienta |
| `agent` | `verbose` | `True` | Muestra progreso en consola |
| `vision` | `engine` | `"ollama"` | Visión: `ocr` (solo Tesseract), `ollama`, `anthropic`, `openai` |
| `vision` | `model` | `"llava:7b"` | Modelo de visión (Ollama) |
| `evaluator` | `enabled` | `True` | Registra cada tarea en `evaluations/evaluations.jsonl` |
| `logging` | `enabled` | `True` | Escribe logs JSONL en `logs/` |
| `memory` | `enabled` | `True` | Persiste tareas, hechos y sugerencias en `memory/memory.db` |
| `memory` | `max_entries` | `1000` | Máximo de tareas en el historial |
| `memory` | `semantic_threshold` | `500` | Usar búsqueda semántica a partir de este nº de tareas |

---

## Uso

### Modo Planner multi-agente — una sola tarea (por defecto)

```bash
python main.py "abre el bloc de notas y escribe Hola Mundo"
```

### Modo solo — agente único

```bash
python main.py --solo "busca en Google el precio del bitcoin y dímelo"
```

### Modo interactivo

```bash
python main.py            # Planner multi-agente
python main.py --solo     # agente único
```

El primer mensaje abre una sesión y muestra su ID. Escribe `exit` o pulsa
`Ctrl+C` para salir. Puedes continuar con `--reanudar-sesion ID`.

### Desde Python

```python
from config import CONFIG
from core.planner import build_planner_graph
from core.memory import MemoryStore

memory = MemoryStore(path=CONFIG.memory.path)
graph = build_planner_graph(CONFIG, memory=memory)
```

Para configuraciones simples se puede usar `_init_graph()` de `main.py`, que construye el grafo (planner o agente único) con los objetos de memoria/evaluador/logger ya resueltos:

```python
from main import _init_graph, _init_memory, _init_evaluator, _init_logger, run

memory = _init_memory()
evaluator = _init_evaluator()
logger = _init_logger()
graph = _init_graph(solo=True, memory=memory, evaluator=evaluator)

resultado = run(
    "captura una pantalla y dime qué hay en ella",
    solo=True, graph=graph, memory=memory, evaluator=evaluator, logger=logger,
)
print(resultado)
```

> Nota: `run()` no construye nada internamente — recibe `graph`, `memory`, `evaluator` y `logger` ya preparados. El flujo interactivo de `main.py` (función `interactive`) muestra cómo construirlo todo una sola vez y reutilizarlo entre tareas.

### Parada de emergencia

Con `screen.failsafe = True` (por defecto), mueve el ratón rápidamente a la **esquina superior-izquierda** de la pantalla. Pyautogui lanza una excepción y el agente para inmediatamente.

---

## Herramientas disponibles

El agente dispone de **35 herramientas** repartidas en 5 módulos. Las llama automáticamente según la tarea — no tienes que invocarlas tú.

### Sistema de archivos (`tools/filesystem.py`)

| Herramienta | Descripción |
|---|---|
| `read_file(path)` | Lee el contenido de un archivo |
| `write_file(path, content)` | Escribe o sobreescribe un archivo (crea carpetas si faltan) |
| `list_dir(path)` | Lista el contenido de un directorio |
| `delete_file(path)` | Elimina un archivo (no elimina carpetas) |

### Terminal (`tools/terminal.py`)

| Herramienta | Descripción |
|---|---|
| `run_code(code, language)` | Ejecuta código Python, shell, JavaScript o R vía Open Interpreter |
| `run_command(command)` | Ejecuta un comando de shell directamente |

`language` puede ser `"python"`, `"shell"`, `"javascript"` o `"r"`. Si Open Interpreter no está instalado, usa subprocess como fallback para Python y shell.

### Navegador (`tools/browser.py`)

| Herramienta | Descripción |
|---|---|
| `browser_open(url)` | Abre una sesión propia de Chrome |
| `browser_navigate(url)` | Navega a una URL conocida |
| `browser_snapshot(query="", offset=0)` | Observa DOM, URL y referencias de elementos |
| `browser_click(ref)` | Interactúa con el elemento observado |
| `browser_type(ref, text)` | Rellena el campo y lee su valor |
| `browser_press_key(ref, key)` | Envía una tecla al elemento |
| `browser_wait(milliseconds)` | Espera de forma acotada |
| `browser_media_status()` | Comprueba si avanza la reproducción |
| `browser_close()` | Cierra la sesión propia |

Playwright controla Chrome directamente, sin Browser Use ni otro LLM. Tanto el perfil web de `--solo` como el agente `researcher` usan estas herramientas. Para pruebas de interacción se escribe en el buscador y se comprueba la URL de resultados; la navegación directa no sustituye ese paso. El navegador utiliza un perfil independiente y se cierra al finalizar salvo que se mantenga la CLI interactiva o se use `--keep-browser-open` (en este caso se espera Enter). Para otros Chromium, configurar `CONFIG.tools.browser_channel` o `browser_executable_path`.

Las observaciones del navegador se filtran y paginan mediante `browser_snapshot(query="...", offset=0)`. El grafo conserva las evidencias originales y solo envía al modelo el objetivo, el progreso resumido y las dos últimas interacciones completas. Si Ollama rechaza el contexto, reintenta únicamente la inferencia con una observación aún menor. `CONFIG.llm.num_ctx` (8192 por defecto) controla la ventana de contexto, independientemente de `max_tokens`; se puede reducir a 4096 si los recursos de la máquina lo requieren.

La validación automática cubre búsqueda en formulario y reproducción observable, incluida la selección del primer vídeo reconocido. Otros objetivos sin validador específico se marcan `unverified`, no como éxito. Se trata de una primera implementación, no de un validador universal.

### Control de pantalla (`tools/screen.py`)

| Herramienta | Descripción |
|---|---|
| `take_screenshot(save_path)` | Captura la pantalla. Sin argumento genera nombre automático en `screenshots/` |
| `get_current_url()` | Lee la URL real de Chrome (Ctrl+L + Ctrl+C + portapapeles) |
| `list_open_windows()` | Lista las ventanas abiertas con sus títulos (PowerShell) |
| `get_screen_size()` | Resolución actual en píxeles |
| `get_mouse_position()` | Posición actual del cursor |
| `click(x, y, button)` | Clic en coordenadas absolutas. `button`: `"left"`, `"right"`, `"middle"` |
| `double_click(x, y)` | Doble clic |
| `right_click(x, y)` | Clic derecho (abre menú contextual) |
| `move_mouse(x, y)` | Mueve el cursor sin clicar |
| `drag(x1, y1, x2, y2)` | Arrastra desde un punto hasta otro |
| `scroll(x, y, clicks)` | Scroll en (x, y). Positivo = arriba, negativo = abajo |
| `type_text(text, interval)` | Escribe texto en el campo activo simulando teclado |
| `press_key(key)` | Pulsa una tecla o combinación: `"enter"`, `"ctrl+c"`, `"alt+f4"`, `"win+d"` |
| `copy_to_clipboard(text)` | Copia texto al portapapeles |
| `get_clipboard()` | Lee el portapapeles actual |
| `sleep_seconds(seconds)` | Espera N segundos (recortado a 0.1–30 s) |

### Visión (`tools/vision.py`)

Visión en dos capas independientes — primero OCR (locale, instantáneo, sin LLM); solo si hace falta, visión LLM:

| Herramienta | Descripción |
|---|---|
| `read_screen_text()` | Extrae todo el texto visible con OCR (Tesseract) |
| `find_text_on_screen(text)` | Localiza un texto en pantalla y devuelve sus coordenadas |
| `describe_screen(question)` | Descripción IA de lo que hay en pantalla (visión LLM) |
| `find_element(description)` | Localiza un elemento de UI (iconos, imágenes) con visión LLM |

Para OCR necesitas [Tesseract](https://github.com/UB-Mannheim/tesseract/wiki) instalado (o `CONFIG.vision.tesseract_cmd`). La visión LLM necesita `ollama pull llava` (u otro modelo multimodal).

---

## Arquitectura

```
OmniForge/
├── config.py           ← Configuración central — secciones LLM/Tools/Screen/Agent/Vision/Evaluator/Logging/Memory
├── main.py             ← Entrada CLI, modo interactivo y función run()
├── requirements.txt
├── core/
│   ├── state.py        ← AgentState y PlannerState (TypedDict) — fuente única de verdad
│   ├── llm.py          ← build_llm(config) → BaseChatModel + cadena de fallbacks
│   ├── graph.py        ← Grafo de agente: reason → tools → post_tools (+ compresión, fallbacks)
│   ├── planner.py      ← Grafo multi-agente: plan → execute_step ×N → synthesize
│   ├── agents.py       ← REGISTRO de agentes (coder, researcher, pc_controller)
│   ├── memory.py       ← MemoryStore — tareas, hechos, hints y embeddings
│   ├── evaluator.py    ← Evaluator — registra y analiza cada ejecución
│   ├── logger.py       ← OmniForgeLogger — eventos JSONL + integración LangSmith
│   └── skills.py       ← Cargador de skills (plugin loader)
├── tools/
│   ├── __init__.py     ← ALL_TOOLS = FS + Terminal + Browser + Screen + Vision (29)
│   ├── filesystem.py
│   ├── terminal.py
│   ├── browser.py
│   ├── screen.py
│   └── vision.py
└── skills/             ← skills cargadas automáticamente (ver abajo)
```

### Agente (modo `--solo`) — `core/graph.py`

```
Usuario
  │
  ▼
[reason] → LLM decide qué herramienta usar
  │
  ├─ sin tool call ──────────────► [remind] si aún no llamó action tools → [reason]
  │                                 ► [END] si ya actuó
  └─ con tool call
        │
        ▼
      [tools] → ejecuta la herramienta
        │
        ▼
    [post_tools] → detecta errores, actualiza contador
        │
        ├─ historial largo ──────► [compress] (resume medio, preserva cabeza+cola)
        │
        └──────────────────────► [reason] siguiente iteración
```

El agente usa una **cadena de fallbacks**: si el LLM primario falla (timeout, sobrecarga), prueba el siguiente `fallback_providers` en orden. `Error_count` y `max_iterations` cortan los bucles; el modo `remind` corrige al agente cuando responde con texto sin haber llamado una herramienta de acción.

### Planner multi-agente (por defecto) — `core/planner.py`

```
Usuario
  │
  ▼
[plan] → LLM descompone la tarea en pasos [{agent, subtask}]
  │
  ├─ sin pasos válidos ──────────► [synthesize]
  │
  └─ con pasos ─────────────────► [execute_step] → invoca al agente especializado del paso
                                    │
                                    └─ (repite hasta completar todos) ──► [synthesize]
                                                                              │
                                                                              ▼
                                                              respuesta final + efectos en background
```

Los agentes especializados se construyen una sola vez desde `core/agents.py` (`REGISTRY`):
- **`coder`** — ejecuta código, lee/escribe archivos, y usa las tools de OCR (`read_screen_text`, `find_text_on_screen`).
- **`researcher`** — busca en la web, navega URLs, extrae contenido.
- **`pc_controller`** — controla la pantalla (capturas, clics, teclado) y es el único con visión IA (`describe_screen`, `find_element`). Obligado a un tool por respuesta (`sequential_tools`).

---

## Skills (plugins de herramientas)

Apiádate del patrón de OpenClaw/Hermes: coloca un `.py` con funciones `@tool` en `skills/` y se carga automáticamente — sin tocar nada más.

Incluidas de serie:

| Skill | Descripción |
|---|---|
| `compress.py` | Compresión/extracción de archivos ZIP con stdlib |
| `example_notify.py` | Notificación de escritorio (Windows) — plantilla para crear skills |
| `fetch.py` | HTTP fetch ligero para APIs REST y JSON |
| `speak.py` | Texto a voz con Windows SAPI (sin dependencias) |
| `system_info.py` | Información del sistema y procesos (system awareness) |

`SKILL_METADATA` (opcional) en cada archivo restringe a qué agentes se añade: `{"agents": ["coder", "pc_controller"]}`; omitirlo = todos los agentes.

El modo `--solo` carga los plugins asignados a `coder` y los comunes en sus perfiles general y de código. Puedes pedir `compress_to_zip` y `extract_archive` tanto en modo solo como en el planificador.

Para ver los comandos de las skills aprendidas y activas, ejecuta `python main.py --listar-skills`. Después puedes pegar `/CopiarArchivo entrada.txt copia.txt` en la sesión interactiva o pasar el comando como una tarea a la CLI. OmniForge también reconoce pedidos naturales como «Haz una copia de entrada.txt como copia.txt». Consulta las reglas de selección y más ejemplos en [Skills procedurales](SKILLS_PROCEDURALES.md#selección-semántica-y-comandos).

### Skills compartidas y privadas

Las skills aprendidas se comparten por defecto entre los perfiles de esta
instalación. Los procedimientos existentes pasan a `memory/skills.db`,
ignorado por Git, con sus identificadores e historial de validación. OmniForge
conserva los almacenes anteriores y realiza esa migración una sola vez. Las
skills siguen sujetas a la política de herramientas y a las preferencias de
skills del proyecto donde se usan.

Para cambiar la visibilidad, ejecuta el comando desde el directorio de un
perfil registrado:

```powershell
python main.py --listar-skills
python main.py --privatizar-skill ID_SKILL
python main.py --compartir-skill ID_SKILL
```

Al privatizar una skill, su catálogo, comando y reutilización quedan
disponibles únicamente en el perfil activo. Ese mismo perfil puede volver a
compartirla. Puedes consultar su visibilidad con `--ver-skill ID_SKILL`.

---

## Memoria persistente

`MemoryStore` guarda en `memory/memory.db`:
- **Tareas completadas** (hasta `max_entries`), con timestamp, resultado y agentes usados.
- **Hechos durables** del usuario/sistema (rutas, apps instaladas, preferencias).
- **Hints de planificación** generados por el evaluador.

La búsqueda usa FTS5 sobre la tarea y su resultado. Al superar `semantic_threshold`, prioriza la similitud coseno con `nomic-embed-text` (requiere `ollama pull nomic-embed-text`). Si Ollama no responde, usa FTS5. Cuando la búsqueda no encuentra coincidencias, recupera las últimas `n_recent` tareas.

La primera apertura importa en una transacción las tareas, los hechos, las sugerencias y los vectores disponibles en `memory.json` y `memory.embeddings.json`. Ambos JSON se conservan como respaldo. Para volver a la versión anterior, conserva esos archivos y una copia de `memory.db` con OmniForge detenido. La versión anterior leerá el respaldo JSON con los datos anteriores a la migración.

`core/evaluator.py` registra cada tarea en `evaluations/evaluations.jsonl` (fallo, eficiencia, agentes) y cada `analyze_every` tareas analiza los patrones para generar un hint de mejora que se inyecta en el siguiente `plan()`.

## Sesiones y perfiles por proyecto

Registra los proyectos en `memory/projects.json` o indica una ruta absoluta
con `OMNIFORGE_PROJECTS`. OmniForge elige el perfil del directorio registrado
más específico al iniciar la CLI. Las rutas relativas del registro se
interpretan desde el directorio del propio JSON.

```json
{
  "projects": {
    "D:/Trabajo/alfa": {
      "model": "qwen3.5:9b",
      "tool_policy": "politicas/alfa.json",
      "skills": "auto",
      "retention_days": 90,
      "export_sessions": true
    },
    "D:/Trabajo/beta": {
      "skills": "validate",
      "retention_days": 30
    }
  }
}
```

Cada perfil guarda sus sesiones, memoria, cola y programaciones en su propio
directorio dentro de `memory/projects/`. Las skills aprendidas pertenecen al
[catálogo compartido](#skills-compartidas-y-privadas) con visibilidad por perfil. Los
plugins instalados siguen disponibles sujetos a la política. Si omites
`tool_policy` y la política global, se aplica la política integrada, que
deniega red, terminal, escritorio y plugins opacos. Las operaciones de
archivos se limitan a la carpeta de trabajo, sus subcarpetas y el alcance
del perfil. Una política explícita aplica sus reglas a ese ámbito. Los
directorios sin perfil usan el almacén general.

Desde el directorio del proyecto, ejecuta `main.py` mediante su ruta absoluta
si está en otra carpeta.

```powershell
python main.py --nueva-sesion --solo --titulo "Pruebas del proyecto"
python main.py --reanudar-sesion ID "Describe el resultado de la última prueba"
python main.py --buscar-sesiones "resultado de prueba"
python main.py --listar-sesiones
python main.py --ver-sesion ID
python main.py --exportar-sesion ID > sesion.json
```

Sin texto tras el ID, `--reanudar-sesion` abre el modo interactivo. La sesión
conserva su directorio, modo y modelo, e incorpora los turnos recientes como
contexto. Al reanudarla se aplican la política vigente y las skills que estén
disponibles en el perfil. Si el proceso se interrumpió durante un turno, la
pregunta queda registrada y la sesión continúa con una petición nueva.

La búsqueda FTS5 indexa preguntas y respuestas. `retention_days` elimina
del historial y del índice las sesiones inactivas al consultar el almacén.
El valor predeterminado es 90 días y `0` conserva el historial sin caducidad.
La retención de sesiones se aplica a la conversación. La memoria de tareas y
los checkpoints tienen su propio almacenamiento. `export_sessions` controla
el comando de exportación JSON.

## Cola, recuperación y scheduler

El modo solo y el planificador guardan checkpoints de LangGraph en `memory/agent_checkpoints.db`. Cada invocación del grafo imprime un identificador. Los checkpoints incluyen mensajes y resultados de herramientas. Los flujos deterministas registran sus operaciones en el diario de workflows.

```powershell
python main.py --encolar "Prepara un resumen de los informes" --solo
python main.py --trabajar-cola
python main.py --listar-tareas
python main.py --ver-tarea ID
python main.py --ver-checkpoint ID
python main.py --ver-ejecucion ID
python main.py --cancelar-tarea ID
python main.py --estado-trabajador
```

La cola conserva el directorio desde el que se encoló la tarea. El trabajador elige primero la prioridad más alta y conserva el orden de entrada entre tareas con la misma prioridad. Cada tarea tiene un plazo total de 300 segundos por defecto. Usa `--plazo SEGUNDOS` al encolar o programar para ajustarlo.

`--cancelar-tarea` descarta trabajos pendientes o en revisión y solicita la parada de trabajos activos. Antes de despachar una nueva operación, el proceso de la tarea comprueba si recibió una parada. Si queda bloqueado, el supervisor le da un margen breve y termina su árbol de procesos. En Windows, el supervisor asigna el proceso a un Job Object antes de arrancar la tarea. `--estado-trabajador` muestra el latido y el PID supervisado. `--ver-tarea` incluye el plazo, las transiciones y el resultado. Una parada tras iniciar operaciones con efectos deja el trabajo en `review`. [Job Objects de Windows](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects)

### Revertir un cambio de archivo

Usa el ID de la cola o el que aparece como `[Tarea]` en una ejecución directa.
El listado muestra un identificador por cambio y la vista previa compara el
contenido actual con la versión anterior. Para archivos binarios, muestra las
huellas y los metadatos de ambas versiones. Ejecuta la restauración desde el
directorio de la tarea original.

```powershell
python main.py --listar-cambios ID_TAREA
python main.py --ver-cambio ID_CAMBIO
python main.py --restaurar-archivo ID_CAMBIO
python main.py --ver-aprobacion ID_APROBACION
python main.py --aprobar-herramienta ID_APROBACION
python main.py --restaurar-archivo ID_CAMBIO
```

La restauración comprueba el estado actual antes de aplicar el cambio, incluso
después de conceder la aprobación. Una edición, eliminación o sustitución
posterior produce un conflicto. Se aplica la política vigente y se exige una
aprobación por cambio, también en proyectos sin política configurada. Si la
tarea creó el archivo, la reversión lo elimina. Si lo borró, recupera sus bytes.
La operación actúa sobre el archivo de trabajo y conserva el índice y el historial de Git.

El diario SQLite conserva los últimos 128 cambios, con un máximo de 1 MiB por
versión previa. Cubre `write_file`, `delete_file` y la creación directa desde
skills y flujos. Los cambios de herramientas opacas como terminal, escritorio
y plugins ZIP quedan fuera del diario. Los archivos que superen el límite y
las operaciones interrumpidas sin resultado registrado no se pueden restaurar
automáticamente.

Al arrancar de nuevo el trabajador, reconcilia los trabajos activos. Si el checkpoint tiene un resultado final, lo recupera. Si quedó pendiente una inferencia previa a cualquier acción externa, continúa desde ese checkpoint. Los pasos con efectos inciertos quedan en `review`. En un flujo determinista, `--ver-ejecucion` muestra qué pasos están verificados, pendientes o inciertos. Comprueba los efectos antes de repetir una tarea en revisión.

```powershell
python main.py --programar "Consulta los procesos en ejecución" --en "2027-01-15T09:00:00+01:00" --cada 86400 --prioridad 10 --solo
python main.py --programar "Prepara el informe" --a-las 09:00 --zona Europe/Madrid --dias 12345 --plazo 180
python main.py --scheduler
python main.py --listar-programaciones
python main.py --ver-programacion ID
python main.py --pausar-programacion ID
python main.py --reanudar-programacion ID
python main.py --cancelar-programacion ID
```

Omite `--cada` para una sola ejecución. El scheduler guarda las fechas en UTC y encola los trabajos al vencer. Si pierde varios intervalos mientras está detenido, consolida el retraso en la última ocurrencia vencida. Una programación recurrente espera si tiene una tarea pendiente, activa o en revisión. Pausar o cancelar una programación afecta a futuras ocurrencias. Los trabajos ya encolados se gestionan por su propio ID.

Usa `--a-las HH:MM --zona ZONA_IANA` para conservar la hora local aunque cambie el desfase UTC. `--dias` es opcional y acepta los dígitos del 1 (lunes) al 7 (domingo). El calendario omite una hora local inexistente y usa la primera ocurrencia cuando una hora se repite. [Zonas IANA de Python](https://docs.python.org/3/library/zoneinfo.html)

`--scheduler` mantiene activo el proceso que comprueba vencimientos y trabaja la cola. `--tick-scheduler` solo encola las ocurrencias vencidas. Para ejecución desatendida, se puede iniciar `main.py --scheduler` con el Programador de tareas de Windows usando el Python del entorno virtual. Las programaciones y los trabajos se conservan al cerrar el proceso.

El estado final y su aviso se registran en la misma transacción. El trabajador reintenta los avisos pendientes al arrancar y después de cada tarea. Los publica como `memory/avisos/<ID>.json`. Un fallo de entrega queda registrado en el aviso y el trabajo conserva su resultado.

```powershell
python main.py --listar-avisos
python main.py --entregar-avisos
```

Consulta la sintaxis de condiciones, colecciones y procedimientos observados en [Skills procedurales](SKILLS_PROCEDURALES.md#flujos-estructurados-y-programas-observados).

---

## Cambiar de modelo LLM

### Usar Claude (Anthropic)

```python
# En config.py o antes de llamar a run()
CONFIG.llm.provider = "anthropic"
CONFIG.llm.model = "claude-sonnet-4-6"
CONFIG.llm.api_key = "sk-ant-..."   # o ponlo en .env como ANTHROPIC_API_KEY
```

Instala el paquete:
```bash
python -m pip install langchain-anthropic
```

### Usar GPT (OpenAI)

```python
CONFIG.llm.provider = "openai"
CONFIG.llm.model = "gpt-4o"
CONFIG.llm.api_key = "sk-..."   # o OPENAI_API_KEY en .env
```

```bash
python -m pip install langchain-openai
```

### Usar Gemini (Google)

```python
CONFIG.llm.provider = "google"
CONFIG.llm.model = "gemini-2.0-flash"
CONFIG.llm.api_key = "..."   # o GOOGLE_API_KEY en .env
```

```bash
python -m pip install langchain-google-genai
```

### Usar otro modelo local con Ollama

```python
CONFIG.llm.model = "llama3.2"   # cualquier modelo disponible en tu Ollama
```

```bash
ollama pull llama3.2
```

---

## Añadir herramientas propias

Hay dos vías:

**1. Tools en `tools/` (agentes que las use deben listarlas)**

```python
# tools/mis_tools.py
from langchain_core.tools import tool

@tool
def abrir_aplicacion(nombre: str) -> str:
    """Abre una aplicación por nombre en Windows."""
    import subprocess
    try:
        subprocess.Popen(nombre)
        return f"OK: {nombre} abierto"
    except Exception as e:
        return f"ERROR: {e}"

MIS_TOOLS = [abrir_aplicacion]
```

Regístrala en `tools/__init__.py` y, si la quieres en un agente concreto, en su entrada de `core/agents.py`.

**2. Skills en `skills/` (recomendado — sin tocar nada más)**

```python
# skills/mis_tools.py
from langchain_core.tools import tool

@tool
def abrir_aplicacion(nombre: str) -> str:
    """Abre una aplicación por nombre en Windows."""
    import subprocess
    try:
        subprocess.Popen(nombre)
        return f"OK: {nombre} abierto"
    except Exception as e:
        return f"ERROR: {e}"
```

Al arrancar, `core/skills.load_skills()` la carga y la inyecta en los system prompts — el agente la usará automáticamente.

---

## Tests

La suite usa `pytest`. Instala las dependencias de desarrollo:

```bash
python -m pip install -r requirements-dev.txt
```

Ejecuta:

```bash
pytest
```

La ejecución estándar verifica el núcleo, los checkpoints, la cola, la recuperación, la memoria, los flujos y el scheduler con modelos simulados. Las dos pruebas de navegador son optativas (`OMNIFORGE_BROWSER_TEST=1`).

---

## Solución de problemas

### `ModuleNotFoundError: No module named 'langchain_core'`

Asegúrate de instalar con el mismo Python que ejecutas el proyecto:
```bash
python -m pip install -r requirements.txt
```

### El agente mueve el ratón pero el sistema lo bloquea (Windows UAC)

Pyautogui no puede interactuar con ventanas elevadas (UAC, Task Manager) sin permisos de administrador. Ejecuta el terminal como administrador si necesitas controlar esas ventanas.

### Playwright no encuentra el navegador

Instala los binarios de Playwright:
```bash
python -m playwright install chromium
```

### El agente entra en bucle sin terminar

Reduce `CONFIG.agent.max_iterations` a 10 para forzar la parada antes. O activa el failsafe (ya está activo por defecto) y mueve el ratón a la esquina superior-izquierda.

### Ollama no responde

Comprueba que el servicio está corriendo:
```bash
ollama list       # lista modelos descargados
ollama serve      # arranca el servidor si no está activo
```

El endpoint por defecto es `http://localhost:11434`. Cámbialo en `CONFIG.llm.base_url` si usas otro puerto.

### Las tools de visión dan error de Tesseract

Instala [Tesseract](https://github.com/UB-Mannheim/tesseract/wiki) o apunta `CONFIG.vision.tesseract_cmd` a su ejecutable. Sin él, `read_screen_text()` y `find_text_on_screen()` devuelven un error claro.

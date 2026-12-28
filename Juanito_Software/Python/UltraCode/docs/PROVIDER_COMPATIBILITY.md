# Compatibilidad y evidencia del Hito 0

Entorno inspeccionado: Windows, PowerShell, `D:\Proyectos\UltraCode`. Las verificaciones de este hito fueron consultas locales de comandos y metadatos de archivos, más revisión de documentación oficial.

## Disponibilidad local

| Componente | Evidencia | Resultado |
|---|---|---|
| OpenCode | `opencode --version` → `1.19.3`. `opencode run --help` muestra `--format json`, `--file`, `--dir` y `--model`. | PASS para versión y ayuda. |
| Codex | `codex --version` → `codex-cli 0.177.4`. `codex exec --help` muestra entrada por stdin, `--json`, `--sandbox`, `--cd`, `--model` y `--output-schema`. Ambas consultas terminaron con código 0 y advertencias de acceso denegado en la preparación de alias temporales. | PASS para versión y ayuda. Efecto de la advertencia sobre ejecución real sin evaluar. |
| Claude Code | `Get-Command claude` sin coincidencia y `%USERPROFILE%\.local\bin\claude.exe` ausente. | Sin localizar en las ubicaciones comprobadas. Versión y ayuda pendientes. |
| Unity | Se localizaron binarios `Editor\Unity.exe` en la carpeta de Unity Hub para `2022.3.9f1`, `6000.3.2f1`, `6000.4.4f1`, `6000.5.8f1` y `6000.6.3f1`. | Detectado por archivo. Instancia objetivo, versión efectiva del proyecto y MCP sin evaluar. |
| Blender | `blender.exe` bajo `Blender Foundation\Blender 5.2`, con `ProductVersion` 5.2. | Detectado por metadatos. Implementación, versión y conexión de Blender MCP sin evaluar. |
| Python | `py -0p` muestra Python 3.13 registrado en `C:\Python313\python.exe`. `python --version` devuelve 3.14.7 en el entorno MSYS2. | PASS para detección. La elección del intérprete y el venv corresponden al Hito 3. |
| Git | `git --version` → `2.46.2.windows.1`. `git rev-parse --show-toplevel` confirma que la carpeta aún carece de repositorio Git. | Git disponible. Inicialización, rama y primer checkpoint pendientes. |

## Mecanismos documentados y validación pendiente

| Integración | Referencia para los próximos hitos | Validación real |
|---|---|---|
| OpenCode | Carga de `AGENTS.md` y referencias a archivos mediante `instructions`. La interfaz programática candidata es `run` con salida JSON según la ayuda local. [Instrucciones](https://opencode.ai/docs/instructions/), [MCP](https://opencode.ai/docs/mcp-servers/) | Carga de prompts, inferencia, autenticación, permisos y sesión Unity pendientes. |
| Codex | Carga de `AGENTS.md` por alcance. `exec` documenta JSONL y entrada por stdin. [Instrucciones](https://learn.chatgpt.com/docs/agent-configuration/agents-md), [Modo no interactivo](https://learn.chatgpt.com/docs/non-interactive-mode), [MCP](https://learn.chatgpt.com/docs/extend/mcp?surface=cli) | Carga de prompts, inferencia, autenticación, permisos y sesión Unity pendientes. |
| Claude Code | `CLAUDE.md` admite referencias a archivos con `@ruta`. La guía CLI documenta modo print y `stream-json`. [Memoria del proyecto](https://code.claude.com/docs/en/memory), [Referencia CLI](https://code.claude.com/docs/en/cli-reference), [MCP](https://code.claude.com/docs/en/mcp) | Requiere binario accesible y entorno autorizado para verificar ayuda, carga e integración. |
| Unity MCP | El proyecto documenta inspección de escena, operaciones de Editor, pruebas y capturas. La referencia vigente describe cambios en el catálogo a partir de 1.0, por lo que habrá que descubrir las herramientas y esquemas visibles en la versión efectiva. [Instalación](https://github.com/IvanMurzak/Unity-MCP/wiki/Installation-Guide), [Herramientas](https://github.com/IvanMurzak/Unity-MCP/wiki/AI-Tools-Reference) | Configuración efectiva, conexión, alcance de permisos y operaciones pendientes. |

Para H2, registrar por cliente los niveles **detectado**, **configurado**, **conexión confirmada** y **operación probada**, con evidencia para cada uno. La guía nativa debe incluir una alternativa manual que entregue el mismo contenido canónico y un control de que los archivos o bytes esperados efectivamente llegaron a la sesión.

## Estado de las pruebas diferenciales

| Caso | Estado al cierre técnico de H0 | Dependencia |
|---|---|---|
| D0 | BLOCKED para la verificación integral. El inventario local anterior es evidencia parcial. | Ruta y escena de un proyecto 3D desechable autorizado, versión del plugin, configuración efectiva y permisos. |
| D1–D3, F1–F3 | BLOCKED para ejecución real. | Proyecto y MCP verificados, modelo y ejecución autorizados, framework para F1–F3 y binario de Claude Code para sus casos. |
| M1–M6 | BLOCKED para ejecución real. | Pasos de lectura completados, operación autorizada sobre la copia y evidencia de cada cambio. |
| B1 | BLOCKED para ejecución real. | Identificación del Blender MCP configurado y autorización de exportación e importación en la copia. |
| S1 | NOT_RUN. | Framework del Hito 1 y validación durante 0.1. Repetir con la CLI en 0.2. |
| C1–C3 | NOT_RUN. | Adaptadores de 0.2 y escenario comparable con 0.1. |

La próxima comprobación real empieza en H2 con acceso de lectura a «Mining Lab» o un equivalente. El propietario proporciona la ruta, confirma el objetivo 3D y prepara el plugin. Tras comprobar la identidad de la instancia y el alcance de permisos, se decide qué operaciones controladas se autorizan. En H0 se consultó la ayuda disponible sin iniciar sesiones de inferencia ni operar sobre el Editor.

# Evidencia local · Hito 2

**Estado: guías y protocolo listos. Validación con Unity pendiente.** El propietario aprobó H1 y seleccionó Codex como primer cliente para probar su conexión existente de Unity MCP. OpenCode conserva el valor predeterminado del producto.

| Comprobación | Estado | Evidencia |
|---|---|---|
| Coherencia documental | PASS | `py -3.13 -X utf8 tests/check_framework.py` comprobó 18 reglas, 42 perfiles, 10 flujos, siete plantillas y 44 enlaces. Una comprobación local adicional resolvió los tres fragmentos nativos a los mismos tres archivos canónicos, en el mismo orden. |
| OpenCode · ayuda local | PASS | `opencode mcp --help` muestra `list`. `opencode run --help` confirma `--file` y `--dir`. |
| Codex · ayuda e inventario local | PASS | `codex mcp list --help` admite `--json`. `codex mcp add --help` admite Streamable HTTP por URL o STDIO por comando. `codex mcp list --json` devolvió cuatro entradas y ninguna identificable como Unity MCP por nombre o comando. Volvió a aparecer el aviso de acceso denegado para los alias temporales, con código de salida 0. |
| Claude Code · ayuda local | BLOCKED | No se localizó el ejecutable en PATH. Los mecanismos de la guía se contrastaron con documentación oficial. |
| D0 · Codex en VS Code | PASS para conexión observada | El propietario confirmó que el proyecto es de pruebas. La captura aportada de AI Game Dev 2.3.0 muestra modo Cloud, Unity conectado, Codex con sesión iniciada, MCP configurado por HTTP y el cliente `codex-mcp-client (0.180.0-alpha.5.1)` conectado. Esa versión identifica el cliente MCP mostrado. La versión de la extensión y el modelo quedan por registrar durante la prueba. Los metadatos locales indican Unity `6000.6.3f1` y el plugin `2.3.0`. |
| D0 · Codex CLI en este entorno | BLOCKED | En la comprobación anterior, `codex mcp list --json` aún no mostraba la entrada de proyecto `ai-game-developer`. La evidencia de conexión posterior corresponde a la extensión de VS Code. |
| D2 · lectura directa con Codex | PASS reportado por el propietario | El propietario ejecutó el [encargo de lectura](../../examples/CODEX_VSCODE_READ.md) en la extensión conectada de VS Code y confirmó que el nombre devuelto coincide con Unity. El registro de la llamada, modelo y salida completa quedan sin adjuntar. |
| F2 · lectura con UltraCode en Codex | NOT_RUN | [Prompt de ensayo ensamblado](artifacts/UltraCode-F2.md) con el encargo D2 íntegro y las fuentes de UltraCode 0.1.0. SHA-256 `aa56dabfe89e99f54d7de8e24545b61ecfcae8d77f48c9934525274dd54f37a9`. |
| D1/D3 y F1/F3 | NOT_RUN | Las sesiones de OpenCode y Claude Code quedan por configurar y autorizar. |
| M1–M6 y B1 | NOT_RUN | Las escrituras requieren una copia de pruebas y aprobación específica. Blender MCP continúa sin identificar. |
| S1 · alcance 3D | PASS documental / NOT_RUN en agente | [Revisión de H1](HITO_1.md) y casos que quedarán sujetos a prueba de cliente. |

El propietario decidió omitir F2 y pasar a 0.2 con la [prueba de extremo a extremo mediante Codex](SCENE_READ_02.md).

Documentos de trabajo. [Guías de carga](../../clients/README.md), [ensayo diferencial](../../examples/UNITY_READ.md).

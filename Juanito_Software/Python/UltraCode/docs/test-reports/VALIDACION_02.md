# Validación de UltraCode 0.2

Versión de entrega `0.2.0a2`. El propietario pidió continuar con el producto y preparar una guía para su proyecto Unity existente.

| Capacidad | Estado y evidencia |
|---|---|
| Proyecto, brief y catálogo | Implementados. El registro requiere un proyecto Unity ya creado; el brief pregunta por los campos pendientes. Los prompts usan la biblioteca 0.1 empaquetada. El recorrido simulado acepta 3D con HUD 2D y rechaza encargos explícitos 2D o 2.5D. |
| Delegación de tareas | Probada con adaptadores simulados. Cada tarea invoca una sesión independiente por perfil, en secuencia, con resultados aprobados de sus dependencias. Los roles del plan inicial son dirección, diseño, técnica, arte, audio, QA y gameplay. |
| Codex | CLI 0.177.4 detectada. La prueba real de escena previa obtuvo `SampleScene` y verificó cero cambios en 163 archivos. El flujo nuevo de diseño y propuestas tiene cobertura simulada. [Evidencia de escena](SCENE_READ_02.md) |
| OpenCode | CLI 1.19.3 detectada. Se comprobó localmente la configuración efectiva con permiso general de denegación, sin MCP ni plugins externos, en un entorno temporal sin credenciales. El parser cuenta con fixtures. La inferencia real queda sin ejecutar. |
| Claude Code | Adaptador textual y parser con fixtures. La CLI quedó sin localizar en esta máquina y la inferencia real queda sin ejecutar. |
| Hitos y estado JSON | Probados con dependencias, revisión por criterio y hash, aceptación por el propietario, límites, bloqueo, reintento explícito y recuperación verificada de una copia. Git es opcional; la CLI consulta HEAD, rama y estado sin modificar el repositorio. |
| Integración de código | Probada en fixture. La propuesta contiene un archivo C# y requiere autorización específica mediante `apply`. La prueba verifica el contenido exacto, rechazo de sobrescritura y trazabilidad hasta la aprobación. La importación real en el proyecto del propietario queda para el ensayo guiado. |
| Compilación, Play Mode, builds y Blender MCP | Compilación y Play Mode se comprueban en Unity y se registran en la revisión. Automatización de estas comprobaciones, build mediante herramientas y Blender MCP quedan pendientes de configuración y verificación real. |

## Reproducir

- `py -3.13 tests/check_framework.py` verifica el catálogo y los enlaces.
- `py -3.13 -m pytest -q` ejecuta la suite local. Requiere pytest y Pydantic instalados. Las pruebas no inician inferencia real.
- La wheel se comprobó en un directorio temporal con setuptools. Incluye la entrada `ultracode` y los 65 archivos canónicos y plantillas. El comando `catalog` se ejecutó desde el contenido de la wheel y devolvió 42 perfiles y diez flujos.
- CI de Windows queda configurada para ejecutar pytest, comprobación del framework y Ruff sin credenciales. La ejecución alojada y Ruff local están pendientes.
- `ultracode doctor --project RUTA` consulta las versiones locales y evidencia de escena registrada. No contacta con el modelo.

La guía describe instalación local, entrevista, ejecución por perfil, revisión y creación explícita del primer archivo C#. [Manual de uso](../MANUAL_DE_USO.md)

## Studio con subagentes nativos

| Comprobación | Resultado |
|---|---|
| Suite local | PASS · 23 pruebas. Cubre la previsualización, la apertura y reanudación con Codex simulado, el bloqueo de proyecto, el consentimiento de consumo y el alcance 3D. |
| Lint y tipos | PASS · Ruff y mypy para Windows y Linux. |
| Codex CLI | PASS · La ayuda local de 0.180.0-alpha.5.1 acepta los parámetros de sesión y reanudación. `features list` confirma que `--enable multi_agent_v2` activa la función. |
| Wheel y arranque | PASS · La instalación local incluye las instrucciones de Studio. El comando instalado ensambló el encargo para `D:\misJuegos\Proyecto` en modo de previsualización. |
| Implementación guiada en el Editor real | NOT_RUN · La lectura anterior del MCP está documentada. La entrevista con modelo, la actividad real de los hilos, la escritura en Unity y Play Mode se comprobarán con un hito autorizado y su brief. |

Studio usa el historial de Codex y el registro Markdown de producción. La entrevista y la revisión dentro de la sesión son responsabilidad del coordinador, con el propietario aprobando el alcance y las operaciones solicitadas por Codex.

## Verificación de QA con Unity MCP y el Editor sin foco

El ensayo del propietario completó la delegación y creó `UltraCode_SmokeTest`. El registro de esa sesión mostró una entrada simulada que no movió al jugador, seguida por un intento con control del escritorio que perdió el foco. Studio ahora desactiva la función `computer_use` de Codex y da al coordinador y a QA un flujo de pruebas por Unity MCP.

| Comprobación | Resultado |
|---|---|
| Controles en Play Mode vía `csharp-exec` | PASS · Unity informó «sin foco». Un teclado virtual del Input System movió al jugador en X con D (+0,930) y flecha izquierda (−0,850). Se ajustó temporalmente el enrutamiento del Input System para entregar eventos al juego. |
| Recogida y resultado visual | PASS · El recorrido por entrada virtual recogió los tres cristales en orden 0 → 1 → 2 → 3. `screenshot-game-view` mostró `Cristales: 3/3` y `¡Victoria!`. |
| Salida de la prueba | PASS · Se retiró el dispositivo virtual, se restauraron los ajustes temporales y se salió de Play Mode. La consola no devolvió errores ni excepciones en la consulta final. Las huellas de ambas escenas coincidieron con las tomadas antes de probar. |
| Corrección de Studio | PASS local · La suite verifica el flag de arranque y que las instrucciones empaquetadas usan el MCP para QA. La partida anterior se condujo por el MCP del Editor para verificar el método. |

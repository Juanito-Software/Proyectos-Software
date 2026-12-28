# Operación de UltraCode por tareas

Este recorrido parte de tu proyecto existente `D:\misJuegos\Proyecto`. Usarás Codex y la conexión Unity MCP que ya verificaste para llevar una idea desde el brief hasta una primera mecánica comprobable.

## 1. Instala y comprueba la CLI

Abre el proyecto de pruebas en Unity y confirma en **Window → AI Game Dev** que el Editor está conectado. Para la lectura de escena deja una sola escena cargada. En PowerShell:

```powershell
Set-Location 'D:\Proyectos\UltraCode'
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
$u = '.\.venv\Scripts\ultracode.exe'
$p = 'D:\misJuegos\Proyecto'

& $u doctor --project $p
```

Inicia sesión en **Codex CLI** si `codex login status` lo solicita. La extensión de VS Code y la ejecución de UltraCode se diagnostican por separado. `doctor` consulta versiones y archivos locales. No inicia inferencia ni verifica una conexión en vivo. Si el ejecutable está instalado fuera de PATH, añade `--agent-bin 'RUTA\codex.exe'` a `doctor` y a cada `run` que lo necesite.

## 2. Da una idea y responde lo que falte

Registra el proyecto y selecciona Codex para este recorrido. Este paso crea el registro `.ultracode/state.json` dentro del proyecto.

```powershell
& $u init --project $p --idea 'Eco de Sal. Exploración 3D de una mina inundada: recoge cristales, vuelve al depósito y mejora la capacidad.'
& $u provider use codex --project $p
& $u brief --project $p --interactive
```

Sustituye **Eco de Sal** por tu idea si ya tienes una. UltraCode pregunta solo por campos pendientes. Estas respuestas sirven para el ejemplo:

| Pregunta | Respuesta de ejemplo |
|---|---|
| Jugador | Una exploradora que recoge muestras en una galería mineral. Una partida breve y tranquila. |
| Bucle | Recoger cristales, llenar la mochila, regresar al depósito, vender y ampliar la capacidad. |
| Cámara | Cenital ortográfica sobre una sala 3D. Movimiento en el plano XZ, colisiones 3D e interacción por proximidad. |
| Plataforma | Windows, ratón y teclado. |
| Entrada | WASD para moverse, E para interactuar. Usar el sistema de entrada que ya funciona en el proyecto. |
| Pipeline | Conservar el render pipeline instalado y usar Unity C#. El primer prototipo cabe en un MonoBehaviour nuevo. |
| Arte | Low-poly, galería azul verdosa, cristales naranja y depósito blanco. Emplea geometría simple para el blockout. |
| Audio | Diseñar dos señales distinguibles para recogida y depósito. El primer prototipo puede probarse sin clips. |
| Primera prueba | Una sala, un recurso y un depósito. El jugador recoge tres cristales, vende y puede cargar una unidad más. El alcance del prototipo termina ahí. |

`brief` sin opciones vuelve a mostrar respuestas y preguntas pendientes. Para completar un campo sin menú, por ejemplo, usa `& $u brief --project $p --set 'camera=Ortográfica sobre una sala 3D con movimiento XZ'`. Si un especialista devuelve una pregunta sobre la implementación, añade la respuesta con `& $u brief --project $p --clarify 'El depósito está activo desde el comienzo'`. Queda registrada para encargos posteriores.

## 3. Crea y revisa el plan

```powershell
& $u plan --project $p --from-brief
& $u status --project $p
& $u run --project $p --milestone preproduccion
```

La previsualización muestra proveedor, tareas, dependencias, alcance, criterios y límites. No lanza Codex. UltraCode crea encargos para dirección, diseño de juego, dirección técnica, arte y audio, además de QA y gameplay para el prototipo. Al ejecutar, arranca una sesión nueva por tarea y entrega el perfil adecuado y extractos de los resultados anteriores que hayas revisado. Las sesiones son secuenciales y el proveedor puede cambiar entre tareas. No requiere que actives subagentes internos en Codex.

Si quieres comprobar primero la conexión sin esperar a preproducción, ejecuta una lectura independiente. Autoriza el posible consumo solo cuando puedas comprobar el resultado en Unity:

```powershell
& $u run --project $p --provider codex --task active-scene --allow-unknown-cost --json
```

## 4. Delega la preproducción y revisa cada entregable

```powershell
& $u milestone start --project $p --id preproduccion --note 'Autorizo sesiones de diseño textual para el prototipo.'
& $u run --project $p --task vision --confirm --allow-unknown-cost
$vision = & $u task show --project $p --id vision --json | ConvertFrom-Json
$vision.run.evidence.content
```

Lee la visión. Si expresa pilares, exclusiones y un criterio jugable, registra la comprobación con el hash que devolvió UltraCode:

```powershell
& $u review --project $p --task vision --sha $vision.run.evidence.digest --pass-criterion pilares --note 'Revisé los pilares, el alcance y la prueba inicial.'
```

Repite el ciclo ejecutar → mostrar evidencia → revisar para el resto. `status` indica qué tareas están en `ready`. `run --milestone preproduccion --confirm --allow-unknown-cost` puede ejecutar más de una tarea lista, según los límites.

| Tarea | Criterio para `--pass-criterion` |
|---|---|
| `jugabilidad` | `bucle` |
| `tecnica` | `tecnica` |
| `arte` | `coherencia` |
| `audio` | `sonido` |

Si una respuesta falla, usa `review --reject` con su hash y describe el motivo. Una vez comprobado que la sesión anterior terminó, usa `resume --task ID --action retry --note 'Sesión anterior comprobada; motivo del reintento'` dentro del límite de intentos. El comando requiere `--project $p`.

Cuando las cinco tareas estén completadas:

```powershell
& $u approve --project $p --milestone preproduccion --note 'Acepto el diseño del prototipo.'
```

## 5. Pasa del plan a la primera mecánica

Activa el hito de prototipo. Ejecuta primero el control de QA y compara el nombre devuelto con la escena que ves en Unity:

```powershell
& $u milestone start --project $p --id prototipo --note 'Autorizo leer la escena y preparar una propuesta de código.'
& $u run --project $p --task escena --provider codex --confirm --allow-unknown-cost
$escena = & $u task show --project $p --id escena --json | ConvertFrom-Json
$escena.run.evidence.content
& $u review --project $p --task escena --sha $escena.run.evidence.digest --pass-criterion escena --note 'El nombre coincide con el que muestra el Editor.'

& $u run --project $p --task mecanica --confirm --allow-unknown-cost
$codigo = & $u task show --project $p --id mecanica --json | ConvertFrom-Json
$codigo.run.proposal.filename
$codigo.run.proposal.content
```

**Hasta aquí la ejecución genera una propuesta textual.** Lee el C# completo y comprueba que respeta el proyecto, que no tiene código de inicialización del Editor y que no accede a la red, archivos externos o procesos. Solo cuando quieras integrar esa propuesta en el proyecto de pruebas, autoriza la escritura:

```powershell
& $u apply --project $p --task mecanica --sha $codigo.run.evidence.digest --confirm-write --note 'Revisé el código y autorizo crear este archivo en Assets/UltraCode.'
```

`apply` crea un solo archivo C# con el contenido revisado en `Assets/UltraCode`. Si ya existe el nombre o su metadato, se detiene. Unity puede importar y compilar el script al detectar el nuevo archivo. La confirmación anterior autoriza esa integración y la importación habitual del Editor.

En Unity comprueba que la consola compila. En la escena de pruebas, configura el GameObject y las referencias que el código indique. Puedes usar una cápsula como jugador, un plano como piso y cubos con colliders 3D para el depósito y los cristales. Usa la cámara ortográfica para ver el espacio. En Play Mode registra el resultado observado para recogida, venta y mejora. Los valores del ejemplo son tres cristales vendidos y una unidad de capacidad añadida. Adapta la escena a la propuesta revisada y conserva la configuración existente del proyecto.

Si comprobaste el código, la compilación y la interacción, registra la revisión. Escribe tus observaciones reales en la nota:

```powershell
& $u review --project $p --task mecanica --sha $codigo.run.evidence.digest --pass-criterion codigo --pass-criterion compila --pass-criterion interaccion --note 'Anota aquí la compilación observada y qué ocurrió en Play Mode.'
& $u approve --project $p --milestone prototipo --note 'Acepto el prototipo tras revisar los criterios.'
& $u status --project $p
```

## 6. Guarda evidencia, detén fallos y cambia el flujo

- `task show --id ID` muestra el resultado y su hash. `issue add` guarda un defecto con tarea, prioridad P0–P4, observado, esperado y pasos. Un P0 abierto bloquea la aceptación del hito.
- `budget` muestra o ajusta límites de tareas, intentos, tiempo, contexto y salida. UltraCode guarda los tokens que el cliente reporte. El consentimiento de coste desconocido corresponde a cada ejecución.
- Si se interrumpe una sesión o se corta una integración, inspecciona el proceso, el Editor y el archivo antes de usar `resume`. No inicies otra escritura mientras esté pendiente la conciliación.
- `task add` añade un encargo a un hito pendiente. `catalog` muestra las combinaciones de perfiles y flujos. `chat`, `audit`, `polish`, `repair`, `optimize` y `test` preparan encargos específicos. Para ver la sintaxis de un comando, ejecuta `& $u COMANDO --help`.
- `provider use` y `model use` cambian las preferencias sin perder el estado. OpenCode y Claude Code tienen adaptadores de texto. La lectura real de Unity de este recorrido está verificada con Codex.
- El proyecto se conserva como fuente de verdad. UltraCode guarda decisiones, evidencias y puntos de referencia Git si existe repositorio. La configuración de builds, Blender MCP y las validaciones automatizadas de compilación o Play Mode siguen pendientes. En este recorrido la comprobación en Unity se registra mediante revisión humana.

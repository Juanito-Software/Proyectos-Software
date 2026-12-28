# Manual de UltraCode

UltraCode convierte una idea en hitos jugables sobre un proyecto 3D de Unity. Tú creas el proyecto, instalas el MCP de Iván Murzak y lo conectas a tu cliente. Luego eliges la raíz del proyecto en UltraCode. Studio recoge las decisiones pendientes y coordina subagentes de Codex para producir y revisar cada hito.

## 1. Crea el proyecto manualmente en Unity Hub

1. Instala y abre Unity Hub. En **Installs**, instala una versión del Editor compatible con tu plataforma y con Unity MCP. Iván Murzak documenta compatibilidad a partir de Unity 2022.3. [Requisitos del plugin](https://github.com/IvanMurzak/Unity-MCP/wiki/Installation-Guide)
2. En **Projects → New project**, elige una plantilla 3D adecuada para tu juego, por ejemplo Universal 3D para URP. Asigna un nombre y una ubicación. Usa una ruta sin espacios, como `D:\Juegos\MiJuego`, según los requisitos del plugin. [Creación de proyectos en Unity](https://docs.unity3d.com/Manual/create-first-project.html)
3. Abre el proyecto, espera a que el Editor termine de importar y guarda la primera escena. La raíz que usarás después contiene `Assets`, `Packages` y `ProjectSettings`. Si ya tienes un proyecto 3D, abre su raíz existente y empieza en el paso siguiente.

## 2. Instala y conecta Unity MCP manualmente

1. Descarga `AI-Game-Dev-Installer.unitypackage` desde la guía oficial de Iván Murzak. Con tu proyecto abierto, usa **Assets → Import Package → Custom Package**, selecciona el archivo y espera a que el Package Manager resuelva las dependencias. [Instalador oficial de Unity MCP](https://github.com/IvanMurzak/Unity-MCP/wiki/Installation-Guide#option-1-installer)
2. En **Window → AI Game Dev**, elige la conexión Cloud para el recorrido de Studio. Pulsa **Authorize** si aparece, inicia sesión en AI Game Dev y comprueba que ese proyecto figura conectado. Mantén abierto el Editor durante las consultas. [Conectar el Editor a AI Game Dev](https://github.com/IvanMurzak/Unity-MCP/wiki/Getting-Started#2-connect-your-ai-agent)
3. Para **Studio**, instala **Codex CLI** y abre una terminal del sistema. Comprueba `codex --version` y `codex login status`. Si la CLI pide autenticación, ejecuta `codex login` y completa el acceso en el navegador. La autorización del plugin en Unity y el inicio de sesión de Codex son dos pasos distintos. [Instalación e inicio de sesión de Codex CLI](https://learn.chatgpt.com/docs/cli)
4. En la ventana de Unity MCP, elige el perfil de **Codex** y pulsa **Configure MCP**. Revisa dónde guarda la configuración. Para Studio, coloca la entrada del servidor en `<raíz-del-proyecto>/.codex/config.toml`, con nombre `ai-game-developer` y la URL HTTPS y la autenticación que el plugin te haya dado. Si el preset escribe en otra ubicación, copia la entrada correcta a ese archivo local. Conserva cualquier configuración previa y mantén la credencial fuera de Git y del chat. [Configuración MCP de Codex](https://learn.chatgpt.com/docs/extend/mcp?surface=cli)

La entrada del archivo tiene esta forma si el plugin proporciona un encabezado Bearer. Sustituye ambos valores de ejemplo por los que muestra tu instalación.

```toml
[mcp_servers.ai-game-developer]
enabled = true
url = "<URL HTTPS que muestra el plugin>"
http_headers = { Authorization = "Bearer <credencial de este proyecto>" }
```

Antes de abrir UltraCode, comprueba el vínculo directamente en Codex desde una terminal. Cambia la ruta del ejemplo por la tuya.

```powershell
$UnityProject = 'D:\Juegos\MiJuego'
Set-Location $UnityProject
codex
```

Si Codex pregunta si confías en la carpeta, verifica primero que sea la raíz de tu juego. En esa sesión escribe `/mcp`, busca `ai-game-developer` y pide una primera lectura:

> Usa exclusivamente las herramientas de lectura del Unity MCP para listar las escenas cargadas con `rql-query`. Devuelve el nombre y la ruta de cada escena. Conserva el estado del Editor.

Compara el resultado de la herramienta con la escena abierta en Unity. `codex mcp list` sirve para comprobar que la CLI carga la configuración. La respuesta de `rql-query` acredita que llegó al Editor. Si prefieres el chat de Codex en VS Code, abre la **raíz de Unity** como carpeta, inicia una conversación nueva y repite la misma consulta desde la extensión. La CLI y la extensión pueden compartir la configuración en el mismo host. [MCP de Codex](https://learn.chatgpt.com/docs/extend/mcp?surface=cli), [prueba de lectura con la CLI independiente](test-reports/SCENE_READ_02.md)

OpenCode y Claude Code se pueden vincular manualmente desde sus perfiles de Unity MCP para usar ese MCP en sus propias conversaciones. En UltraCode, sus adaptadores actuales ejecutan encargos textuales del modo por tareas. El flujo guiado de Studio con implementación sobre el Editor usa Codex CLI. [Configuración por cliente](../clients/README.md), [referencia del modo por tareas](OPERACION_POR_TAREAS.md)

## 3. Vincula la raíz de Unity a UltraCode

Instala Python 3.12 o posterior y ten disponible la carpeta de UltraCode. Desde PowerShell, sustituye las dos rutas por las tuyas. La carpeta de UltraCode contiene su `pyproject.toml`.

```powershell
$UltraCodeDir = 'D:\Herramientas\UltraCode'
$UnityProject = 'D:\Juegos\MiJuego'
Set-Location $UltraCodeDir
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
$UltraCode = Join-Path $UltraCodeDir '.venv\Scripts\ultracode.exe'
& $UltraCode doctor --project $UnityProject --provider codex
```

Si tienes Python 3.12, usa `py -3.12`. Si no tienes el lanzador `py`, usa `python -m venv .venv` tras comprobar `python --version`. En macOS o Linux, crea el entorno con `python3 -m venv .venv`, instala con `./.venv/bin/python -m pip install .` y usa `./.venv/bin/ultracode`. Si el ejecutable nativo de Codex está fuera de PATH, indica su ruta con `--agent-bin` en `doctor` o `--codex-bin` en `studio` y en la prueba de escena.

`--project` vincula la sesión a la raíz del juego. `doctor` comprueba la ruta, la presencia de configuración y el ejecutable. Con Unity MCP 2.3.0 y una sola escena cargada puedes repetir la consulta cerrada desde UltraCode.

```powershell
& $UltraCode run --provider codex --task active-scene --project $UnityProject --allow-unknown-cost --json
```

Para usar Studio tampoco hace falta registrar primero el estado del modo por tareas. Pasa la misma ruta al arrancar. Si quieres usar el flujo guiado dentro del chat de Codex de VS Code, genera el encargo con el comando siguiente, pégalo en una conversación abierta en la raíz de Unity y luego escribe tu idea. Ese flujo manual usa las herramientas disponibles en ese chat.

```powershell
& $UltraCode studio --project $UnityProject --preview
```


## 4. Abre Studio y cuenta la idea

```powershell
& $UltraCode studio --project $UnityProject --allow-unknown-cost
```

El comando abre Codex dentro del proyecto. Introduce la idea en el chat. La opción `--allow-unknown-cost` expresa tu autorización para usar el modelo y los subagentes. Si utilizas un binario que está fuera de PATH, añade `--codex-bin 'C:\ruta\codex.exe'`.

Puedes empezar con una frase. Si tienes los detalles, incluye los que ya hayas decidido:

| Tema | Qué conviene aportar |
|---|---|
| Juego | Género, papel del jugador, objetivo, acción que se repite y recompensa o condición de fin. |
| Espacio y controles | Cámara, geometría y movimiento 3D, interacciones y dispositivos de entrada. |
| Técnica | Plataforma, rendimiento objetivo, escenas o sistemas ya hechos, restricciones de paquetes. UltraCode puede leer la versión de Unity, el pipeline y los paquetes existentes. |
| Arte y sonido | Estilo, paleta, escala, legibilidad, recursos autorizados y qué señales sonoras necesita el primer hito. |
| Entrega | Qué quieres jugar al terminar el primer hito, cuánto debería durar y qué cambios o recursos están autorizados. |

Ejemplo para pegar en Studio:

> Quiero un juego 3D de exploración y reparación de balizas con cámara en tercera persona. En cada salida localizo una baliza, recojo una célula de energía y vuelvo para instalarla antes de que se agote la batería. Quiero probarlo en Windows con teclado y ratón. Usa el pipeline del proyecto y conserva los sistemas de entrada que ya funcionen. Arte low-poly con niebla azul, balizas ámbar y siluetas claras. Para el prototipo basta con señales sonoras de recogida y activación. El primer hito es un recorrido de dos minutos con una célula, una baliza reparable y una señal de victoria visible. Quiero conservar las escenas actuales. Puedes proponer una escena de prototipo nueva.

También puedes usar un archivo de texto UTF-8 o pasar una frase al arrancar:

```powershell
& $UltraCode studio --project $UnityProject --brief 'D:\Juegos\mi-idea.md' --allow-unknown-cost
& $UltraCode studio --project $UnityProject --idea 'Exploración 3D y reparación de balizas' --allow-unknown-cost
```

Si quieres ver el encargo ensamblado antes de conectar, añade `--preview` y omite `--allow-unknown-cost`. Para ideas largas, pégalas directamente en Codex una vez abierta la sesión. Los argumentos de inicio pueden quedar en el historial de la terminal o ser visibles para procesos locales. Mantén las credenciales fuera del chat, los briefs y los comandos.

## 5. Responde y autoriza el primer hito

Tras inspeccionar los archivos y el Editor, UltraCode debería preguntarte solo por las decisiones que cambien el resultado. Con el ejemplo anterior, podría preguntar qué ocurre al acabarse la batería o si la célula se recoge automáticamente. Puedes responder «decide tú, prioriza que el recorrido sea fácil de probar» cuando quieras delegar esa decisión.

Revisa el alcance cuando UltraCode proponga el primer hito. Debe indicar qué escenas, archivos o sistemas se tocarán, cómo comprobará el resultado y qué trabajo recibirán los subagentes. Una respuesta de aprobación puede ser:

> Apruebo este hito y los cambios en la nueva escena del prototipo y sus scripts. Puedes integrar los cambios mediante el MCP del Editor confirmado. Conserva las escenas existentes y avísame si necesitas ampliar el alcance.

Codex también puede mostrar una aprobación de herramienta en la terminal. Revisa la operación y la instancia antes de aprobarla. La autorización del hito y las aprobaciones técnicas se gestionan dentro de la sesión.

## 6. Sigue el trabajo y prueba el incremento

- El coordinador delega trabajo de implementación y revisión a hilos distintos. Puede incorporar diseño, arte o audio si el hito lo necesita. Usa `/subagents` en Codex para ver los hilos y sus resultados. [Subagentes de Codex](https://learn.chatgpt.com/docs/agent-configuration/subagents)
- Los subagentes trabajan en encargos acotados. El coordinador integra y serializa las mutaciones del Editor. El resultado debe identificar los archivos, la escena y qué comprobó QA.
- Studio ejecuta las comprobaciones del Editor por Unity MCP. Usa el Test Runner, consultas al Editor, entrada simulada dentro de Unity y capturas del MCP según el criterio. Puede trabajar con Unity en segundo plano cuando el Editor sigue procesando la prueba. Si una comprobación requiere interacción humana, deja ese resultado pendiente.
- Para la revisión manual, abre la escena que indique UltraCode y sigue los pasos de prueba. En el ejemplo, entra en Play Mode, recoge la célula y llévala a la baliza. Comprueba el feedback, la condición de victoria y la consola. Dile a UltraCode qué esperabas y qué ocurrió si detectas un fallo.
- Acepta el hito cuando se cumplan los criterios o pide la corrección concreta. Para continuar, autoriza el siguiente hito acordado. Studio mantiene un registro de producción en `.ultracode/produccion.md` a partir de la autorización de escritura.

## 7. Retoma el proyecto

Para volver al mismo hilo:

```powershell
& $UltraCode studio --project $UnityProject --resume --allow-unknown-cost
```

Elige la conversación anterior de UltraCode. Para cargar instrucciones nuevas de Studio después de una actualización, inicia una sesión nueva y pide «retoma el último hito» para que contraste el registro de producción con Unity y los archivos. Si se perdió la conexión mientras el Editor guardaba una escena, deja que UltraCode compruebe el estado antes de repetir la operación.

Studio usa la conversación y el registro Markdown. La CLI por tareas tiene su propio estado en `.ultracode/state.json` y sigue disponible para encargos estructurados mediante `init`, `brief`, `plan`, `run` y `review`. [Referencia de operación por tareas](OPERACION_POR_TAREAS.md)

## 8. Si algo falla

| Lo que ves | Qué comprobar |
|---|---|
| Codex no encuentra el MCP | Confirma el nombre `ai-game-developer`, la confianza de la raíz en Codex y que el proyecto correcto está conectado en Unity. Dentro de Codex, `/mcp` muestra herramientas disponibles. |
| No aparece ningún subagente | Revisa que abriste la sesión con `studio` y que Codex admite `multi_agent_v2` con `codex features list`. Si no puede delegar, Studio debe informar el bloqueo. |
| El Editor devuelve otra escena u otro proyecto | Confirma la instancia y la escena en Unity antes de aprobar cambios. |
| La terminal dice que el proyecto está en uso | Sal de la otra sesión iniciada por UltraCode y vuelve a intentar. Si una ejecución por tareas quedó interrumpida, consulta `status` y usa `resume` por tareas para conciliarla antes de abrir Studio. |
| Studio pide una terminal interactiva | Ejecuta el comando directamente en PowerShell o en un terminal integrado. Para obtener el prompt desde una automatización, usa `--preview --json`. |

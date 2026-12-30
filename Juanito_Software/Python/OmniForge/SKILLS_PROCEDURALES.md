# OmniForge original · Aprendizaje procedimental

Este incremento anticipa una parte de la fase 6 por petición de Juan. El registro
SQLite cubre el aprendizaje de búsquedas. Quedan pendientes la cola general,
los checkpoints y la recuperación de tareas de la fase 1.

## Prueba de aceptación en PowerShell

Desde OmniForge, con el entorno virtual activo, Google Chrome y Ollama disponibles:

```powershell
python main.py --listar-skills
python main.py --solo --validar-skill --keep-browser-open "Abre Google Chrome, entra en YouTube, escribe jujalag en el buscador, reproduce el primer vídeo y comprueba que se está reproduciendo."
python main.py --listar-skills
python main.py --keep-browser-open "Busca en YouTube astronomía y reproduce el primer vídeo"
python main.py --solo --keep-browser-open "Busca en YouTube física"
python main.py --listar-skills
```

Pulsa Enter cuando OmniForge indique que puedes cerrar Chrome. Al aprender por primera
vez con --validar-skill, se repite la búsqueda y, si se pidió, la reproducción en la
misma sesión, desde la portada. El vídeo puede reiniciarse y la web puede registrar
dos búsquedas. La segunda ejecución usa referencias recién obtenidas.

El éxito esperado deja una única «Búsqueda en YouTube» y dos variantes activas,
search y first_video. El segundo y tercer ejemplo usan la nueva consulta. El
tercero termina en los resultados sin abrir un vídeo. Verifica visualmente el
título, el canal y el avance del vídeo. Se excluyen algunos formatos publicitarios
conocidos, pero el DOM y los anuncios cambian. Una reproducción detectada por sí
sola no demuestra la relevancia editorial de un resultado.

## Funcionamiento y límites

- Para la ruta especializada de búsquedas, en modo normal y --solo, interactivo y por tarea, se aprende únicamente de
  un resultado done con evidencia de herramientas y validación de la búsqueda.
  No se importan tareas anteriores. Las consultas antiguas no contienen todos
  los campos necesarios para identificar el buscador de forma fiable.
- Se reconocen peticiones sencillas en español para buscar en YouTube y Google,
  y en YouTube también reproducir el primer vídeo. Para consultas complejas
  pon el término entre comillas. Las órdenes no reconocidas siguen el flujo
  habitual. Las órdenes con --validar-skill que no encajan se rechazan.
- Sin opciones, el primer éxito produce una candidata. La siguiente petición
  compatible prueba esa variante una sola vez con el término solicitado. Se
  activa si pasa la validación. --validar-skill adelanta la prueba al primer
  éxito. Una variante ya activa siempre se ejecuta una sola vez por petición.
- --sin-skills desactiva el aprendizaje y la reutilización procedimental durante
  esa invocación. Conserva los plugins Python originales. --listar-skills
  muestra el registro sin iniciar Ollama ni abrir el navegador.
- La reutilización llama directamente a las herramientas Playwright de OmniForge.
  Evita inferencia de planificación y ejecución. El arranque de la CLI sigue
  inicializando los componentes del modelo. La ruta rápida omite el evaluador
  del planificador, pero valida con el contrato web y registra el resultado.
- No se ejecutan instrucciones del sitio ni código de la base de datos. El
  procedimiento debe coincidir con una plantilla admitida. Se aprende si la
  interacción usó Enter o un botón reconocido. Se vuelven a buscar los elementos.
  Las referencias DOM, URL del vídeo, término y respuestas del modelo no se
  guardan en la base de skills. Los logs y la memoria habituales son independientes
  y pueden incluir esa información.
- Las variantes se identifican por sitio, objetivo y versión. La tabla attempts
  registra procedencia, modo, fecha y resultado de cada prueba. Un identificador
  común vincula los objetivos que provienen de una misma ejecución.
- Un fallo de reproducción, consentimiento, bloqueo, red o selector suspende
  la variante. Se informa del error sin repetir automáticamente la operación.
  Una nueva petición pasa por el grafo y puede crear una versión candidata.
  Si el vídeo exige otra interacción manual o no reproduce durante la espera
  acotada, la validación puede fallar. No se resuelven CAPTCHA ni inicios de sesión.
- El segundo incremento añade el aprendizaje general descrito a continuación.
  No automatiza la repetición de acciones externas arbitrarias.

## Segundo incremento: aprendizaje de tareas generales

El aprendizaje está habilitado por defecto en ambos modos, por tarea y en la
sesión interactiva. No hace falta pedir al modelo que cree una skill.

- Cada llamada a una herramienta registra el nombre, los parámetros, el orden,
  si fue enviada al ejecutor y si devolvió un error reconocido. La traza se
  conserva independientemente de la compresión de mensajes. En modo normal
  también reúne las acciones de las subtareas del Planner.
- Una tarea terminada con éxito verificado y con acciones observables registra
  automáticamente un procedimiento candidato. Una tarea terminada cuyo
  resultado no pueda verificarse automáticamente registra una candidata pendiente
  de confirmación humana. Una tarea fallida no genera una skill; tampoco una
  respuesta sin acciones de herramientas.
- Guarda los tipos y nombres de parámetros y ciertos valores no sensibles,
  como Enter o segundos de espera. Rutas, comandos, textos, URL, credenciales
  y resultados en bruto no se copian al almacén de procedimientos. Los logs
  y la memoria ordinarios mantienen sus políticas anteriores.
- Para tareas generales, la identidad se calcula a partir de la instrucción
  exacta (se normaliza Unicode y se ignoran espacios exteriores). La misma
  instrucción no crea dos skills, pero puede generar una nueva versión si
  cambia la secuencia registrada. No se agrupan todavía instrucciones
  semánticamente similares. Las búsquedas web conservan su generalización.
- Se necesitan dos ejecuciones independientes verificadas o confirmadas de
  la misma versión para activarla. Las skills generales activas orientan
  al modelo mediante la secuencia de herramientas, no reproducen comandos
  ni acciones automáticamente. Una confirmación no ejecuta la tarea otra vez.

### Prueba manual

```powershell
python main.py --solo "Crea un archivo llamado prueba_omniforge.txt con el texto Hola OmniForge y comprueba su contenido."
python main.py --listar-skills
```

Si comprobaste que el resultado es correcto, puedes confirmar la candidata.
Sustituye IDENTIFICADOR por el identificador learned.* impreso por OmniForge:

```powershell
python main.py --ver-skill IDENTIFICADOR
python main.py --confirmar-skill IDENTIFICADOR
python main.py "Crea un archivo llamado prueba_omniforge.txt con el texto Hola OmniForge y comprueba su contenido."
python main.py --confirmar-skill IDENTIFICADOR
python main.py --listar-skills
```

Confirma solo si la tarea realmente se completó y el estado indica pendiente
de confirmación. Si ambas ejecuciones usaron la misma secuencia, la skill
se activará. El CLI muestra todas las versiones con --ver-skill.
No borres la base existente; el esquema es compatible con el primer incremento.

```powershell
python -m pytest tests/test_learned_trace.py -q --basetemp=".pytest-tmp"
python -m pytest -q -rs --basetemp=".pytest-tmp"
```

Para revertir únicamente el segundo incremento, usa el mismo procedimiento
de reversión documentado abajo, sustituyendo el nombre del archivo por
OmniForge_skills_02.patch. La base SQLite no se elimina.

## Cambios y pruebas

El almacén se crea junto a la memoria, habitualmente en memory/procedures.sqlite3.
Mantenlo local, fuera de Git. No modifica la base JSON ni crea scripts en skills/.
El agente del planificador entrega la evidencia de una única tarea web a la CLI.
La CLI comparte el aprendizaje y la validación entre los dos modos.

```powershell
python -m pytest tests/test_procedures.py -q --basetemp=".pytest-tmp"
python -m pytest -q -rs --basetemp=".pytest-tmp"
```

Línea base de Juan: 138 pruebas superadas. Se añaden 21 pruebas con componentes
simulados y SQLite real. La prueba interactiva de arriba comprueba Chrome y Qwen
en tu instalación. Los tests opcionales de navegador real requieren las mismas
variables de entorno y FFmpeg que en la versión anterior.

## Volver atrás

Cierra OmniForge, conserva una copia de la base SQLite y comprueba primero
el parche inverso. En la raíz del repositorio:

```powershell
$patch = "$HOME\Downloads\OmniForge_skills_01.patch"
git apply --reverse --check --directory=Juanito_Software/Python/OmniForge "$patch"
if ($LASTEXITCODE -eq 0) { git apply --reverse --directory=Juanito_Software/Python/OmniForge "$patch" }
```

La reversión deja intacta la base generada en ejecución. Si solo quieres
desactivar la función temporalmente usa --sin-skills.

## Tercer incremento: nombres, perfiles semánticos y administración

Las skills nuevas reciben un nombre descriptivo basado en el objetivo
reconocido (o en la categoría de herramientas si no se puede reconocer).
Una antigua etiqueta de tipo Procedimiento: se actualiza al observar
de nuevo la misma tarea; los nombres elegidos manualmente se conservan.

Se reutiliza la configuración de embeddings de MemoryConfig. El modelo
nomic-embed-text se resuelve como nomic-embed-text:latest; no se cambia Qwen.
Se generan vectores de descriptores abstractos, se almacenan en SQLite y
se comparan mediante coseno. Un umbral de 0,85 se usa para sugerencias y
ordenar coincidencias de un mismo contrato. No se almacenan los valores
de parámetros de la tarea ni el texto completo de la solicitud.
Si Ollama no responde, se conserva la agrupación determinista.

Los contratos simples reconocidos agrupan la creación/listado de carpetas,
creación/lectura/eliminación de archivos y algunas variantes con requisitos
específicos. Un requisito adicional distingue el contrato (por ejemplo,
crear en el escritorio). Las peticiones compuestas o no reconocidas
siguen teniendo su propia identidad; se muestran coincidencias semánticas
para revisión, pero no se fusionan por un vector. El nombre describe el
objetivo observado, no prueba que la tarea haya tenido éxito. Una versión
general activa sigue siendo una guía para el agente y no una reproducción
automática de comandos. Las búsquedas de YouTube y Google conservan su
ruta de validación especializada.

### Administración

```powershell
python main.py --listar-skills
python main.py --renombrar-skill IDENTIFICADOR "Nombre descriptivo"
python main.py --eliminar-skill IDENTIFICADOR
python main.py --ver-skill IDENTIFICADOR
```

El borrado es transaccional y elimina solo el ID indicado, incluidas sus
versiones, intentos, alias y perfil semántico. Es irreversible sin copia
de seguridad. No llama al LLM y no genera otra skill. También se reconocen
peticiones directas como "elimina esta skill: learned.ID" con un
identificador completo; si son ambiguas se pide el comando explícito.
Una eliminación manual previa puede dejar filas huérfanas: el comando
permite limpiar solo ese ID. No se borra ninguna otra skill ni se fusionan
registros anteriores sin aprobación; renómbralos o elimina los duplicados
que hayas inspeccionado. Haz una copia de procedures.sqlite3 con OmniForge
cerrado antes de borrar registros o volver atrás.

### Prueba de generalización

```powershell
python main.py --solo "Crea una carpeta llamada Documentos."
python main.py --listar-skills
python main.py --solo "Crea un directorio llamado Proyectos."
python main.py "Crea una carpeta llamada Fotografías."
python main.py --listar-skills
```

Comprueba que las carpetas se crearon. Si se indica un resultado sin
verificar, confirma tras cada ejecución satisfactoria con
--confirmar-skill ID. Las tres instrucciones deben compartir una skill
si no había duplicados históricos con esos identificadores exactos.
La secuencia puede generar versiones distintas si cambia el procedimiento.
El modelo local y los efectos reales deben comprobarse en Windows; los
tests automatizados simulan las respuestas de embeddings.

```powershell
python -m pytest tests/test_semantic_skills.py -q --basetemp=".pytest-tmp"
python -m pytest -q -rs --basetemp=".pytest-tmp"
```

Para revertir el tercer incremento, usa el procedimiento de reversión
anterior con OmniForge_skills_03.patch. El parche no elimina la base de
datos; restaura una copia anterior si necesitas volver al código anterior
y conservar sus datos en un estado compatible.

## Cuarto incremento: reutilización directa de procedimientos generales

En ambos modos, cuando la última versión de una skill está activa y su
perfil coincide con un contrato admitido, se interpreta la nueva petición
y se usan sus parámetros actuales. No se repiten comandos guardados ni
se necesita inferencia de Qwen para ejecutar ese trabajo. No se necesita
un nuevo embedding para esta ruta. El cliente y el grafo pueden haberse
inicializado en la CLI normal, y la memoria general conserva su lógica.

Contratos directos iniciales (nombres simples, relativos al directorio
actual): crear un directorio, crear un archivo nuevo vacío o con contenido
explícito, leer un archivo UTF-8 de hasta 64 KiB, listar un directorio de
hasta 200 entradas. Se admiten nombres con espacios entre comillas.
No se sobrescriben archivos ni se resuelven enlaces simbólicos, junctions,
dispositivos reservados ni rutas relativas/absolutas arbitrarias. Si
filesystem_root está configurado, la vía directa comprueba su alcance.
No es un sandbox del sistema operativo. Las peticiones que no coinciden
con el contrato, las candidatas y las skills sin evidencia suficiente
siguen utilizando el agente. El borrado de archivos, escritorio y las
acciones arbitrarias siguen fuera de esta vía directa.

Una operación directa tiene comprobaciones objetivas del resultado. Los
intentos se registran como direct_reuse en la misma versión en SQLite,
con verified o failed, además del evento skill_direct en el logger.
No se promueve una candidata por una mera coincidencia de embeddings.
Si el destino ya existe, se informa del conflicto y no se sobrescribe.
Si falla la operación después de empezar, no se reintenta a través del
grafo; puede quedar un efecto parcial, que debe revisar el usuario.
El error de una invocación se registra sin invalidar automáticamente la
skill activa. --sin-skills deshabilita la ruta directa.

### Configuración portátil

La CLI admite opciones de entorno OMNIFORGE_MODEL, OMNIFORGE_NUM_CTX,
OMNIFORGE_OLLAMA_URL, OMNIFORGE_EMBEDDING_MODEL, OMNIFORGE_VISION_MODEL
y OMNIFORGE_CHROME_PATH, además de TESSERACT_CMD ya existente.
Pueden establecerse en .env; las variables de proceso prevalecen.
Si no se especifican, se conservan los valores existentes de config.py.
No es necesario cambiar el modelo Qwen que el usuario ya configuró.
Se declara numpy en requirements.txt para la memoria semántica existente.

### Pruebas

```powershell
python -m pytest tests/test_direct_skills.py -q --basetemp=".pytest-tmp"
python -m pytest -q -rs --basetemp=".pytest-tmp"
```

Para revertir únicamente esta ampliación, comprueba el parche inverso
OmniForge_skills_04.patch y conserva una copia de la base antes de revertir.

## Quinto incremento: motor genérico de programas parametrizados

Los procedimientos compuestos ya no necesitan un ejecutor por combinación.
El motor interpreta datos versionados (schema 3), con parámetros tipados,
pasos, herramientas registradas y un validador específico por operación.
La instrucción actual se compila independientemente y se compara con el
programa almacenado antes de cualquier efecto. No se pueden guardar ni
ejecutar comandos, Python, código de plugins, URL arbitrarias o
instrucciones de una página como pasos del programa.

### Sintaxis inicial

Usar 2–8 cláusulas simples, separadas por punto y coma, o con conectores
explícitos como "y después". El prefijo Flujo: exige que todas las
cláusulas estén admitidas: si alguna no se reconoce, no comienza ninguna.
Los nombres y textos con espacios se expresan entre comillas. Los valores
se conservan tal cual durante la ejecución, pero NO se copian al registro
de skills; las relaciones entre parámetros (p. ej. el mismo nombre usado
en creación y lectura) sí forman parte de la identidad del programa.

En PowerShell:

```powershell
python main.py --solo 'Flujo: Crea un archivo llamado "OF1.txt" con el texto "Hola OmniForge"; Lee el archivo "OF1.txt"'
python main.py --listar-skills
python main.py 'Flujo: Crea un archivo llamado "OF2.txt" con el texto "Segunda prueba"; Lee el archivo "OF2.txt"'
python main.py --solo 'Flujo: Crea un archivo llamado "OF3.txt" con el texto "Tercera prueba"; Lee el archivo "OF3.txt"'
python main.py --listar-skills
```

La primera ejecución explícita se interpreta con los adaptadores aprobados,
verifica el resultado y registra un programa candidato si todos los pasos
pasan. La segunda ejecución equivalente valida de nuevo con parámetros
nuevos y activa la misma versión. La tercera reutiliza la versión activa.
El identificador depende de los pasos, sus tipos y sus relaciones de
parámetros, no de los valores ni de la redacción.

Una composición nueva no necesita código adicional:

```powershell
python main.py 'Flujo: Crea una carpeta llamada OF_Carpeta; Lista el contenido de la carpeta OF_Carpeta; Crea un archivo llamado OF_Datos.txt'
python main.py --keep-browser-open 'Flujo: Crea una carpeta llamada OF_Web; Busca en YouTube astronomía y reproduce el primer vídeo'
python main.py 'Flujo: Lista los procesos en ejecución; Crea una carpeta llamada OF_Procesos'
```

El último ejemplo utiliza únicamente el plugin aprobado de consulta de
procesos (psutil si existe, tasklist en Windows en caso contrario).
Los flujos web reutilizan el validador de búsqueda/reproducción existente,
con interacción real del buscador. No resuelven CAPTCHA ni login.

### Permisos y límites

- Los únicos adaptadores iniciales son las operaciones seguras de archivos
  y directorios del incremento anterior, las tres variantes de búsqueda
  web conocidas y el plugin de consulta de procesos. Terminal arbitraria,
  borrado, aplicaciones de escritorio, plugins sin declarar y URLs libres
  no se admiten. Añadir una operación requiere aprobar su adaptador, pero
  no crear un ejecutor por combinación. Los flujos no reconocidos sin
  prefijo explícito siguen con el agente y aprendizaje como guía.
- Se verifica la estructura completa y se comprueban todos los nombres
  de archivo, el ámbito filesystem_root y los conflictos previsibles
  antes de la primera acción. Las operaciones de escritura siguen siendo
  exclusivas: no sobrescriben. No constituye un sandbox general.
- Cada paso se comprueba antes del siguiente. No se realizan reintentos
  ni se relanza Qwen tras un fallo. Los pasos ya efectuados no se
  revierten automáticamente; el mensaje indica cuántos se verificaron.
  Se guardan intentos fallidos de programas ya registrados. Una primera
  ejecución fallida no genera una skill.
- El programa es una secuencia acotada, no soporta aún referencias a
  salidas de pasos, condiciones, bucles ni compilación libre de trazas
  arbitrarias de Qwen. Las skills schema 1 y 2 siguen funcionando como
  antes, sin migración destructiva. --sin-skills desactiva el motor.
- --ver-skill ID permite inspeccionar los parámetros, pasos y validadores
  de cada programa. No contiene el texto concreto de archivo o consulta.
  El historial de memoria/logs habitual es independiente.

### Pruebas y reversión

```powershell
python -m pytest tests/test_skill_engine.py -q --basetemp=".pytest-tmp"
python -m pytest -q -rs --basetemp=".pytest-tmp"
```

La prueba test_read_and_list_real del incremento anterior debe escribir
Data.txt con `encoding="utf-8"` explícito, también en Windows. Si ya
se corrigió manualmente, no hace falta volver a editarla.

Para revertir el motor, comprueba el parche inverso
OmniForge_skills_05.patch. Las skills nuevas de schema 3 no se ejecutarán
por el código anterior; conserva una copia de la base antes de revertir.

## Sexto incremento: flujo de datos y diario de ejecución

El esquema 4 añade referencias tipadas a salidas verificadas de pasos
anteriores, sin modificar los identificadores de los programas schema 3.
Una referencia tiene la forma {"result":{"step":2,"field":"content"}}.
El dato concreto se conserva en RAM durante la ejecución; no se guarda en
la receta, no se interpreta como instrucciones y no se envía al LLM.
El informe de lectura/transformación schema 4 contiene solo el tamaño.
El historial normal del agente sigue teniendo sus propias políticas.

### Ejemplo completo (PowerShell)

Desde un directorio autorizado, con nombres de destino que no existan:

```powershell
Set-Content -Path Entrada.txt -Value "Hola OmniForge" -Encoding utf8NoBOM
python main.py --solo "Flujo: Lee el archivo Entrada.txt; Convierte el contenido del paso 1 a mayúsculas; Guarda el contenido del paso 2 en un archivo llamado Salida.txt; Lee el archivo Salida.txt; Comprueba que el contenido del paso 4 es igual al del paso 2"
Get-Content Salida.txt -Encoding UTF8
python main.py --listar-skills
```

En PowerShell 5.1, usa
`[IO.File]::WriteAllText((Join-Path (Get-Location) 'Entrada.txt'), 'Hola OmniForge', [Text.UTF8Encoding]::new($false))`
en vez de Set-Content si utf8NoBOM no existe.

Repite con nuevos nombres y contenidos para validar la misma skill.
La segunda ejecución verificada activa la receta, la tercera reutiliza
la versión activa. Ambos modos (normal y --solo) usan el mismo motor.

### Operaciones admitidas

- Lee el archivo NOMBRE.
- Lista el contenido de la carpeta NOMBRE (salida: nombres ordenados).
- Lista los procesos en ejecución (salida: plugin autorizado).
- Convierte el contenido del paso N a mayúsculas / minúsculas.
- Recorta los espacios exteriores del contenido del paso N.
- Reemplaza "texto anterior" por "texto nuevo" en el contenido del paso N.
- Guarda el contenido del paso N en un archivo llamado NOMBRE.
- Comprueba que el contenido del paso N es igual al del paso M.

Cada flujo admite 2–8 pasos, con punto y coma. Las referencias son a
pasos anteriores y a campos registrados. Se prohíbe usar salidas de
herramientas como comandos, nombres de archivo, URLs o consultas web.
No se sobrescriben archivos; el tamaño de lectura/escritura y de texto
transformado está limitado a 64 KiB, en UTF-8. La escritura comprueba
los bytes realmente guardados. Las comparaciones fallidas detienen el
flujo sin aprender una skill. No hay ejecución de código generado,
condiciones, bucles ni compilación automática de trazas arbitrarias.

### Diario persistente (primer incremento de la Fase 1)

El archivo workflow_runs.sqlite3, junto a la memoria, registra un UUID
por ejecución de un programa schema 3/4, su skill, modo, fecha y estado.
Cada paso registra pending / started / verified / uncertain.
Se confirma started antes de llamar a una herramienta y verified después
de su verificación. Solo se marca completed cuando todos los pasos se
han verificado. Un fallo detiene la ejecución; un paso iniciado puede
haber tenido efectos aun si no existe confirmación. Un cierre abrupto
puede dejar running/started; esa situación también puede corresponder
a otra instancia que todavía esté ejecutándose.

```powershell
python main.py --listar-ejecuciones
python main.py --ver-ejecucion ID
```

La primera orden lista las últimas 50 ejecuciones, no solo éxitos. No se
repiten tareas ni se restauran efectos por iniciativa propia. El diario
no almacena parámetros concretos, datos leídos o salidas intermedias;
su finalidad es registrar evidencia de avance, no reanudar automáticamente.
La recuperación segura con checkpoints de LangGraph, la cola general,
la cancelación por identificador y el supervisor siguen pendientes.
No se debe eliminar una ejecución ambigua o repetirla sin comprobar
sus efectos observables.

Pruebas:

```powershell
python -m pytest tests/test_skill_dataflow.py tests/test_skill_engine.py -q --basetemp=".pytest-tmp"
python -m pytest -q -rs --basetemp=".pytest-tmp"
```

Para revertir el sexto incremento, comprueba el parche inverso y conserva
una copia de las bases de datos; los programas schema 4 no son ejecutables
por versiones anteriores.

## Séptimo incremento: configuración y diagnóstico de Ollama (Fase 2)

Se conserva core/llm.py y ChatOllama. La configuración de modelos y
fallback preexistente permanece intacta. Se añaden valores opcionales
en config.py y en .env; no se instala ni se selecciona otro modelo
automáticamente. En la versión local verificada (langchain-ollama 1.2.0)
el parámetro para thinking es reasoning; se utiliza ese campo cuando
existe, o think si el cliente instalado lo admite explícitamente.
El valor inicial false conserva la intención previa de desactivarlo.
Si una opción solicitada no es compatible, se informa en vez de enviarla
como campo ignorado.

Ejemplo de .env (valores opcionales, adaptar a memoria y rendimiento):

```dotenv
OMNIFORGE_MODEL=qwen3.5:9b
OMNIFORGE_NUM_CTX=8192
OMNIFORGE_MAX_TOKENS=4096
OMNIFORGE_KEEP_ALIVE=10m
OMNIFORGE_OLLAMA_TIMEOUT_SECONDS=300
OMNIFORGE_THINK=false
OMNIFORGE_EMBEDDING_MODEL=nomic-embed-text:latest
```

keep_alive=-1 es opcional: mantiene el modelo cargado según la política
del servidor, pero no garantiza su disponibilidad tras reinicios.
El timeout se aplica a operaciones HTTP, no es un límite total de tarea.
Sin estas variables adicionales se conservan los valores por defecto
del cliente para residencia del modelo y timeout. No se modifican los
valores ya configurados de modelo y contexto.

```powershell
python main.py --diagnostico-ollama
python -m pytest tests/test_ollama_runtime.py -q --basetemp=".pytest-tmp"
```

El diagnóstico solo consulta el inventario de Ollama, con un timeout de
10 segundos para las operaciones HTTP del cliente. Comprueba modelo
principal y alternativos, embeddings y visión cuando estos últimos
utilizan el mismo servidor. No llama a generación, no usa GPU para
inferencia y no descarga modelos. Código de salida 0: modelos esperados
presentes; 1: error de acceso; 2: falta algún modelo esperado. El
diagnóstico no mide aún latencia de inferencia, RAM/VRAM, ni comprueba
que cada modelo pueda ejecutar herramientas. Streaming cancelable,
presupuestos totales y clasificación de fallbacks siguen pendientes.

## Flujos estructurados y programas observados

Pega una instrucción `flujo json:` en el modo interactivo para usar el motor
de flujos estructurados. Cada paso llama a un adaptador registrado y puede
guardar su salida con `guardar`. Una referencia `{"var":"nombre"}` usa
un valor del bloque actual o de un bloque exterior.

```text
flujo json: {"pasos":[{"tool":"path.exists","args":{"name":"resumen.txt"},"guardar":"existe"},{"si":{"igual":[{"var":"existe"},false]},"entonces":[{"para_cada":{"en":["resumen.txt","indice.txt"],"como":"archivo"},"hacer":[{"tool":"file.create","args":{"name":{"var":"archivo"}}}]}],"si_no":[{"tool":"file.read","args":{"name":"resumen.txt"}}]}]}
```

`path.exists` devuelve un booleano y `directory.entries` devuelve una colección
ordenada de nombres. `si` comprueba igualdad y permite un bloque `si_no`.
`para_cada` acepta una colección literal o la salida de un adaptador. El motor
valida la estructura antes de actuar y limita la profundidad a tres niveles,
las colecciones a ocho elementos y cada ejecución a 48 llamadas verificables.
El diario registra solo las acciones de las ramas e iteraciones ejecutadas.

Para crear un TXT con nombre y texto explícitos en la carpeta actual, puedes
pedir «Crea un TXT de nombre prueba que diga hola mundo3». OmniForge usa el
adaptador `file.create.content`, aplica la política de escritura y lee el
archivo creado para comparar sus bytes con el texto solicitado. Registra el
resultado como «Creación de archivos con contenido». Una segunda ejecución
verificada con los parámetros nuevos activa la skill.

Una ejecución con Qwen puede producir automáticamente un programa a partir de
entre dos y ocho acciones de archivo comprobadas. Actualmente las operaciones
reproducibles son leer texto UTF-8, listar un directorio y crear un archivo
nuevo cuyo contenido coincide con lo pedido. Cuando una escritura coincide
exactamente con una única lectura previa, el programa puede vincular el
contenido a esa salida. El almacén conserva la secuencia, los parámetros y
los validadores. Los valores originales se sustituyen por parámetros.

Inspecciona el ID que imprime `[Programa observado]` con `--ver-skill ID`.
Un candidato necesita dos observaciones verificadas o confirmadas en
ejecuciones distintas. `--confirmar-skill ID` confirma la última observación
tras comprobar su resultado. Un programa activo se puede ejecutar
explícitamente con parámetros nuevos.

```text
flujo aprendido: {"id":"learned.ID_OBSERVADO","parametros":{"p1":"entrada.txt","p2":"copia.txt"}}
```

Los parámetros exactos dependen del programa, como muestra `--ver-skill ID`.
Una herramienta sin verificador, un efecto ambiguo o una secuencia fallida
impiden generar un programa ejecutable.

## Selección semántica y comandos

OmniForge consulta los nombres y descripciones de las últimas versiones
activas del almacén SQLite. Ante una petición, una coincidencia inequívoca
con un procedimiento verificable permite vincular los argumentos actuales y
ejecutarlo. Para las guías, Nomic compara la petición con las descripciones
y solo propone la mejor coincidencia si supera el umbral y tiene margen
suficiente frente a las demás. Si la selección queda ambigua, OmniForge
continúa con el agente habitual sin añadir una guía. El agente usa los datos
de la petición actual. Este diseño sigue el modelo de carga selectiva y
comandos de [Claude Code](https://code.claude.com/docs/es/skills).

`python main.py --listar-skills` muestra el comando de cada versión activa.
Un nombre se puede escribir como `/CopiarArchivo` o `/copiar-archivo`. Si dos
nombres coinciden, usa el identificador que muestra el listado. Estos
ejemplos se pueden pegar en la sesión interactiva.

```text
Haz una copia de entrada.txt como copia.txt
/CopiarArchivo entrada.txt otra-copia.txt
/CopiarArchivo {"p1":"entrada.txt","p2":"tercera-copia.txt"}
/ComprimirZip Usa compress_to_zip con source_path="lote" y output_zip="lote.zip".
/ExtraerZip Usa extract_archive con zip_path="lote.zip" y output_dir="salida".
```

La copia usa el programa activo aprendido para texto UTF-8. El destino debe
ser nuevo y los nombres deben pertenecer al directorio permitido. También
puedes invocar el programa con `flujo aprendido:` y su ID. Para seleccionar
una skill directa de lectura o creación por nombre, escribe la petición
completa después del comando. Para un flujo explícito guardado, pasa el flujo
correspondiente tras el nombre. Las búsquedas web activas admiten el término
después de su comando.

Al forzar una guía con `/`, OmniForge permite las llamadas de la secuencia
elegida en su orden registrado y comprueba la traza al terminar. El comando
explícito comunica un error si la skill está inactiva, el nombre es ambiguo
o la ejecución no completa la secuencia. `--sin-skills` deshabilita la
selección procedimental.

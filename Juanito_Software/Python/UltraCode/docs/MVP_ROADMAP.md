# Hoja de ruta y criterios de aceptación

## Hito 0 · Preparación y contrato

**Estado: aprobado por el propietario en la conversación de desarrollo.** La inspección inicial encontró una carpeta vacía sin metadatos de Git. La estructura de arranque consta de `AGENTS.md`, `README.md` y los documentos de requisitos, hoja de ruta y compatibilidad en `docs/`. Se consultaron las referencias oficiales y se registraron versiones locales, ausencias y resultados parciales. La inicialización de Git queda pendiente.

## Hito 1 · Constitución y perfiles

**Estado: aprobado por el propietario en la conversación de desarrollo.** Consulta la [biblioteca canónica](../prompts/README.md) y la [evidencia local](test-reports/HITO_1.md).

## Hito 2 · Portabilidad y pruebas directas

**Estado: el propietario autorizó continuar a 0.2 sin ejecutar F2.** Consulta las [guías](../clients/README.md) y la [evidencia de 0.1](test-reports/HITO_2.md). Se priorizó la [prueba de lectura con UltraCode 0.2](test-reports/SCENE_READ_02.md).

## Entrega de 0.2

El propietario autorizó continuar el núcleo y la preparación del primer prototipo. Consulta el [manual desde cero](MANUAL_DE_USO.md) y el [estado verificado de cada capacidad](test-reports/VALIDACION_02.md). La demostración sobre el proyecto Unity permanece sujeta a revisión y aprobación del propietario en cada hito.

## Secuencia de entrega

| Hito | Entregable y dependencias | Evidencia para aceptar |
|---|---|---|
| **1 · Framework 0.1** | Constitución, registro de directores y especialistas, diez workflows, contratos de tarea/resultado y plantillas de visión, GDD, TDD, arte y música. Requiere aprobación de H0. | Revisar cobertura de §§ 4–7, selección de perfiles, procedencia de recursos y calidad de criterios. Usar encargos de varios géneros y cámaras, y verificar los casos de alcance S1. |
| **2 · Portabilidad 0.1** | Entradas nativas y manuales, ejemplos y matriz D/F. Requiere H1 y, para las pruebas reales, un proyecto Unity 3D desechable aprobado, Unity MCP configurado y clientes/modelos autorizados. | Atestiguar la carga de la misma fuente, hacer una lectura de escena comparable y verificar una mutación 3D autorizada contra el Editor. Registrar límites, evidencia y recomendación antes de 0.2. |
| **3 · Núcleo y CLI 0.2** | Paquete Python, contratos, gestor de proyectos, catálogo, ensamblado y persistencia local. Requiere H2 y aprobación para 0.2. | `init`, `status`, `doctor` y `prompt` operan localmente. Fixtures prueban rutas Windows y Unicode, validación, backup y recuperación inicial. |
| **4 · Adaptadores 0.2** | Interfaz común, tres adaptadores y diagnósticos. Requiere H3, documentación vigente y ayuda de cada versión disponible. | Fixtures de contrato para los tres clientes. C1–C3 repiten el escenario de H2 donde el entorno lo permita. Pruebas de eventos parciales, errores, timeout y cancelación. |
| **5 · Ejecución por hitos 0.2** | Grafo, estados, locks, límites, revisiones y recuperación, checkpoints y operaciones comunes entre CLI y menú. Requiere H4. | E2E local con ejecutables simulados desde alta hasta revisión, aprobación y reanudación. Dependientes bloqueados tras fallo. Éxito del proceso sujeto a evidencia. Cambio de cliente conserva progreso. Reconciliación previa a repetir una mutación. |
| **6 · Validación y entrega 0.2** | Quality Gates, guía de instalación, informe diferencial y defectos conocidos. Requiere H5. | Ejecutar pytest, lint, tipos, empaquetado y smoke test de CLI. Demostración Unity 3D autorizada con evidencia del cambio, compilación y regresión. Verificar también los dos sentidos del control de alcance S1. |

Al cerrar cada hito, entregar cambios, comandos reproducibles, resultados y defectos priorizados P0–P4, riesgos abiertos, decisiones y acción siguiente. Mantener el trabajo independiente con fixtures dentro del hito autorizado si una integración falta.

## Metodología

- **0.1, análisis estático y manual.** Comprobar registro, rutas, referencias internas, cobertura de perfiles, workflows y contratos. S1 prueba rechazo de producción 2D/2.5D y aceptación de un mundo 3D ortográfico con HUD o sprites auxiliares.
- **0.2, ejecución local predeterminada.** pytest para unidad, integración y E2E con proyectos fixture y procesos simulados. Cubrir estado inválido, errores de escritura, locks, cancelación, cambio de proveedor y recuperación tras un efecto incierto. CI sin credenciales ni modelos reales.
- **Prueba real opt-in.** Usar «Mining Lab» en una copia autorizada con baseline Git y escena controlada. Ejecutar sesiones nuevas y secuenciales con el mismo prompt y criterios. Registrar versión, configuración sin secretos, modelo, hash, tiempo, uso conocido, estado de Git y evidencia del Editor. Dar primero prioridad a la lectura. Autorizar operaciones de escritura por separado y comprobar los efectos tras cada ejecución.
- **Resultados.** Usar PASS, FAIL, SKIPPED, BLOCKED o NOT_RUN por prueba. Conservar evidencia reproducible sin credenciales. Informar por separado los resultados de UltraCode y Unity.

## Riesgos y dependencias abiertas

| Riesgo | Control y momento |
|---|---|
| Cliente detectado sin modelo, sesión o MCP probado. Claude Code sin binario localizado. | En H2, verificar cliente por cliente desde el proyecto autorizado. Confirmar instalación de Claude Code o registrar su caso bloqueado. |
| Diferencias de versión, modelo y permisos confunden los resultados. | Mantener versiones, escena y permisos equivalentes. Comparar el mismo modelo si está disponible y registrar divergencias. |
| La documentación del plugin indica rutas sin espacios. | Para H2, pedir una ruta de fixture sin espacios. Probar soporte de la CLI para espacios y Unicode en fixtures locales separados en 0.2. [Guía de Unity MCP](https://github.com/IvanMurzak/Unity-MCP/wiki/Installation-Guide) |
| Una conexión MCP puede operar sobre otra instancia o conservar efectos tras un error. | Verificar identidad y permisos antes de escribir. Tras cancelación o error incierto, reconciliar proceso, editor y artefactos antes de otra mutación. |
| Eventos y wrappers Windows pueden diferir de la documentación. | Contrastar la ayuda instalada en H4, evitar interpolación de shell y probar stdout, stderr, codificación y cancelación. |
| Coste, capturas, escucha o pruebas pueden quedar fuera de observación. | Pedir autorización para inferencia con coste desconocido. Registrar las capacidades ausentes y dejar criterios obligatorios bloqueados si falta evidencia. |

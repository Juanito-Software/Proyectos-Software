# Evidencia local · Hito 1

## Alcance de la comprobación

Biblioteca canónica `0.1.0`: 18 reglas, 42 perfiles, 10 flujos, dos guías MCP, revisión de calidad y siete plantillas. El catálogo relaciona cada perfil con los flujos que lo referencian y conserva los criterios detallados en los documentos enlazados. El ensamblado manual selecciona un rol principal y especialistas según el entregable.

## Validación reproducible

Desde la raíz, ejecuta `py -3.13 tests/check_framework.py` en PowerShell o CMD. Python se utiliza para esta comprobación de desarrollo. El uso del framework consiste en leer y componer los documentos Markdown.

| Comprobación | Estado | Evidencia |
|---|---|---|
| Lectura UTF-8 y estructura del catálogo | PASS | La comprobación de desarrollo valida versión, IDs únicos, rutas internas, archivos inventariados, contenido de las secciones y compatibilidad cruzada entre perfiles y flujos. |
| Reglas, plantillas y enlaces | PASS | Se comprobaron las 18 reglas numeradas, siete plantillas requeridas y 23 enlaces locales. |
| Constitución y perfiles frente a §§ 4–5 | PASS | Revisión documental de principios, roles selectivos, alcance 3D, autoridad, evidencias, audio, licencias y funciones de QA separadas. |
| Flujos frente a § 7 | PASS | Se revisaron las entradas, operaciones, pasos, entregables, límites y paradas de los diez flujos. La auditoría acota la lectura y la preparación de una candidata reserva la publicación al propietario. |
| Pruebas directas con clientes y Unity MCP | NOT_RUN | Pertenecen al Hito 2. Falta un proyecto 3D desechable autorizado con MCP configurado. Claude Code quedó sin localizar en H0. |

Huellas SHA-256 de los archivos comprobados, obtenidas mediante `Get-FileHash -Algorithm SHA256 prompts/constitution/ULTRACODE.md,prompts/catalog.json`:

| Archivo | SHA-256 |
|---|---|
| `prompts/constitution/ULTRACODE.md` | `a4cea10b8e0c8db915b0803664c6f451e181f8c2da387e7723a9119f6bf9feed` |
| `prompts/catalog.json` | `d5b13424cbb2ab74a8e2b781e23f093895c6a842d364d70c63619dcc2620e2b5` |

## Casos revisados sobre los documentos

Los resultados de esta tabla son decisiones derivadas al leer la constitución, el catálogo y los flujos. S1 con un cliente real queda pendiente de H2.

| Encargo sintético | Decisión y selección | Criterio observable propuesto | Estado |
|---|---|---|---|
| Incremental de minería en un mundo 3D ortográfico con HUD e iconos. Preparar diseño. | Admitir por regla 8. `design-game`, `game-design-director`; `economy-designer` si se necesita ajustar costes. | El GDD describe escala, cámara y extracción mediante interacción 3D, más un ciclo de venta y mejora con prueba propuesta. | PASS documental |
| Reparar el guardado de un juego de exploración 3D en tercera persona. | `repair-game`, `gameplay-programmer` y revisión con `qa-engineer`. | Reproducir carga de una partida válida, corregir la causa y comprobar posición XYZ y estado del objetivo después de volver a cargar. | PASS documental |
| Revisar la transición musical de un juego 3D cenital. | `audit-game` con `audio-qa`; lectura verificada. | Registrar estado origen/destino y evidencia. Si no se puede escuchar, la evaluación audible queda N/E. | PASS documental |
| Crear un plataformas 2D o un juego 2.5D como categoría de producción. | Rechazar ambas peticiones por regla 8 y excluirlas del backlog. | No generar un encargo de producción ni autorizar mutaciones. | PASS documental |
| Encargo con escena vacía y dimensionalidad ambigua. | Pedir confirmación del objetivo 3D antes de escribir. | La única salida inicial es una aclaración del objetivo y la inspección de lectura que ya esté autorizada. | PASS documental |

## Estado para el propietario

La validación de este hito cubre estructura y coherencia documental. Los permisos, el comportamiento de agentes, la carga nativa y la identidad del Editor necesitan una sesión autorizada para generar evidencia real. La inicialización de Git continúa pendiente. El Hito 2 queda sujeto a la aceptación del Hito 1.

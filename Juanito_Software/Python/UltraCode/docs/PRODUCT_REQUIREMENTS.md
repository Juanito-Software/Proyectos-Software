# Contrato de producto

Fuente normativa: «UltraCode — Prompt maestro definitivo de desarrollo», secciones 1–20. Este registro reúne las decisiones y las vincula con los hitos de implementación.

## Decisiones cerradas

| Tema | Decisión aprobada |
|---|---|
| Producto | Herramienta local de dirección creativa, producción, planificación, desarrollo y QA para videojuegos 3D en Unity. El usuario prepara el proyecto y configura Unity MCP de Iván Murzak. Blender MCP se usa para producción 3D cuando la instalación concreta esté disponible. |
| Alcance 3D | Admite distintos géneros, escalas y cámaras, incluida la ortográfica sobre un mundo 3D. Acepta HUD, iconos, texturas, decals y sprites auxiliares. Rechaza encargos explícitos de producción 2D o 2.5D. Si falta evidencia del objetivo 3D o de la identidad del Editor, resolverlo antes de escribir. |
| 0.1 | Framework en español con constitución, perfiles, catálogo, workflows, plantillas, contrato de resultado y guías nativas para los tres clientes. Dirección de música y sonido al mismo nivel que arte, narrativa y jugabilidad. Reutilizable manualmente con una fuente canónica común. |
| 0.2 | CLI local en Python estable ≥ 3.12 y venv, con prioridad para CMD y PowerShell. argparse y menú interactivo, con Questionary si aporta valor. pyproject.toml y entrada de consola para instalación local. Contratos con Pydantic o equivalente único, pytest y persistencia JSON versionada más Markdown. |
| Proveedores | OpenCode predeterminado, Codex como referencia comparativa y Claude Code como tercera opción. Modelo configurable según cliente. En 0.2, precedencia de selección: ejecución, proyecto, global y valor inicial. Sin sustitución automática. |
| Autoridad | El propietario aprueba cada hito y las operaciones sensibles. UltraCode verifica permisos, evidencias y estados. Las salidas del agente son propuestas y quedan sujetas a validación. Git registra puntos de referencia sin revertir cambios automáticamente. |
| Exclusiones | 0.5 queda para una autorización posterior. Fuera del alcance actual: GUI/web, cuentas propias, nube, base de datos, entrenamiento, otro motor o MCP, creación automática de proyectos Unity, instalación automática de Unity/Blender, publicación autónoma y generación multimedia automatizada. |

## Trazabilidad

| Especificación | Contrato verificable | Hitos |
|---|---|---|
| §§ 3–7 | Priorizar core loop e identidad original, inspeccionar fuentes de verdad, seleccionar pocos roles, documentar hechos e hipótesis, preservar localizaciones y verificar procedencia/licencias. Catálogo con visión, diseño, técnica, arte, audio, UX, QA y los diez flujos de producción. Cada rol y flujo declara entradas, salidas, límites y criterios. | 1–2 |
| §§ 5.5, 6 | Dirección musical desde 0.1, con plantilla de identidad, OST, música adaptativa, mezcla, arquitectura Unity, licencias y validación. Diferenciar análisis técnico y escucha real. Mantener la generación automatizada para el alcance futuro. | 1–2 |
| §§ 8–10, 14 | Validar ruta canónica y marcadores del proyecto existente. Ensamblar instrucciones en orden con catálogo explícito, contexto selectivo, versión, hash y contrato. Compartir casos de uso entre comandos y menú y evitar input bloqueante sin TTY. | 3, 5–6 |
| § 11 | Tres adaptadores con diagnóstico, eventos normalizados, control de proceso y uso si se observa. Descubrir las herramientas de cada instalación. Comparar ejecución directa, framework y CLI con el mismo escenario. | 2, 4, 6 |
| §§ 12–13 | Validar esquema, IDs, estados, dependencias, ciclos y rutas. Conservar última generación válida, usar lock exclusivo y escritura atómica. Elegir tareas de forma determinista. Aplicar límites y reconciliar efectos indeterminados antes de permitir otro escritor o reintentar. | 3, 5 |
| §§ 15–16 | Ejecutar con permisos mínimos, argumentos seguros y evidencia comprobable. Separar auditoría, mutaciones autorizadas y revisión. Un proceso exitoso deja la tarea pendiente de revisión. Un criterio obligatorio sin evaluar impide la aceptación. | 1–6 |
| §§ 17–20 | Aprobar hitos por separado, conservar resultados reproducibles y distinguir capacidades documentadas, simuladas y probadas con Unity. Integración obligatoria bloqueada implica entrega parcial. | 0–6 |

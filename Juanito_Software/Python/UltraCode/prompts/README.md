# UltraCode 0.1 · Framework canónico

1. Verifica que el encargo corresponde a un videojuego 3D de Unity. Aplica la [constitución](constitution/ULTRACODE.md) antes de elegir un flujo.
2. Usa el [catálogo](catalog.json) para elegir un flujo y un perfil principal. Agrega un especialista si un entregable o criterio lo requiere. Reserva QA para una revisión diferenciada de la implementación.
3. Ensambla en este orden: constitución y reglas de [QA](QUALITY_REVIEW.md) pertinentes, perfiles seleccionados, flujo, visión y restricciones, contexto relevante, [tarea](../templates/TASK.md) y criterios, capacidades observadas y [resultado](../templates/RESULT.md). Agrega las instrucciones de [Unity MCP](integrations/unity-mcp.md) o [Blender MCP](integrations/blender-mcp.md) a las capacidades cuando intervengan. Usa extractos mínimos e identifica las fuentes.
4. Conserva la versión del catálogo, los IDs, las rutas de fuentes y el prompt exacto si se puede retener de forma segura. Para comparar copias guardadas con la misma codificación y saltos de línea, calcula su SHA-256 con `Get-FileHash -Algorithm SHA256 -LiteralPath 'prompt.md'`. Identifica cualquier diferencia de contexto del cliente.
5. Aplica la [revisión de calidad](QUALITY_REVIEW.md) a las evidencias y registra la decisión del propietario antes de continuar con un hito dependiente.

El catálogo enlaza perfiles y flujos por ID estable. La lista de flujos de cada perfil se deriva de las referencias de rol de los flujos. Cada archivo enlazado especifica capacidades, entradas, entregables, límites y criterios. Las plantillas son editables y deben conservar las fuentes de verdad de cada juego.

- [Visión](../templates/GAME_VISION.md)
- [Diseño de juego](../templates/GAME_DESIGN_DOCUMENT.md)
- [Diseño técnico](../templates/TECHNICAL_DESIGN_DOCUMENT.md)
- [Dirección de arte](../templates/ART_DIRECTION_DOCUMENT.md)
- [Diseño musical](../templates/MUSIC_DESIGN_DOCUMENT.md)

La versión 0.1 se puede componer y leer como texto. Las reglas de escritura y los límites efectivos dependen de permisos del cliente y del MCP, más la supervisión cuando corresponda.

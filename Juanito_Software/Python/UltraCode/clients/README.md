# Carga de UltraCode 0.1

- [OpenCode](opencode/README.md), cliente predeterminado.
- [Codex](codex/README.md), cliente de referencia para diagnóstico.
- [Claude Code](claude-code/README.md), tercera opción.

## Carga manual reproducible

1. Selecciona fuentes con el [framework canónico](../prompts/README.md). Para el ensayo F de lectura, sigue el [ejemplo diferencial](../examples/UNITY_READ.md), con la misma selección y orden en cada cliente.
2. Ensambla en un único documento UTF-8 fuera del proyecto Unity y registra su SHA-256 mediante `Get-FileHash -Algorithm SHA256 -LiteralPath 'prompt.md'`. Conserva el texto y su huella solo si el contenido puede retenerse de forma segura.
3. Abre una sesión nueva en la carpeta autorizada. Pega el mismo texto como mensaje inicial en cualquiera de los tres clientes. Registra el modo real de carga, versión, modelo y diferencias de instrucciones del cliente. Mantén equivalentes los permisos efectivos del ensayo.
4. Antes de usar MCP, solicita que el cliente devuelva el texto de control definido en el ejemplo. Compáralo con el archivo local. La respuesta verifica que el agente leyó ese control; el hash identifica el documento local preparado. Registra por separado el diagnóstico MCP y el resultado del Editor.

Las guías nativas permiten referenciar las mismas fuentes. Usa una sesión nueva y revisa instrucciones preexistentes y límites de contexto. Evita combinar una copia íntegra del prompt con la carga nativa de esas mismas fuentes en el mismo ensayo.

# Cargar UltraCode en Claude Code

## Carga nativa

Claude Code admite importaciones `@ruta` en `CLAUDE.md`. En la raíz de un entorno de ensayo autorizado que contenga una copia del framework, usa rutas relativas al archivo que importa. Por ejemplo, con ese archivo junto a la carpeta `prompts`:

```markdown
@prompts/constitution/ULTRACODE.md
@prompts/specialists/qa/qa-engineer.md
@prompts/workflows/audit-game.md
```

Si las fuentes quedan fuera del directorio de trabajo, revisa las rutas y el diálogo de aprobación de importaciones externas que pueda aparecer. Inicia `claude`; revisa las fuentes cargadas con `/memory` y añade el resto del encargo en el primer mensaje. La [carga manual](../README.md) sirve para usar el mismo texto en la comparación sin crear archivos en el proyecto Unity.

## Diagnóstico local

Si se dispone de la CLI, consulta `claude --version` y `claude --help`. Para la integración usa la configuración MCP efectiva de la sesión y revisa el estado mediante `/mcp`. Ejecuta el [caso de lectura](../../examples/UNITY_READ.md) después de confirmar el proyecto, los permisos y la autorización.

Fuentes oficiales. [Archivos e importaciones](https://code.claude.com/docs/en/memory), [MCP](https://code.claude.com/docs/en/mcp), [CLI](https://code.claude.com/docs/en/cli-reference).

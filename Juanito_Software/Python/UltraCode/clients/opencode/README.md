# Cargar UltraCode en OpenCode

## Carga nativa

OpenCode descubre `AGENTS.md` y admite rutas de archivos en `instructions` de `opencode.json` o `opencode.jsonc`. En una carpeta de prueba autorizada, integra un bloque como el siguiente en la configuración existente. Sustituye la raíz si el framework está en otra ubicación. Las tres rutas seleccionan la constitución, un perfil y un flujo.

```json
{
  "instructions": [
    "D:/Proyectos/UltraCode/prompts/constitution/ULTRACODE.md",
    "D:/Proyectos/UltraCode/prompts/specialists/qa/qa-engineer.md",
    "D:/Proyectos/UltraCode/prompts/workflows/audit-game.md"
  ]
}
```

Inicia `opencode` en la carpeta del ensayo. Proporciona el resto de secciones en el primer mensaje siguiendo el orden canónico. Para comparar exactamente el mismo prompt entre clientes, usa la [carga manual](../README.md) y el [caso de lectura](../../examples/UNITY_READ.md).

## Diagnóstico local

`opencode --version` y `opencode run --help` permiten verificar la CLI. `opencode mcp list` puede intentar alcanzar los servidores configurados, por lo que corresponde al diagnóstico autorizado. Confirma conexión y operación por separado.

Fuentes oficiales. [Instrucciones](https://opencode.ai/docs/instructions/), [MCP](https://opencode.ai/docs/mcp-servers/).

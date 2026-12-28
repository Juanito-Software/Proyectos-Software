# Cargar UltraCode en Codex

## Carga nativa

En una carpeta de ensayo donde se autoricen instrucciones de proyecto, `AGENTS.md` puede pedir a Codex que lea rutas canónicas explícitas. Integra un bloque como el siguiente con las instrucciones existentes. Si existe `AGENTS.override.md`, revisa cuál es el archivo efectivo. La referencia instruye una lectura de archivo durante la sesión, así que verifica que Codex tenga acceso a esas rutas.

```markdown
Lee estos archivos autorizados en este orden antes de resolver el encargo:

1. D:/Proyectos/UltraCode/prompts/constitution/ULTRACODE.md
2. D:/Proyectos/UltraCode/prompts/specialists/qa/qa-engineer.md
3. D:/Proyectos/UltraCode/prompts/workflows/audit-game.md

Continúa con el contexto, criterios, herramientas y contrato de resultado del encargo.
```

Abre el proyecto local desde Codex Desktop o inicia `codex` en la carpeta del ensayo. Para evitar editar el proyecto y comparar el mismo texto, usa la [carga manual](../README.md). La prueba F requiere comprobar fuentes y texto de control según el [ejemplo diferencial](../../examples/UNITY_READ.md). [Documentación de AGENTS.md](https://learn.chatgpt.com/docs/agent-configuration/agents-md)

## Conectar el Unity MCP existente

1. Abre el proyecto correcto en Unity y confirma en **Window → AI Game Dev** que el plugin está conectado. Identifica el transporte y la configuración para el cliente AI. Si tu versión ofrece el perfil de Codex, revisa el destino de **Configure MCP** antes de aplicarlo. La acción escribe configuración de agente. [Guía del plugin](https://github.com/IvanMurzak/Unity-MCP/wiki/Getting-Started)
2. Si el servidor usa **Streamable HTTP**, agrega en **Codex Desktop → Settings → MCP servers → Add server** un servidor, por ejemplo `unity-mcp`, y usa la URL exacta del cliente AI. Si usa **STDIO**, selecciona ese transporte y conserva el comando y argumentos emitidos por el plugin. Usa el modo de autenticación ya configurado y mantén los secretos fuera del chat. [Configuración de Codex](https://learn.chatgpt.com/docs/extend/mcp?surface=cli), [Transportes del plugin](https://github.com/IvanMurzak/Unity-MCP/wiki/Server-Setup)
3. Guarda y reinicia Codex. Comprueba el servidor con `/mcp` en una sesión nueva de Desktop o la TUI. En la CLI, `codex mcp list` muestra el inventario de configuración, incluso si el Editor está cerrado. Para una URL HTTP sin credenciales que ya esté aprobada para registrarse en el host, la ayuda local confirma `codex mcp add unity-mcp --url '<URL exacta>'`. [Guía MCP de Codex](https://learn.chatgpt.com/docs/extend/mcp?surface=cli)
4. Antes de consultar la escena real, confirma su ruta, el ámbito autorizado y las herramientas de lectura. Para la primera prueba elige solo la operación comprobada que identifica la instancia y lee el nombre de la escena activa, con permisos efectivos o supervisión de esa llamada. Verifica el resultado en el Editor y registra evidencia. Si no puedes comprobar que la operación es de lectura, pausa.

Para registrar pruebas comparativas evita una conexión global si basta una configuración limitada al proyecto autorizado y confiable. No se debe cambiar el transporte o habilitar herramientas del Editor solo para ejecutar la prueba.

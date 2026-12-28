# UltraCode 0.2 · lectura de la escena activa

El propietario autorizó omitir F2 y comenzar 0.2 por una prueba de integración mediante Codex. La prueba ejercita `ultracode run --provider codex --task active-scene`. Lee la configuración seleccionada del proyecto, inicia Codex con un contexto temporal, solicita a Unity MCP 2.3.0 la tabla de escenas cargadas y valida el resultado contra los eventos de herramientas. La credencial se transmite en el entorno del proceso. Los diagnósticos omiten el tráfico bruto y los encabezados.

Se admite el escenario con exactamente una escena cargada. El adaptador de escenas de la versión inspeccionada expone nombre, ruta y estado de carga, pero la tabla consultada carece de indicador de escena activa para distinguir entre escenas aditivas. UltraCode bloquea ese caso. La prueba está acotada al endpoint de proyecto HTTPS de AI Game Dev y a herramientas documentadas de lectura; el Editor debe estar conectado.

| Comprobación | Resultado |
|---|---|
| Pruebas locales | PASS · Ocho pruebas con un proceso simulado, evidencia verificable, restricción de credenciales, herramientas y caso de varias escenas. |
| CLI y empaquetado local | PASS · Ayuda de `run` en Python 3.13. Se construyó una wheel temporal de `ultracode-0.2.0a1` con el punto de entrada `ultracode`. |
| Primer intento en el ejecutor aislado | BLOCKED · Codex no pudo abrir su estado local. La comparación de archivos de Unity dio cero cambios. |
| Primera ejecución autorizada con acceso al host | Resultado sin escena verificada. Se compararon 163 archivos de `Assets`, `Packages`, `ProjectSettings` y `.codex`. Cero archivos creados, modificados o eliminados en las carpetas comprobadas. |
| Segunda ejecución autorizada, con el Editor abierto | PASS · Código de salida 0. Codex y Unity MCP devolvieron `SampleScene` (`Assets/Scenes/SampleScene.unity`) mediante `rql-query` del servidor `ai-game-developer`. Se repitió la comparación de 163 archivos con cero cambios en las carpetas comprobadas. |

El comando real se ejecutó desde el código fuente con Python 3.13 y Codex CLI 0.177.4, usando la credencial regenerada del proyecto. La CLI requiere permiso para usar el estado y la red de Codex en el host, con independencia del sandbox de solo lectura de la sesión que realiza la consulta.

Referencias. [Codex no interactivo](https://learn.chatgpt.com/docs/non-interactive-mode), [permisos por herramienta MCP en Codex](https://learn.chatgpt.com/docs/extend/mcp?surface=cli), [herramientas Unity MCP](https://github.com/IvanMurzak/Unity-MCP/wiki/AI-Tools-Reference).

## Verificación con Codex CLI independiente · 28/12/2026

Se ejecutó `codex.exe` 0.177.4 de la instalación independiente de npm desde PowerShell, con inicio de sesión confirmado mediante `codex login status`. El comando `codex mcp list` detectó `ai-game-developer` habilitado. El inventario por sí solo acredita configuración.

| Ejecución | Evidencia |
|---|---|
| `ultracode run --provider codex --task active-scene --project D:/misJuegos/Proyecto --allow-unknown-cost --json` con el binario nativo de npm | PASS · Salida 0. `rql-query` devolvió `SampleScene` y `Assets/Scenes/SampleScene.unity`. La comparación SHA-256 de los 163 archivos de `Assets`, `Packages`, `ProjectSettings` y `.codex` encontró cero cambios. |
| `codex exec` ejecutado directamente desde la raíz de Unity | PASS · Salida 0 y el mismo resultado de `ai-game-developer / rql-query`. La sesión era efímera y de solo lectura, con solo `rql-schema` y `rql-query` permitidos. Se aisló la configuración global y se pasó la entrada completa del MCP del proyecto. La credencial viajó por el entorno del proceso. |

Resultado verificado en ambas llamadas:

```json
{
  "scene_name": "SampleScene",
  "scene_path": "Assets/Scenes/SampleScene.unity",
  "provider": "codex",
  "server": "ai-game-developer",
  "tool": "rql-query"
}
```

Las dos consultas se hicieron fuera del chat de VS Code. El flujo guiado interactivo completo, la creación de subagentes y la escritura en Unity siguen pendientes de una prueba de producción con un hito autorizado.

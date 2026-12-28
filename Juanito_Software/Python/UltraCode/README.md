# UltraCode

UltraCode coordinará la dirección creativa, la producción y el control de calidad de videojuegos 3D en Unity mediante clientes de agentes y el MCP de Iván Murzak. OpenCode será el cliente predeterminado, con Codex para diagnóstico comparativo y Claude Code como tercera opción.

UltraCode 0.2 permite registrar un proyecto existente, completar una idea mediante preguntas, organizar un plan y ejecutar encargos por perfil con evidencia y revisión. La lectura de escena mediante Codex y Unity MCP se probó en el Editor real. El recorrido completo de producción se verificó con un proyecto de prueba simulado.

- [Manual desde cero y primera prueba con una idea de juego](docs/MANUAL_DE_USO.md)
- [Validación y compatibilidad de UltraCode 0.2](docs/test-reports/VALIDACION_02.md)
- [Framework canónico 0.1](prompts/README.md)
- [Requisitos y decisiones aprobadas](docs/PRODUCT_REQUIREMENTS.md)
- [Hoja de ruta, pruebas y criterios de aceptación](docs/MVP_ROADMAP.md)
- [Compatibilidad y comprobaciones del Hito 0](docs/PROVIDER_COMPATIBILITY.md)
- [Evidencia local del Hito 1](docs/test-reports/HITO_1.md)
- [Guías de carga para OpenCode, Codex y Claude Code](clients/README.md)
- [Evidencia local del Hito 2](docs/test-reports/HITO_2.md)

## Empezar una producción 3D con Studio

Después de instalar UltraCode, abre Unity y arranca la sesión guiada en PowerShell:

```powershell
.\.venv\Scripts\ultracode.exe studio --project 'D:\misJuegos\Proyecto' --allow-unknown-cost
```

Dale una idea, responde las preguntas que queden y aprueba el primer hito. Studio usa Codex con subagentes nativos para producir y revisar sobre el proyecto existente. [Manual de Studio](docs/MANUAL_DE_USO.md), [referencia del modo por tareas](docs/OPERACION_POR_TAREAS.md).

## Probar la lectura de escena con UltraCode 0.2

Con Python 3.12 o posterior, crea un entorno virtual e instala el paquete local. En PowerShell:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
.\.venv\Scripts\ultracode.exe run --provider codex --task active-scene --project 'D:\misJuegos\Proyecto' --allow-unknown-cost --json
```

En CMD se pueden usar los mismos ejecutables con comillas dobles en la ruta y la sintaxis de activación que corresponda. Si el ejecutable nativo de Codex no está en PATH, indica su ruta con `--codex-bin`.

El comando usa la sesión de Codex CLI y la entrada HTTPS de AI Game Dev ya configurada en el proyecto con Unity MCP 2.3.0. Abre el proyecto en Unity y comprueba la conexión al servidor. UltraCode inicia Codex en una carpeta temporal con sandbox de solo lectura y solo admite las herramientas de esquema y consulta de Unity. El resultado exige evidencia del servidor MCP en los eventos de Codex. Consulta el [estado y la evidencia de esta prueba](docs/test-reports/SCENE_READ_02.md).

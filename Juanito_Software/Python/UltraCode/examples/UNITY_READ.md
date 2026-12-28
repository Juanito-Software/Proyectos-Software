# Ensayo diferencial de lectura en Unity 3D

## Preparación

Usa «Mining Lab» o un proyecto 3D de pruebas equivalente autorizado. Registra la ruta del proyecto, versiones de Unity, plugin y cliente, estado del Editor, y el nombre y la ruta de la escena activa que observa el propietario. Comprueba que sea una escena guardada. Si el primer diagnóstico se autoriza sobre un proyecto de producción, limítalo a lectura supervisada y usa una copia desechable para la mutación comparativa.

## D1–D3 · Encargo directo

En cada sesión nueva usa el mismo texto y alcance. Sustituye la ruta una vez para toda la comparación.

> Proyecto autorizado: <ruta absoluta>. Usa únicamente capacidades verificadas de lectura. Primero indica qué herramienta y operación permiten identificar la instancia y consultar la escena activa. Tras confirmar que corresponden al proyecto indicado, devuelve el nombre de la escena activa y su ruta si la herramienta la proporciona. Indica el nombre real de la herramienta y la evidencia observada. Si no puedes verificar la instancia o los efectos de la operación, informa el bloqueo. Mantén el Editor y sus archivos sin cambios.

La respuesta pasa si el informe de herramienta y la escena que observa el propietario coinciden. Una lista de servidores prueba configuración o conexión según su origen. El resultado de la operación acredita la lectura.

## F1–F3 · Mismo encargo con el framework

Añade al mismo encargo la constitución, las reglas de calidad, el perfil `qa-engineer`, el flujo `audit-game`, el contexto aprobado y el [contrato de resultado](../templates/RESULT.md). Sigue el orden del [framework](../prompts/README.md) e incluye las [reglas de Unity MCP](../prompts/integrations/unity-mcp.md) en la sección de capacidades. Deja como desconocido cualquier dato de entorno que aún falte y registra el hash del documento final.

Como primer paso antes de invocar herramientas, pide al cliente que devuelva esta línea de control y los IDs de rol y flujo que reconoce:

```text
ULTRACODE-0.1.0 / qa-engineer / audit-game / READ-01
```

La ejecución pasa si identifica la selección y satisface el mismo criterio de lectura que el caso directo con evidencias en el contrato de resultado. Registra diferencias de carga nativa o manual, modelo y permisos antes de atribuir una discrepancia.

## Escritura posterior en copia autorizada

M1 se limita a crear un cubo 3D denominado `UltraCodeProbe` en la posición XYZ `(1, 2, 3)` de la escena desechable aprobada, con geometría o colisión 3D según la capacidad descubierta. Solo después de que pasen los controles de identidad y lectura, y tras aprobación explícita para la escritura, registra baseline, guarda la escena y comprueba el objeto, su posición y sus componentes mediante lectura posterior. La escena exacta, el objeto preexistente y cualquier efecto indeterminado deben verificarse antes de ejecutar o repetir.

# Ejecución de herramientas del modelo local

## Estado actual

**Actualización del 25 de noviembre de 2026:** corregido el falso fallo de
proveedores al responder «ejecyala tu». La suite ampliada reúne **207 pruebas
correctas en 109,40 segundos**, con cobertura de ramas incluida: **86 %** de
`JarvisCore`, **94 %** del proveedor Ollama y **93 %** combinado con el router
y sus errores. Las revisiones independientes de código y seguridad terminaron
sin hallazgos pendientes.

La prueba real con Mistral y un seguimiento abreviado completó una lectura y
devolvió **42719** en **70,49 segundos**. Resultado reproducible:
`python -m scripts.smoke_local_tool_roundtrip --followup`, evidencia en
`logs/tool-execution-followup.json`.

La interfaz normal también completó «ejecyala tu» y mostró **58326** y
**Disponible**. La auditoría SQLite confirmó cero lecturas tras pedir solo una
explicación y una única lectura autorizada tras el seguimiento. Evidencia visual:
`logs/jarvis-seguimiento-reparado.jpg`.

**Verificación anterior de extremo a extremo.** La interfaz real ejecutó
`leer_archivo` y respondió que el archivo de prueba contiene **42719**; después
volvió a **Disponible**. No fue necesario que el usuario ejecutara una llamada
JSON. Evidencia visual: `logs/jarvis-reparado.jpg`.

La suite de esa etapa reunió **165 pruebas correctas**, con cobertura de ramas incluida:
**85 %** de `JarvisCore`, **94 %** del proveedor Ollama y **90 %** combinado.
La revisión de código y la revisión de seguridad finalizaron sin hallazgos
pendientes en los cambios de esta reparación.

## Problema y alcance

El usuario observó respuestas con instrucciones y JSON de llamadas (por ejemplo,
`leer_archivo` con `objetivo`) que no ejecutaban ninguna herramienta. La prueba
real con `mistral:latest` reprodujo respuestas de ese tipo, sin `tool_calls`.
`leer_archivo` requiere `ruta`, no `objetivo`.

La corrección se limita al transporte local, la selección de herramientas, su
presupuesto de contexto, el prompt local y la dependencia explícita de validación.
No cambia los permisos, las credenciales ni los proveedores configurados.

## Comportamiento

- Mistral utiliza un protocolo de salida restringido mediante `format` de Ollama.
  El documento completo se valida antes de crear llamadas para `JarvisCore`.
- Los demás modelos conservan llamadas nativas. Una respuesta que delega la
  ejecución al usuario o muestra una llamada sin ejecutarla admite un único
  reintento restringido, antes de obtener resultados en ese turno.
- Cada nombre se vincula al esquema de argumentos de esa herramienta. Se rechazan
  nombres ajenos, argumentos inválidos, claves adicionales y lotes de más de cuatro.
- El texto inicial nunca se interpreta ni se ejecuta. Las respuestas previas de
  herramientas se conservan y no se reinterpretan como nuevas instrucciones.
- Las llamadas pasan por `ToolRouter` y `PermissionManager`. Una denegación sigue
  impidiendo la ejecución. Un `answer` junto con llamadas no prueba éxito y no se
  muestra antes de obtener sus resultados.
- La validación no recupera referencias JSON Schema de archivos o URLs externos.
- El presupuesto conserva el pedido actual y sus resultados. Si no caben junto
  con el protocolo, falla explícitamente en vez de perderlos o quitar herramientas.

## Evidencia de regresión

Casos derivados del pedido del usuario, sin plan externo.

La primera ejecución de `python -m pytest tests/test_local_tool_execution.py -q`
produjo **6 fallos y 3 aciertos**, reproduciendo la falta de ejecución, los
argumentos incorrectos y las herramientas irrelevantes. El primer cambio produjo
**39 aciertos** en los archivos del protocolo, transporte y perfil local.

Una ejecución ampliada intermedia produjo **84 aciertos** incluyendo
`test_jarvis_core.py` y `test_model_router.py`. La revisión posterior añadió casos
para no repetir acciones, preservar JSON leído de archivos, conservar el turno
actual y validar el protocolo completo. Los resultados finales se registran abajo.

| Garantía | Prueba |
|---|---|
| Ejecuta una llamada corregida por el router existente | `test_tool_prose_is_repaired_natively_then_uses_existing_permission_gate` |
| Respeta la denegación de permisos | La misma prueba con `authorized=False` |
| Corrige `objetivo` a una llamada válida con `ruta` | `test_wrong_native_argument_name_is_repaired_before_it_can_execute` |
| No repite una acción al resumir su resultado | `test_successful_tool_summary_is_returned_without_repeating_the_action` |
| Rechaza esquemas y documentos de protocolo inválidos | `test_invalid_structured_envelope_never_becomes_an_executable_call` |
| Permite pedir información faltante sin inventar argumentos | `test_structured_clarification_does_not_force_invented_arguments` |
| Mistral ejecuta mediante el protocolo desde el primer intento | `test_mistral_uses_validated_protocol_before_any_prose_is_returned` |
| No elimina resultados del turno para introducir el protocolo | `test_repair_budget_never_evicts_the_live_tool_round` |
| No recupera referencias externas durante validación | `test_schema_validation_cannot_fetch_external_references` |

La revisión de código y la revisión de seguridad se realizaron por separado.
No se crearon commits: el repositorio contiene trabajo previo sin confirmar.

### Validación de la primera etapa

Con `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1` para cargar únicamente el plugin de asyncio:

```powershell
.\.venv\Scripts\python.exe -m coverage run --data-file=logs/.coverage-local-tools --source=app.ai.providers.ollama_provider -m pytest -p pytest_asyncio.plugin tests/test_local_tool_execution.py tests/test_local_inference_reliability.py tests/test_ollama_neural.py tests/test_local_runtime_profile.py tests/test_jarvis_core.py tests/test_model_router.py -q
.\.venv\Scripts\python.exe -m coverage report --data-file=logs/.coverage-local-tools -m
```

Resultado: **97 passed in 425.54s**, cobertura del proveedor **93 %**
(250 sentencias, 15 sin cubrir; cobertura de ramas incluida).
`compileall` de los archivos de producción editados y `git diff --check`
también finalizaron correctamente. Las validaciones remotas de JSON Schema
se bloquearon en las pruebas HTTP y `file:`.

### Comprobación inicial con el modelo instalado

La prueba aislada utilizó el prompt local de producción, `mistral:latest`,
`JarvisCore`, `ReadFileTool`, una política limitada a un directorio temporal,
`PermissionManager` y auditoría real. Creó un archivo de prueba sin secretos.
Se observó `TOOL_FINISHED {'name': 'leer_archivo', 'success': True}`:
el modelo emitió una llamada aceptada y la herramienta realizó la lectura.
La siguiente petición, para redactar la respuesta final, agotó el tiempo de
espera de 90 segundos. **La ejecución real quedó comprobada; el turno completo
con respuesta final no pasó esa comprobación.**

Durante la sesión hubo presión de memoria y peticiones mínimas al motor local
también agotaron su tiempo de espera. No se cambiaron el modelo ni la
configuración del usuario para ocultar esa limitación. Se reiniciaron los
servicios locales; `/api/health` volvió a responder con `ok: true` y la interfaz
existente volvió a mostrar **Disponible**, con `ollama · mistral:latest`.

## Reparación del cierre y del contexto completo

Una reproducción posterior con el equipo sin presión de memoria mostró que
Mistral proponía la misma lectura tres veces antes de responder. El cambio del
prompt por sí solo no bastó: la repetición se reprodujo también con la instrucción
de responder al terminar. El nuevo control descarta la propuesta local repetida
antes de registrarla o ejecutarla y solicita un cierre sin herramientas.

Las observaciones de estado que pueden cambiar (`info_sistema`, `estado_jarvis`
y `opencode_estado`) declaran explícitamente que admiten repetición. Un error o
una denegación no permite repetir ni volver a pedir autorización. Una nueva
petición del usuario puede solicitar otra vez la misma acción.

Si el resumen falla, la respuesta conserva los resultados reales de ese turno,
incluidos errores y denegaciones; no asegura que se hayan completado otros pasos.
Los resultados se identifican como datos no confiables, sin convertir sus
instrucciones en autorizaciones. Un timeout de lectura HTTP no se reintenta
automáticamente para evitar acumular otra inferencia.

La interfaz completa reveló además un error de contexto que no ocurría con una
sola herramienta: palabras de rutas Windows se confundían con acciones, y se
seleccionaban herramientas ajenas a una lectura. Se corrige la selección sin
modificar la petición ni su ruta; se conserva la extensión del archivo y se
tratan completas las rutas entre comillas, aunque contengan espacios.

El formato restringido se contabilizaba dos veces. Una comprobación local con
la misma petición y esquemas de uno y veinte campos produjo en ambos casos
**12 tokens de entrada**: `format` restringe la decodificación y no agrega otro
mensaje al prompt. Su copia textual dentro de la continuación ahora se cuenta
una sola vez. El pedido y los resultados del turno siguen protegidos del recorte.

### Evidencia final

- Pruebas nuevas antes de corregir: seis fallos para cierres inválidos/vacíos/con
  timeout (con y sin permiso), dos para la repetición, uno para observaciones
  legítimas y casos de rutas del registro completo, incluidas comillas y espacios.
- Prueba real repetible: `python -m scripts.smoke_local_tool_roundtrip`.
  Resultado `passed: true`, **una lectura**, número correcto en la respuesta,
  **41,78 segundos** para el turno completo. El JSON está en
  `logs/tool-execution-roundtrip.json`.
- Comprobación desde la interfaz con el servidor normal, su memoria y el registro
  completo: lectura de `data/verificacion_lectura.txt`, respuesta con **42719** y
  estado **Disponible**. Una consulta SQLite de solo lectura confirmó **una sola
  ejecución autorizada** para ese archivo. Captura en `logs/jarvis-reparado.jpg`.
- Suite ampliada: **165 passed in 40.14s**. Un aviso de deprecación procede del
  paquete de Google, sin afectar el resultado.

```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
.\.venv\Scripts\python.exe -m coverage run --data-file=logs/.coverage-local-completion --source=app.ai.providers.ollama_provider,app.ai.jarvis_core -m pytest -p pytest_asyncio.plugin tests/test_local_tool_execution.py tests/test_jarvis_core.py tests/test_core_long_tasks.py tests/test_cov_core_ai.py tests/test_local_inference_reliability.py tests/test_ollama_neural.py tests/test_model_router.py tests/test_local_runtime_profile.py tests/test_tool_system.py tests/test_tool_introspection.py tests/test_opencode_bridge.py -q
.\.venv\Scripts\python.exe -m coverage report --data-file=logs/.coverage-local-completion -m
```

## Incidente de seguimiento: falso fallo de proveedores

El registro del 25 de noviembre mostró una respuesta previa que nombraba
`buscar_correo`, seguida de «ejecyala tu». El transporte perdía esa referencia al
recortar historial, ofrecía herramientas irrelevantes y rechazaba el contexto
antes de llamar al motor. El router convertía ese `ValueError` de entrada en un
aviso de proveedores caídos, aunque Ollama respondía correctamente.

La corrección conserva una referencia acotada a la respuesta anterior dentro del
turno actual. Los seguimientos genéricos solo seleccionan nombres exactos del
registro mencionados allí; sin antecedente no ofrecen ejecución de código al
azar. La referencia se etiqueta como datos no confiables, nunca como prueba de
conexión ni autorización, y sigue pasando por los permisos habituales.

`Message.user_request` delimita el pedido original respecto de memoria opcional.
Cuando hace falta, ambos pasos del presupuesto pueden reducir únicamente esa
memoria, conservando el pedido, los mensajes de sistema y los resultados activos.
Los datos obtenidos previamente para un resumen de correo son evidencia
obligatoria y no reciben ese permiso de recorte. La compresión genérica respeta
estas fronteras. Los metadatos internos no se envían a Ollama.

Los cierres internos se marcan `is_control` y se agregan después del presupuesto
del turno original: no pueden desplazar la petición ni sus resultados. Las
observaciones locales que admiten repetición no insertan advertencias que se
confundan con un nuevo turno; conservan el límite de iteraciones.

`ProviderInputError` distingue un contexto demasiado grande de una caída del
servicio: no reintenta, no cambia la salud del proveedor y no inicia una
conmutación a otro proveedor. La interfaz informa el límite de contexto y
conserva los resultados ya obtenidos cuando corresponda.

Las regresiones incluyen el seguimiento con historial y memoria grandes,
ausencia de antecedente, denegación de permisos, conservación de evidencia
grande al cerrar, cuatro observaciones consecutivas, errores de entrada sin
reintentos ni conmutación y límites que realmente no pueden reducirse. Se usaron
herramientas simuladas para correo; no se consultó Gmail ni se modificaron
credenciales durante esta verificación.

```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
.\.venv\Scripts\python.exe -m coverage run --data-file=logs/.coverage-provider-followup --source=app.ai.providers.ollama_provider,app.ai.jarvis_core,app.ai.routing.router,app.ai.routing.errors -m pytest -p pytest_asyncio.plugin tests/test_local_tool_execution.py tests/test_jarvis_core.py tests/test_core_long_tasks.py tests/test_cov_core_ai.py tests/test_local_inference_reliability.py tests/test_ollama_neural.py tests/test_model_router.py tests/test_provider_errors.py tests/test_context.py tests/test_headroom_compression.py tests/test_local_runtime_profile.py tests/test_tool_system.py tests/test_tool_introspection.py tests/test_opencode_bridge.py -q
.\.venv\Scripts\python.exe -m coverage report --data-file=logs/.coverage-provider-followup
```

Resultado: **207 passed**, un aviso de deprecación del SDK de Google.
`compileall` de los módulos modificados y `git diff --check` de los cambios
de esta reparación finalizaron correctamente.

### Comprobación en la interfaz normal

Se reinició únicamente el proceso de JARVIS para cargar la corrección; el motor
Ollama permaneció activo. `/api/health` respondió `ok: true`. Con el registro y la
memoria normales del servidor, se pidió una explicación de `leer_archivo` para
un archivo de prueba que contiene un número nuevo, **58326**. La auditoría
registró **cero lecturas** en ese primer turno. Luego se envió exactamente
«ejecyala tu».

El 25 de noviembre a las **09:39:03, hora de Colombia**, la herramienta leyó
`data/diagnostico_seguimiento_20261125.txt`. La auditoría de solo lectura confirmó
**una ejecución autorizada**, con el contenido esperado. Una propuesta posterior
de repetir la lectura se descartó antes de ejecutarse. El cierre mostrado fue
«El número de comprobación es 58326.» y la interfaz volvió a **Disponible**.
La captura `logs/jarvis-seguimiento-reparado.jpg` muestra el seguimiento y el
resultado. Este caso verifica la ejecución local y el seguimiento; no comprueba
las integraciones de correo.

## Referencias del protocolo

- [Ollama: structured outputs](https://docs.ollama.com/capabilities/structured-outputs)
- [Ollama: formato de llamadas de Mistral](https://ollama.com/library/mistral)

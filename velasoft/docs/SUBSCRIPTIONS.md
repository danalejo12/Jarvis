# Suscripciones nativas

VelaSoft usa las sesiones de los CLI oficiales instalados en esta computadora.
El motor predeterminado es **Codex con ChatGPT**. Claude Pro/Max se usa mediante
**Claude Code oficial**. OpenCode admite ChatGPT o Copilot cuando existe una
sesión OAuth del proveedor del modelo. No se extraen tokens de un producto
para enviarlos desde otro.

## Arranque y configuración

Ejecuta `scripts/Start-VelaSoft.ps1`. API y worker deben correr como el usuario
de Windows que inició sesión en los CLI. Las sesiones del host no se montan
en Docker: las suscripciones se usan en el modo local de Windows.

Configura `velasoft/.env`:

```dotenv
LLM_ENGINE=codex
LLM_ALLOW_API=false
CLI_ENABLED=true
CLI_TIMEOUT_SECONDS=120
CLI_RESERVE_TOKENS=8192
LLM_CONVERSATION_BUDGET=262144
```

Codex y Claude Code no requieren `LLM_API_KEY`. Las claves API y rutas de
proveedores alternativas se eliminan del entorno de los procesos de
suscripción. Cada CLI gestiona su almacén nativo y la renovación de su sesión.

En Configuración consulta instalación y sesión. Una sesión detectada no
certifica cuota disponible ni acceso a todos los modelos. Abre un agente y
elige su motor en Perfil y autonomía. Un modelo vacío usa el predeterminado
del CLI. Cada ejecución conserva el motor y modelo solicitados al encolarse.

## Iniciar sesión si hace falta

Desde tu terminal:

```powershell
codex login
claude auth login
opencode auth login
```

El diagnóstico muestra una orden con ruta absoluta si el ejecutable está
fuera del PATH, incluyendo Claude Code de VS Code y OpenCode de `.opencode/bin`.
Completa personalmente el login. VelaSoft no pide contraseñas ni códigos OAuth
por chat y no copia archivos de autenticación.

En OpenCode conecta OpenAI con ChatGPT o GitHub Copilot y elige un modelo
disponible en tu cuenta. Configura `OPENCODE_MODEL` o el modelo del agente como
`openai/identificador` o `github-copilot/identificador`. El proveedor debe tener
su propia sesión OAuth: una clave API de OpenAI no se autoriza porque exista
una sesión de Copilot. Claude Pro se utiliza mediante Claude Code.

Si la autodetección falla, configura rutas absolutas a ejecutables nativos:

```dotenv
CODEX_CLI_PATH=C:/ruta/al/codex.exe
CLAUDE_CLI_PATH=C:/ruta/al/claude.exe
OPENCODE_CLI_PATH=C:/ruta/al/opencode.exe
```

No se aceptan fragmentos de comandos ni wrappers `.bat`, `.cmd` o `.ps1`.
Reinicia API y worker tras cambiar `.env`. Los estados se almacenan en caché
durante 60 segundos; se comprueban otra vez antes de ejecutar.

## Diagnóstico reproducible

Desde `velasoft/`, sin inferencia:

```powershell
.\.venv\Scripts\python scripts\Check-Subscriptions.py
```

Pruebas opcionales de una consulta mínima real; consumen cuota del plan:

```powershell
.\.venv\Scripts\python scripts\Check-Subscriptions.py --test codex
.\.venv\Scripts\python scripts\Check-Subscriptions.py --test claude
```

Los tests automatizados normales usan fixtures y procesos Python locales;
no consumen cuota de modelos. Los diagnósticos muestran metadatos, nunca tokens.

## Alcance y consumo

- Se habilitan consultas con suscripciones. La edición de repositorios y
  ejecución de comandos del modelo siguen pendientes de fase 2.
- Cada proceso usa una carpeta aislada sin JARVIS ni archivos del proyecto.
  Los permisos se fijan fuera del prompt. Codex usa read-only con shell,
  imágenes, navegador, code mode y hooks desactivados. Claude usa restricted,
  ninguna herramienta y MCP vacío. OpenCode usa pure y permisos denegados.
- Hay tiempo máximo, límite de salida y terminación del árbol de procesos al
  cancelar o agotar tiempo. Los CLI son software confiable del propietario;
  esta capa no sustituye un sandbox para código hostil.
- VelaSoft no reenvía una solicitud ni cambia a API automáticamente. El CLI
  puede aplicar su propia política de reintentos, dentro del tiempo máximo.
- La cuota se comparte con el uso normal del plan. No se promete uso ilimitado
  ni se adivina la cuota restante. Las opciones de uso adicional del proveedor
  se administran en la cuenta del propietario.
- CLI_RESERVE_TOKENS es contabilidad conservadora, no un límite duro de
  generación del CLI. Sus instrucciones internas también consumen contexto:
  el consumo puede superar la reserva. Se registra el total reportado y se
  bloquean solicitudes posteriores si se agota el presupuesto. No se inventa
  una tarifa monetaria ni se presenta el precio teórico del CLI como cobro real.
- Cancelar no recupera la cuota ya consumida. Sin medición, el consumo es
  desconocido y se conserva la carga contable conservadora.

## Evidencia real de esta computadora · 27/10/2026

| CLI | Sesión detectada | Prueba mínima real |
|---|---|---|
| Codex 0.163.0-alpha.11 | ChatGPT | VELASOFT_OK; 35.225 tokens de entrada, 9 de salida; 8,8 s |
| Claude Code 2.1.311 | Claude Pro | VELASOFT_OK; 3.051 tokens de entrada, 11 de salida; 6,7 s |
| OpenCode 1.18.23 | Sin OAuth compatible detectado | No ejecutada |

Son dos pruebas puntuales iniciales del adaptador, no estimaciones de cuota ni
garantías de disponibilidad futura. No se usaron claves API ni se extrajeron
tokens o editaron manualmente las credenciales.
Un cambio de versión o cuenta requiere comprobar otra vez compatibilidad.

Después se verificó desde el navegador la ruta completa: usuario → conversación
de Sofía → cola persistente → worker → CLI con suscripción → respuesta registrada.

| Motor | Estado persistido | Entrada / salida | Duración |
|---|---|---|---|
| Codex / ChatGPT | COMPLETED | 35.360 / 14 tokens | 7,83 s |
| Claude Code / Pro | COMPLETED | 3.452 / 18 tokens | 4,79 s |

Se conservaron cuatro mensajes, dos ejecuciones y sus eventos de finalización.
Cambiar el motor del agente de Codex a Claude no cambió la procedencia de los
mensajes anteriores. Configuración muestra el éxito registrado como evidencia
histórica, sin afirmar disponibilidad actual de cuota. La cuenta y base de QA
están identificadas como temporales y no son proyectos comerciales del propietario.

![Chat verificado mediante ChatGPT](screenshots/subscription-chat-qa.jpg)

![Chat verificado mediante Claude Pro](screenshots/subscription-chat-claude-qa.jpg)

## Documentación oficial consultada

- [Codex: autenticación](https://developers.openai.com/codex/auth).
- [Codex: modo no interactivo](https://developers.openai.com/codex/noninteractive).
- [Claude Code: ejecución programática](https://code.claude.com/docs/en/headless).
- [Claude Code: referencia CLI](https://code.claude.com/docs/en/cli-reference).
- [OpenCode: proveedores](https://opencode.ai/docs/providers/).
- [OpenCode: permisos](https://opencode.ai/docs/permissions/).

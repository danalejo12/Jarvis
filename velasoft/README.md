# VelaSoft · fase 1

Empresa de agentes de IA con oficina interactiva, centro de mando y datos
persistentes. Esta entrega implementa el MVP administrativo y conversaciones
reales con tus suscripciones nativas de Codex/ChatGPT y Claude Code, además de
OpenCode cuando tiene OAuth compatible. Los agentes operan en consulta: todavía
no editan repositorios, ejecutan comandos ni despliegan productos.

## Arrancar en Windows 11

Requisitos: Python 3.12–3.14, Node 22.12+ o 24 y npm. Desde esta carpeta:

```powershell
.\scripts\Start-VelaSoft.ps1
```

El script crea `.venv` y `.env`, instala dependencias, aplica migraciones y
solicita usuario/contraseña al crear la primera cuenta. No lee el `.env` de
JARVIS. Abre [VelaSoft local](http://127.0.0.1:5175). Mantén la terminal abierta;
Ctrl+C detiene el frontend, la API y el worker iniciados por el script.

Para posteriores arranques con dependencias instaladas:

```powershell
.\scripts\Start-VelaSoft.ps1 -SkipInstall
```

Si PowerShell restringe scripts, utiliza tres terminales con los comandos de
la siguiente sección.

## Arranque manual

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r backend\requirements.txt
Copy-Item .env.example .env
# Edita .env y define VELASOFT_ADMIN_USER y VELASOFT_ADMIN_PASSWORD (mínimo 12 caracteres).
cd backend
..\.venv\Scripts\python manage.py migrate
..\.venv\Scripts\python manage.py bootstrap
..\.venv\Scripts\python manage.py runserver 127.0.0.1:8010
```

En otra terminal, desde `backend/`:

```powershell
..\.venv\Scripts\python manage.py worker
```

En una tercera, desde `frontend/`:

```powershell
npm.cmd ci
npm.cmd run dev
```

La URL del navegador debe usar el mismo hostname configurado en los orígenes
CSRF. Vite reenvía `/api/` a Django. En local la base SQLite y el secreto local
se guardan fuera del código, en rutas ignoradas por Git.

Después del bootstrap puedes vaciar `VELASOFT_ADMIN_PASSWORD` en `.env`; la
contraseña se conserva como hash en la base. Bootstrap nunca cambia la
contraseña de una cuenta existente.

## Usar tus suscripciones

El predeterminado es Codex con ChatGPT; la API está desactivada. VelaSoft detecta
los ejecutables y consulta su estado de sesión sin copiar tokens. En el perfil
de cada agente puedes elegir Codex, Claude Code u OpenCode. Claude Pro utiliza
Claude Code oficial. OpenCode requiere OAuth de OpenAI o Copilot y un modelo
de ese proveedor; no reutiliza los tokens de Claude Pro.

```dotenv
LLM_ENGINE=codex
LLM_ALLOW_API=false
CLI_ENABLED=true
```

Consulta [la guía de suscripciones](docs/SUBSCRIPTIONS.md) para rutas, login,
límites y diagnóstico. Codex y Claude Code ya respondieron en pruebas reales
en este equipo. OpenCode está instalado pero sin sesión OAuth compatible
detectada. Los límites del plan se comparten con su uso normal.

```powershell
.\.venv\Scripts\python scripts\Check-Subscriptions.py
```

Ese comando solo comprueba sesiones; no envía consultas a modelos.

## API opcional, desactivada por defecto

Edita exclusivamente `velasoft/.env`:

```dotenv
LLM_ENGINE=api
LLM_ALLOW_API=true
LLM_API_KEY=tu_clave
LLM_BASE_URL=https://api.openai.com/v1
LLM_MODEL=identificador_del_modelo_habilitado_en_tu_cuenta
LLM_MAX_OUTPUT_TOKENS=1024
```

Reinicia API y worker. El adaptador utiliza `POST /chat/completions`. Se puede
apuntar a un servicio con una interfaz compatible documentada. La compatibilidad
de cada modelo debe comprobarse con su proveedor. No existe fallback que haga
llamadas a otros proveedores por sorpresa. Enviar un mensaje con una conexión
configurada puede generar facturación independiente. Cambiar a API requiere
esta habilitación explícita y seleccionar ese motor; nunca se usa como
alternativa automática a una suscripción agotada o desconectada.

Los ocho cargos usan instrucciones diferentes, el historial de su conversación
y el contexto del proyecto. Sus respuestas son contenido generado, no evidencia
de haber ejecutado código. No tienen herramientas de shell, archivos, correo
ni publicación en esta fase. Los mensajes se procesan por un worker y se
guardan con estado, error y consumo reportado por el proveedor.

## Docker Desktop

Instala Docker Desktop con Linux containers. Copia `.env.example` a `.env` y
define `DJANGO_SECRET_KEY`, `POSTGRES_PASSWORD` y la contraseña del CEO. Utiliza
valores largos y diferentes. Luego:

```powershell
docker compose up --build -d
docker compose run --rm backend python manage.py bootstrap
docker compose logs -f backend worker
```

Abre [VelaSoft en Docker](http://localhost:8088). PostgreSQL persiste en el volumen
`postgres_data`; la base no expone un puerto al host. Nginx escucha solamente
en loopback. La configuración local usa HTTP; para publicar se requieren TLS,
cookies seguras, revisión de hosts/orígenes, monitoreo y política de respaldos.
No se ha publicado ningún servicio.

El contenedor no recibe las sesiones nativas de Windows y tiene CLI desactivado.
Para usar suscripciones ejecuta el arranque local de Windows. No montes carpetas
de credenciales del host en Docker como solución improvisada.

## Verificación

```powershell
.\scripts\Verify-VelaSoft.ps1
```

Ejecuta los tests Django, comprobación de migraciones, tests frontend y build.
Los tests del proveedor usan respuestas simuladas identificadas como fixtures;
no hacen llamadas facturables. Consulta [los resultados](docs/VERIFICATION.md).

Para verificar HTTP real y persistencia tras reiniciar, con base temporal:

```powershell
.\.venv\Scripts\python scripts\smoke_api.py
```

Respaldo consistente de SQLite local (no sobrescribe respaldos existentes):

```powershell
.\.venv\Scripts\python scripts\Backup-Local.py
```

Los respaldos quedan en `data/backups/`; contienen datos privados de la app.

## Uso y arquitectura

- [Guía del CEO](docs/USER-GUIDE.md).
- [Suscripciones nativas](docs/SUBSCRIPTIONS.md).
- [Arquitectura y diagrama de componentes](docs/ARCHITECTURE.md).
- [Modelo de datos y evolución](docs/DATA-MODEL.md).
- [Contrato de API](docs/API-CONTRACT.md).
- [Alcance y pendientes](docs/ROADMAP.md).
- [Especificación proporcionada](docs/PRODUCT-SPEC.md).


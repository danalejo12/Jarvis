# Verificación · 27 de octubre de 2026

## Resultado ejecutado

| Comprobación | Resultado |
|---|---|
| Django system check | Sin errores |
| Migraciones `makemigrations --check --dry-run` | Sin cambios pendientes |
| Suite backend actual | 51 pruebas aprobadas |
| Cobertura backend actual, API + config | 93 %, 978 sentencias y 67 sin cubrir; excluye tests y migraciones |
| Frontend actual | 20 pruebas aprobadas |
| TypeScript + Vite producción | Compilación correcta |
| npm audit | 0 vulnerabilidades, dependencias de desarrollo incluidas |
| Scripts PowerShell | Parser sintáctico sin errores |
| Backup SQLite | Copia consistente, integridad, cierre de conexiones y protección contra sobrescritura verificados |
| Smoke HTTP real | Aprobado con base temporal y API reiniciada |
| Navegador local | Login, proyecto, tarea, transiciones, oficina y chat sin proveedor comprobados |
| Móvil | Oficina a 390 px sin desbordamiento horizontal; viewport restaurado |
| Docker / PostgreSQL | Configuración revisada; no ejecutados: Docker no está instalado |
| Suscripciones nativas | Codex/ChatGPT y Claude Pro respondieron en pruebas reales; ver SUBSCRIPTIONS.md |
| API independiente | Desactivada por defecto; no se llamó |

Entorno usado: Windows, Python 3.14, Django 6.1, DRF 3.18, Node 24.19,
Vite 7.3.7, React 19.3.1 y Vitest 5.0.5. Las dependencias frontend quedan
resueltas en `package-lock.json`. Backend declara rangos compatibles; el entorno
de otra instalación debe volver a ejecutar las pruebas con las versiones que
resuelva pip. No se afirma reproducibilidad binaria entre diferentes fechas.

## Comandos

Desde `velasoft/`:

```powershell
.\scripts\Verify-VelaSoft.ps1
.\.venv\Scripts\python scripts\smoke_api.py
```

Cobertura desde `backend/`:

```powershell
..\.venv\Scripts\python -m coverage run --source=api,config manage.py test
..\.venv\Scripts\python -m coverage report --omit="api/test*.py,api/migrations/*"
```

Frontend desde `frontend/`:

```powershell
npm.cmd test
npm.cmd run build
npm.cmd audit
```

## Qué verifican las pruebas

- Sesiones, login y CSRF incluso antes de iniciar sesión; mutaciones protegidas.
- Recursos de otro propietario inaccesibles, referencias ajenas rechazadas.
- Presupuestos y entrada validada; estados iniciales y transiciones restringidos.
- Dependencias de proyecto y evidencia obligatoria para completar tareas.
- Cola persistente, rechazo sin proveedor, reserva y liquidación de tokens.
- Error remoto, respuesta inválida y consumo desconocido sin falsa respuesta.
- Cancelación antes y durante llamada; descarte de respuestas tardías y medición
  conciliada cuando el proveedor sí reporta el consumo.
- Recuperación de worker interrumpido sin volver a enviar una petición ambigua.
- Dos workers concurrentes: una reclamación y una llamada al proveedor.
- Bootstrap idempotente que conserva la contraseña existente.
- Estado de oficina derivado de tareas persistidas y ejecuciones.
- Frontend con CSRF y rotación después del login; errores HTTP/red/timeout;
  timeout también durante la lectura del JSON.
- Formularios que conservan la entrada cuando el servidor rechaza una acción.
- Etiquetas que distinguen conexión configurada de conexión verificada y tokens
  desconocidos de cero tokens reportados.

## Evidencia RED → GREEN

Backend: las pruebas de contrato se escribieron antes de crear la configuración;
la primera ejecución falló por ausencia de `config`. Después se implementó la API
y la suite pasó. Durante la revisión se reprodujo un conflicto real de SQLite
con dos conexiones; se aplicaron transacciones IMMEDIATE y se añadió una prueba
con dos hilos. Esta prueba y la suite completa pasan.

Frontend: los tests de contrato e interfaz se ejecutaron al completar el
scaffold. La revisión final encontró un timeout que terminaba tras recibir las
cabeceras. Dos regresiones reprodujeron el fallo; después del cambio pasan las
siete pruebas del cliente API. No hubo commits de checkpoints: esta entrega
mantiene los cambios locales para revisión del propietario.

La primera verificación del backup descubrió conexiones SQLite sin cerrar en
Windows. Se corrigió con `contextlib.closing` y la repetición pasó, incluyendo
la eliminación normal del directorio temporal al terminar.

## Navegador y persistencia

La verificación visual usó una cuenta y base temporales, sin credenciales de IA.
Se creó **Verificación local · temporal**, se creó una tarea para Sofía y se
movió a READY y RUNNING. La oficina reflejó su estado real. Enviar un chat mostró
el error de configuración, mantuvo el borrador y no generó respuesta falsa.
La imagen adjunta muestra datos reales de ese procedimiento de QA; no son
proyectos ni resultados comerciales del propietario.

![Dashboard con datos temporales de verificación](screenshots/dashboard-qa.jpg)

El script `smoke_api.py` usa sockets HTTP reales, crea datos con una cuenta
generada en memoria, comprueba CSRF/login/logout y rechazo sin evidencia,
reinicia el servidor y verifica que el proyecto y la tarea siguen en SQLite.
La base temporal se elimina después. No utiliza respuestas prefabricadas de
proveedor para afirmar una conexión real.

## Revisión independiente y límites

Se revisaron Python, TypeScript/React, permisos, sesiones/CSRF, llamadas externas,
presupuestos, workers, infraestructura, scripts y respaldo. Los hallazgos se
corrigieron antes de la entrega. El análisis estático no sustituye una prueba de
penetración, una validación de PostgreSQL ni una auditoría SaaS de producción.

No se mide cobertura frontend en esta entrega; el 93 % actual corresponde
al backend API/config. El 98 % de la primera entrega correspondía a un alcance
API anterior y no es la cifra actual. Los tests de HTTP usan `httpx.MockTransport` y se
identifican como pruebas, no como acceso verificado a un modelo real.

No se han probado Docker Desktop, PostgreSQL, Linux/gunicorn ni un despliegue
público en este equipo. No se conectaron GitHub, Gmail, Calendar o Drive; no se
enviaron correos externos, publicaron sitios ni realizaron llamadas a APIs
con facturación independiente. Las pruebas reales de CLI sí consumieron cuota
de las suscripciones autorizadas y se documentan en SUBSCRIPTIONS.md.
Los servidores de QA se detienen al terminar la revisión; el arranque normal
se hace con el script documentado, con una cuenta elegida por el propietario.

La revisión automática rechazó la limpieza final del directorio temporal de QA
con el mensaje `blocked by policy`. Los puertos 8010 y 5175 quedaron sin
servidores escuchando. Se conserva exclusivamente la base descartable del
navegador en `C:\Users\velas\AppData\Local\Temp\velasoft-browser-qa-f3v4mehd`;
no es la base de VelaSoft del propietario ni se incluye en el repositorio.

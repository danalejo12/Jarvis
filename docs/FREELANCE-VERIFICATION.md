# JARVIS: investigación de servicios freelance

Fecha: 2026-09-30. No se enviaron postulaciones ni se cambiaron cuentas, credenciales o permisos.

## Resultado

- `investigar_freelance` consulta índices de búsqueda, no páginas de anuncios.
  Compara familias Excel/CSV, Python y dashboards en Upwork (predeterminado),
  Freelancer o Workana. Máximo nueve consultas y seis enlaces por llamada.
- Conserva fecha, fuentes, advertencias y procedencia del fragmento. Un enlace
  es candidato: disponibilidad, contratación y pago siempre quedan sin verificar.
- `consultar_investigacion_freelance` recupera el reporte guardado por id,
  incluso después de reiniciar. Utiliza la tabla existente `business_research_reports`.
- Workflow manual `Descubrir servicios freelance`: capacidades → búsqueda →
  selección → oferta estimada → borradores español/inglés y plan de demo.
- No activa monitor periódico, login, scraping, cookies, compras, contratos o cobros.
- La arquitectura de agentes influyó en herramientas acotadas y respuestas con
  estado, artefactos y siguientes acciones; seguridad mantuvo límites externos.

La instrucción de no usar herramientas en las fases de redacción no es un
sandbox adicional: siguen aplicándose el router y los permisos existentes.

## Evidencia real y decisión inicial

Consulta real de Excel/CSV: tres candidatos guardados en el reporte
`1edffc849e754ad8868a1bf1e59f2c67`. El primer intento dentro del sandbox falló
por certificados/red; el reintento autorizado fuera del sandbox funcionó.
El fallo no se presentó como ausencia de trabajos.

Servicio inicial propuesto: **limpieza y reportes Excel/CSV con Python**.
El índice muestra un [anuncio de ese servicio](https://www.upwork.com/freelance-jobs/apply/Python-Automation-Script-Excel-CSV-Data-Processing_~022102452385220593190/)
con presupuesto de US$100 y más de 50 propuestas. No se comprobó su vigencia.
El presupuesto no es ingreso ni una tarifa de mercado representativa.

Propuesta interna: un archivo de entrada, reglas acordadas, salida limpia,
resumen de resultados, código, instrucciones y pruebas. Precio de referencia:
US$100 brutos para ese alcance, pendiente de requisitos y comisiones. Plazo
tentativo: dos días hábiles desde requisitos completos. Excluye accesos a
cuentas, datos sensibles, conexiones bancarias, despliegue y mantenimiento.
La demo todavía no está implementada ni probada. Estas condiciones son estimaciones,
no compromisos asumidos ante un cliente.

Canal candidato: contrato y cobro dentro de Upwork; no se creó cuenta ni retiro.
JARVIS puede proponer decisiones, pero no inventar identidad o autorizaciones.

## Condiciones verificadas

Upwork exige API y caso de uso aprobados para automatizar interacciones; eso no
autoriza scraping ni spam de propuestas ni uso de cookies exportadas.
[Política oficial](https://support.upwork.com/hc/en-us/articles/43342677368467-Use-bots-and-other-automation-properly).
Muchas postulaciones requieren Connects y los ingresos pueden tener comisiones.
[Guía oficial](https://support.upwork.com/hc/en-us/articles/24492534968211-How-to-sign-up-as-a-freelancer-on-Upwork).

## Uso desde Telegram o navegador

> Ejecuta el workflow «Descubrir servicios freelance». Define el servicio más
> viable, alcance, precio estimado y pruebas. Prepara una propuesta en español
> e inglés sin enviarla ni gastar dinero.

> Consulta la investigación freelance con id 1edffc849e754ad8868a1bf1e59f2c67.

`historial_workflows` conserva resultados de cada paso. La conversación del
workflow es interna y no comparte automáticamente su contenido con el chat.

## Evidencia TDD

Journeys derivados de la petición: investigar trabajos, elegir servicios sin
inventar evidencia, preparar oferta/borrador y recuperar resultados persistentes.

- RED: 21 fallos por módulo, herramientas y plantilla inexistentes. Antes hubo
  fallos del directorio temporal que no se contaron como RED de negocio.
- GREEN inicial: 21 aprobadas. Luego se añadieron pruebas de timeout, SQLite
  fallido, JSON corrupto y workflow con router/runner/historial reales.
- Regresión final: **77 aprobadas en 28.79 s; cobertura del módulo nuevo 97%**.
  Buscador y modelo de texto sustituidos en tests; SQLite y runner reales.
- Compilación Python y `git diff --check` correctos; avisos CRLF preexistentes.
- Sin commits/checkpoints: `.git` tiene acceso de solo lectura; evidencia aquí.

Comandos ejecutados, con `COVERAGE_FILE` y directorio temporal únicos dentro de `data/`:

```powershell
.\.venv\Scripts\python.exe -m coverage run --source=app.tools.freelance --branch -m pytest tests/test_freelance_research.py tests/test_business_tools.py tests/test_business_workflow_template.py tests/test_workflows.py tests/test_main_launcher.py -q --tb=short -p no:cacheprovider --basetemp <directorio-nuevo>
.\.venv\Scripts\python.exe -m coverage report
```

No se ejecutaron los pasos de oferta con un modelo real, APIs de cuenta Upwork,
pagos ni pruebas de entrega al teléfono. Timeout del await no interrumpe
inmediatamente un hilo del metabuscador que ya corre. No hay garantía de ventas.

## Autoevaluación

Resumen: 4.0/5. Investigación/preparación integradas; venta/cobro no activados.

| Eje | Nota | Evidencia y mejora |
| --- | --- | --- |
| Exactitud | 4/5 | 77 tests y búsqueda real; verificar vigencia mediante integración autorizada. |
| Cobertura | 4/5 | Búsqueda, recuperación y borradores; cuenta y operaciones comerciales pendientes. |
| Claridad | 4/5 | Separa presupuesto e ingreso; comprobar presentación en el teléfono. |
| Utilidad | 4/5 | Workflow y servicio inicial propuesto; falta demo probada. |
| Concisión | 4/5 | Dos herramientas y plantilla; simplificar reportes tras integrar la cuenta. |

Mejoras: demo probada; integración oficial con cuenta/alcance aprobados; pedidos
y conciliación. Autocomprobación: el usuario puede delegar la definición de
servicios, pero no debe interpretar candidatos como clientes o dinero.
Veredicto: entregar investigación/preparación, sin afirmar autonomía comercial completa.

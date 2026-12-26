# Contexto para Claude Code — finauto (producto unificado MAGA+/Speedmed → farmacias/PYME)

Handoff maestro. Leer antes de tocar nada.

## Qué es finauto
El **producto nuevo y unificado** que Thomas quiere vender a farmacias y comercios PYME:
automatización financiera de punta a punta (6 piezas, ver README). Se construye reusando
y refactorizando el código del sistema productivo actual de MAGA+ (que vive en el repo
`MAGA`, separado). finauto NO toca ese repo ni la producción.

## Decisiones tomadas (2026-09-03, con Thomas)
- Vender el **sistema completo** (6 piezas), no solo los bots.
- **Multi-cliente diferido**: la estructura ya lo soporta (`clientes/<cliente>/perfil.json`),
  pero la decisión de "mantener stack Google vs backend propio" se define en Fase 5.
- Nombre de trabajo: **finauto** (comercial a definir).

## Arquitectura (lo que está armado — Fase 1)
- **`nucleo/`** = el MOTOR, compartido, sin nada específico de un banco. Puesto: recorrido
  (`loop.py`), regla de fechas (`fechas.py`), estado anti-duplicado (`estado.py`), credenciales
  llavero del sistema (`credenciales.py`), log/capturas (`log.py`), salidas a Drive (`salidas.py`),
  navegador Playwright (`navegador.py`), config del cliente (`config.py`), `contexto.py`.
- **`bots/base.py`** = el CONTRATO (`BotBanco`, clase abstracta). Un banco = una clase que lo
  implementa con SUS selectores. Galicia ✅ (portado 1:1 del bot que funciona), Comafi 🟡
  (andamiaje, `# >>> TODO COMAFI`), Santander ⬜ (esqueleto).
- **`clientes/maga/perfil.json`** = todo lo hardcodeado de MAGA (carpeta Drive, filtros de
  empresas, `nombre_archivo` cuit/empresa, prefijos). Sumar cliente = otro perfil.
- **`orquestador/correr.py`** = entrypoint CLI.

Esencia del refactor: el motor que estaba **duplicado** en `bot_galicia.py` y `bot_comafi.py`
ahora vive **una sola vez** en `nucleo/`. Se portó SIN cambiar la lógica.

## Cómo sumar un banco nuevo
1. `bots/<banco>/bot.py`: clase `Bot<Banco>(BotBanco)` implementando los métodos del contrato
   (login, capturar_empresa_activa, descubrir_empresas, cambiar_a_empresa, ir_a_cuenta,
   capturar_saldos, aplicar_filtro_fechas, descargar_csv; opcional extraer_cuenta_id).
2. Registrarlo en `orquestador/correr.py` (`REGISTRO_BANCOS`).
3. Agregar su bloque en el perfil del cliente (`activo`, filtros, `nombre_archivo`, prefijo).
4. Afinar selectores en modo prueba mirando capturas (mismo proceso que Galicia).

## OJO / convenciones
- **EL REPO ES PÚBLICO (GitHub). Nada de datos reales en archivos versionados**: ni montos, ni nombres
  de personas, ni mails, ni nombres de clientes/proveedores de un cliente, ni situación de deuda. Eso va
  en `clientes/<c>/privado/` o en los documentos que no se versionan (`clientes/navar/LEEME.md`,
  `clientes/navar/documentos/`, `docs/`: están en `.gitignore`, viven solo en esta Mac). En código,
  comentarios, pruebas y consignas de `tareas/`: ejemplos inventados. Los mails del aviso van en las
  Propiedades del script de Apps Script. (Incidente 04/10/2026: había datos reales en el repo; se
  limpió y se reescribió el historial.)
- **Nombre del archivo descargado**: Galicia deja el nombre ORIGINAL (trae el CUIT que usa el
  clasificador); Comafi RENOMBRA con el nombre de la empresa. Eso lo maneja `descargar_csv` de
  cada banco + `nombre_archivo` en el perfil.
- **Credenciales**: llavero del sistema vía `keyring` (Keychain en macOS, Administrador de
  credenciales en Windows), servicio `finauto:<cliente>:<banco>`. Por-usuario+por-máquina:
  NO viajan a otra máquina → regenerar con `setup_credenciales.py`.
- **Runtime** (perfil navegador, capturas, estado, log): `clientes/<c>/.run/<banco>/` (gitignored).
- **Python**: en la Mac, entorno virtual del repo (`.venv`, se activa con
  `source .venv/bin/activate`). En Windows, usar el intérprete real
  (`C:\Users\thoma\AppData\Local\Programs\Python\Python314\python.exe`); `python` a secas
  puede resolver al stub de Microsoft Store.
- **Playwright**: `python -m playwright install chromium` una vez.

## Cliente real: NAVAR S.A. (desde 12/09/2026, contrato 15/09)
Yerbatera en Corrientes. Vive en `clientes/navar/`: **leer su `LEEME.md` primero**: desde el 22/12/2026 es una
tarjeta de una página con el estado real. La historia completa está en `privado/HISTORIA.md`: no leerla entera, buscar con
grep. Al cerrar un paso, editar el renglón del tema en la tarjeta y anotar el detalle, con fecha, al final de la historia.

- **Fuente de verdad: la Sheet "NAVAR - Cash Flow"** (Google Sheets, en hora de Buenos Aires). Las
  LISTAS tienen los datos y las pantallas (Cash, Cash Semanal, Cash Mensual, Plan) son fórmula. Los
  scripts de Apps Script (`clientes/navar/herramientas/*.gs`) se pegan a mano en el editor; la copia
  al día vive en Drive `NAVAR - Datos/Scripts/`.
- **La notebook de NAVAR es el "servidor"** (Windows, `C:\finauto`, sin servidor pago). Tiene la
  bajada de Tango por API a las 07:30 (`ingestas/tango_live.py`), el bot de Galicia a las 07:00 y el
  vigilante cada 15 min (`clientes/navar/herramientas/vigilante.py`). El vigilante mira
  `NAVAR - Datos` en Drive y corre los lectores (`lector/`). La Sheet importa lo nuevo cada hora.
  El código se actualiza allá con `actualizar.ps1`, que baja `main` de GitHub y **pisa el repo**
  (menos `.venv`, `.run`, `privado`). Por eso lo que depende de la máquina no va en archivos del repo.
- Thomas está conectado a la notebook por Chrome Remote Desktop: **los comandos de allá los corre
  él, de a uno**, y pega la salida.
- Datos reales en `clientes/navar/privado/` (gitignored) y en Drive. Nunca a GitHub. Codex SÍ puede verlos (decisión de Thomas, 19/11/2026).
- Tango: 8 consultas personalizadas de Live ("Finauto ...", customQuery 10-18) de las que depende
  la bajada. **No borrarlas ni editarlas.** Detalle en el LEEME.

## Cómo trabajamos (desde 22/09/2026)
- **Claude = cerebro, Codex = ejecutor.** El código de tareas aisladas lo escribe Codex, a partir de
  consignas en `tareas/<nn>-<nombre>.md`, en un worktree y rama propios. Claude escribe la consigna,
  revisa el diff y, **con el OK de Thomas**, mergea a `main` y sube a GitHub. Circuito completo en
  `tareas/LEEME.md`. Lo que necesita la Sheet, Drive o la pantalla de Thomas lo hace Claude.
- **Si Codex se queda sin cupo, Claude sigue la tarea** (Thomas, 21/12/2026) en el mismo worktree y rama, desde donde quedó, y lo
  anota en "Qué hice". Al terminar, la haya programado quien la haya programado, **Astra 6.3 la revisa y cruzan ideas** (qué
  corregiría, qué haría distinto) antes de pedirle a Thomas el OK de merge. Astra usa el mismo cupo que Codex: si tampoco responde,
  la tarea espera en su rama hasta que vuelva el cupo. Sin la revisión de Astra no se mergea.
- **Cuidar el cupo de ChatGPT** (Thomas, 26/12/2026; lo comparten todos los chats y Codex). Una revisión de Astra por tanda terminada, no por
  tarea, y a lo sumo una de cierre: lo que marque y sea rebuscado queda como mejora, sin otra vuelta. Siempre con `herramientas/astra.sh`, que
  manda los cambios adentro del pedido. Nada de tandas en paralelo. Las tareas chicas las programa Claude, no Codex.
- Hay chats en paralelo (bancos, cruce banco ↔ Tango): antes de crear una consigna, mirar
  `tareas/` y tomar el número libre siguiente. Al terminar, borrar el worktree y la rama mergeada.
- Nada sale a NAVAR sin validar los números antes (ver memoria del proyecto).
- **Mapa de chats** (`docs/mapa_de_chats.md`, solo en esta Mac): dice qué chat lleva cada tema. Cada chat,
  al abrir o cerrar un tema, actualiza SU renglón (estado + fecha). Si un pedido es de un tema que lleva
  otro chat, avisarle a Thomas a cuál ir en vez de retomarlo.

## Estado / pendiente (06/10/2026)
- ✅ Tango por API, automático de punta a punta (tareas 18, 20, 22); 11 bajadas diarias desde la 48.
- ✅ Galicia: bot en la notebook, baja solo (tareas 17, 19, 23-26). Pendientes finos en el LEEME.
- ✅ Cruce banco ↔ Tango (tareas 40, 45-47) y mail semanal del cruce (49). ✅ Cuotas reales de
  préstamos (50). ✅ Cajas de A y AA en el cash, con cuenta de Tango y leyenda (48).
- ⬜ Macro (usuario bloqueado), BBVA (Akamai: manual), Nación (escaneado; tarea 21), Corrientes.
- ⬜ Planes de ARCA: la planilla trae solo la próxima cuota de cada plan; faltan las siguientes
  (se pidió a NAVAR cuántas cuotas quedan). ⬜ Reintentos solos todo el día + mails en criollo.
  ⬜ Tablero web con los bloques del Cash nuevo.
- ⬜ Producto general (fuera de NAVAR): piezas 2-6 del README. **MAGA descartado (07/10/2026)**: no
  se avanza con ellos; su código queda en el repo pero no se mantiene.

## Preferencia de Thomas
Consultarle antes de cambios grandes; dejar todo lo más limpio y comentado posible. Thomas no
programa: los comentarios tienen que explicar el "qué/por qué" en criollo.

## Codex = espejo de Claude (desde 19/11/2026)
Thomas paga los dos y no puede quedarse sin cupo en la mitad de una reunión o de un proyecto. Codex tiene
acceso total (datos reales, Drive, la Mac) y tiene que poder seguir cualquier tema donde lo dejó Claude, y
al revés. Es un control cruzado: cada uno puede revisar lo del otro y pedirle cosas.
- **El contexto vive en archivos, no en los chats.** Cada chat, al cerrar un paso importante, deja el estado
  en el LEEME de su tema (sección "Dónde estamos" con fecha) o en su `estado_*.md`. Sin eso no hay traspaso.
- Para retomar un chat desde su último mensaje: `python herramientas/retomar_chat.py --lista` y
  `--chat <id o título>` (tarea 95). Las copias de chats que Codex importa solas quedan congeladas: no usarlas.
- Codex le pide cosas a Claude con `herramientas/claude.sh -p "..."`; Claude a Codex con `codex exec`.
- **Modelo según la tarea:** los chats corren en Sonnet por defecto. Consultas y estados: Sonnet (o Haiku
  vía subagente). Validar números difíciles o diseñar algo grande: subagente `validador` (Opus). Código: Codex.
  Del lado de Codex, el modelo también va según la tarea: programar una consigna de `tareas/` con
  `codex exec -m gpt-6-astra`; decisiones grandes, diseño o revisar algo difícil, consulta a Astra
  (`gpt-6.3-astra`, solo lectura, con el codex de la app ChatGPT). Las decisiones de un cliente se anotan con las dos
  opiniones (Claude y Astra) y lo que eligió Thomas (ej.: `00 Decisiones.md` de la carpeta del cliente en Drive).

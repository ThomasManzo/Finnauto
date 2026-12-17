# Tarea 120 — Plataforma: cimientos (modelo de datos común + importador del cliente piloto)
Estado: aprobada (mergeada 17/12/2026)
Rama: tarea/plataforma-cimientos

## Objetivo
Arrancar el **software general de Finauto** (la "plataforma"): una aplicación nueva, en su propia carpeta, que guarda en
**una sola base de datos** los datos de todos los clientes con **el mismo formato**, venga de donde venga cada dato.

En esta tarea hay que hacer solo los cimientos:
1. el esqueleto de la aplicación;
2. el **modelo de datos común**;
3. un **importador** que copia a esa base los archivos que ya baja hoy el cliente piloto (el importador de e-commerce,
   perfil `horizon-global`);
4. un **resumen para validar** los números contra lo que el cliente ve hoy.

Todavía no hay pantallas para clientes ni servidor. Todo se prueba en la Mac.

## Contexto
- Hoy cada cliente tiene su propio "motor":
  - el de la yerbatera calcula en una Google Sheet con Apps Script y en Python (`lector/`, `simulador/`, `dashboard/`);
  - el piloto baja datos con Python (`ingestas/mercado_datos.py` y el bot de Galicia, con launchd en la Mac) y calcula
    todo en Apps Script.
- La decisión de Thomas (17/12/2026) es tener todo el código en GitHub y todos los datos en un solo servidor.
  Para eso la plataforma usa **Python + Django + Postgres**, y más adelante se sube a **Render**.
  - **Postgres desde el principio**, también en la Mac. SQLite guarda los decimales como números con coma flotante y
    las sumas de plata pueden no dar exacto.
  - Para no instalar un servicio en la Mac, probar primero con un Postgres que se instala con pip dentro de
    `plataforma/.venv` (por ejemplo, el paquete `pgserver`): arranca solo y guarda sus datos en `~/finauto-plataforma/pg/`.
  - Si eso no funciona, **no instalar nada con brew**. En ese caso: SQLite, los totales del resumen se suman en Python
    con `Decimal` (no con `SUM` de la base), y se anota en "Qué hice" que falta probar en Postgres.
- Esta revisión la pidió Thomas y la hizo Astra (ChatGPT) el 17/12. Sus cambios ya están en esta consigna.
- **Regla de oro: esta tarea NO toca nada de lo que usan los clientes hoy.** Ni `ingestas/`, ni `bots/`, ni `lector/`, ni
  `nucleo/`, ni los `.gs`, ni las Sheets, ni los archivos de Drive, ni launchd.
  - El importador **solo lee** los CSV (los abre en modo lectura) y **copia** su contenido a la base nueva.
  - No mueve, no renombra y no escribe nada en la carpeta de origen.
- El formato de los CSV del piloto está documentado en Drive, en
  `~/Library/CloudStorage/GoogleDrive-*/Mi unidad/01 Trabajo/Finauto/Clientes/Horizon Global/04 Sistema/formato_datos.md`
  (secciones "Archivos que deja Conexiones"), y los CSV reales están en la carpeta `Datos/` de al lado.
  - **Podés leerlos** para conocer las columnas y probar el importador en tu máquina.
  - **El repo es público:** ningún dato real puede quedar en archivos versionados. Ni montos, ni nombres, ni números de
    venta, ni CUIT, ni la ruta con el mail de la cuenta. Las pruebas usan CSV chicos **inventados**.
  - Archivos que hay hoy: `ml_ventas.csv`, `ml_publicidad.csv`, `mp_movimientos.csv`, `mp_liberaciones.csv` (no está
    documentado: deducí sus columnas del encabezado), `mp_saldo.csv`, `galicia_movimientos.csv`, `galicia_saldo.csv`,
    `tn_ordenes.csv`, `dolar.csv`, `dolar_tipos.csv` (oficial/MEP/blue; tampoco documentado) y `control.json`.
- **Ojos con dos detalles del formato:**
  - En `ml_ventas.csv` y en `tn_ordenes.csv`, una venta con varios productos trae varias filas, y los importes de la venta
    van **solo en la primera fila** (la "cabecera"). Si se suman todas las filas, se duplica.
  - `descuento` y los cargos de Mercado Libre vienen negativos.
- Quien opera esto no programa. Comentarios en criollo: qué hace cada cosa y por qué.

## Archivos permitidos
Todo **dentro de una carpeta nueva `plataforma/`** en la raíz del repo, y además esta consigna (sección "Qué hice").
No se toca ningún otro archivo del repo: tampoco `requirements.txt`, `.gitignore` ni `CLAUDE.md`. Si hace falta, se anota
en "Qué hice" y se pregunta.

## Resultado esperado

### 1. Esqueleto (`plataforma/`)
- Un proyecto Django (versión LTS vigente, 5.2.x) con `manage.py` y la configuración en `plataforma/finauto/`.
- `plataforma/requirements.txt` propio, con versiones fijas. Se instala en un entorno propio, `plataforma/.venv`, que el
  `.gitignore` general ya excluye. El `.venv` del repo **no se toca**.
- Configuración por variables de entorno, sin secretos en el repo:
  - `FINAUTO_SECRET_KEY`: si falta y `FINAUTO_DEBUG=1`, usar una clave de desarrollo; si falta sin debug, cortar con un
    mensaje claro.
  - `FINAUTO_DB_URL`: la URL de Postgres. Si no está, se usa el Postgres local de `~/finauto-plataforma/`, **fuera del
    repo**. Crear la carpeta si no existe, con permisos solo para el usuario (700), porque tiene datos financieros.
  - `USE_TZ = True`: los instantes con hora se guardan en UTC y los períodos (día, mes) se calculan en hora de Buenos Aires.
    Las fechas contables sin hora (fecha de un movimiento bancario, de una cotización) van como fecha simple. Idioma: castellano.
- `plataforma/LEEME.md` en criollo: qué es, cómo se instala, cómo se importa, cómo se corren las pruebas y cómo se ve el
  resumen. Comandos copiables.

### 2. Modelo de datos común (app `datos`)
Todo es "de un cliente": **cada tabla tiene su cliente** (salvo las que son de todos, como el dólar).
- `Cliente`: nombre corto único (ej. `horizon-global`), nombre visible, activo.
- `Membresia`: un usuario de Django con un cliente y un rol (`dueno` / `operativo`; por ahora solo se guarda). Un usuario
  puede tener varios clientes. Para ver todos los clientes hace falta un **permiso explícito**, por ejemplo
  `datos.ver_todos_los_clientes`. Ser "staff" de Django no alcanza.
- `Cuenta`: banco, billetera (Mercado Pago) o caja. Lleva entidad, un identificador propio dentro del cliente (por ejemplo,
  `galicia-principal`, `mercadopago`), moneda y descubierto (opcional). Un cliente puede tener varias cuentas del mismo
  banco y varias tiendas: el identificador las distingue.
- `Movimiento`: cuenta, fecha, fecha de liberación o acreditación (opcional), descripción, monto **con signo**, moneda,
  tipo (impuesto / comisión / transferencia / venta / otro), id externo, origen (qué archivo o fuente) y la corrida que
  lo trajo.
- `SaldoDiario`: cuenta, fecha, saldo, y además `disponible` y `a_liberar` para las billeteras.
- `Venta` y `VentaItem`: canal (`mercadolibre` / `tiendanube` / `mostrador`), id externo, fecha, estado, y los importes
  de la venta (bruto, cargos, envío cobrado, costo de envío, descuentos, reembolsos, otros cargos, total, neto cobrado).
  Los productos van en `VentaItem`: sku, título, unidades, precio unitario. **Así nunca se duplican importes.**
  Para ML, guardar también provincia, forma de entrega e ids de pago de MP.
- `PublicidadDiaria`: fecha, publicación, costo, clics, ventas atribuidas.
- `Cotizacion` (común a todos): fecha, tipo (`oficial` / `mep` / `blue`), compra, venta, fuente.
- `Liberacion` (para `mp_liberaciones.csv`): cuándo se libera cada pago de MP. Va en una tabla aparte, para no duplicar
  movimientos.
- `Corrida`: cada importación. Lleva cliente, fuente, inicio, fin, estado (`ok` / `fallo` / `parcial`), filas leídas,
  nuevas, actualizadas, repetidas y rechazadas, y mensaje. De `control.json` alcanza con guardar la última corrida que
  informa, por fuente.
- **Esta tarea no incluye:** cobrar/pagar, deudas, stock, contenedores ni planillas de carga. Van en tareas siguientes.

**Claves únicas (para no duplicar nunca):**
- Cada tabla importada tiene una **restricción única en la base** por `cliente + fuente + cuenta o tienda + identificador estable`.
- Identificadores estables:
  - ML: id de venta;
  - Tiendanube: número de orden;
  - MP: id de origen más tipo de transacción;
  - saldos y cotizaciones: la fecha (más el tipo).
- Para los archivos sin identificador (los movimientos de Galicia): fecha, importe, saldo, concepto y referencia, más el
  número de aparición de esa misma combinación en el día. Así, dos movimientos legítimos idénticos no se pisan.
  Documentar esa estrategia en `plataforma/datos/MAPEO.md`.

**Que un cliente no pueda mezclarse con otro:**
- La base y el modelo impiden relacionar datos de clientes distintos. Ejemplo: un `Movimiento` del cliente A con una
  `Cuenta` del cliente B tiene que dar error al guardar.

**Reglas de dinero y fechas:**
- La plata siempre en `Decimal` (`DecimalField`, 2 decimales; cotizaciones con 4). **Nunca `float`.** Al leer los CSV,
  pasar de texto a `Decimal` sin pasar por `float`.
- Moneda explícita en cada importe (`ARS` / `USD`).
- Fechas con zona de Buenos Aires.

**Separación entre clientes (lo más importante de seguridad):**
- Un único lugar del código que, dado un usuario, devuelve solo los datos de sus clientes; por ejemplo, un manager o una
  función `para_usuario(usuario)`.
- Pruebas que demuestren que el usuario del cliente A **no ve nada** del cliente B y **no puede escribir** en él.

**Mapeo documentado (`plataforma/datos/MAPEO.md`, en criollo):**
- de cada archivo, qué columna va a qué campo y con qué signo;
- qué fecha manda para asignar el mes de cada número (venta: fecha de venta; movimiento: fecha del movimiento);
- cómo se tratan las cancelaciones, los reembolsos, los días sin cotización y los saldos que faltan;
- las fórmulas exactas del resumen.

**Nunca se suman importes de monedas distintas.**

### 3. Importador (comando `importar_csv`)
`python manage.py importar_csv --cliente horizon-global --carpeta "<ruta a Datos>"`
- Lee los archivos de la lista de arriba que encuentre en la carpeta. Si falta uno, lo informa y sigue con los demás.
- Para cada archivo crea una `Corrida` con lo que pasó.
- **Se puede correr mil veces sin duplicar.** Cada fila tiene una clave única: id externo o, si no hay, una huella de
  la fila. Si una fila ya está, no se vuelve a cargar; si cambió (por ejemplo, una venta que pasó a entregada), se actualiza.
- Arma las cabeceras de venta y sus items respetando la regla de "importes solo en la primera fila".
- Cada venta se guarda con sus items **de una sola vez** (transacción): o entra completa o no entra. Si una venta ya
  estaba y cambiaron sus items, los items quedan exactamente como en el archivo.
- Si el cliente no existe, el comando avisa y corta. Las cuentas que hagan falta (por ejemplo, Galicia y MP) se crean
  solas la primera vez.
- Comando `crear_cliente --cliente horizon-global --nombre "..."` para el arranque desde cero.
- Si una fila viene rota, no frena todo: se cuenta, se anota en el mensaje de la corrida (sin datos del cliente en el log)
  y se sigue.
- El código que entiende los CSV de este cliente va en un **adaptador** separado (por ejemplo `datos/adaptadores/csv_ecommerce.py`).
  Mañana, el adaptador de otro cliente (Tango, extractos de banco) carga las mismas tablas.
- Se puede leer `--carpeta` desde una variable de entorno para no escribir la ruta cada vez.

### 4. Resumen para validar (comando `resumen`)
`python manage.py resumen --cliente horizon-global --mes 2026-11`

Imprime en castellano, con totales del mes:
- ventas de ML y de Tiendanube: cantidad, total y neto;
- comisiones y cargos de ML;
- publicidad;
- movimientos de MP y de Galicia: entradas, salidas y neto;
- saldo de cierre del mes de Galicia y de MP (disponible y a liberar);
- dólar oficial comprador del último día.

Sirve para que Claude compare estos números contra el tablero actual del cliente, **fuera del repo**.

### 5. Pruebas
Con el runner de Django (`python manage.py test`), usando CSV **inventados** en `plataforma/datos/pruebas/ejemplos/`. Tienen
que cubrir:
- que importar dos veces no duplica, y que una venta modificada (cambió el estado o le sacaron un item) se actualiza bien;
- que dos movimientos de Galicia idénticos el mismo día quedan como dos;
- que si la importación falla a mitad de una venta, no queda una venta a medias;
- que un movimiento no se puede asociar a una cuenta de otro cliente;
- que la regla de la cabecera no duplica importes (una venta con 3 productos);
- que una fila rota no frena la importación;
- los montos con signo y en `Decimal`, incluidos valores como `-1234.5` y `0`;
- la separación entre clientes;
- que el importador **no modifica** la carpeta de origen (comparar huellas de los archivos antes y después);
- el resumen sobre los datos de ejemplo, con totales calculados a mano en la prueba.

## Comprobaciones
(Todas con `FINAUTO_DEBUG=1` en el entorno.)
1. `cd plataforma && python3.13 -m venv .venv && .venv/bin/pip install -r requirements.txt` instala sin errores.
2. `.venv/bin/python manage.py check` y `.venv/bin/python manage.py makemigrations --check` no dan error. Las migraciones
   van commiteadas.
3. `.venv/bin/python manage.py test` pasa completo, **sobre Postgres** (o, si no se pudo, decirlo en "Qué hice").
4. `migrate`, `crear_cliente` y después `importar_csv` sobre la carpeta **real** del piloto (solo en tu máquina)
   terminan bien. Correrlo dos veces da 0 filas nuevas la segunda vez.
5. `resumen --mes 2026-11` imprime los totales.
6. Antes y después de importar, sacar la huella (sha256) de cada archivo de la carpeta real de Drive: tienen que ser
   iguales. `git status` del repo: no cambió nada fuera de `plataforma/` y de esta consigna. Los datos quedaron en
   `~/finauto-plataforma/` y no en el repo.
7. `git diff main --stat` muestra solo `plataforma/` y esta consigna. `grep` de control: no hay montos reales, nombres,
   mails ni rutas con el mail de la cuenta.

## Qué hice

- Armé el proyecto Django, los modelos, las migraciones, el control de acceso por membresía y los comandos de alta, importación y resumen. Dejé los pasos de uso en `plataforma/LEEME.md`, el detalle de columnas y fórmulas en `plataforma/datos/MAPEO.md` y las pruebas inventadas en `plataforma/datos/pruebas/`.
- Comprobaciones 1 y 2. Instalé las dependencias fijadas en `plataforma/.venv` con Python 3.13. Usé Django 5.2.20, psycopg 3.3.10 y el paquete `embedded-postgres` 18.6.0, que incluye Postgres para esta Mac. Pasaron `pip check`, `manage.py check` y `makemigrations --check`.
- Comprobación 3. Pasaron 10 pruebas de Django sobre Postgres. Cubren cargas repetidas, cambios de ventas y movimientos, reversión de una venta incompleta, aislamiento entre clientes, signos, monedas y el resumen de ejemplo.
- Comprobaciones 4 y 6. Corrí las migraciones y di de alta al piloto. Importé todos los archivos de su carpeta sin rechazos. La segunda carga dio cero filas nuevas y cero actualizadas. Comparé SHA-256 antes y después. Los archivos de origen conservaron sus huellas y la base quedó en `~/finauto-plataforma/pg/`, con acceso solo para el usuario local.
- Comprobación 5. El resumen de noviembre quedó en `~/finauto-plataforma/resumen_2026-11.txt`. Cotejé cada línea con un cálculo hecho directamente sobre los CSV. Para la revisión queda compararlo con el tablero actual.
- Comprobación 7. Revisé el diff contra `main` y los archivos a commitear. Los cambios están en `plataforma/` y esta consigna. Los ejemplos son inventados y la base y el resumen privado quedaron fuera del repo.
- El neto de Mercado Libre sale de los pagos con datos de liquidación y muestra su cobertura. El reporte de Mercado Pago trae renglones distintos con el mismo id y tipo, así que la clave conserva también el orden de aparición. Si el exportador reordena esos renglones, puede reasignar la aparición. El mapeo deja asentadas ambas decisiones.

## Revisión
Claude, 17/12/2026:
- **Código:** revisado. Incluye modelos, vínculos entre clientes (también como restricción de la base), acceso por membresía
  con permiso explícito, adaptador, claves únicas, transacción por venta y resumen. Sin datos reales en el diff. Las 10
  pruebas pasan sobre Postgres (`embedded-postgres`, sin instalar nada con brew). El repo principal y los archivos de Drive
  quedaron sin cambios.
- **Validación contra el tablero actual** (subagente validador, detalle fuera del repo): el importador copia bien. Los 19
  números del resumen, rehechos desde los CSV, dan igual al centavo. Contra el tablero, 9 coinciden y 9 difieren por
  criterio del resumen. Hay 1 diferencia de origen: el saldo diario de Galicia del CSV se toma antes de los últimos
  débitos del día.
- **Para las tareas siguientes (no bloquean esta):**
  - la caja de MP tiene que salir del reporte de liberaciones, porque el de liquidaciones no trae los retiros;
  - el neto de ML y el conteo de Tiendanube tienen que excluir las ventas canceladas o anuladas, como el tablero;
  - el neto de Tiendanube no viene en el CSV;
  - faltan mostrador, venta bruta, Flex y "a liberar".
- **Veredicto:** aprobable como cimientos. El resumen es una herramienta interna de control, no algo que se le muestre al cliente.


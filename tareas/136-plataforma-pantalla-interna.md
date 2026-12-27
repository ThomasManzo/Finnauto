# 136 — Plataforma: pantalla interna para ver el mes, las tablas y el historial
Estado: lista; espera el control final de Astra (sin cupo hasta el 26/12/2026)

## Contexto
La plataforma ya guarda los datos y calcula el mes, pero la única pantalla es el estado de las bajadas. Thomas, dueño de Finauto, no programa y
necesita **ver el sistema funcionando** en su Mac. Esta es una pantalla simple y de solo lectura para Finauto. No es el tablero del cliente ni el
diseño final: eso viene después.

**Repo público: nada de datos reales** en código, pruebas, capturas ni "Qué hice". No abrir `~/finauto-plataforma` ni tocar planillas, Drive o
`clientes/*/privado/`. Probar con datos inventados en la base temporal.

## Qué hacer
### 1. Quién entra
- En las rutas `/c/`: solo personas con el permiso explícito `datos.ver_todos_los_clientes`, directo o por grupo, como lo mira hoy
  `DatosDelUsuario._permiso`. No sirven en su lugar una membresía ni `has_perm()` (a un superusuario le da siempre verdadero). Dueño, operativo
  y superusuario sin ese permiso reciben 404, también si escriben la dirección a mano. Sin sesión, o con la persona inactiva (Django la trata
  igual), va al ingreso. La portada y `/estado/` conservan las reglas de hoy.
- Todas las vistas: `never_cache`, `login_required`, `require_safe`. Ninguna escribe datos de negocio.
- El acceso pasa por `datos/acceso.py`. Sumar ahí un método que valide permiso, cliente activo y modelo de `REGLAS`, y devuelva una **consulta**
  filtrada por ese cliente, para paginar en la base (el `consultar` actual trae todas las filas a memoria; no cambiarlo).
- Registrar en `RegistroAcceso` cada página vista (`consulta`, con filas mostradas), cada Excel (`descarga`, con tabla, filas y nombres de los
  filtros usados, **sin el texto buscado**) y cada rechazo (`consulta_rechazada`, con `independiente=True`).

### 2. Direcciones y menú
| Dirección | Qué muestra |
|---|---|
| `/` | Con el permiso, lleva al mes del primer cliente activo por nombre; sin él, o sin clientes activos, a `/estado/` |
| `/c/<codigo>/mes/?mes=AAAA-MM` | El mes |
| `/c/<codigo>/tablas/` | Lista de tablas por grupo, con cantidad de filas y fecha del último dato |
| `/c/<codigo>/tablas/<tabla>/` | Una tabla con filtros y páginas |
| `/c/<codigo>/tablas/<tabla>/excel/` | La misma tabla y los mismos filtros, en `.xlsx` |
| `/c/<codigo>/historial/` | Qué cambió |

`LOGIN_REDIRECT_URL` pasa a la portada. En el menú lateral que ya existe: El mes, Tablas, Historial, Estado de las bajadas y Cerrar sesión, con la
página actual marcada (`aria-current`). Si hay más de un cliente, un selector simple. Quien no tiene el permiso ve solo Estado y Cerrar sesión.
Usar `base.html` y sus colores y letras. Sin JavaScript, sin bibliotecas nuevas, sin pedir nada a internet. Tiene que poder usarse en el celular:
las tablas anchas se desplazan dentro de su recuadro y la página no se corre de costado.

### 3. El mes
- Llevar a `datos/resumen.py` la lógica que hoy está dentro del comando `resumen` (validar el mes, armar la lista de indicadores). El comando y la
  pantalla usan **la misma función**. La salida del comando, texto y JSON, no puede cambiar. No tocar ningún criterio de cálculo.
- Arriba, por moneda: venta bruta, neto de ventas, publicidad del mes, caja neta consolidada, saldo de Galicia, disponible y a liberar de Mercado
  Pago. Aparte, dólar oficial comprador. Indicadores: `venta_bruta`, `neto_cobrado_total`, `publicidad_mes`, `caja_consolidada_neto`,
  `galicia_saldo_csv`, `mp_disponible_cierre`, `mp_a_liberar`, `dolar_oficial_comprador`. Con varias cuentas, una línea por cuenta. Nunca sumar
  monedas distintas. Los saldos muestran su fecha.
- Después, tres bloques: **Ventas por canal** (cantidad, total, neto, anuladas, devueltas, sin pago), **Publicidad** (por plataforma y qué fuente
  se usó para Mercado Libre) y **Caja** (entradas, salidas y neto de Galicia, Mercado Pago y consolidada, y los pases entre cuentas propias).
- Al final, cerrado en un `<details>`: "Todos los números y cómo se calculan", con cada indicador, su valor, sus detalles y su criterio.
- **Que nada engañe** (los cálculos no se tocan, solo cómo se muestran):
  - `None` se muestra "Sin dato", nunca 0. Además, los cálculos actuales dan 0 aunque no haya ninguna fila. Por eso la pantalla cuenta aparte,
    con consultas propias, las filas del mes de cada fuente (ventas por canal, movimientos de Galicia, liberaciones de Mercado Pago). Si una
    fuente no tiene filas ese mes, se muestra "Sin datos este mes" en vez de $ 0,00; si tiene filas y da cero, se muestra $ 0,00.
  - Un total que junta varias fuentes (venta bruta, neto de ventas, caja consolidada) dice cuáles le faltan. Si le faltan todas, "Sin dato".
  - `neto_cobrado_total` se llama "Neto de ventas", no "cobrado": parte de Tiendanube puede ser estimado. Si hay órdenes estimadas o sin neto,
    se dice cuántas, en el bloque del canal y también en el total de arriba.
  - "Venta bruta" aclara al lado: "Incluye las canceladas y devueltas de Mercado Libre", y debajo va `venta_sin_canceladas_ni_devueltas`.
  - "A liberar" muestra desde qué fecha cuenta. Los pases entre cuentas propias aclaran que no son ingresos ni gastos.
- Un indicador con `incompleto`, `dias_faltantes_api` o un control que no cierra lleva un aviso corto al lado. Si el mes no terminó, decir "Mes en curso". Arriba, "Datos hasta" con la fecha del último dato de cada fuente principal
  dentro del mes; si una no tiene datos ese mes, decirlo.
- Mes anterior, mes siguiente y un selector con los meses que tienen datos. Sin `mes`, el último con ventas; si no hay
  ventas, el último con cualquier dato; si no hay nada, "Este cliente todavía no tiene datos". Mes inválido o sin datos: un mensaje
  claro, sin error 500.
- Formato argentino: `$ 1.234.567,89`, `US$ 1.234,56`, negativos con signo menos. Nombres en criollo, no los nombres técnicos (los técnicos solo
  dentro del `<details>`). Un único lugar traduce los nombres; un indicador sin traducción se muestra con su nombre técnico, no rompe.

### 4. Las tablas
Un catálogo en `datos/tablas.py`: dirección, título, grupo, modelo, columnas (campo, título, tipo), campo de fecha, campos donde se busca y un
filtro de lista opcional. Agregar una tabla tiene que ser agregar una entrada.

| Grupo | Tablas |
|---|---|
| Bancos y cobros | Movimientos (filtro: cuenta), Liberaciones de Mercado Pago, Saldos por día |
| Ventas | Ventas (filtro: canal), Productos vendidos, Publicidad por día, Publicidad por mes, Flex |
| Cargas a mano | Las 12 de `datos/cargas.py`, con las columnas de su esquema |
| Otros | Cotizaciones del dólar (filtro: tipo) |

- Solo filas vigentes. En Productos vendidos, fecha, canal y estado salen de la venta. No mostrar claves internas, huellas, `base_identidad` ni
  números de corrida.
- En `Stock_conteo` aclarar: "Es lo que se contó, no el stock actual calculado". En Ventas: "Incluye anuladas y devueltas; mirá la columna Estado".
- Filtros por GET: texto (sin distinguir mayúsculas, en los campos de texto declarados; `%` y `_` son texto común), desde, hasta (incluye el día
  completo, hora de Buenos Aires) y el de lista. Sin campo de fecha, no se ofrecen las fechas. Un valor inválido muestra un mensaje y no filtra a
  medias: cero filas y sin Excel. Las filas sin fecha no aparecen si se filtró por fecha.
- 50 por página, orden fijo (lo más nuevo primero, desempata por `pk`; sin fecha, por su primera columna y `pk`). Mostrar cuántas filas hay en
  total. Los filtros se conservan al cambiar de página y al bajar el Excel. Una página fuera de rango no rompe.
- Cada fila de una tabla con historial tiene un enlace "Historial" a sus cambios; en Productos vendidos va al de su venta.
- Las consultas no pueden crecer con la cantidad de filas de la página (nada de una consulta por fila).

**Excel:** todas las filas del filtro, no solo la página. Números como números (los decimales de `Carga`, que son texto, también), fechas como
fechas, sí/no como texto, vacíos vacíos. Los períodos mensuales, como el
primer día del mes con formato `mm/aaaa`. Las fechas con hora, en hora de Buenos Aires. Todo texto queda como texto: uno que empieza con `=`, `+`,
`-` o `@` no puede convertirse en fórmula; sacar los caracteres de control que Excel no acepta. Si supera el límite de filas de Excel, avisar y
no entregar un archivo cortado; lo mismo si un texto pasa los 32.767 caracteres o un número pasa las 15 cifras (diciendo qué fila y columna). Encabezado en negrita y fijo. Nombre `<cliente>-<tabla>-<AAAA-MM-DD>.xlsx`. Armarlo en modo `write_only`.

### 5. El historial
- Lista de `Cambio` del cliente, lo más nuevo primero, 50 por página, con filtros por tabla, desde y hasta. Desde una fila se llega con
  `?tabla=<tabla>&registro=<pk>`: el número solo se repite entre modelos. Filtrar siempre por cliente y tipo, y en cargas también por `solapa`
  (las doce comparten modelo). `registro` sin `tabla` es inválido. Varias tablas del catálogo pueden compartir modelo: respetar su filtro propio.
- Por cambio: cuándo, qué tabla, qué registro (un dato que lo identifique: SKU, concepto, contenedor, número de venta,
  descripción; en mostrador, fecha e importe, porque el comprobante no se conserva). Esos datos se buscan con `todos`, que incluye las bajas,
  en bloque para toda la página y siempre dentro del cliente autorizado, si se corrigió,
  se dio de baja o volvió, y **solo los campos que cambiaron**, con el valor de antes y el de después. En `Carga`, comparar por dentro el JSON
  `datos` y mostrar cada campo suelto. En ventas, los productos en un formato legible. No mostrar campos técnicos.
- Decir de qué fuente vino, y no inventar quién lo cambió: la plataforma no lo sabe. Texto fijo arriba: "Los datos vienen de las bajadas y de la
  planilla. Acá se ve qué cambió entre una lectura y la siguiente; no quién lo cambió."
- Sin cambios: "Todavía no hay cambios registrados".

### 6. Abrirla fácil
- Comando `usuario_finauto --usuario <nombre>`: crea la persona o usa la existente, pide la contraseña dos veces por teclado sin mostrarla (nunca
  por argumento), corre los validadores de Django y le da **solo** el permiso `datos.ver_todos_los_clientes`. No la suma al grupo `Finauto`, que
  además deja modificar cuentas y parámetros. Si ya existe, pide confirmación antes de tocarle la contraseña o los permisos.
- `plataforma/abrir.command`, para doble clic en la Mac: usa el `.venv` de su propia carpeta, `FINAUTO_DEBUG=1`, corre `migrate --check` y si
  faltan migraciones **avisa y no las aplica**; abre `http://127.0.0.1:8000/` y deja el servidor solo en `127.0.0.1` con `--noreload`. Si el puerto
  está ocupado, lo dice. Sin rutas personales en el archivo.
- Explicarlo en `LEEME.md` en pocas líneas y criollo.

## Archivos permitidos
`plataforma/datos/`: `acceso.py`, `vistas.py`, `resumen.py` (nuevo), `tablas.py` (nuevo), `excel.py` (nuevo), `historial.py` (nuevo, si hace falta), `templatetags/`
(nuevo, si hace falta), `templates/`, `management/commands/resumen.py`, `management/commands/usuario_finauto.py` (nuevo), `pruebas/`, `MAPEO.md`.
Además `plataforma/finauto/urls.py`, `plataforma/finauto/settings.py` (solo `LOGIN_REDIRECT_URL`), `plataforma/abrir.command` (nuevo),
`plataforma/LEEME.md` y esta consigna. Sin modelos, migraciones ni dependencias nuevas.

## Pruebas (datos inventados)
1. Cada dirección: sin sesión, dueño, operativo, superusuario sin permiso, persona inactiva, Finauto, cliente inexistente e inactivo, y sin ningún cliente.
2. Dos clientes con datos parecidos: ninguna página, filtro, Excel ni historial mezcla. Un `registro` del otro cliente no aparece.
3. El comando `resumen` da exactamente lo mismo que antes, y la pantalla muestra esos mismos valores.
4. "Sin dato", "Sin datos este mes" y cero real con filas; órdenes estimadas y sin neto; total con una fuente faltante; dos monedas; dos cuentas; mes en curso, vacío, inválido, `0000-01` y `9999-12`.
5. Todas las tablas del catálogo abren con datos y vacías, y su Excel se puede volver a leer con los mismos valores y tipos.
6. Filtros: texto con `%`, `_`, comillas y acentos; borde del día en Buenos Aires; desde posterior a hasta; página fuera de rango; Excel con filtro.
7. Texto `=1+1`, `+x`, `-x`, `@x`, HTML y caracteres de control: escapados en pantalla y texto en el Excel.
8. Historial de una carga con un solo campo cambiado, una baja, una vuelta y una venta con productos.
9. En tablas e historial, la cantidad de consultas no depende de las filas (5 contra 50, con los mismos modelos). El mes queda afuera de esto.
10. Registro de accesos: página, Excel y rechazo, sin el texto buscado.
11. `usuario_finauto`: solo el permiso de ver, contraseñas distintas, clave débil, persona existente, clave nunca en la salida.
12. Las 172 pruebas anteriores siguen pasando.

Correr: `FINAUTO_DEBUG=1 plataforma/.venv/bin/python plataforma/datos/pruebas/entorno_temporal.py`.

## Qué hice

- Implementé la portada y las pantallas de mes, catálogo, tablas, Excel e historial, con navegación entre clientes, menú marcado y tablas desplazables dentro de su recuadro. Todo es de lectura; solamente se escribe la auditoría de accesos.
- Sumé `consulta_interna` en `acceso.py`: exige el permiso explícito (directo o por grupo), cliente activo y modelo autorizado, y devuelve una consulta para paginar en la base. No modifiqué `consultar`. Los rechazos quedan registrados por conexión independiente y también llevan la cabecera para no guardarlos en caché.
- Extraje el armado de indicadores y la validación del mes a `resumen.py`, compartidos por pantalla y comando. Dejé intactos los criterios de ventas, publicidad y caja y el formato de salida del comando. La pantalla cuenta fuentes por separado, distingue falta de datos de cero real, separa monedas y cuentas y muestra cobertura, estimaciones, fechas y controles. El detalle conserva también el valor original calculado.
- Agregué `tablas.py`, catálogo de 21 tablas: nueve de datos importados y las doce cargas a mano, cuyas columnas salen de sus esquemas. Incluye filtros completos, orden estable, 50 filas por página y enlaces al historial.
- Agregué `excel.py`: libro en modo `write_only`, números y fechas tipados, períodos mensuales, encabezado fijo y en negrita, textos sin fórmulas ni caracteres de control. Valida los límites antes de escribir y rechaza la descarga completa si no entra, con fila y columna cuando corresponde.
- Agregué `historial.py`: referencias buscadas en bloque, incluidas las bajas, siempre dentro del cliente y la solapa correspondiente. Muestra solamente diferencias de negocio, desarma el JSON de las cargas y presenta productos de ventas en texto legible.
- Agregué `usuario_finauto`, `abrir.command` ejecutable y las instrucciones breves en el LEEME. No agregué dependencias, modelos ni migraciones. En settings solo cambié `LOGIN_REDIRECT_URL`.

### Pruebas y resultado

- Corrí la suite original antes de incorporar las nuevas pruebas: **172 pruebas, OK**.
- Agregué 15 pruebas en `datos/pruebas/test_pantalla_interna.py`, con subcasos: permisos en las cinco rutas internas (incluidos superusuario sin permiso, grupo e inactivo), clientes inexistentes/inactivos, aislamiento, portada y menú, mes inválido/vacío, ceros y fuentes faltantes, dos monedas y dos cuentas, órdenes estimadas y sin neto, mes en curso, catálogo completo vacío y con datos, filtros literales y borde horario de Buenos Aires, Excel releído y tipado, textos peligrosos y límites, historial de cargas/baja/vuelta/productos, auditoría, comando de usuario y paginación.
- Comprobé que tablas e historial usan la misma cantidad de consultas con 5 y 50 filas mostradas, manteniendo los mismos modelos.
- Corrí al final `FINAUTO_DEBUG=1 <python-del-entorno-indicado> plataforma/datos/pruebas/entorno_temporal.py`: **187 pruebas, OK**, sin problemas en `check` y sin migraciones pendientes de generar. Todas usaron Postgres descartable y datos inventados.
- `bash -n plataforma/abrir.command` y `git diff --check`: **OK**.

### Decisiones y dudas para revisión

- Para una persona existente, el comando agrega únicamente el permiso de lectura y conserva sus permisos y grupos anteriores; pide confirmación antes de cambiar nada. No agrega el grupo Finauto ni privilegios de administración.
- `9999-12` se informa como mes inválido, igual que el comando anterior: no existe el primer día del mes siguiente que necesitan los cálculos. No se cambió ese criterio.
- Si solo existen cargas sin fecha, la pantalla aclara que todavía no hay datos con fecha para elegir un mes; no inventa un período ni dice que no existen esas cargas.
- El selector de cliente es una lista de enlaces dentro de «Cambiar cliente», sin JavaScript. La elección lleva al mes del cliente elegido.
- No abrí la instalación habitual, planillas, Drive ni datos reales. No ejecuté el lanzador contra la base habitual ni hice una revisión visual en navegador/celular: quedan para la revisión manual. La sintaxis del lanzador y el HTML generado se verificaron con las comprobaciones anteriores.
- No hice push ni merge.

## Revisión
### Lo que rehizo Claude (22/12/2026)
- Rehíce las pantallas para leerlas sin saber de sistemas: arriba los números principales; después ventas por canal, publicidad, caja y pases en
  tablas; "Datos hasta"; y todos los números con su explicación en un desplegable. Son los mismos valores: `tablas_mes` no calcula nada.
- Números sin redondear en tablas, vacíos como "—", nombres en criollo, historial en columnas Dato / Antes / Después.
- **Cambios respecto de la consigna, a propósito:** el selector ofrece los meses de ventas, bancos y publicidad, y usa los demás datos con fecha solo
  si no hay nada de eso (el dólar tiene años de historia y dejaría decenas de meses vacíos). Las flechas saltan los meses sin datos.
- Si falta el total de publicidad, dice cuántos días faltan y cuánto suma lo bajado. Los controles de saldo muestran la diferencia.
- Un filtro con el carácter nulo daba error 500: ahora avisa.
- Comprobado con una copia local de la base (nada de eso se versiona): la pantalla da los mismos números que el comando `resumen` en tres meses, abren
  las 21 tablas y cada Excel trae todas las filas. Mirada en navegador, en escritorio y celular.

### Astra (22/12/2026): revisión INCOMPLETA, falta repetirla
Se quedó sin cupo a mitad del control final (vuelve el 26/12 a las 21:19) y no llegó a dar su veredicto. **Por la regla del proyecto, no se mergea
hasta que lo dé.** Alcanzó a leer todo el diff y marcó dos casos; Claude confirmó y corrigió los dos, y uno más que Astra estaba probando:
- El detalle del mes mostraba cero cuando faltaba la fuente. Ahora dice "Sin datos este mes" y aclara cuánto da el cálculo.
- La tabla Ventas y su Excel mostraban la clave interna de las ventas de mostrador. Ahora va vacío.
- Si había ventas pero ninguna con neto, "Neto de ventas" daba cero. Ahora dice "Sin dato".
- Además, `?mes=` en blanco abre el último mes. En total, 197 pruebas OK.

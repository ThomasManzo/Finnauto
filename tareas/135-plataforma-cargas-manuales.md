# 135 — Plataforma: guardar todas las cargas a mano de la planilla
Estado: aprobada (falta el OK de merge de Thomas)

## Contexto
El equipo del cliente carga a mano, en una planilla, datos que ninguna conexión trae: productos, contenedores, conteos de stock, mermas, gastos
fijos, deudas. La plataforma hoy lee de esa planilla solo tres solapas (`Ventas_mostrador`, `Logistica_flex`, `Publicidad`), desde un Excel
descargado, con `importar_cargas`. Faltan las demás.
Esta tarea trabaja **solo con el Excel descargado**. Leer la planilla directo de Google es la tarea siguiente: dejar el lector separado del
origen, sin programar nada de Google acá.

**Repo público: nada de datos reales** en código, pruebas ni "Qué hice". No tocar `clientes/*/privado/`, planillas, Drive ni la base de
`~/finauto-plataforma`.

## Qué hacer
### 1. Un solo modelo para las cargas
Un modelo `Carga` que hereda de `Importado`: `solapa`, `clave`, `datos` (JSON) y `fecha` (puede ser nula). Única por cliente, solapa y clave.
Es la capa de entrada: los cálculos de caja, deuda y stock usarán después modelos o consultas tipadas. No hacerlos acá.
Los campos de cada solapa se definen en código, en una tabla corta (nombre, tipo, obligatorio). Así, un cliente con otra planilla suma una
definición y no una migración. En `datos`, los importes van como texto decimal exacto (nunca `float`) y las fechas como `AAAA-MM-DD`.
Usar lo que ya existe: `integridad.publicar`, originales, `Cambio`, freno de bajas, `Corrida` por solapa. No armar un circuito paralelo.

**Dónde hay que sumar `Carga` en el código actual** (hoy falla si no se hace; comprobado):
- `integridad.base()`: identidad `(solapa, base_identidad)`, con `True`. Sin esto cae en la última línea y busca `cuenta_id`, que no existe.
- `integridad.identidad_variable()` ya da verdadero porque el modelo tiene `clave`. Es lo que se quiere, para todas las solapas: la clave interna
  la pone la plataforma y `base_identidad` lleva la clave de la tabla de abajo, normalizada (mayúsculas, espacios, fecha ISO). Si hay
  una sola entrada y una sola vigente con esa identidad, priorizar la vigente para `Carga`, incluso si coincide el contenido de una baja anterior
  (hoy `publicar()` mira primero el contenido y podría reactivar la baja). No cambiar ese orden para los demás modelos.
- `integridad.publicar()` calcula mínimo y máximo de `fecha()`: ignorar las nulas; si no hay ninguna, `desde` y `hasta` son nulos.
- `importar_cargas` y `verificacion.repetir` eligen `Venta` por defecto: un único selector compartido que devuelva modelo y consulta. Para las
  nuevas, `Carga.todos.filter(cliente=cliente, solapa=nombre)`.
- `Cambio.validar_vinculos`, `acceso.REGLAS` (ver: dueño y operativo; guardar: nadie), `verificacion.MODELOS`, `fuente()`, `contenido()`,
  `cubre()`, historial y agrupación final.
- Migraciones nuevas equivalentes a la 0006 (vínculos del mismo cliente), la 0008 (tipo permitido en el disparador de `Cambio`) y la 0009 (historial
  protegido). No editar las migraciones existentes. La vuelta atrás tiene que restaurar los disparadores tal como estaban.
- `Cambio` guarda el JSON `datos` completo de antes y de después, no solo el campo que cambió.

### 2. Solapas, campos y clave
La fila 1 es una explicación y la fila 2 el encabezado; aceptar también el encabezado en la fila 1. `*` = obligatorio.

| Solapa | Campos | Clave |
|---|---|---|
| Productos | sku*, producto*, categoria, alias, activo, notas | sku |
| Contenedores | contenedor*, proveedor, fecha_pedido, fecha_salida, llegada_estimada, llegada_real, estado*, fob_usd, notas | contenedor |
| Contenedor_productos | contenedor*, sku*, unidades*, fob_unitario_usd, costo_nacionalizado_unitario_usd, notas | contenedor + sku |
| Contenedor_pagos | id*, fecha*, contenedor*, concepto*, moneda*, importe*, dolar, pagado_por, estado, notas | id |
| Stock_conteo | fecha*, sku*, unidades*, quien, ubicacion, notas | fecha + sku + ubicacion |
| Mermas | fecha*, sku*, unidades*, motivo, proveedor, Recuperado, notas | fecha + sku + motivo |
| Gastos_fijos | concepto*, proveedor, categoria, moneda*, importe_mensual*, desde*, hasta, con_iva, iva_revision, notas | concepto + proveedor + desde |
| Deudas | fecha*, acreedor*, concepto*, moneda*, importe*, vencimiento, pagada*, fecha_pago, notas | fecha + acreedor + concepto + moneda |
| Saldos_a_favor | fecha*, concepto*, importe*, fuente, notas | fecha + concepto |
| Impuestos_parametros | parametro*, tasa*, nota | parametro |
| DDJJ | periodo*, impuesto*, debito, credito, a_pagar, saldo_favor_tecnico, saldo_libre_disponibilidad, fecha_presentacion | periodo + impuesto |
| Historia_mensual | mes*, venta, margen_bruto, publicidad, gastos_fijos, resultado, fuente, notas | mes |

- `sku` puede venir como número en Excel (`1001.0`): se guarda `"1001"`. Se guarda en mayúscula y sin espacios en las puntas.
- `sí/no` se acepta con y sin acento, en cualquier combinación de mayúsculas, y se guarda como verdadero o falso. Vacío es "sin dato", no "no".
- Un campo opcional vacío queda **sin dato (`null`), nunca cero**. Un obligatorio vacío en una fila con datos rechaza la solapa, con el número de fila.
- Tipos: fechas (celda fecha o texto ISO); `periodo` y `mes` se guardan `AAAA-MM` y aceptan celda fecha o ese texto; importes y unidades con los
  decimales que trae la celda, hasta 15 cifras útiles, usando la conversión de flotantes a 15 cifras de `importe()` pero sin llamar a
  `monto()`, que limita a dos decimales: tasas y costos unitarios guardan su precisión original; `tasa` como fracción, tal como viene (0,21 no se convierte en 21).
- `fecha` del modelo: `fecha`; en Gastos_fijos, `desde`; en DDJJ e Historia_mensual, el día 1 del período; en Contenedores, `fecha_pedido`; en las
  demás, nula.
- Columnas calculadas (las que contienen "en pesos"): se ignoran. Una columna desconocida no frena: se anota su nombre en la corrida.
- Leer las celdas conservando `data_type` y rechazar las de tipo `e` en columnas importadas, incluso de texto: `.values` dejaría pasar `#REF!`.
- Si falta una columna obligatoria o hay una celda con error (`#REF!`, `#N/A`), se rechaza **esa solapa entera** y se conserva lo último bueno.
  Las otras solapas siguen.
- **No importar `Capital`** (movimientos de socios): tiene otro nivel de acceso. Debe quedar informado como "omitida a propósito".

### 3. Filas repetidas
- En Productos, Contenedores, Contenedor_pagos, Saldos_a_favor, Impuestos_parametros, DDJJ e Historia_mensual una clave repetida es un error:
  se rechaza la solapa y se dicen los números de fila. Comparar la clave ya normalizada.
- En las demás puede haber dos filas con la misma identidad: conservar ambas, no sumarlas. Reordenarlas no cambia nada. Si se edita una de dos
  repetidas, se acepta que quede como baja + alta: el resultado vigente es correcto y no se le pide al cliente que agregue un número de fila.

### 4. Controles que avisan pero no frenan
Un `sku` que no está en Productos; un contenedor que no está en Contenedores; una deuda pagada sin fecha de pago, o con fecha y sin marcar
pagada. Se guardan como cantidad y números de fila en la corrida, sin copiar los datos de la fila.

### 5. Comandos y panel
- `importar_cargas` procesa las solapas nuevas además de las tres actuales. Con un Excel que no las tiene, las informa como "no está" y las tres
  actuales tienen que seguir igual que hoy.
- `cargas --cliente X --solapa Deudas [--csv archivo]`: muestra lo vigente o lo baja a CSV. Neutralizar en el CSV los textos que
  empiezan con `=`, `+`, `-` o `@` (los números negativos quedan como números).
- El panel muestra las cargas a mano en un bloque aparte, con la última lectura buena y el motivo si falló. **Sin** semáforo por horas: un mes
  sin mermas nuevas no es una falla.
- `LEEME.md` y `MAPEO.md` al día.

## Archivos permitidos
`plataforma/datos/`: `models.py`, `integridad.py`, `verificacion.py`, `acceso.py`, `estado_bajadas.py`, `adaptadores/cargas_excel.py`, un módulo
nuevo para las definiciones, migraciones nuevas, los comandos `importar_cargas`, `cargas` (nuevo), `historial` y `verificar_integridad`, la vista y
plantilla del panel, `pruebas/` y `MAPEO.md`; además `plataforma/LEEME.md` y esta consigna. **No tocar** `bajadas.py` ni `conectores/`: son del circuito
automático. Si hace falta otro archivo, anotarlo en "Qué hice" con el motivo.

## Pruebas (datos inventados, armados dentro de la prueba)
1. Importar las 12 solapas; volver a importar el mismo Excel no cambia nada.
2. Marcar una deuda como pagada modifica esa fila (no baja + alta) y `Cambio` guarda el antes y el después.
3. Borrar una fila la da de baja. Freno en su límite exacto, usando las constantes de `integridad.py`: justo en el límite pasa, uno más se rechaza.
   Solapa presente pero vacía, con datos vigentes: se rechaza salvo confirmación. Solapa nueva ausente: se informa, sin corrida y sin bajas (las tres
   originales siguen dando corrida fallida, como hoy).
4. SKU numérico, vacíos que quedan sin dato, sí/no con variantes, importes con centavos exactos.
5. Clave repetida en una solapa única: se rechaza y se conserva lo anterior. Dos mermas iguales: quedan las dos.
6. Celda `#REF!` y columna obligatoria ausente: falla esa solapa, las otras se publican.
7. Un cliente no ve ni pisa las cargas de otro.
8. De `Capital` solo se informa el nombre y "omitida a propósito". Ningún contenido suyo queda en `Carga` ni en mensajes. El Excel original completo sí se guarda, como hoy: anotarlo en "Qué hice".
9. `verificar_integridad` normal y `--completo` dan bien con altas, cambios, bajas y reactivaciones; si se altera `datos` a propósito, lo detectan.
10. Reordenar las filas no genera ningún cambio. Una solapa sin ninguna fecha se publica bien.
11. En `test_seguridad.py`, sumar una `Carga` por cliente en `poblar()`. En `test_bajadas_propias.py` (cerca de la línea 549), restaurar las
    migraciones hasta `leaf_nodes()` en el `finally`: hoy vuelve a la 0012 y dejaría la base sin la tabla nueva.
12. Las pruebas anteriores siguen pasando. Migración hacia adelante y hacia atrás en una base temporal.

Correr: `FINAUTO_DEBUG=1 plataforma/.venv/bin/python plataforma/datos/pruebas/entorno_temporal.py`.

## Qué hice
Implementé la entrada de las doce solapas en `Carga`, con definiciones y conversión de tipos
separadas del Excel (`datos/cargas.py`). Reutilicé originales, Corrida, publicar, bajas e historial;
las cargas únicas priorizan la vigente y Cambio conserva el JSON completo. Agregué las migraciones
0013/0014 con vínculos del mismo cliente y protección de historial, reversibles.

Extendí `importar_cargas`, el selector compartido y la verificación/reconstrucción; agregué el comando
`cargas` con CSV protegido y la consulta de historial por carga. Sumé permisos de solo lectura para
dueño/operativo, el bloque del panel sin semáforo por edad y la documentación en LEEME/MAPEO.
Ajusté las pruebas de seguridad para incluir Carga y la restauración de migraciones a `leaf_nodes()`.
Solo se tocaron archivos permitidos. Sin dependencias nuevas.

Pruebas: toda la batería con
`FINAUTO_DEBUG=1 /Users/thomasmanzo/Documents/Finnauto/plataforma/.venv/bin/python plataforma/datos/pruebas/entorno_temporal.py`.
Resultado: **167 pruebas aprobadas**, controles de Django sin errores y sin migraciones pendientes. Incluye las pruebas anteriores y diez casos nuevos:
las doce solapas, precisión y tipos, repetición/reordenamiento, edición y JSON anterior/posterior,
bajas y reactivaciones, freno justo en el límite absoluto y porcentual y uno más, vacíos/ausentes,
duplicados, errores de celda y encabezados, avisos, CSV, panel, clientes separados y protecciones SQL.
Verificación normal y completa después de cambios/bajas/reactivaciones y detección de JSON adulterado.
Migración hacia atrás hasta 0012 y vuelta al último estado; comprobada la restauración exacta de la
función anterior del disparador. `git diff --check` limpio. Todo con datos inventados y Postgres temporal.

Decisiones y dudas para revisar:
- La tabla no precisa el tipo de todos los campos: interpreté `Recuperado`, `activo`, `con_iva` y
  `pagada` como sí/no; `iva_revision` queda como texto para conservar su contenido sin inventar una
  conversión. Un valor que no sea sí/no en un booleano rechaza la solapa y conserva lo último bueno.
- Una solapa totalmente en blanco sigue el freno de vacíos; si tiene contenido pero falta el
  encabezado obligatorio, se rechaza incluso con confirmación de bajas. Las filas que solo tienen
  columnas desconocidas o calculadas no cuentan como cargas.
- Capital no se interpreta ni se copia a Carga o mensajes: solo se informa el nombre y «omitida a
  propósito». **El Excel original completo sí queda guardado**, como exige la consigna.
- Los avisos de referencias usan el catálogo vigente del mismo cliente; si Productos o Contenedores
  fallan, se usa su última versión buena. No frenan las otras solapas.
- No se usaron datos reales ni la base/archivos de `~/finauto-plataforma`. No se probó con planillas
  reales ni se hizo revisión visual en navegador; el panel se comprobó con datos inventados.

## Revisión
**Claude (22/12/2026):** leí el diff completo y corrí la batería. Con una copia de planilla real, en una base
temporal ya borrada: las 15 solapas entran sin rechazos, la segunda vuelta no cambia nada, los datos coinciden
con una lectura independiente y `verificar_integridad` da bien, normal y `--completo`.

**Astra 6.3, primer control:** marcó cuatro errores, corregidos por Claude con una prueba cada uno (las
pruebas fallan con el código anterior):
1. Capital se podía importar pidiéndola por rango: ahora se rechaza siempre.
2. Una fecha fuera de rango hacía que la biblioteca de Excel escribiera el valor en la consola: silenciado.
3. Una fórmula sin resultado guardado se tomaba como vacío y podía borrar un dato: rechaza la solapa.
4. Un título de columna con error borraba esa columna en todas las filas: rechaza la solapa.

También se corrigió el conteo de cifras y se documentó en MAPEO el límite de volver a la migración 0012.

**Astra, segundo y tercer control:** pidió un tope para números con exponente enorme (quedó en 30) y cerró con
**«OK para mergear»**. Batería final: **172 pruebas aprobadas**.

Queda para más adelante: quién puede ver `Capital`, y leer la planilla directo de Google (tarea 136).

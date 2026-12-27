# Cómo se leen los archivos del piloto

Todos estos CSV se leen en UTF-8, con coma entre columnas. El adaptador solo abre los archivos para leer. Cada fila que trae plata del piloto se guarda en ARS, y la cotización expresa ARS por USD. Los importes se leen como decimales de texto. Un cero es un importe informado. Un campo opcional vacío queda sin dato.

Los archivos con día contable se guardan como fecha simple. La fecha y hora de los archivos se toma en horario de Buenos Aires y se guarda en UTC. El mes de una venta usa su fecha de venta. El de un movimiento usa la fecha del movimiento, también en Buenos Aires, aunque se liquide, acredite o libere después.

## Ventas y publicidad

| Archivo | Qué se copia |
| --- | --- |
| `ml_ventas.csv` | `id_venta` identifica la venta suelta y `id_pack` agrupa la cabecera y los productos de un paquete. `fecha_venta` y `estado` salen de la cabecera. `provincia_comprador`, `forma_entrega` e `id_pago_mp` se guardan como provincia, forma de entrega y lista de pagos separados por `\|`. Las filas de producto aportan `sku`, `titulo`, `unidades` y `precio_unitario`. |
| `tn_ordenes.csv` | `numero_orden` identifica la venta. La primera fila da `fecha`, `estado_pago`, `subtotal` → bruto, `descuento` → descuentos (negativo), `costo_envio` → envío cobrado al comprador, `total`, `neto_cobrado` y `fecha_acreditacion`. Cada fila aporta un producto con `sku`, `producto` → título, `cantidad` → unidades y `precio` → precio unitario. |
| `ml_publicidad.csv` | `fecha` + `id_publicacion` identifican la fila por tienda. `costo` se guarda positivo, `clics` como cantidad y `ventas_por_anuncio` como importe atribuido. |

En Mercado Libre se guardan los importes de la cabecera una sola vez:

| Columna | Campo | Signo |
| --- | --- | --- |
| `ingresos_productos` | Bruto | El de origen |
| `cargo_venta_impuestos` | Cargos | Negativo |
| `ingresos_envio` | Envío cobrado | El de origen |
| `costos_envio` | Costo de envío | Negativo |
| `descuentos_bonificaciones` | Descuentos | El de origen, incluidas bonificaciones positivas |
| `anulaciones_reembolsos` | Reembolsos | Negativo |
| `otros_cargos` | Otros cargos | El de origen |
| `total` | Total | El de origen |

En Mercado Libre el tablero toma `total` como neto de la venta. Las liquidaciones de Mercado Pago se muestran también como referencia. En Tiendanube se guarda el neto que informa el CSV y se puede estimar en el resumen. El campo `costo_envio` de ese CSV corresponde al envío cobrado.

En un paquete de Mercado Libre, el renglón principal no dice si se canceló: lo dice cada producto. Ese estado se guarda en el producto cuando es distinto al de la venta.

La posición identifica cada producto dentro de la venta. Al actualizarla se guarda la lista completa junto con la cabecera. Se conserva el estado y los importes originales de ventas canceladas y devueltas. Un reembolso ya incluido en el total de origen no se vuelve a restar. Se guarda una venta por cabecera, cualquiera sea su estado. El resumen aplica los filtros de cada canal.

Se omiten los datos auxiliares de producto, cuotas y diagnósticos del exportador que quedan en los CSV. Cada archivo de ventas representa una tienda del piloto. El identificador de tienda permite incorporar otras tiendas con el mismo canal en futuros adaptadores.

## Movimientos, saldos y dólar

| Archivo | Qué se copia |
| --- | --- |
| `galicia_movimientos.csv` | `fecha`, `concepto` → descripción, `referencia`, `importe` → monto con signo, `saldo` y `tipo`. Tiendanube se clasifica como venta. Impuesto, comisión y transferencia van a sus categorías respectivas. El resto va a otro. |
| `mp_movimientos.csv` | `id_origen` → id externo, `tipo_transaccion` → descripción y tipo general, `id_venta_ml` → referencia, `monto_neto` → monto con signo, `fecha_transaccion` → instante y fecha local, `fecha_liquidacion` → fecha de acreditación, `fecha_liberacion` → instante de liberación. Cargos, impuestos y bruto de origen ya están reflejados en el monto neto. |
| `mp_liberaciones.csv` | `fecha` → instante y fecha local, `id`, `descripcion`, `credito`, `debito`, `saldo`, `medio` y `unidad`. Crédito y débito se guardan como magnitudes positivas. El efecto sobre el saldo es crédito menos débito. Se usa una tabla aparte porque este reporte cuenta los hechos de liberación. |
| `galicia_saldo.csv` | `fecha` y `saldo` de la cuenta. |
| `mp_saldo.csv` | `fecha`, `disponible` y `a_liberar`. El saldo es disponible más a liberar cuando están los dos. Si falta a liberar se conserva el disponible y el saldo total queda sin dato. El interés del día queda en el CSV. |
| `dolar.csv` | `fecha`, `compra`, `venta` y `fuente` con tipo oficial. |
| `dolar_tipos.csv` | `fecha`, `compra`, `venta`, `fuente` y `tipo` (oficial, mep o blue). Se guarda el archivo de origen en las dos series para poder comparar. |
| `control.json` | Por fuente, se guarda el informe completo tal como viene, incluidos `desde`, `hasta`, `motivo` y los campos propios de cada bajada. Para ubicarlo en el tiempo se usa `actualizado` o, si falta, la hora general `corrida`. Si una fuente desaparece o llega un informe más viejo, se conserva su último estado conocido. |

Para Galicia, fecha, importe, saldo, concepto y referencia forman la base de identidad. En Mercado Pago la base es `id_origen` y `tipo_transaccion`; en liberaciones, evento, instante e ID. Dentro de cada grupo se empareja primero el contenido idéntico vigente y luego el idéntico dado de baja, respetando duplicados. Solo se interpreta como corrección una única fila entrante contra un único vigente cuando hay identificador del origen. Galicia nunca usa esa excepción. Los otros casos son altas y bajas, sin adivinar cuál reemplaza a cuál. La posición solo se actualiza para elegir el último movimiento del día; no genera historial. En liberaciones el saldo intermedio tampoco define identidad: se corrige sobre el mismo registro.

Los saldos se identifican por fecha y cuenta. Las cotizaciones se identifican por cliente, archivo, fecha, tipo y monedas. La migración copia las series anteriores a cada cliente con una importación registrada de ese archivo; si una serie no tiene importador, frena sin borrar datos.

### Campos que pueden venir vacíos

Se contrastaron los campos consumidos con los exportadores de `ingestas/`. Vacío no equivale a cero en los importes opcionales.

- ML: `id_pack`, SKU, título, provincia, entrega e IDs de pago. La cabecera de un paquete puede no tener campos de producto; las filas hijas llevan vacíos los importes de cabecera. Los datos auxiliares no consumidos no condicionan la carga.
- Tiendanube: SKU, título, `neto_cobrado` y `fecha_acreditacion`. Los renglones adicionales de productos llevan vacíos los importes de cabecera.
- Galicia: referencia y tipo (un tipo vacío se clasifica como otro).
- MP movimientos: ID de origen, tipo, referencia de venta, fechas de liquidación y liberación. Si falta transacción se usa liquidación; debe haber al menos una fecha. Sin ID no se aplica la excepción de corrección única. Las columnas auxiliares de medio de pago, bruto, comisión, impuestos y unidad de negocio no se consumen: el neto informado es obligatorio.
- Liberaciones: ID (incluidos intereses), medio y unidad. Descripción, fecha, crédito, débito y saldo son obligatorios.
- Saldo MP: `a_liberar`; el disponible es obligatorio. Intereses del día no se consumen.
- Publicidad diaria y dólar: los campos consumidos son obligatorios; las métricas auxiliares de publicidad no se consumen.

Una fila o un grupo inválido impide publicar toda la unidad. El original queda guardado y la corrida informa los registros rechazados; nuevas, actualizadas, repetidas y bajas quedan en cero. Las demás unidades siguen. `control.json` conserva su tratamiento independiente por fuente porque informa estado, no importes.

## Cargas desde Excel

Se lee una copia descargada del archivo en modo lectura. Se buscan los encabezados en la primera o segunda fila. Si el Excel trae fechas como celdas de fecha, se toma el día local. `periodo` acepta una fecha de Excel o texto AAAA-MM y se guarda como el primer día del mes. Los montos se guardan en ARS con dos decimales.

| Solapa | Columnas y datos que se guardan | Clave dentro del cliente |
| --- | --- | --- |
| `Ventas_mostrador`, formato de carga | `fecha` y `comprobante` obligatorios, `sku` si está, y `total` como bruto y neto del renglón. Se guarda en Ventas con canal mostrador. `unidades`, `precio_unitario`, `descuento`, `medio_cobro` y `cobrado` son datos auxiliares del comprobante. | Comprobante y SKU, emparejando contenido y multiplicidad. |
| `Ventas_mostrador`, formato de Ventas | `fecha`, `id_venta`, `estado`, `ingresos_productos` como bruto, `total_neto` como neto y `forma_entrega` si figura. `sku` distingue renglones de un mismo comprobante. | ID de venta y SKU, emparejando contenido y multiplicidad. |
| `Logistica_flex` | `periodo`, `proveedor` e `importe` obligatorios, más `envios`, `fecha_factura` y `notas` si están. | Período, proveedor y fecha de factura, emparejando contenido y multiplicidad. |
| `Publicidad` | `periodo`, `plataforma` e `importe` obligatorios, más `fuente` y `notas` si están. | Período, plataforma y fuente, emparejando contenido y multiplicidad. |
| Rango de mostrador histórico, por ejemplo `Archivo de ejemplo!B5:Y9` | Bloque de 24 columnas en el orden de Ventas, sin encabezado. Dentro del bloque, la fecha es la columna 1, el estado la 2, el ID de venta la 8, el bruto (`ingresos_productos`) la 10, el neto (`total_neto`) la 17 y la forma de entrega la 18. Se guarda en ARS con canal mostrador. | Solapa, columna inicial y fila del Excel, con una clave propia de mostrador histórico. |

Se omiten las filas vacías. La corrida de cada solapa o rango informa filas nuevas, actualizadas, repetidas, bajas y rechazadas. Cada solapa o rango se publica entero o se conserva lo último bueno. Los rangos se identifican por solapa y coordenadas, independientemente del orden del comando; una celda superpuesta cuenta una sola vez. Se guardan los parámetros completos del comando en cada corrida y el Excel entero una sola vez por contenido y cliente.

## Originales, cobertura e historial

El archivo se lee una sola vez a memoria: de esos mismos bytes salen la huella SHA-256, el contenido comprimido y la importación. Se guarda un original por cliente, fuente y contenido, también en fallos de formato. Si no se pudo leer el archivo, no hay bytes que conservar. El Excel usa la fuente estable `cargas.xlsx`; las corridas identifican la solapa o el rango. `control.json` también se conserva.

En CSV, se dan de baja los ausentes entre la fecha mínima y máxima, inclusive. Para MP movimientos manda liquidación, o transacción cuando falta. Lo anterior al inicio no se toca. Lo posterior al final se conserva con aviso y cantidad en amarillo. En Excel se cubre toda la solapa o solo las celdas del rango histórico.

Se frena si había vigentes y la unidad viene vacía, si el inicio supera el último día vigente, o si las bajas superan el mayor entre 5 filas y 5 % de vigentes en el período. En Excel el límite es el mayor entre 3 filas y 25 %. Los límites están en constantes de `integridad.py`. `--confirmar-bajas NOMBRE` confirma únicamente ese archivo, solapa o referencia de rango para esa ejecución: incluye los posteriores y, si está vacío, todos los vigentes de esa unidad. La corrida guarda confirmación, período o celdas y cantidad de bajas. Repetir el mismo recorte ya confirmado no requiere nueva confirmación.

Los modelos consultan vigentes por defecto, incluidos los productos de ventas. Para investigar bajas se usa explícitamente `todos`. Cada dato guarda corrida de alta, último cambio y baja. Los anteriores a esta tarea pueden no tener corrida de alta. El historial registra solo campos modificados, bajas y reactivaciones; las altas quedan en la referencia de creación. Una venta conserva el antes y después de sus productos. Originales e historial rechazan edición y borrado desde el modelo, incluso operaciones en bloque. Las claves entre cliente, original, corridas e historial se comprueban también en Postgres. Los datos importados no son editables por `para_usuario`; solo cuentas y parámetros. El historial se consulta por cliente y los originales no se exponen por esa entrada.

## Panel de las bajadas

La página y el comando usan las mismas reglas. Las fechas y horas se leen en hora de Buenos Aires.

- **Rojo** si falló la bajada, si falló la última importación de algún archivo de esa fuente o si pasaron más de 50 horas desde la última bajada.
- **Amarillo** si la última importación de algún archivo quedó parcial o rechazó filas, o si pasaron entre 26 y 50 horas desde la última bajada, incluidos los dos límites. Para Galicia, Mercado Pago, su saldo y las dos fuentes de dólar, también queda amarillo cuando el archivo llega hasta un día que quedó más de dos días hábiles atrás. Se cuenta desde el día siguiente a esa fecha hasta hoy, de lunes a viernes. Los feriados pueden dar una falsa alarma.
- **Verde** en los demás casos. En ventas y publicidad se muestra hasta qué día llega la fuente aunque sea antiguo. Puede haber días sin ventas o sin publicidad.

Si la fuente figura como «Sin control», se usa la importación más nueva entre sus archivos para medir el atraso. Queda amarilla entre 26 y 50 horas, incluidos los límites, y roja después de 50 horas. Una importación más reciente queda verde si salió bien y ningún archivo de la fuente tiene una alerta. Si ya hay datos guardados sin control ni importación, queda amarilla con el motivo «Sin control ni importación registrada».

Los rojos tienen prioridad sobre los amarillos. Cada aviso muestra su motivo. Los datos que faltan aparecen con un guion o con un texto que indica qué falta. Para los controles guardados antes de este panel, la fecha y el resultado se pueden ver de entrada. El detalle del informe se completa cuando se vuelve a importar el control.

Galicia reúne movimientos y saldos. La fuente de saldo de Mercado Pago reúne el saldo y las liberaciones. Cuando una fuente genera más de un archivo, se muestra por separado el resultado de la última importación y el último día guardado de cada uno. El último día de cada dólar se toma exclusivamente de la serie de ese cliente. Se muestran las bajas de la última importación y, si falló, de cuándo es lo último bueno. Un tramo posterior conservado por falta del final del archivo se muestra en amarillo.

## Números del resumen

- **Ventas válidas.** Una cabecera por venta o paquete. Mercado Libre excluye estados que contienen `cancel` o `devuelt`. Un paquete se excluye si todos sus productos cayeron; si cayó una parte, se descuenta esa parte del precio, repartida por precio × unidades. Tiendanube cuenta órdenes pagadas. El resumen muestra cantidad, total original y precio de productos de las ventas excluidas, con el estado que las dejó afuera.
- **Venta bruta y venta sin canceladas ni devueltas.** La bruta suma `ingresos_productos` de Mercado Libre de todos los estados, precio por unidades de Tiendanube pagadas y mostrador. La segunda aplica el filtro de ventas válidas a los mismos importes. Las dos indican si cargaron mostrador para el mes.
- **Neto de ventas.** El neto del tablero para Mercado Libre suma `total` de todos los estados, donde ya están los cargos, envíos y reembolsos. La referencia de liquidaciones suma `monto_neto` para los ID de pago de las ventas del mes, incluidos los movimientos registrados en otro mes. Se muestran los cargos e impuestos y los otros cargos. En Tiendanube, un `neto_cobrado` informado, incluido cero, tiene prioridad. Si está vacío, se reparte el total entre los productos, se resta la comisión redondeada por producto y se suma el neto estimado. Se muestra cuántas órdenes tienen neto informado, estimado o pendiente de valor. El neto total suma el neto del tablero de Mercado Libre, el de Tiendanube disponible y el de mostrador cargado.
- **Flex.** Costo de las cargas mensuales repartido entre los envíos de Mercado Libre válidos con entrega Flex. El resumen lo muestra con signo negativo si hay envíos válidos y en cero si hay una carga y ningún envío. Queda sin dato si falta la carga.
- **Publicidad.** `publicidad_mes` suma el importe elegido para Mercado Libre y lo cargado para las demás plataformas, como Meta. Mercado Libre usa el costo de Mercado Ads si la API tiene al menos un renglón por cada día del mes, incluso si el costo del día es cero. En el mes en curso, la API se suma y se revisa hasta ayer, en hora de Buenos Aires. Si faltan días, el resumen los lista en `dias_faltantes_api` y usa la planilla mensual para Mercado Libre. Si esa carga también falta, Mercado Libre queda sin dato y el total muestra solo las otras plataformas cargadas, marcado con `incompleto: falta Mercado Libre`. Si tampoco hay otras cargas, el total queda sin dato. `publicidad_ml_elegida` indica la fuente usada (`api` o `planilla`). Para cotejar, se siguen mostrando la API, la planilla de Mercado Libre, su diferencia y el desglose y el total de la planilla. El margen del tablero del piloto sigue usando la planilla.
- **Caja.** Galicia usa el extracto y Mercado Pago usa crédito menos débito de cada liberación en fecha de Buenos Aires, incluidos retiros. Entradas y salidas son los movimientos con signo positivo y negativo, y el neto es su suma. El consolidado separa los pares retiro de Mercado Pago y crédito de Galicia del mismo importe dentro de tres días, cuando cada punta tiene una única candidata. Los pares se buscan en todo el historial y se muestran con las dos fechas, aunque una punta quede fuera del mes. El neto de pases registra solo las puntas del período. El cálculo automático usa los archivos importados. El Cierre puede tener clasificaciones manuales adicionales para sus categorías.
- **Saldos.** Para Galicia se muestran el último día del CSV de saldos y el saldo del último movimiento del mes. La diferencia usa el último movimiento del día del CSV si hay uno. Para Mercado Pago se muestran el disponible previo y el último disponible informado del mes. El control compara disponible inicial más neto de liberaciones contra el disponible del último día calendario. El total y el campo a liberar del CSV quedan disponibles como referencia.
- **Mercado Pago a liberar.** Suma del neto de los movimientos liquidados hasta el final del mes y que se liberan a partir del día siguiente al saldo disponible, siguiendo el corte de la Foto y del calendario del tablero. Si falta la fecha del saldo, se usa el primer día del mes siguiente.
- **Dólar oficial comprador.** Se usa `compra` del último día del mes con cotización disponible. Si ambas series tienen ese día, se prioriza `dolar.csv`. Si falta la cotización del mes, queda sin dato.

Los totales se calculan con decimales por moneda.

## Comparación contra los originales

La verificación compara todos los campos de negocio de cada modelo, contando repeticiones.
Incluye fecha, número del origen, moneda, importes, estado, descripción, referencias y demás
campos que guardan los adaptadores. La cuenta se compara por identificador y moneda; su nombre
se puede editar y no sale del archivo. Los productos comparan SKU, título, unidades, precio y
moneda como conjunto con multiplicidad, sin depender de su posición.

Se excluyen números internos, cliente, corridas, marca de baja, `clave`, `base_identidad` y
`orden_origen`. Excepciones: Galicia sí compara `orden_origen` porque define el último saldo;
mostrador sí compara `base_identidad`, y excluye su `id_externo` generado por la plataforma.
En los demás casos el número del origen siempre se compara. La cobertura usa `fecha()` de
integridad: en MP, liquidación o transacción; en Excel, solapa completa o celdas del rango.
Rangos superpuestos se publican cronológicamente, de modo que manda la última carga de la celda.

El historial usa todos los registros, incluso bajas y sus productos. Compara valores con
`serializar()`; en campos de fecha y hora normaliza el huso a UTC para reconocer el mismo instante
cuando el original traía hora local. Verifica el encadenamiento por campo, su último valor y las
referencias de baja. Un original se comprueba por descompresión, tamaño y SHA-256.


## Acceso y secretos

`acceso.REGLAS` clasifica todas las tablas visibles y los roles que pueden consultar o guardar.
Sólo cuentas y parámetros admiten escritura por dueño o administración explícita; membresías
sólo se leen como dueño o con permiso de lectura global. Ningún rol accede a clientes inactivos.
`Original`, `Secreto` y `RegistroAcceso` están clasificados como sólo consola.

`RegistroAcceso` es general: cliente y usuario son opcionales y están protegidos contra borrado.
Guarda momento, nombre de usuario, origen, acción, modelo, cantidad, IP y detalle. Un guardado
comparte transacción con su registro. Los rechazos van por conexión independiente y guardan
los números de referencia en el detalle para no depender de filas sin confirmar. UPDATE,
DELETE y TRUNCATE se rechazan también en Postgres. El panel registra cada cliente consultado.

`Secreto` guarda sólo el token Fernet, su versión de clave (huella SHA-256), nombre y fechas.
La unicidad cliente/nombre incluye cliente nulo para secretos generales. El valor no pasa por
`Cambio` ni por `RegistroAcceso`: allí sólo queda el nombre de la operación y del secreto.
La rotación y las escrituras se coordinan con un candado y una transacción; una rotación fallida
no cambia ningún token. No se usaron tokens ni datos reales para estas comprobaciones.

## Bajadas propias y reintentos

`Bajada` es sólo consola, única por cliente y fuente, inactiva por defecto. El control del panel
usa la misma `Corrida` de siempre con `es_control=True` y `detalle_control.origen=plataforma`.
El control de la Mac no reemplaza fuentes activas. Una pausa conserva el amarillo hasta recibir
un control con fecha posterior. Las demás fuentes de ese mismo control se importan normalmente.

- Dólar: desde 2025-10-01 hasta ayer, hora de Buenos Aires. Una respuesta válida sin días nuevos
  sólo es exitosa si el período ya estaba completo; en tipos se controla cada una de las tres series.
- Éxito: próxima corrida al día siguiente desde las 07:30, con fallos consecutivos en cero.
- Fallo: esperas de 5, 15 y 45 minutos desde que termina el fallo; después, 120 minutos por intento. Constantes en `bajadas.py`.
- Límite de una fuente: 300 segundos. El proceso de preparación se mata y su temporal privado
  se borra también ante errores. No importa Django ni recibe credenciales de base.
- Candado de sesión de Postgres por cliente y fuente. No se espera por una corrida simultánea.
  La consulta externa se hace fuera de transacciones; la publicación toma el bloqueo del cliente.
- Galicia conserva el máximo de repeticiones idénticas de cada fuente (historia o Excel), sin
  sumarlas entre descargas superpuestas. Conserva los tipos y el orden previo dentro de cada día.
  Los saldos y movimientos se publican juntos; ante un fallo quedan ambos originales y corridas
  fallidas, sin altas, cambios ni bajas de ninguno.
- Sólo se reutiliza el último original publicado si contiene todos los datos vigentes, contando
  repeticiones. Sin ese respaldo se pide una importación completa. Todo dato se publica mediante
  `importar_archivo`; originales idénticos se reutilizan.

`comparar_bajadas` valida con los mismos lectores sin crear cuentas ni corridas. Compara contenido
con multiplicidad en la intersección de fechas; incluye identificador de cuenta y moneda,
y omite posición e identificadores internos. En una
fecha, empareja primero filas idénticas; los sobrantes de ambos lados cuentan como diferencias,
y el resto como faltantes o sobrantes en base. No intenta adjudicar una corrección a un movimiento
sin identificador. Las fechas exclusivas se informan por separado.

## Cargas manuales (Excel)

Las doce solapas nuevas se guardan en `Carga`, única por cliente + solapa + clave interna.
`cargas.py` define campos, tipos, obligatoriedad, identidad y fecha sin depender de Excel; el
lector `adaptadores/cargas_excel.py` conserva el tipo de celda para rechazar errores, incluso
si el campo es texto. Las definiciones usan `t` (texto), `sku`, `n` (decimal exacto), `b` (sí/no),
`f` (fecha ISO) y `p` (mes AAAA-MM). `Recuperado`, `activo`, `con_iva` y `pagada` son sí/no;
`iva_revision` se conserva como texto. Opcionales vacíos son null, nunca cero ni falso.
Los decimales se guardan como texto con hasta 15 cifras útiles, sin redondear a centavos.
Las fechas del modelo siguen fecha/desde/fecha_pedido o el día 1 del mes; las otras son nulas.

`base_identidad` conserva la clave de negocio normalizada en mayúsculas, espacios unificados y
fechas ISO. La clave interna permite conservar repetidas sin sumarlas. En las solapas de clave
única, duplicados rechazan toda la solapa e informan las filas. El orden no genera cambios.
Una identidad con una sola vigente se corrige sobre esa fila, aun si coincide con una baja anterior.

Original, Corrida, freno de bajas, Cambio y reconstrucción usan el circuito de integridad existente.
Cambio conserva `datos` completo antes y después, también al dar de baja o reactivar. Las migraciones
0013/0014 agregan tabla, vínculos del mismo cliente y protecciones de historial reversibles.
Volver a 0012 borra la tabla `Carga`, pero los `Cambio` de esas cargas quedan sin su registro. Con
cargas ya importadas, volver atrás se hace restaurando una copia de la base, no con la migración.
Dueño y operativo pueden consultar Carga; nadie la edita desde la web.

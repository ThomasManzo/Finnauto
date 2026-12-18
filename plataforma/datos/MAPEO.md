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

Mercado Libre no trae columna de neto cobrado en el CSV de ventas. El resumen lo calcula con el reporte de liquidaciones de Mercado Pago. En Tiendanube el neto se guarda como viene. El campo `costo_envio` de ese CSV corresponde al envío cobrado, según la exportación actual.

La posición identifica cada producto dentro de la venta. Al actualizarla se guarda la lista completa junto con la cabecera. Se conserva el estado y los importes originales de ventas canceladas y devueltas. Un reembolso ya incluido en el total de origen no se vuelve a restar. Se cuenta una venta por cabecera, cualquiera sea su estado.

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

Para Galicia, fecha, importe, saldo, concepto y referencia forman una huella. Si la combinación aparece más de una vez en el día, se agrega su número de aparición para conservar cada movimiento. El tipo se puede corregir en una carga posterior.

En los movimientos de Mercado Pago la base de la clave es `id_origen` más `tipo_transaccion`. La exportación trae renglones distintos para algunas de esas claves, por lo que se numera cada aparición en el orden del CSV. En liberaciones se usa evento, instante e id, también con número de aparición. Los archivos de saldos se identifican por día y cuenta. Al volver a cargar se actualizan las claves que cambiaron. Si una fuente quita un movimiento histórico del archivo, el importador conserva la copia anterior. El origen no ofrece un identificador propio para distinguir los renglones repetidos de un mismo evento. Si se reordenan, el número de aparición puede quedar asignado a otro de esos renglones.

Una fila con valores inválidos se deja para revisar y se sigue con la siguiente. Si el problema está en una venta, se deja afuera el grupo completo. Los grupos cuentan todas sus filas en el resultado de la corrida. Si el formato del archivo impide distinguir los registros con seguridad, se marca como fallido.

## Panel de las bajadas

La página y el comando usan las mismas reglas. Las fechas y horas se leen en hora de Buenos Aires.

- **Rojo** si falló la bajada, si falló la última importación de algún archivo de esa fuente o si pasaron más de 50 horas desde la última bajada.
- **Amarillo** si la última importación de algún archivo quedó parcial o rechazó filas, o si pasaron entre 26 y 50 horas desde la última bajada, incluidos los dos límites. Para Galicia, Mercado Pago, su saldo y las dos fuentes de dólar, también queda amarillo cuando el archivo llega hasta un día que quedó más de dos días hábiles atrás. Se cuenta desde el día siguiente a esa fecha hasta hoy, de lunes a viernes. Los feriados pueden dar una falsa alarma.
- **Verde** en los demás casos. En ventas y publicidad se muestra hasta qué día llega la fuente aunque sea antiguo. Puede haber días sin ventas o sin publicidad.

Si la fuente figura como «Sin control», se usa la importación más nueva entre sus archivos para medir el atraso. Queda amarilla entre 26 y 50 horas, incluidos los límites, y roja después de 50 horas. Una importación más reciente queda verde si salió bien y ningún archivo de la fuente tiene una alerta. Si ya hay datos guardados sin control ni importación, queda amarilla con el motivo «Sin control ni importación registrada».

Los rojos tienen prioridad sobre los amarillos. Cada aviso muestra su motivo. Los datos que faltan aparecen con un guion o con un texto que indica qué falta. Para los controles guardados antes de este panel, la fecha y el resultado se pueden ver de entrada. El detalle del informe se completa cuando se vuelve a importar el control.

Galicia reúne movimientos y saldos. La fuente de saldo de Mercado Pago reúne el saldo y las liberaciones. Cuando una fuente genera más de un archivo, se muestra por separado el resultado de la última importación y el último día guardado de cada uno. El último día de cada dólar se toma de su serie compartida, para los clientes con esa fuente registrada.

## Números del resumen

- **Ventas por canal y moneda.** Cantidad de cabeceras y suma de `total`. Neto de Tiendanube igual a la suma de `neto_cobrado` informado. Neto de Mercado Libre igual a la suma de `monto_neto` de los movimientos de liquidación para los identificadores de pago distintos de las ventas del mes, incluidos los retiros o ajustes si llevan uno de esos identificadores. Las liquidaciones se asignan a esas ventas por identificador aunque el movimiento se registre en otro mes. Se informa la cobertura de órdenes o pagos para que se vea cuánto tiene respaldo. El neto queda sin dato cuando no hay ninguno informado.
- **Cargos de Mercado Libre.** Suma por separado de `cargo_venta_impuestos` y `otros_cargos`, con sus signos. La primera columna viene agrupada con impuestos en el CSV.
- **Publicidad.** Suma de `costo` de los días del mes, por moneda.
- **Movimientos de Galicia y Mercado Pago.** Para cada cuenta y moneda, entradas igual a la suma de montos positivos, salidas igual a la suma de montos negativos, y neto igual a entradas más salidas. En Mercado Pago se usa el reporte de liquidaciones. La tabla de liberaciones queda disponible para contrastar el cierre y trae otros hechos, como retiros, que pueden faltar en liquidaciones.
- **Saldos de cierre.** Se muestra el último saldo informado dentro del mes para cada cuenta, con la fecha que le corresponde. Si falta todo el mes, figura sin dato. En Mercado Pago se muestran también disponible y a liberar de ese mismo día.
- **Dólar oficial comprador.** Se muestra `compra` del último día del mes con cotización disponible. Si los dos archivos tienen ese día, se prioriza `dolar.csv`. Días sin cotización se saltean. Si no hay ningún oficial en ese mes, queda sin dato.

Cada total se calcula dentro de una moneda con decimales.

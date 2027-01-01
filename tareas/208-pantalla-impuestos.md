# 208 · Pantalla «Impuestos», con Ingresos Brutos

**Pedido (Thomas, 31/12/2026 y 01/01/2027):** «lo de los impuestos?», «Para la liquidación de impuestos se puede?» y «Dale, seguí con el servidor y después Impuestos».

## Qué se hace
- En el menú, **Impuestos** reemplaza a IVA y tiene tres solapas: lo que vence, IVA (la que ya estaba) e Ingresos Brutos.
- **Lo que vence:** los impuestos de la lista y los cargados a mano que nombran uno, por urgencia, para marcar pagados o pasar de fecha. Arriba, el IVA y los
  Ingresos Brutos del último mes cerrado. Si la lista tiene más de 35 días, lo dice.
- **Ingresos Brutos:** ventas sin IVA × parte de la provincia × alícuota − retenido − a favor de antes. Los porcentajes los da el contador y valen desde el mes en
  que se cargan. Cada provincia va por su lado: lo que sobra en una no paga otra. Las ventas salen de ARCA, o de Tango si hay una sola empresa, o se escriben.
- Es un borrador: el contador revisa y presenta.

## Qué no hace
- No cambia Cash flow: ahí los impuestos siguen saliendo de la lista y de la estimación. Sumar este cálculo los contaría dos veces.
- Una sola alícuota por provincia. Con varias actividades, se pone la que resulta. No contempla mínimos ni regímenes especiales.
- No calcula Ganancias ni cargas sociales, ni pone solo las fechas de vencimiento.

## Qué hice (Claude, 01/01/2027)
- `datos/iibb.py`, `datos/vistas_impuestos.py`, migración 0035 (una tabla nueva, no toca las que están).
- Los archivos de ARCA guardan además «otros tributos»: las percepciones cobradas a un cliente no son ventas.

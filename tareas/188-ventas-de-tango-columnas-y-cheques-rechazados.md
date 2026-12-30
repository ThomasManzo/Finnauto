# Tarea 188: ventas de Tango, con las columnas reales y sin los cheques rechazados

La consulta de ventas ya existe en Tango, una por empresa. Al verla con datos reales aparecieron dos cosas para ajustar.

## Qué hace
- Dos columnas se llaman distinto a lo previsto: «Descripción» (el artículo) y «Nombre provincia (cliente)».
- Un cheque que rebotó se le vuelve a cargar al cliente. A veces va con nota de débito, que ya quedaba aparte, y a veces con una factura, que se sumaba como venta.
  Ahora queda aparte en los dos casos y la pantalla dice cuánto es.

## Reglas
- Se reconoce por el nombre del artículo, que empieza con «Cheque rechazado», y no por el código: cada empresa tiene los suyos.
- El gasto que se le cobra al cliente por el rechazo sí es facturación: sigue sumando.
- Si el archivo no trae el nombre del artículo, no se adivina: suma como cualquier factura.
- La cuenta de control que hace la base usa la misma regla. Si no coincide al centavo, no se muestra nada.

## Qué hice (29/12/2026)
- `tango_excel.py` (columnas), `ventas.py` (regla y control), `respuestas.py` y la pantalla (aviso con el importe).
- No cambia la bajada diaria: automatizarla es otra tarea.

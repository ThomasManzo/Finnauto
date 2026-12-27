# Tarea 175: las cajas no pierden lo que Tango ya no entrega

**Problema (27/12/2026).** Tango entrega solo los últimos 180 días de tesorería y el importador reemplaza todas las filas de caja.
La lista Movimientos perdía un día por día, y al rearmar el Cash histórico se vaciaban los primeros días en las cajas.

**Qué se hizo (Claude).** `lector/cajas.py` completa lo anterior al primer día del archivo nuevo con los archivos ya guardados en la
misma carpeta de Drive, hasta `perfil.json → cajas.desde`. No pisa días ni comprobantes que ya estén, no usa un archivo a menos de 60
días de lo que completa (podía estar incompleto) y saltea los que no se leen. La planilla no cambia: el importador es el mismo.

**También las comisiones por banco.** `lector/comisiones.py` reconoce un pago a un vendedor buscando su orden de pago en Tango. Con los
180 días, las más viejas volvían a figurar como proveedores. Ahora usa los mismos archivos guardados, desde el primer movimiento bancario.

**Pruebas.** Casos inventados en `lector/pruebas/test_cajas.py`. Con los datos del cliente: no se pierde ni se repite ninguna fila y el
período recuperado coincide día por día con el histórico anterior.

**Ojo.** No borrar de Drive los archivos viejos de "Tesoreria A detalle" y "Tesoreria AA detalle": ahora son la única fuente de lo viejo.

**Revisión de Astra:** en la próxima tanda.

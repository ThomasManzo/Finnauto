# Tarea 139 — HG: diciembre sin IVA y con impuestos, y registro de incidencias

Estado: publicada como tablero v66 (22/12/2026 20:54). La hizo Claude a pedido de Thomas. Astra la revisa cuando vuelva el cupo. Entrega en Drive: `Scripts/correcciones_138/` (la carpeta lleva el número 138; en el repo ese número ya lo usa la plataforma).

## Por qué
Los meses ya presentados al cliente no se pueden mover, pero la cuenta correcta es sin IVA y con impuestos. Thomas eligió cambiar de criterio desde diciembre de 2026.

## Qué se hizo
- Rentabilidad, Cierre, Inicio y Simulador: cada mes se calcula con su cuenta. Los meses de criterios distintos van en tablas separadas y no se comparan.
- Mermas: registro de incidencias (SKU, problema, estado y resolución). No toca stock ni resultado.
- `ingestas/galicia_datos.py`: con `saldo_extracto_desde` en el perfil, los días cerrados toman el saldo del último movimiento del extracto. El saldo que lee el bot no incluye lo que el banco debita más tarde. Sin ese dato en el perfil, todo sigue igual.

## Pruebas
- Servidor y pantalla, con datos inventados: noviembre idéntico a la versión anterior.
- Las 18 baterías del tablero y las de `tests/test_galicia_datos.py`.

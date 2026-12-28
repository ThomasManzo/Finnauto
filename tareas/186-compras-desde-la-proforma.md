# Tarea 186: cargar una compra desde la proforma

La versión de la 97 era para la planilla de Google. Esta vive dentro de la plataforma.

## Qué hace
- Stock → Compras → «Cargar proforma»: se arrastra el Excel y se completan proveedor, productos, anticipo, saldo y fechas. Se revisa y se carga. Un PDF o una foto queda adjunto y se completa a mano.
- Los productos se suman a «En camino» en Stock. El anticipo y el saldo aparecen en «Por pagar», en «Cash flow» y en Inicio, como cualquier comprobante en dólares.
- Se puede marcar que llegó, cambiar cuándo llega o quitarla. Con un pago marcado no se quita.

## Reglas
- Las sumas tienen que cerrar: unidades por precio, y anticipo más saldo. Si la proforma no cierra, no se completa nada.
- Los datos bancarios del proveedor no se leen: el lector corta ahí.
- Las fechas propuestas salen de la proforma y de cuatro plazos fijos (`compras.py`): 3 días hasta el anticipo, 45 hábiles de fabricación, saldo 5 días antes de salir, 60 de viaje. Se cambian antes de cargar.
- Si después el contenedor aparece en la planilla con el mismo nombre, manda la planilla.
- No calcula la nacionalización (aduana, flete, despachante): esos pagos se cargan aparte.

## Qué hice (28/12/2026)
- Modelo `Compra` (migración 0027), `compras.py`, `conectores/proforma.py`, `vistas_compras.py` y cuatro plantillas.

## Revisión de Astra (28/12/2026)
- Cada pago de la planilla reemplaza al del mismo importe, no a todos los de la compra.
- El lector entiende subtotales por bloque, y no completa nada si un número puede leerse de dos formas («1.000») o hay más de 200 productos.
- Al elegir otro archivo se empieza de cero. Si la compra está en la planilla, la llegada se cambia allá y acá se muestra la de allá.
- Con anticipo y saldo iguales, el nombre dice cuál es el que ya está en la planilla. Un «Total» tiene que ser el de todo; solo un «Subtotal» puede ser de un bloque.

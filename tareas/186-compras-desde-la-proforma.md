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

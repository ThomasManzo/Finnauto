# Tarea 194: gastos y caja en efectivo

**Para qué:** cargar un gasto escribiendo un renglón («nafta 45 mil, caja»), llevar la caja en efectivo y ver en qué se fue la plata del mes.

## Qué hace
- **El renglón** se lee con reglas propias, sin IA: importe (45 mil, 45k, 1,2 millones, u$s), día (ayer, el viernes, 18/12), cuenta y categoría. Lo que no está claro queda vacío. Muestra el formulario
  completo y recién guarda cuando la persona confirma. Aprende la categoría y la cuenta del mismo concepto.
- **Caja en efectivo:** se abre contando la plata. Cada gasto, ingreso o pase la mueve en el momento. Al volver a contar dice cuánto falta o sobra. Entra en el total de «Caja».
- **Banco:** un gasto pagado por banco se resta aparte hasta que el saldo del banco sea posterior.
- **No contar dos veces:** avisa si ya está en «Por pagar» o si se cargó el mismo renglón; un gasto fijo que se cargó acá se descuenta de «Lo que viene».
- Si las cajas de un cliente llegan de su sistema, acá no se abre otra en pesos.

## Qué no hace
No entra en el resultado de «El mes»: ese sale de la planilla del cliente.

## Qué hice
`datos/gastos.py` (lectura, caja y guardado), `vistas_gastos.py`, `gastos.html`, modelo `Gasto` (migración 0030) y pruebas en `test_gastos.py`.

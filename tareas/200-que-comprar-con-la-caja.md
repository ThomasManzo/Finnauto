# Tarea 200 — Qué comprar primero, con la caja al lado

**Para qué.** Stock decía cuántas unidades pedir, pero no si alcanza la plata.

En Stock, para quien ve Cash flow (`datos/comprar.py`):
- **Pedir todo:** unidades que faltan para cubrir el plazo × costo puesto en depósito, en dólares y en pesos al oficial.
- **Se puede usar:** lo que sobra el día más justo de los próximos 30 en Cash flow. Suma los dólares que haya. No cuenta ventas nuevas.
- **Falta / Sobra:** la diferencia.
- **Producto por producto**, primero lo que se termina antes: alcanza, alcanza para N, o no alcanza. Lo que sobra se pone en el primero que no entra entero.
- «Probar en Cash flow» lleva la compra entera a «¿Y si…?».

Sin saldo, sin dólar oficial o sin costos no se muestra: no se supone nada.
**Pruebas:** `test_stock.py`.

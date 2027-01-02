# Tarea 211: «¿Y si…?» se caía con deudas vencidas de bancos o impuestos

**Para qué.** Thomas probó correr un pago en «¿Y si…?» y salió «Algo falló».

## Qué hice (Claude, 02/01/2027)
- **Causa:** lo vencido con bancos e impuestos guardaba sus fechas con el mismo nombre (`partes`) que usa lo vencido con proveedores para sus nombres. Al probar un cambio, la caja leía una cosa como la otra.
  Pasaba en cualquier cliente con cuotas o impuestos vencidos, con casi cualquier cambio.
- **Arreglo:** lo de bancos e impuestos ahora se llama `vencimientos` (`datos/compromisos.py`). No cambia ninguna cuenta.
- Prueba nueva en `test_compromisos.py`: con cuotas e impuestos vencidos, corre y saca cada pago, también junto con las pruebas fijas.

## Cómo se probó
- Batería entera: 1.990 pruebas bien.
- Con datos reales: todos los cobros y pagos que se pueden elegir, corridos 7 días y sin pagar, solos y con las pruebas fijas. Antes fallaba casi todo; ahora ninguno.
- Recorrido de los enlaces y filtros de las pantallas con datos reales: sin errores.

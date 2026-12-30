# 202 · Lo vencido de a un proveedor y las reservas de Mercado Pago

**Qué falta.**
- En «¿Y si…?», lo vencido con proveedores se mueve todo junto: no se puede probar «a este le pago la semana que viene».
- Mercado Pago aparta plata (para un retiro, un reclamo) y muchas veces la devuelve el mismo día. «Caja mes a mes» y «Más números» lo suman como si entrara y saliera. El neto está bien; lo que entró y lo que salió, inflado.
- En Ventas de Tango, los comprobantes «REV» (una reversión: anula una factura por el mismo importe) quedaban aparte y la factura anulada seguía sumando.
- Clasificar un pago a AFIP lo recordaba para todos los que vinieran, y el mismo texto sirve para el IVA y para un despacho de importación.

**Qué se hace.**
- Cada proveedor se elige solo, con lo vencido y lo que le falta vencer. «Vencido con proveedores» sigue estando, para moverlos a todos. En Cash flow lo vencido se sigue viendo en un renglón, salvo el que se esté probando.
- Las reservas de cada tipo se compensan dentro del mes: cuenta solo lo que quedó apartado o lo que se soltó de antes. El neto no cambia.
- Cualquier reserva nueva que invente Mercado Pago va a «Dinero retenido» en los asientos, y no a «A clasificar».
- Las reversiones restan, como las notas de crédito. Una con el signo al revés sigue yendo aparte.
- Un pago a AFIP, ARCA o un VEP sin CUIT se clasifica de a uno.

**Pruebas.** `test_ventas_tango.py`, `test_y_si.py`, `test_criterios_tablero.py`, `test_asientos.py`. Con datos reales: el neto de cada mes, la caja y los 30 días tienen que dar lo mismo que antes.

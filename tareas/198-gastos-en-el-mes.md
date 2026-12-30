# Tarea 198 — «El mes» con lo cargado en Gastos

**Para qué.** Lo que se cargaba en Gastos (efectivo y cuentas que no se ven) no aparecía en «El mes».

- **Quien trae bancos y cajas clasificados:** lo cargado a mano suma en su categoría. En «Control de saldos» hay un renglón «Sin lo cargado a mano», porque esa plata no pasó por ninguna de esas cuentas.
- **Quien está conectado a banco y Mercado Pago:** sección nueva «En qué entró y en qué se fue», por categoría y con los meses anteriores al lado. Es la misma lista con la que se arman los asientos.
- **Nada dos veces:** lo pagado desde un banco ya viene con el banco; a mano entra solo el efectivo y «Otra cuenta» (`asientos.a_mano`). Los pases entre cuentas propias no cuentan.
- Lo que se clasifica en la pantalla (tarea 199) vale también acá.

**Control:** el neto por categoría es el de la caja consolidada del mes, al centavo, más lo cargado a mano.
**Pruebas:** `test_mes_categorias.py` y `test_asientos.py`.

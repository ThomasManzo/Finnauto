# 170 · Plataforma: ventas por producto, provincia, canal y mes

Rama `tarea/plataforma-ventas-cruzadas`, apilada sobre la 169. Programada por Claude (Codex sin cupo). Espera a Astra.

## Por qué
Es la etapa 1 del diseño de la IA (motor sin IA): las cuentas las hace el programa, con un pedido de formato fijo. Sirve ya como pantalla, y
después la IA solo tendrá que traducir la pregunta a ese pedido.

## Qué tiene que hacer
- Pantalla «Ventas»: ver por producto, provincia, canal o mes; cruzar con otra de esas cuatro; filtrar por producto, provincia y canal; elegir desde y hasta qué mes.
- «Vendido» es lo mismo que en «El mes»: precio de los productos, sin canceladas, devueltas ni sin pago.
- El total de los grupos se controla contra la cuenta de «El mes» para el mismo período. Si no da igual al centavo, no se muestra ningún número.
- Lo que no se sabe se dice: ventas sin provincia, mostrador sin detalle de productos, meses incompletos, canales atrasados.
- La ve el dueño y el equipo de finauto. El operativo no. Solo aparece para clientes con ventas cargadas.

## Aceptación
- Con la copia real, cada cruce suma lo mismo que «El mes», mes por mes, y coincide con una cuenta aparte hecha directo sobre el archivo.
- Un pedido inventado en la dirección no rompe la pantalla ni muestra otra cosa que la pedida.

## Qué hice
- `datos/ventas.py`: `leer_pedido` revisa el pedido, `renglones` baja cada venta a sus productos, `cruzar` agrupa y `pantalla_ventas` presenta. No agrega tablas a la base.
- En un paquete, el importe se reparte por precio × unidades y el centavo del redondeo queda en el último producto.
- Los códigos viejos cuentan con el oficial, con la misma lista que usa Stock.
- Con la copia real: 15 meses iguales a «El mes» y los 12 cruces cierran. Una cuenta aparte, hecha directo sobre los archivos de Mercado Libre y Tiendanube, coincide
  en todas las combinaciones de producto, provincia, canal y mes, en pesos y en unidades.
- «Sin provincia» en Mercado Libre son las ventas con entrega a acordar con el comprador.
- 878 pruebas.

## Segunda vuelta de Astra
Corregida en la rama de la 171, que reescribe la misma pantalla. Se suben juntas.
- El centavo del redondeo va a los productos que más perdieron, nunca a uno que vale cero. Sin precios, el paquete se reparte por unidades.
- El cruce sigue sin centavos, y ahora avisa que la suma de lo que se ve puede diferir en algún peso. Los totales se calculan con centavos.
- Cambiar de mes ya no saca el filtro: dice que no hubo ventas con esos filtros.
- Una venta con fecha anterior al 2000 ya no rompe la pantalla.
- Con filtros dice «Con el mismo criterio que El mes». Los avisos de datos incompletos salen aunque no haya ventas. Dos productos con el mismo nombre llevan su código.

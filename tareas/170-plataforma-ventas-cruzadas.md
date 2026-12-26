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

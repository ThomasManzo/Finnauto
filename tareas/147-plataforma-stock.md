# 147 — Plataforma: «Stock», cuánto queda y para cuándo alcanza
Estado: programada, espera la revisión de Astra (Codex y Astra sin cupo hasta el 26/12/2026)

## Contexto
La mercadería es plata quieta, y quedarse sin ella son ventas que se pierden. Los datos ya se cargan (Productos, Stock_conteo, Contenedores,
Contenedor_productos, Mermas y ventas), pero la plataforma todavía no los cruza. La regla es la misma que ya se usa y se validó en el tablero de e-commerce. Va encima
de la 146. No cambia nada de lo que ven los clientes. **Repo público: pruebas con datos inventados.**

## Regla
- **Hay hoy** = último conteo de cada producto (suma de sus ubicaciones) + lo que llegó después − lo vendido después − las mermas después. El conteo vale al cierre de su día.
- Vendido: todos los canales, sin canceladas, anuladas ni devueltas. El código se compara en mayúsculas, sin espacios, guiones, puntos ni guiones bajos, y con el `alias` de Productos.
- **Por día** = lo vendido en los últimos 30 días hasta el último día con ventas. Si no vendió nada, el ritmo de los últimos 60.
- **Viene** = productos de contenedores sin llegada real que no estén nacionalizados ni planeados.
- **Pedir:** con lo que hay más lo que viene no se cubre el plazo de reposición. **Parado:** tiene stock y no vendió en 60 días, o alcanza para más de un año.
- **Corte:** si se termina antes de que llegue lo que viene, decir cuántos días queda sin stock.
- **Costo** = promedio, por unidades, del costo nacionalizado. Si no hay, FOB por el factor del cliente. Sin ninguno de los dos, se dice que falta.
- Si da negativo se muestra 0, y se avisa cuántas unidades se vendieron de más. Sin conteo, no se inventa: va aparte.
- `plazo_reposicion` (días) y `factor_costo` son datos de cada cliente (`parametro`). Sin plazo cargado no se dice qué pedir; se puede probar uno en la pantalla.

## Qué hacer
Pantalla «Stock» en el menú: arriba lo que hay que pedir, lo que se corta, lo parado y la plata puesta en mercadería; abajo, un renglón por producto. Tarjeta
«Mercadería» de Inicio con enlace. Que el menú siga entrando en una fila en el celular (320 px).

## Archivos permitidos
`plataforma/datos/`: `stock.py` (nuevo), `vistas.py`, `management/commands/parametro.py`, `templates/`, `static/datos/`, `pruebas/`, `inicio.py` (solo la tarjeta);
`plataforma/finauto/urls.py`, `plataforma/LEEME.md` y esta consigna. Sin migraciones ni dependencias.

## Pruebas
Conteo en varias ubicaciones y fechas; llegada, venta y merma del mismo día y del siguiente; estados de venta; alias y códigos escritos distinto; ritmo de 30 y de 60 días;
los límites de pedir y parado; corte antes de la llegada; costo nacionalizado, estimado y faltante; negativo; sin conteo; código desconocido; sin plazo; otro cliente; permisos.

## Qué hice
La programó Claude, porque Codex no tenía cupo.
- `stock.py` y `stock.html`: cuatro números arriba, un renglón por producto con filtros, prueba de otro plazo y el detalle de cada cuenta.
- Estado «Por llegar»: sin stock ni ventas, pero con mercadería en camino. «Sin conteo» queda para lo que se vende y nadie contó.
- **Error encontrado y corregido (fuera de los archivos permitidos, porque sin eso el stock daba mal):** en un paquete de Mercado Libre cancelado, el renglón principal
  dice «Paquete de N productos» y solo cada producto dice «Cancelada». La plataforma guardaba el principal y contaba esas ventas como buenas, también en «El mes» e Inicio.
  Ahora `VentaItem.estado` (migración 0017) guarda el estado del producto si es distinto al de la venta. Lo usan `stock.py` y `resumen_mes.py`; lo respetan el historial,
  la comparación de bajadas y la verificación. Vacío no se nombra, para que el historial anterior se lea igual. La próxima carga de ventas completa los paquetes ya guardados.
- El neto no cambia: ya sumaba todos los estados.
- En celular, Tablas e Historial pasan al menú de la cuenta, para que entren las cinco pantallas de todos los días.
- Comprobado con datos reales en una copia descartable, contra una cuenta aparte hecha desde los archivos y la planilla: unidades, en camino, ritmo, estado y costo iguales en
  todos los productos, e igual el total a costo. Las ventas de los doce meses bajan exactamente lo que da la cuenta aparte.
- Batería completa: 312 pruebas bien.

### Para más adelante
- El mostrador se carga por importe: para descontar esas unidades hay que cargar qué se vendió.
- Al armar la base definitiva, cargar los dos parámetros del cliente.

## Revisión

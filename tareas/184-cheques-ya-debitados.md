# Tarea 184: avisar qué cheques propios ya debitó el banco

Tango sigue mostrando «Al Cobro» un cheque que el banco ya pagó. El extracto trae el número: se puede saber cuál es.

## Qué hace
- En «Por pagar» aparecen, aparte y sin sumar, los cheques propios con fecha pasada («Cheques para revisar»).
- Si el banco muestra una salida con el **mismo número y el mismo importe**, dice «El banco lo debitó el …». El día ya viene puesto al marcarlo pagado.
- Un cheque cargado acá no tiene número: dice «Parece pagado» solo si hay un único cheque y una única salida de ese importe en esos días.
- Inicio avisa cuántos faltan marcar.

## Reglas
- Nada se marca solo. Los totales y la caja no cambian hasta que alguien lo marque.
- Un cheque rechazado (la plata volvió a los pocos días) no se debitó.
- Poner «Otra fecha» a uno con fecha pasada lo vuelve a sumar.

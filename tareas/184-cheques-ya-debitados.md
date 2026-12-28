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

## Qué hice (28/12/2026)
- `compromisos.buscar_cheques`, el grupo «Cheques para revisar» en «Por pagar» y el aviso en Inicio.

## Revisión de Astra (28/12/2026)
- El mismo número e importe en dos cheques y un solo débito: no se adivina cuál es.
- Los que se reconocen por el importe solo dicen «parece debitado», también en Inicio y en el filtro.
- No se cambió: un cheque propio cargado a mano con fecha pasada se sigue sumando, igual que en Cash flow (decisión de la 182).
- Un débito que podría ser de dos cheques numerados tampoco se le adjudica a otro sin número.

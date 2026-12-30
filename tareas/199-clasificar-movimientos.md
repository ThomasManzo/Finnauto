# Tarea 199 — Clasificar desde la pantalla lo que el banco no explica

**Para qué.** En «Para el contador» quedaba un renglón «A clasificar» que solo se podía resolver en el Excel. Ahora se dice de qué es cada cosa ahí mismo y queda recordado para todos los meses.

**Cómo se recuerda** (`datos/clasificar.py`, modelo `Clasificacion`)
- Si el texto trae un CUIT, por el CUIT y si entra o sale: la misma persona aparece escrita de varias formas.
- Si no, por el texto sin los números de operación («Pago remis 123456» y «Pago remis 987654» son lo mismo).
- Un texto que no dice quién es («Transferencia de terceros», sin nombre) puede ser de cualquiera: se recuerda solo ese movimiento.
- Solo se aplica a lo que estaba «A clasificar»: nunca cambia lo que ya venía clasificado.

**Pantalla:** `mes/clasificar/`. De mayor a menor, con sugerencias; abajo, lo ya clasificado, para cambiarlo o borrarlo.
De paso se nombraron cuatro códigos de Mercado Pago que aparecían en inglés.

**Pruebas:** `test_asientos.py`. Migración 0033.

**Revisión de Astra (30/12, una sola para 198 a 200):** marcó 11 cosas. Corregidas con prueba: que un vacío de una pantalla vieja no borre lo que clasificó otra persona, pesos y dólares sin mezclar, números de operación cortos, los gastos «Otros» clasificados valen en «El mes», un mes con solo gastos se puede ver, el faltante cuenta la caja en rojo, los productos sin costo se avisan y el botón Guardar en el celular. Dos transferencias sin nombre del mismo día, cuenta e importe se siguen clasificando juntas: la pantalla dice «2 movimientos».

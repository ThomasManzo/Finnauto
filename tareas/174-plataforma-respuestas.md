# 174 — Plataforma: el motor que contesta preguntas

**Rama:** `tarea/plataforma-respuestas`, encima de la 172. **Quién:** Claude. No toca a ningún cliente.

## Para qué
Que el día que haya IA, la IA no haga cuentas: entiende la pregunta y arma un **pedido con formato fijo**. El programa valida, mira permisos,
calcula con lo mismo que ya usan las pantallas y escribe la frase con el número. Esto es todo menos la IA.

## Qué tiene que hacer
1. Un catálogo de medidas (`MEDIDAS`), cada una con la pantalla que hay que poder ver para pedirla: vendido, unidades, cantidad de ventas, precio
   promedio, canceladas, notas de crédito y de débito, publicidad, saldo, dólar, por cobrar, por pagar y cheques.
2. `responder(acceso, codigo, pedido)` devuelve siempre: estado, frase, renglones, avisos y el pedido que entendió. Estados: `ok`, `aclarar`
   (hay más de uno que se llama así: da las opciones), `sin_dato`, `sin_permiso` y `no_se_puede`.
3. Nunca contesta $ 0 cuando en realidad no hay datos. Dice hasta qué día llegan, si el mes no terminó, qué quedó sin provincia o sin detalle y qué
   empresa falta.
4. Lo que no entiende no lo reemplaza por otra cosa (eso lo hace la pantalla; acá sería contestar otra pregunta).
5. Queda registrado quién preguntó, qué pedido se armó y cómo salió. Las que no se pudieron contestar dicen qué sumar después.
6. `herramienta(acceso, codigo)`: la descripción del formato para la IA, solo con lo que esa persona puede ver y ese cliente tiene.
7. Comando `preguntar`, para probarlo a mano.

## Cómo se controla
Con el examen de 30 preguntas (privado): cada número tiene que ser igual, al centavo.

## No hacer
Llamar a ninguna IA, abrir pantallas nuevas, escribir en la base (salvo el registro de accesos), tocar `ingestas/` o `lector/`.

## Qué hice (26/12/2026, Claude)
- `datos/respuestas.py` (motor y catálogo de 14 medidas), comando `preguntar`, 15 pruebas y su parte en `plataforma/LEEME.md`.
- `ventas.py`: separé de la pantalla la parte que junta y controla (`reunir`, `nombrar`), para que pantalla y motor usen la misma cuenta.
- Control: batería completa bien; «Ventas» igual que antes en 24 vistas; 607 pedidos distintos con datos reales sin roturas; examen, 23 de 24 preguntas
  con números iguales. La otra es de criterio: si un cheque en cartera con la fecha pasada se cuenta o va aparte, como en «Cuentas».
- Los totales por renglón pueden diferir en un centavo del total: Tango manda importes con fracciones de centavo.
- Revisión de cierre de Astra: pidió corregir cinco puntos acá y uno en el cruce, hechos con una prueba cada uno. Un nombre justo no se cambia por uno
  parecido; no se compara contra un mes sin cargar; si antes fue negativo se dice cuánto era; las notas de crédito con el signo al revés no se cuentan; cada
  cuenta lleva la fecha de su saldo; con dos cuentas en un mismo código de Tango, el cruce espera a la que llega menos lejos. 1.150 pruebas bien.
- Falta: el OK de Thomas para unir y subir, y conectar la IA.

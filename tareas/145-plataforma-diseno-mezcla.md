# 145 — Plataforma: el diseño mezclado (orden de la maqueta, colores de la 138)
Estado: hecha en la rama; falta la revisión de Astra (sin cupo hasta el 26/12/2026) y el OK de Thomas

## Contexto
Thomas comparó la pantalla de la 138 con otra maqueta y eligió el 23/12/2026: **el orden de la maqueta con los colores de la actual, y la cinta en
movimiento**. Va encima de la 143. No cambia nada de lo que ven los clientes ni sus tableros. **Repo público: pruebas con datos inventados.**

## Qué hacer
### Inicio
- La cinta sigue corriendo, con «Pausar». «Quiero ver primero» queda.
- Caja: importe en millones y el exacto debajo, más chico. Al lado, lo que falta liberar en Mercado Pago: es el mismo número de «El mes» y **no se suma**
  a la caja. La fecha de cada saldo queda a la vista.
- El gráfico pasa de barras a una línea, con el día más alto y el más bajo escritos. Un día sin dato corta la línea; no se dibuja como cero.
- «Para resolver»: un solo aviso por contenedor, con todo lo que le pasa. Conserva el encabezado bordó si hay algo urgente.
- Tarjetas grandes: ventas, ventas menos comisiones y envíos, falta pagar. Chicas: publicidad, mercadería en camino, datos al día.
### El mes
- Cuatro números arriba: ventas, ventas menos comisiones y envíos, entró menos salió, por liberar. Flechas y lista de meses, sin botón (sin JavaScript, el
  botón aparece).
- «Caja mes a mes»: con cuánto empezó, qué entró, qué salió, con cuánto terminó. Si las cuatro cosas no cierran, la diferencia se muestra. Si falta un
  saldo dice «Sin dato».
- Ventas por canal con anuladas y devueltas, importes completos, y la publicidad ahí mismo.
- El resto, plegado; se abre solo si adentro hay algo para mirar.
### Todas
- Menú: Inicio, El mes, Conexiones; aparte, «Solo para vos»: Tablas e Historial. «Estado de las bajadas» pasa a llamarse «Conexiones».
- El ojo tapa los importes; «Cerrar sesión» va dentro del botón de la cuenta.
- Historial: una tabla compacta. Celular: «Para resolver» primero y el menú entero en una fila.
### No va
Por qué bajó la caja, banco contra sistema y preguntas: el sistema todavía no los tiene. Nada de «te quedó»: parece ganancia y no lo es.

## Archivos permitidos
`plataforma/datos/`: `inicio.py`, `caja_mensual.py` (nuevo), `resumen.py` (solo cómo se presenta; ningún cálculo cambia), `vistas.py`, `tablas.py` (formato), `avisos.py` (el nombre
de la pantalla), `templates/`, `templatetags/`, `static/datos/`, `pruebas/`; `plataforma/LEEME.md` y esta consigna. Sin modelos, migraciones ni dependencias.

## Pruebas
Los números de Inicio y El mes son iguales entre sí y a los de antes; línea con días sin dato, negativos y un solo día; contenedor con dos avisos; caja
mes a mes que cierra, que no cierra y sin saldo; plegado que se abre; pantallas sin JavaScript. Toda la batería anterior sigue pasando.

## Qué hice
La programó Claude, porque Codex no tenía cupo.
- `caja_mensual.py`: «Caja mes a mes». Galicia sale del saldo que trae cada movimiento del extracto, no del saldo informado del día: a fin de mes el banco
  fecha movimientos el día hábil siguiente y con el informado el mes no cerraría. Solo aparecen los meses con datos de todas las cuentas.
- `inicio.py`: `linea` reemplaza a `barras`; `juntar` deja un aviso por contenedor; `por_liberar` toma el número de «El mes».
- `tablas.py`: `importe` da el texto corto y el exacto. El exacto siempre está escrito, no hace falta pasar el mouse.
- La cinta corre en computadora y celular. Con el mouse encima frena; en pantallas táctiles no, porque quedaba frenada después de tocarla. Si el equipo
  pide menos movimiento, arranca quieta y el botón dice «Mover».
- Celular: «Caja mes a mes» muestra el mes elegido y el anterior, para no dejar importes cortados.
- «Solo para vos» es un nombre en el menú, no un permiso: quién ve Tablas e Historial se define cuando entren clientes.
- Se sacó la nota «Órdenes estimadas: 0; sin neto: 0»; aparece cuando alguno no es cero.
- Comprobado con datos reales en una copia descartable: los números son los mismos que antes en los 15 meses y la caja mes a mes cierra sin diferencia.
- Batería completa: 286 pruebas bien.

## Revisión

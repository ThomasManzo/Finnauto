# 145 — Plataforma: el diseño mezclado (orden de la maqueta, colores de la 138)
Estado: en curso (Claude; Codex y Astra sin cupo hasta el 26/12/2026)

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
`plataforma/datos/`: `inicio.py`, `resumen.py` (solo cómo se presenta; ningún cálculo cambia), `vistas.py`, `tablas.py` (formato), `avisos.py` (el nombre
de la pantalla), `templates/`, `templatetags/`, `static/datos/`, `pruebas/`; `plataforma/LEEME.md` y esta consigna. Sin modelos, migraciones ni dependencias.

## Pruebas
Los números de Inicio y El mes son iguales entre sí y a los de antes; línea con días sin dato, negativos y un solo día; contenedor con dos avisos; caja
mes a mes que cierra, que no cierra y sin saldo; plegado que se abre; pantallas sin JavaScript. Toda la batería anterior sigue pasando.

## Qué hice

## Revisión

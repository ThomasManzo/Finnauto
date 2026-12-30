# 189 · Bajada diaria de ventas de Tango (A y AA)

**Pedido:** Thomas, 29/12/2026 («Sí, preparala»). Se prepara; la instala Thomas en la notebook.

## Qué hace
`ingestas/tango_live.py` suma dos bajadas: ventas de A (consulta 32) y de AA (consulta 33), proceso 17943, un renglón por artículo con su vendedor.
Archivos: `Ventas A detalle/A ventas detalle AAAA-MM-DD.xlsx` y `Ventas AA detalle/AA ventas detalle AAAA-MM-DD.xlsx`. Los lee solo la plataforma (tareas 171 y 188).

## Decisiones
- **Van aparte de las once.** Corren después y solo si las once están completas, dejan su propio parte (`_para la Sheet/ventas_ultima_bajada.txt`) y se reintentan solas.
  Así `TOTAL_BAJADAS_DIARIAS` sigue en 11, `aviso_diario.gs` no se toca y una falla en ventas no cambia el mail ni la Sheet de NAVAR.
- **Siempre 400 días**, no «400 la primera vez y 90 después»: la plataforma lee solo el archivo más nuevo, y si se salteaba el primero se perdía la historia.
  Además toma correcciones de comprobantes viejos.
- **Nombres de la API:** los de esta consulta no se vieron todavía; siguen la regla de las otras seis. Se aceptan variantes y, si falta una columna,
  no se escribe el archivo y el parte dice cuáles mandó Live (solo nombres de columnas, nunca datos).
- Se controla renglón por renglón que estén las trece columnas. Dos nombres posibles para la misma columna: se frena, no se adivina.
- Si las ventas vienen vacías no se escribe nada: en 400 días siempre hay.

## Instalar (notebook, un solo comando)
`powershell -ExecutionPolicy Bypass -File C:\finauto\clientes\navar\herramientas\actualizar.ps1`
La tarea programada ya existe y usa `--si-falta`: en la hora siguiente baja solo las ventas, aunque las once del día ya estén.

## Controlar después
1. `_para la Sheet/ventas_ultima_bajada.txt` dice «2 de 2».
2. Septiembre, octubre y noviembre dan lo mismo que el control del 29/12 (anotado fuera del repo).
3. El parte de siempre sigue en «11 de 11».

## Revisión de Astra (29/12/2026, junto con la 188)
Corregido: el parte de ventas se mira recién cuando las once terminaron; columnas por renglón; nombres ambiguos; 2 fijo como cantidad esperada;
y en la 188, un cheque rechazado con el signo al revés va a «mal cargados» en vez de sumar a los rechazados.

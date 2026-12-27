# 146 — Plataforma: «Caja», lo que viene
Estado: hecha en la rama; falta la revisión de Astra (sin cupo hasta el 26/12/2026) y el OK de Thomas

## Contexto
El diseño que eligió Thomas tiene una pantalla de caja hacia adelante con casos «¿Y si…?». Esta es la primera versión: **solo lo que ya tiene fecha e
importe**. No adivina ventas. Va encima de la 145. No cambia nada de lo que ven los clientes. **Repo público: pruebas con datos inventados.**

## Qué hacer
- Pantalla «Caja» en el menú, y un enlace desde la caja de Inicio. Próximos 30 días, solo en pesos.
- **Parte** del mismo saldo que muestra Inicio.
- **Entra:** lo que Mercado Pago ya tiene con fecha de liberación, desde el día siguiente al último saldo. Todo sumado tiene que dar «Por liberar».
- **Sale:** deudas sin pagar, pagos de contenedores «previsto» y gastos fijos vigentes. Lo vencido cuenta hoy. Lo que está en dólares pasa al oficial vendedor.
- Los gastos fijos de un mes se pagan el día 10 del siguiente. Si esa persona o empresa ya tiene una deuda cargada con fecha de ese mes, no se suma de nuevo.
- **No se resta, pero se muestra:** lo que pagan los socios, lo que no tiene fecha y lo que cae después de los 30 días.
- Arriba: caja, entra, sale, queda, y el día más justo. Gráfico, planilla por semana y el detalle día por día.
- **¿Y si…?**, sumables: Mercado Pago libera una semana más tarde; el dólar sube 10%; la empresa paga lo de los socios. Siempre a la vista cómo daba sin eso.
- Decir en la pantalla qué no incluye: ventas nuevas, publicidad y logística sin cargar, impuestos.

## Archivos permitidos
`plataforma/datos/`: `caja_futura.py` (nuevo), `inicio.py` (solo reutilizar), `vistas.py`, `templates/`, `static/datos/`, `pruebas/`; `plataforma/finauto/urls.py`,
`plataforma/LEEME.md` y esta consigna. Sin modelos, migraciones ni dependencias.

## Pruebas
Empieza en el saldo de Inicio y las semanas encadenan; lo que entra más lo posterior es «Por liberar»; vencidos, sin fecha, en dólares con y sin cotización;
socios; gastos fijos con y sin deuda cargada, vencidos y futuros; cada caso solo y todos juntos; sin saldo; otro cliente; permisos; sin JavaScript.

## Qué hice
La programó Claude, porque Codex no tenía cupo.
- `caja_futura.py`: junta liberaciones, deudas, contenedores y gastos fijos en una sola lista de cobros y pagos; `proyectar` la ordena por día y aplica los casos.
- `inicio.py`: `linea` acepta los valores de otra línea, para que las dos compartan la escala. No cambia ningún número.
- Un gasto fijo que no se reconoce entre las deudas del mes se resta igual: ante la duda, resta de más. Se compara por proveedor o concepto.
- Un caso solo se ofrece si cambia algo. Ej.: «el dólar sube» no aparece si lo único en dólares lo pagan los socios.
- En el teléfono cada semana es una ficha, para que no quede ningún importe cortado.
- Comprobado con datos reales en una copia descartable, contra una cuenta aparte hecha desde los archivos y la planilla: entra, sale, queda y el día más justo
  dan igual al centavo. Lo que entra es igual a «Por liberar».
- Batería completa: 294 pruebas bien.

### Para más adelante
- Estimar ventas y gastos que todavía no pasaron, sin sumarlos a lo esperado (tomar el mayor), y medir cuánto se acertó.
- El día 10 es igual para todos los clientes; cuando entre otro, pasarlo a un dato de cada cliente.

## Revisión

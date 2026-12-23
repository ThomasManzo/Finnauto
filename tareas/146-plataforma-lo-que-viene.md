# 146 — Plataforma: «Caja», lo que viene
Estado: en curso (Claude; Codex y Astra sin cupo hasta el 26/12/2026)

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

## Revisión

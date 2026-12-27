# 157 — Plataforma: vencimientos que figuran impagos y el banco ya debitó
Estado: en revisión (falta Astra)

## Contexto
Las listas de cuotas e impuestos se arman a mano, más o menos una vez por mes. Entre una y otra, el banco debita y la lista sigue diciendo «Pendiente». Va encima de la 156. **Repo público: pruebas con datos inventados.**

## Regla
- Se busca la salida en el banco, desde 5 días antes del vencimiento hasta 60 después. Cada salida sirve para un solo vencimiento, del más viejo al más nuevo; los que la lista ya marca pagados también gastan la suya.
- Cuotas: mismo banco. Primero el importe exacto; si no, un débito de préstamos hasta 5% más caro (recargo por mora), o varios del mismo día que juntos den eso.
- Impuestos: solo importe exacto al centavo, y nunca con un importe redondo (múltiplo de mil). Puede haber salido de un banco o de una caja.
- Un débito que el banco devolvió en los 5 días siguientes no cuenta.
- Lo encontrado no se resta ni se cuenta como vencido. Se muestra aparte, con el día en que salió, y como aviso en Inicio, para que alguien corrija la lista. La plataforma no cambia la lista.

## Archivos permitidos
`plataforma/datos/` (sin migraciones), `plataforma/LEEME.md` y esta consigna.

## Pruebas
Exacto, con recargo, en partes, devuelto, otro banco, fuera de plazo, dos cuotas iguales, una ya marcada pagada, impuesto exacto, impuesto redondo, y un vencimiento de mañana que ya salió.

## Qué hice
La programó Claude, porque Codex no tenía cupo.
- `compromisos.py`: `vencimientos()`, `salidas_sueltas()` y `buscar_debitos()`. `con_fecha()` devuelve también lo que figura impago y ya salió. `caja_futura.py`, `inicio.py` y `caja.html` lo muestran.
- Con datos reales, en una copia: los débitos que encontró son exactos al centavo. Cuando el banco cobró un importe distinto del previsto, no lo fuerza.
- La cuenta de la caja no cambia: esos vencidos no se restaban. Cambia el «¿Y si se paga hoy lo vencido?», que los sumaba.
- Batería completa bien, con 5 pruebas nuevas.

## Revisión

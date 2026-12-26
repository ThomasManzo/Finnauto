# 166 — Cash, Semanal y Mensual con los días reales de cobro

**Pedido de Thomas (26/12/2026):** pasar también las tres pantallas de la planilla a los días reales, para que coincidan con el
tablero (tarea 165). Vio los números antes y dio el **OK para instalar** el mismo día. Rama `tarea/cash-dias-reales`, sale de `tarea/instalacion-navar`.

## Qué hace
- `armar_tablero.py` deja los días de cobro que usa el tablero en `Tablero/fuente/demora_cobranza.json`.
- La importación de cada hora los copia a una solapa nueva, **Días de cobro**. Si el dato tiene más de 15 días o falta, la solapa da 0
  y la cobranza vuelve sola a su vencimiento (misma regla que el tablero).
- En las fórmulas no se mueve ninguna factura: se busca en la lista esa cantidad de días antes.
- **Cash y Cash Semanal:** A y AA. **Cash Mensual:** solo AA. La cobranza de A del mensual ya sale del promedio de lo cobrado.
- No cambian: lo real, los cheques, los egresos, la deuda, el atrasado ni "Vencido a cobrar".

- Si el archivo desaparece (el tablero se quedó sin el dato), la solapa se vacía. Si Drive falla un momento, quedan los últimos días.

## Qué se ve distinto
La factura vencida hace menos días que la demora ahora entra en la curva (antes quedaba afuera) y sigue figurando en "Vencido a
cobrar", que es informativo y no suma.

## Para instalar (junto con la 165)
Primero la notebook (deja el archivo) y después Apps Script: el cambio de `crear_cash.gs` sobre lo instalado, `importar_cashflow.gs` y
"Armar solapa Cash". No rearmar Plan.

## Pruebas
`probar_cash_dias_cobro.cjs` y una en `test_instalacion_navar.py`, inventadas. Con la última copia real, una cuenta aparte reproduce la
cobranza estimada de hoy en todas las columnas y, con los días corridos, da lo mismo que el tablero.

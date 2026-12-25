# 165 — Lo que se instala en NAVAR antes del 1/1

**OK de Thomas (24/12/2026)** para instalar todo esto junto, después de la revisión de Astra (26/12) y antes del 1/1:
el corte fijo de la deuda vieja (150), los tres mails nuevos (160), tres partes de la 161 y los cinco arreglos de abajo.
Antes del primer envío real de los mails, la última prueba va solo a él desde la planilla. La hizo Claude (Codex sin cupo).

## Qué trae la rama
- **150** entera y **160** entera.
- De la **161**: endoso con proveedores reales, HTML sin comentarios ni nombres de otros clientes, y una proyección guardada
  por día. La comparación contra lo que pasó no se muestra al cliente, ni se nombra, hasta que Thomas la vea.
- **Nuevo:**
  1. *Saldos viejos*: marca roja en la cuenta con más de 5 días sin extracto, y un renglón por cuenta en "Lo que este tablero NO
     sabe". La fecha es hasta cuándo llega el extracto (`cruce_mail.cobertura`), no el último movimiento.
  2. *Cajas juntas* en la vista del grupo. En cada empresa se ve la suya con una nota y cuánto suman las dos.
  3. *Descubierto* en `crear_cash.gs`: las cajas no cuentan como usado y entran sumadas en el saldo disponible.
  4. *Texto de la cobranza estimada*, que ya no se usa: borrado del catálogo.
  5. *Días reales de cobro*: la factura entra a la proyección en su vencimiento más la demora promedio de su empresa.

## Cómo se calcula la demora
`lector/extras_tablero.py`, con las fotos diarias de Tango: real − pactado de lo cobrado en 90 días, pesado por importe, con los
cheques en su fecha. Corre `armar_tablero.py` cada vez; el número no se escribe en el repo. Con menos de 20 facturas no hay
promedio. Si falla, se usa el último de hasta 15 días y si no hay, queda el vencimiento y la pantalla lo dice.

## Decisiones
- La factura vencida hace menos que la demora entra en la curva: es la que se cobra en estos días. La vencida hace más queda afuera.
- Vencido, A cobrar y Calendario siguen con el vencimiento verdadero.
- Probado hacia atrás, cada semana desde octubre, contra lo que entró en los 30 días siguientes: el error baja mucho en las dos empresas
  (los números, en la historia privada del cliente).
- Las pantallas de la planilla (Cash, Semanal, Mensual) siguen cobrando en el vencimiento: no estaba en el pedido.

## Lo que marcó Astra (26/12/2026) y quedó corregido
- La muestra mínima cuenta facturas distintas, no pagos. Hallazgos ya no dice que ninguna vencida está en la proyección.
- Posición sumaba un día más que la proyección: ahora todas las ventanas cuentan hoy como el día 1.
- Fecha de los extractos: entiende el año en el nombre, cuentas con espacios y el mismo número en dos bancos.
- Una cuenta vieja de la que no se sabe hasta cuándo llega el extracto también sale en "Lo que este tablero NO sabe".
- Los extras corren aparte y se cortan a los 12 minutos: el tablero sale igual, con el último dato guardado.
- `_titulo_` estaba repetido entre dos scripts de la planilla y rompía los mails. Hay una prueba para que no vuelva a pasar.
- Mails: la cuenta de días empieza de nuevo si cambia el problema; un extracto sin fecha en el nombre no se da por vigente; una
  anulación necesita algo más que el importe; sin ninguna carga en Tango un gasto no figura "cargado"; el Excel y el mail dicen
  la misma fecha de cada extracto.

## Afuera de esta rama (sigue solo en prueba, `tarea/modulos-navar`)
Vendedor y días en A cobrar, cierre de caja, cierre del mes en Hallazgos, Excel de cuotas y gastos y mail quincenal.
Después del merge, esa rama se pone arriba de `main`.

## Para instalar
1. Astra, correcciones, merge y subida. `actualizar.ps1` en la notebook. La primera corrida del tablero tarda unos minutos.
2. Apps Script: `avisos_nuevos.gs`, los cuatro de la 160 y el cambio de `crear_cash.gs` **sobre lo instalado** (tiene montos que acá no
   están). Rearmar Cash, Semanal y Mensual. No rearmar Plan.
3. Propiedades de la 160 y "Probar los mails nuevos" (solo a Thomas). Después, `AVISOS_NUEVOS` = `diario,lunes,miercoles`.
4. Mirar el tablero publicado y dejar escrito qué quedó para el cliente y qué sigue en prueba.

## Pruebas
`lector/pruebas/test_instalacion_navar.py` y `probar_cash_cajas.cjs` (inventadas), más todas las de siempre. `tests/test_tiendanube.py`
tiene una falla que ya estaba en `main`.

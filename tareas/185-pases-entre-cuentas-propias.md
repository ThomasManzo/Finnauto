# Tarea 185: los pases entre cuentas propias no son cobranzas ni pagos

Al pasar plata entre dos cuentas de la empresa, un banco escribe solo «TRANSFERENCIA» y el número de la otra cuenta. Se contaba como una cobranza de un lado y un pago del otro.

## Qué hace (`plataforma/datos/pases.py`)
Al leer los movimientos de bancos, pasa a «Transferencia Interna»:
1. el que nombra el número entero de otra cuenta propia **y** tiene allá el importe contrario, a no más de 3 días;
2. la otra punta de uno que el banco ya llama pase, si ese día hay una sola posible.

Solo corrige cobranzas, proveedores, «Otros» y sin categoría. Con dudas, no toca nada.

## Reglas
- No cambia la base ni las tablas: ahí sigue la categoría que vino. Por eso la tabla de bancos puede mostrar como «Cobranza» uno que «El mes» ya sacó.
- «Ingresos menos egresos» y los saldos no cambian: baja lo mismo de los dos lados.

## Qué hice (28/12/2026)
- `pases.py`, aplicado al leer los movimientos. La base conserva la categoría original.

## Revisión de Astra (28/12/2026)
- Cada movimiento es la punta de un solo pase, y si hay dos candidatos en esos días no se adivina. Con los datos reales da lo mismo que antes.
- Con dos importes iguales del otro lado, se elige el que nombra la cuenta.

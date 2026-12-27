# 163 — Plataforma: cruce entre el banco y Tango
Estado: hecha, falta la revisión de Astra

## Contexto
El cruce ya corre todos los miércoles (`lector/cruce.py`, tareas 40, 45-47 y 49) y sale por mail. La plataforma tiene los bancos, pero no lo que Tango
registró en ellos. Va encima de la 162. **Repo público: pruebas con datos inventados.**

## Qué se quiere
- `importar_tango` trae también el detalle de comprobantes de Tesorería («A tesoreria detalle 2026-01-31.xlsx»). Trae un tramo de fechas, no todo:
  lo anterior al tramo se conserva. Un renglón repetido frena la carga entera, como hoy.
- Pantalla «Cruce», en el menú solo del cliente que tiene bancos, tesorería de Tango y su bloque `cruce` en el perfil. Un mes por vez, con:
  - cuánto de lo que pasó por los bancos está igual en Tango;
  - lo que está en el banco y falta en Tango, de mayor a menor, con la pista si la hay;
  - lo que está en Tango y no aparece en el banco;
  - gastos e impuestos del banco sin cargar, como un total por cuenta;
  - posibles errores de carga: fecha imposible, dígitos cambiados, más de una combinación posible.
- Lo de los últimos 7 días se muestra aparte: la administración carga con atraso.
- Por cada cuenta, hasta qué día llega su extracto. Un banco sin extracto no es una diferencia.
- Si la cuenta de control no da, no se muestra ningún número.
- Inicio avisa cuando hay movimientos del banco sin cargar en Tango.

## Cómo
Las reglas de emparejar NO se copian: se usa `armar_informe` de `lector/cruce.py`, el mismo archivo, sin cambiarle nada. La plataforma solo le pasa los datos
de la base en lugar de los Excel.

## Archivos permitidos
`plataforma/` y esta consigna. Sin migraciones ni dependencias. `lector/` y `clientes/` no se tocan.

## Pruebas
Tramo que avanza, renglón repetido, cliente sin perfil o sin tesorería, permisos, atraso de 7 días, control que no da, cuentas que comparten código.
Con datos reales, en una copia: el mismo resultado que `lector/cruce_semanal.py`, renglón por renglón, en varias fechas.

## Qué hice
La programó Claude, porque Codex no tenía cupo.
- `Tango_tesoreria` (`cargas.py`, `tango_excel.py`): identificada por empresa, número interno, renglón y cuenta. Da de baja solo dentro del tramo que trae el archivo. Se frena si desaparecen más de 15 renglones y 2%.
- `cruce.py` (nuevo) pasa los datos de la base a `armar_informe` de `lector/cruce.py`, que se abre por su ruta y no se cambió. `cruce.html`, la dirección `/c/<cliente>/cruce/`, el menú y el aviso en Inicio.
- El importe «Falta en Tango» suma entradas y salidas sin signo: dos olvidos no se compensan. Es lo mismo que hace el mail semanal.
- Hasta qué día se conoce cada cuenta sale del último movimiento o del último saldo leído: una cuenta quieta no está atrasada.
- Con datos reales, en una copia: seis meses iguales al cruce actual renglón por renglón (pares, criterios, pistas, lo que falta y los totales por cuenta), y cinco fechas iguales a `cruce_semanal.py`. Seis archivos seguidos del
  detalle de Tesorería: el que traía renglones repetidos se frenó solo y en los demás «Todo coincide». Las otras pantallas dan igual que en la 162, salvo el renglón nuevo del menú y el aviso.
- Batería completa, con 16 pruebas propias.

### Límites
- Los días atrasados y los meses se miran con lo que hay hoy en la base: no reconstruye qué se sabía en una fecha pasada.
- Solo ofrece meses que la tesorería trae enteros desde el día 1.
- Los originales de Tesorería suman unos 190 MB por año por cliente en el respaldo.

## Revisión

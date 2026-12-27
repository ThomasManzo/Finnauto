# 162 — Plataforma: buscador
Estado: en revisión (falta Astra)

## Contexto
Para encontrar un pago hay que adivinar en cuál de las 33 tablas está. Va encima de la 159. **Repo público: pruebas con datos inventados.**

## Qué se quiere
- Un solo cuadro, arriba en todas las pantallas: un nombre, un concepto, un número de comprobante o un importe.
- Busca en todas las tablas que ese cliente tiene, sin importar mayúsculas ni acentos. Con varias palabras, tienen que estar todas, en cualquier orden.
- Un importe se puede escribir «1.234,56», «1234,56» o «$ 1.234», y aparece aunque esté guardado como salida (en negativo). Sin centavos, encuentra también los que tienen centavos.
- Los resultados van agrupados por tabla: cuántos hay, los cinco más nuevos y un enlace a la tabla con el mismo filtro. El filtro de las tablas pasa a buscar igual.
- Mismo permiso y mismo registro de accesos que las tablas. En el registro no queda lo que se buscó.

## Archivos permitidos
`plataforma/datos/`, `plataforma/finauto/urls.py`, `plataforma/LEEME.md` y esta consigna. Sin migraciones ni dependencias.

## Pruebas
Acentos, orden, importes escritos de cada forma, negativos, texto con símbolos raros, demasiado corto, otro cliente, permisos, y que el enlace muestre la misma cantidad.

## Qué hice
La programó Claude, porque Codex no tenía cupo.
- `buscador.py` (nuevo) con el criterio, que también usa `tablas.filtrar`; `buscar.html` (nuevo), la dirección `/c/<cliente>/buscar/` y el cuadro en `base.html`. En el celular se entra desde el menú de la cuenta.
- El texto se compara con una expresión que se arma escapando cada letra, así que un símbolo raro se busca como símbolo.
- Batería completa bien, con 6 pruebas propias. Con datos reales tarda alrededor de una décima de segundo y cada grupo da la misma cantidad que su tabla.

### Límites
- Una cuota guardada como capital e interés se encuentra por cualquiera de los dos, no por la suma.
- No perdona errores de tipeo.

## Revisión

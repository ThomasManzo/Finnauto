# 162 — Plataforma: buscador
Estado: en curso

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

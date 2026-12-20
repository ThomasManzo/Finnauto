# 119 — Tablero HG: arreglos de pantalla de la revisión de punta a punta
Estado: lista para revisión (17/12/2026)
Rama: tarea/tablero-hg-arreglos-revision

## Contexto
Tablero web de Horizon (Apps Script). Claude revisó todo el tablero el 16/12 (informe:
`revision_124/revision_124_informe.md` en Drive, `Clientes/Horizon Global/04 Sistema/Scripts/`).
Trabajar sobre **`correcciones_124/`** (ya es copia de la 123 + el arreglo de `hg_datos.instalado.gs`,
que YA está instalado: no tocarlo). Leer `correcciones_124/INSTALAR.md` y el informe.
No tocar ningún proyecto de Apps Script ni planillas (lo instala Claude). Nada de datos reales en
este archivo ni en commits. Ningún permiso nuevo de Google (nada de DocumentApp, UrlFetchApp, etc.).

## Qué hacer (cada punto con su prueba o captura)
1. **Simulador → Imprimir**: hoy siempre falla con "el bloque Dólar no entra en A4". Que imprima
   (achicar o partir el bloque en hoja nueva).
2. **Simulador con 0 %**: "Saldo al final del plan" muestra un negativo igual al aporte. Con 0 % de
   cambio la diferencia tiene que ser 0; revisar qué se resta.
3. **Mermas → "Motivo más común"**: muestra un texto de fecha vieja fijo ("acumulada hasta …") y se sale
   de la tarjeta. Texto con el período real y que no desborde.
4. **Rentabilidad**: la tabla se sale del ancho y la última columna queda cortada; la insignia
   "Provisorio · falta DDJJ IVA" agranda las filas (que vaya una sola vez arriba o como ícono).
   Revisar que el PDF de Rentabilidad no salga vacío.
5. **Teléfono (390 px)**: en Ventas los botones de período se salen (≈615 px); en Gastos el botón
   "Borrar" se sale. Que entren (envolver o desplazar).
6. **Proforma (formulario web)**: validar en pantalla antes de mandar: unidades enteras > 0, FOB > 0,
   fechas en orden, totales que cierren. Mensaje claro en castellano.
7. **Stock → plazo de reposición**: si el valor no es válido, avisar en vez de ignorarlo callado.
8. **Cierre → Mercadería en camino**: la fila Total muestra "Estado:" vacío; sacarlo en esa fila.
9. **Textos viejos**: sacar los que dicen que Horizon no vende por mostrador (ya vende y entra por la
   lista `Ventas_mostrador`): `hg_tablero.gs` ~186/538/937/1268, `hg_tablero_datos.gs` ~842,
   `pagina2.html` ~1664 (panel Ventas mostrador: decir que se cargan desde los comprobantes subidos)
   y ~2789 (nota de Cierre). Revisar también textos de la sección Empresa que hayan quedado viejos.
10. **Inicio vs Cashflow**: Inicio dice "Caja sobre el mínimo" mientras Cashflow pide aportes. Que la
    etiqueta de Inicio use el mismo criterio que Cashflow (o diga a qué fecha se refiere).
11. Decimales parejos en Importaciones; el dólar del precosteo no puede arrancar en 0 (tomar el del día
    como en el resto del tablero).

Fuera de esta consigna (lo ve Claude con datos): alias de productos duplicados, nombre de un producto
sin nombre, stock de un producto, diferencia de resultado de noviembre entre Rentabilidad y Cierre.

## Cómo
- Pasar `prueba_backend.cjs`, `prueba_pantalla.py`, `prueba_dispositivos_116.py`, `prueba_menu_123.py`
  y `prueba_rentabilidad_pantalla.py`; agregar `prueba_revision_124.py` con capturas de cada punto
  (escritorio y teléfono) en `correcciones_124/capturas`.
- `correcciones_124/INSTALAR.md`: tabla de archivos cambiados con huellas SHA-256 (16 primeros),
  base 123 → entrega 124. Sección "Qué hice" en esta consigna, punto por punto.

## Qué hice

Trabajo terminado en la carpeta `correcciones_124/` indicada por Thomas. Consigna completada en
el worktree `/Users/thomasmanzo/Documents/finauto-tarea-119`, rama `tarea/tablero-hg-arreglos-revision`.
Sin commits ni push; no se modificó `main`. No se abrió ni modificó Apps Script ni ninguna planilla.

1. **Simulador → Imprimir:** el paginador entra al bloque de resultados y reparte tarjetas completas
   entre hojas. Prueba A4 desde Inicio, sin abrir Simulador, en escritorio y teléfono, sin desbordes.
2. **Simulador 0 %:** calcula la diferencia acumulada sobre el cierre base; conserva aportes,
   gastos futuros y demás movimientos ya incluidos. Cada semana coincide exactamente a 0 %;
   también se probaron variaciones positivas/negativas y un caso pequeño con aportes.
3. **Mermas:** motivo del período seleccionado; las notas de acumulación no se toman como causas.
   Si no hay causas informadas, dice “sin dato” y explica por qué. Texto largo sin desborde.
4. **Rentabilidad:** tabla dentro de un área desplazable, leyenda fiscal arriba y marcas breves por
   mes. A4 conserva los datos sin haber visitado la solapa, pagina 24 meses sin resumirlos y muestra
   el aviso cuando faltan datos fiscales. Verificado también dentro de Imprimir todo.
5. **Teléfono:** períodos de Ventas envuelven; Borrar de gastos futuros queda dentro de la pantalla.
   Capturas y comprobaciones geométricas a 390 px, además del barrido de dispositivos existente.
6. **Proforma:** valida antes del envío los campos obligatorios, unidades enteras positivas, FOB
   positivo, orden de fechas, importes no negativos y cierre de anticipo + saldo con ítems,
   con el mismo redondeo y tolerancia que el servidor. Nueve casos inválidos no llaman al envío;
   el caso válido confirma en la muestra local.
7. **Stock:** aviso visible para plazo vacío, cero, negativo, fraccionario o fuera de rango;
   conserva el plazo anterior. Acepta enteros de 1 a 999 y borra el aviso al corregir.
8. **Cierre:** Total no lleva etiqueta Estado vacía; los contenedores conservan su Estado.
9. **Textos:** actualizados mostrador y Empresa en `pagina2.html`, `hg_tablero.gs` y
   `hg_tablero_datos.gs`. Se retiraron afirmaciones vencidas sobre meses/productos específicos.
10. **Inicio:** la señal de caja usa los aportes del escenario base de Cashflow, con la primera
    semana de necesidad. Probadas las variantes con aportes y sin aportes.
11. **Importaciones:** importes detallados con dos decimales; precosteo nuevo con el último dólar
    disponible de la serie elegida. Abrir un precosteo guardado conserva su cotización.

**Archivos cambiados en Drive:** `pagina2.html`, `hg_tablero.gs`, `hg_tablero_datos.gs`,
`INSTALAR.md`, `prueba_dispositivos_116.py` (sólo destino de capturas); nuevo
`prueba_revision_124.py`. Las pruebas regeneran sus resultados y capturas.
`hg_datos.instalado.gs` quedó idéntico a la copia recibida (huella `b11a1adc9cd76086`);
`hg_datos.gs` y `proformas_web.gs` también quedaron intactos. Sin permisos nuevos de Google.
Tabla de huellas de los archivos instalables y pruebas, base 123 → 124, completa en `INSTALAR.md`.

**Comprobaciones ejecutadas:**

- `node prueba_backend.cjs`: 383 comprobaciones de backend + 58 de impuestos, OK.
- `prueba_pantalla.py`: 70 combinaciones, OK; también ejecuta la prueba fiscal/A4.
- `prueba_dispositivos_116.py`: cinco dispositivos y todas las secciones; cero desbordes, OK.
- `prueba_menu_123.py`: menú, persistencia, táctil/mouse, A4 y nativa comparadas con 122, OK.
- `prueba_rentabilidad_pantalla.py`: cinco anchos, impuestos, Cashflow/Caja/Importaciones A4, OK.
- `prueba_revision_124.py`: once puntos a 1456/390 px, impresión completa, historia larga y
  aviso sin datos, OK. Capturas y PDFs locales con datos inventados; revisión visual de las salidas.

Node se usó desde el PATH. Python: `.venv/bin/python` del repo. Sin dependencias nuevas.
Evidencia: `correcciones_124/capturas/`, con `prueba_*.log`, `resultado_revision_124.json`,
`124_*.png`, los dos PDF de prueba y la subcarpeta `dispositivos_116/`.

**Límites y pendientes:** no se instaló ni probó en producción. Los cuatro asuntos de datos
excluidos de la consigna siguen pendientes de Claude. No se tocaron fuentes reales para corregirlos.

## Revisión
17/12/2026 (Claude): revisado el diff de `pagina2.html`, `hg_tablero.gs` y `hg_tablero_datos.gs` contra la base y
las capturas de escritorio y teléfono. Sin permisos nuevos y `@OnlyCurrentDoc` intacto. Instalado por reemplazos
exactos, con las huellas verificadas después de recargar el editor. Probado en /dev con datos reales: Simulador al 0 %
da diferencia 0, Inicio usa el criterio de Cashflow, Rentabilidad muestra la leyenda arriba y Mermas no desborda.
Publicado como versión 57 y /exec verificado. Los cuatro puntos de datos quedan anotados en el LEEME de Drive.

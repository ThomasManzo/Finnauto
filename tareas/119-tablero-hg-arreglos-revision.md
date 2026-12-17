# 119 — Tablero HG: arreglos de pantalla de la revisión de punta a punta
Estado: consigna (16/12/2026)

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

## Revisión

# Tarea 110 — Ventas: margen de lo vendido, día por día

Estado: lista para revisión
Rama: tarea/margen-por-dia

## Objetivo
En la solapa **Ventas** del tablero web del cliente, un bloque nuevo **"Margen de cada día"**: para cada día del período
elegido, cuánto se vendió, cuánto margen dejó (en $ o USD según la moneda elegida) y el margen %. Arriba, el total del
período. Lo lee un socio de casi 80 años: números grandes, poca letra, color solo en lo importante (margen negativo en rojo).

## Contexto
- Publicado: Tablero Final v49. Base en Drive `04 Sistema/Scripts/correcciones_113/pagina2.html` (huella
  `b84ef5ee21bf962a`). Leer su `INSTALAR.md` y el de `correcciones_110` (cómo se arma con un `aplicar_*.py`).
- Cada fila de `tablas.ventas` ya trae su margen (lo calcula `hg_tablero.gs`, "MARGEN REAL POR VENTA": neto − mercadería
  − parte de Flex). La función `medir(p,...)` ya lo suma para cualquier período y lo usa Inicio. Usar lo mismo; **no
  recalcular el margen de otra forma** ni tocar el servidor.
- La factura de Flex llega a fin de mes. Los días de un mes cuya factura Flex no está cargada o está estimada (ver
  cómo Inicio/Cierre arman el aviso "la factura de Flex de este mes todavía no está cargada") se marcan **"provisorio"**
  con una nota corta: "Sin la factura de Flex: el margen todavía no descuenta los envíos." La publicidad no se descuenta
  por día (se resta del mes entero); decirlo en una línea al pie.

## Resultado esperado
1. Bloque en Ventas, después del gráfico principal: tres cuadros arriba (Venta del período, Margen del período, Margen %)
   con el formato de tarjetas existente (`tarjeta(...)`), y debajo una tabla día por día: Día · Venta · Margen · Margen %.
   Días más nuevos arriba. Días sin ventas no se muestran. Si el período es largo (más de 31 días), agrupar por semana o
   mes según `estado.grupo` (como el gráfico de ventas) en vez de por día.
2. Respeta período, comparación, moneda (pesos/USD con la conversión existente) y canal si la solapa tiene filtro de canal.
3. Montos sin centavos (formato existente del tablero). Margen negativo en rojo. Marca "provisorio" visible pero discreta.
4. Impresión / "Imprimir todo" / "Descargar PDF": el bloque se imprime sin desbordes y, si la tabla es larga, continúa en
   la hoja siguiente con los renglones enteros (el armado de impresión ya tiene esa lógica; verificar que aplica).

## Archivos permitidos
- Drive: carpeta nueva `04 Sistema/Scripts/correcciones_114/`: `aplicar_114.py` (parte de `correcciones_113/pagina2.html`
  y genera `pagina2.html` completa), pruebas, capturas e `INSTALAR.md` con huellas SHA-256 (16). No pisar 113.
- Repo: solo esta consigna ("Qué hice").

## Comprobaciones
- Prueba con datos inventados (Playwright, datos de muestra de 113): las sumas de la tabla coinciden con `medir()` del
  período al peso; mes con Flex sin cargar → "provisorio"; margen negativo en rojo; USD y pesos; período de 7, 30 y 90 días.
- Sin desbordes ni superposiciones a 1920/1440/1280/1100/768/390 px, letra normal y grande; A4 apaisado y PDF.
- Las pruebas de `verificar_113.py` siguen pasando (correrlas contra la página nueva).
- Capturas del bloque a 1280 y A4. Nada de datos reales en el repo. No instalar ni publicar. Comentarios en criollo.
  Al terminar, "Qué hice" al final de esta consigna, commiteado en tu rama (sin merge ni push).

## Qué hice

- Creé `correcciones_114/` en la carpeta de Scripts indicada, con `aplicar_114.py`, la página completa,
  pruebas, capturas, PDF de muestra e `INSTALAR.md` con huellas SHA-256 (16). La base 113 quedó intacta.
  Huella de la página entregada: `1139c7847fc35e4f`. Resultado final: **23/23 pruebas OK** (10/12/2026).
- Agregué **Margen de cada día** después del gráfico de Ventas: tres tarjetas, detalle descendente,
  importes enteros, margen negativo en rojo, aviso provisorio de Flex y aclaración de publicidad mensual.
  Tanto los totales como cada intervalo usan `medir()` y la conversión existente. La comparación está
  en las tarjetas; el margen % compara puntos porcentuales. Esta solapa no tiene filtro de canal.
- Hasta 31 días muestra días con movimientos. En períodos más largos usa meses si está elegido Mes;
  para Semana o Día usa semanas, recortadas al período. Conserva cargos/devoluciones con venta cero,
  porque omitirlos haría perder margen; omite los días sin movimientos. Mantiene los datos faltantes.
- Exceptué esta tabla del resumen de diez filas y habilité su continuación con el paginador existente:
  conserva todos los renglones, repite título/columnas y usa letra de 12 pt en la tabla de A4. Corregí
  el ancho mínimo heredado solo para la tabla nueva apilada en celular.
- Pruebas: las 22 de `verificar_113.py` contra la página nueva, más `prueba_margen_114.py`: 180 casos
  de cuentas y filtros, 96 combinaciones de pantalla y 32 de impresión. Incluyen pesos/USD, conversión
  por fecha/fija, comparación anterior/anual, 7/30/90 días y límites 31/32, Flex faltante/estimado,
  negativos y datos faltantes. Las sumas coinciden con `medir()` y las filas de origen con diferencia
  menor a una millonésima de unidad monetaria; se conserva el redondeo visual existente.
- Verifiqué A4, Imprimir todo, Ctrl+P y descarga real de PDF; dejé captura a 1280 px y páginas A4
  renderizadas para revisión. Los resultados completos están en los JSON y logs de la carpeta nueva.
  La única adaptación de la suite heredada es el generador usado por la prueba de integridad.
- En el repo modifiqué únicamente esta consigna. Usé datos inventados; no agregué datos reales ni
  dependencias. No modifiqué servidores, no instalé ni publiqué. Sin merge ni push.
- Límite: las pruebas son locales; no se usó una implementación real de Google ni impresora física.
  No quedaron dudas que bloqueen la revisión.

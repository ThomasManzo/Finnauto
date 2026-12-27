# 161 — Tablero: arreglos, vendedor en A cobrar, caja, cuotas y gastos, cierre del mes

**OK de Thomas (24/12/2026):** después de la revisión de Astra, subir e instalar la primera sección. La segunda espera a que la vea.

**Pedido de Thomas (24/12/2026).** Antes de construir, mirar si ya está en el tablero y mejorar eso. Todo se prueba solo
con Thomas. La hizo Claude (Codex sin cupo hasta el 26/12), arriba de la rama de la 160; la revisa Astra antes del merge.

## Va al tablero de todos los días apenas se mergea e instala
- **Endoso en A cobrar**: el selector ofrece los proveedores reales de la vista elegida, primero los de más vencido.
- **HTML limpio** (`dashboard/limpieza.py`): al generar se sacan los comentarios de CSS y JavaScript y se cambian las
  claves internas que venían de otro cliente. El código del repo queda como está.
- **Una proyección por día** (`memoria/tablero.py`, `finauto.py`, `armar_tablero.py`): se guarda en Drive,
  `Tablero/fuente/proyecciones`. La comparación en Hallazgos se ve solo en la versión de prueba hasta el sí de Thomas: compara lo que decía para el cierre de ayer (1, 7, 14 y 30 días antes) con la
  caja con la que arranca hoy. Si no hay foto para un plazo, no se muestra.

## Módulos (cobranza y cierre del mes, prendidos el 27/12; el resto, en prueba)
- **A cobrar**: columna y filtro por vendedor, y "En cuántos días se cobra" (`lector/plazos_cobranza.py`): pactado, hasta
  el recibo y hasta que entra la plata, por quincena. El mail de cada 15 días sale de lo mismo.
- **Cierre de caja** (`lector/cierre_caja.py`): lo único con solapa propia. Lo informado contra Tango, sobrante y semáforo.
- **Cierre del mes en Hallazgos** (`lector/cierre_mes.py`): los números del cierre ya controlado, cómo viene hoy y hasta
  tres decisiones por regla fija.
- **Excel de cuotas y gastos** (`lector/cuotas_y_gastos.py`): cuota partida, control por mes, suma por concepto y las
  preguntas de a qué cuenta va cada uno. No carga nada en Tango.
- `clientes/navar/herramientas/modulos_tablero.py` los junta; `tablero_prueba.py` arma todo en `privado/salidas/`.

## Decisiones
- El calendario de pagos no se hizo: la solapa Calendario ya existe.
- Los plazos salen de comparar las fotos diarias de Tango; no hace falta una consulta nueva. Contra el informe de octubre,
  sobre las mismas facturas, dan unos 5 días de diferencia. Lo cobrado sin recibo se informa aparte y no se promedia.
- El vendedor sale de dos exports hechos a mano: los clientes nuevos quedan "Sin vendedor asignado".
- El saldo de caja se encadena foto a foto, porque la bajada trae 180 días y la gente carga con fecha vieja.
- `armar_tablero.py` arma solo los módulos que figuran en `perfil.json`, en `tablero.modulos` (27/12): `comparacion`, `cobranza`, `cierre`,
  `caja`. Prendidos con el sí de Thomas del 27/12: `cobranza` y `cierre`. `cierre` y `caja` leen además
  `Tablero/fuente/cierres/<mes>/numeros.json` y `Tablero/fuente/cierre_caja/`, que hay que copiar a Drive antes de prenderlos.
- En el celular el tablero se corría de ancho (también el de siempre): corregido en el CSS.

## Pruebas
`lector/pruebas/test_modulos_tablero.py` (datos inventados) y todas las de siempre.

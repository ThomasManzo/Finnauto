# 160 — Los tres mails automáticos, versión nueva

**Pedido de Thomas (24/12/2026).** Los mails de siempre eran largos, repetían lo mismo y mezclaban problemas
técnicos con lo que tiene que hacer el cliente. Lo nuevo queda detrás de un interruptor y **no se activa para
el cliente hasta que Thomas diga que sí**. Lo viejo no se borra. La hizo Claude (Codex sin cupo hasta el 26/12);
la revisa Astra antes del merge.

## Qué cambia
- **Los tres**: arriba una línea con qué hacer; asunto con el resultado; HTML simple para Gmail en el celular.
- **Diario**: lunes a viernes y solo si falta algo que el cliente puede resolver. Fila de fuentes con punto verde o
  rojo y, por faltante, qué hacer, desde cuándo y el responsable. Si falta lo mismo 3 días hábiles se avisa una
  vez y después solo los lunes. Sin seguimiento de la tarde. Lo técnico va solo a `DESTINATARIOS_FALLA`.
- **Lunes**: cuadro de cuatro filas (total, vencido, cambio) con barras y hasta tres nombres. Altas y bajas, en PDF.
- **Miércoles**: sin anulaciones que se cancelan ni errores ya contestados; semáforo por banco (verde hasta 3 días
  sin extracto, amarillo hasta 14, rojo más); semana contra semana y barras. Los movimientos van en el Excel.

## Archivos
- `clientes/navar/herramientas/avisos_nuevos.gs` (nuevo): el interruptor, los tres mails y las piezas del HTML.
- `aviso_diario.gs`, `resumen_semanal.gs`, `cruce_semanal.gs`, `importar_cashflow.gs`: solo la conexión.
- `lector/cruce_mail.py` (nuevo) y `lector/cruce_semanal.py`: bloque `nuevo` del .json y Excel "- detalle".
- `lector/gastos_banco.py` (nuevo): gastos de cada banco por mes contra la carga única de Tango.
- Pruebas: `lector/pruebas/probar_avisos_nuevos.cjs`, `test_cruce_mail.py` y `test_gastos_banco.py`.

## Decisiones
- El nombre del responsable va en la propiedad `AVISO_RESPONSABLE`: el repo es público. Sin ella no se nombra a nadie (27/12).
- "Extracto hasta" no es el último movimiento: vale también el saldo leído en pantalla y la fecha del nombre
  del archivo. Una cuenta quieta no está atrasada.
- Las semanas anteriores se recalculan desde los Excel guardados con la misma regla de anulaciones.
- El cambio del lunes compara los 20 de hoy con los 20 de la semana anterior: pueden no ser los mismos.
- Si la notebook todavía no arma el bloque `nuevo`, el miércoles sale el mail de siempre.
- Los feriados no son hábiles (pedido de Thomas del 24/12): ese día no sale el diario, no suman días de atraso y, si
  el lunes es feriado, el recordatorio pasa al primer día hábil. Los nacionales los calcula el script por la ley 27.399;
  los puentes turísticos y asuetos van en la propiedad `FERIADOS`. El aviso viejo no cambia.
- Los gastos de los bancos no se cuentan por renglón (corrección del 24/12): la administración los carga juntos a
  principio del mes siguiente, una línea de intereses y comisiones y otra de ingresos brutos. El mail compara el total de
  cada mes contra esa carga (`lector/gastos_banco.py`). El mail viejo sigue diciendo "sin cargar" hasta que se active el nuevo.
- La prueba manda el mail del lunes con sus dos PDF, como el real: los 20 principales y los cambios.

## Para activar (con el sí de Thomas)
1. Revisión de Astra, merge y subida a GitHub; `actualizar.ps1` en la notebook.
2. Pegar en Apps Script `avisos_nuevos.gs` y los cuatro archivos tocados.
3. Propiedades: `DESTINATARIOS_FALLA`, `AVISO_RESPONSABLE` y, si hay puentes, `FERIADOS`.
4. Menú finauto → "Probar los mails nuevos": llegan solo a `DESTINATARIOS_FALLA`.
5. Recién cuando Thomas diga que vio esa prueba: `AVISOS_NUEVOS` = `diario,lunes,miercoles`. Para volver atrás, vaciarla.

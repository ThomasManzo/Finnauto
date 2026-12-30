# 203 · Leer un Excel nuevo guardado con nombre de Excel viejo

**Qué pasaba:** un banco entregó movimientos en un archivo ".xls" que por dentro era un Excel nuevo (".xlsx").
El lector elegía cómo abrirlo por el nombre, fallaba y el archivo quedaba sin leer.

**Qué cambia:** `lector/extractos.py` → `_filas_planilla` mira cómo empieza el archivo, no cómo se llama.
Vale para todos los bancos que se leen de una planilla.

**Prueba:** `lector/pruebas/test_bbva_saldo_parcial.py`, con datos inventados.

**Instalar:** `actualizar.ps1` en la computadora del cliente. El vigilante relee los bancos cuando cambia un archivo.

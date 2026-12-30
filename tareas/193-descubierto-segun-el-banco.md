# 193 · Enterarse solo si un banco saca el descubierto

**Qué falta.** Lo acordado con cada banco se anota a mano. Si el banco lo baja o lo saca, nadie se entera y se cuenta con plata que no está.

**Qué se hace.**

- Al importar los bancos se leen también los `_SALDOS_<Banco>_<día>.json` que ya deja el bot. Disponible menos saldo es el descubierto que da el banco ese día.
- Si no coincide con lo anotado, «Descubiertos» lo muestra al lado. Si da menos o ya no lo da, Inicio avisa, con el día desde que cambió.
- Para no avisar de más, el importe tiene que repetirse al menos cinco días (un cheque retenido también achica lo disponible, pero por menos) y la última lectura no puede tener más de diez. Un banco que nunca sumó el descubierto a lo disponible no se compara.
- Los números de la caja no cambian: el aviso se va cuando se corrige la lista.
- El resumen de Galicia trae el acuerdo y su vencimiento: al subirlo se muestra y, si es el mismo que figura y no venció, la fecha se anota sola.

**Qué queda.** En el servidor no hay carpeta para mirar: `herramientas/enviar.py` tiene que mandar también esos archivos.

**Pruebas.** `datos/pruebas/test_descubiertos.py` y `test_extractos.py`.

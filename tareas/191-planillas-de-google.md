# 191 · Renovar sola una planilla de Google

**Qué falta.** Hay cargas a mano que viven en una planilla de Google y hoy se baja la copia a mano.

**Qué se hace.** `manage.py traer` baja la copia de nuevo cuando la planilla cambió y después importa como siempre, con los mismos frenos.

- Solo lee: el permiso de Google es de lectura y no se toca la planilla ni su Apps Script.
- El permiso es un usuario de servicio. Se guarda cifrado con `manage.py planilla_google`, que primero prueba que Google lo acepte.
- Sin permiso cargado no hace nada: se sigue usando la copia que haya.
- Una bajada que falla o viene rota no reemplaza a la copia buena, y se ve en Conexiones.
- A lo sumo una vez cada 3 horas, o en el momento con «Actualizar».

**Pruebas.** `datos/pruebas/test_planillas_google.py`, con un Google de mentira.

**Necesita a Thomas.** Crear el usuario de servicio y compartirle la planilla como lector.

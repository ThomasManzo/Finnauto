"""Lo que el servidor corre cada pocos minutos: bajadas, respaldo del día, avisos y señal de vida."""
import logging

from django.core.management import call_command
from django.db import close_old_connections
from django.utils import timezone

from . import afuera, correo, models as m, noticias, resumen_mail
from .avisos import avisar, avisar_equipos_nuevos, dar_senal, problemas_de_bajadas, problemas_de_envios
from .bajadas import candado_de, correr
from .conectores import ARCHIVOS
from .cruce import preparar
from .seguimiento import fotografiar

registro = logging.getLogger(__name__)
# El orden de ARCHIVOS importa: una fuente puede necesitar lo que recién bajó otra.
ORDEN = list(ARCHIVOS)


def correr_bajadas(escribir):
    bien = True
    pendientes = m.Bajada.objects.filter(activa=True, cliente__activo=True).select_related('cliente')
    for bajada in sorted(pendientes, key=lambda b: (b.cliente.codigo, ORDEN.index(b.fuente))):
        try:
            ok, mensaje = correr(bajada)
        except Exception as error:
            # Por ejemplo, se cortó la base al anotar el resultado. Las demás fuentes tienen que seguir.
            registro.error('La tanda no pudo completar una fuente (%s).', type(error).__name__)
            close_old_connections()
            ok, mensaje, bien = False, 'No se pudo completar ni anotar.', False
        if ok is not None:
            escribir(f'{bajada.cliente.codigo} · {bajada.fuente}: {mensaje}')
    return bien


def correr_tanda(escribir):
    """Devuelve si la tanda pudo hacer su trabajo. Una fuente que falla no la frena: eso va en los avisos."""
    with candado_de('finauto:tanda') as tomado:
        if not tomado:
            escribir('Ya hay otra tanda trabajando.')
            return True
        try:
            bien = correr_bajadas(escribir)
            for cliente in m.Cliente.objects.filter(activo=True):
                try:
                    preparar(cliente)  # Lo que falta cargar cambia con los días, aunque no entre nada nuevo.
                except Exception as error:  # Es un aviso de Inicio: no puede frenar el respaldo ni los mails.
                    registro.error('La tanda no pudo preparar el cruce (%s).', type(error).__name__)
                    close_old_connections()
            for cliente in m.Cliente.objects.filter(activo=True):
                try:
                    fotografiar(cliente, timezone.localdate())
                except Exception as error:  # Sin la foto de un día solo falta una comparación.
                    registro.error('La tanda no pudo guardar la foto de la caja (%s).', type(error).__name__)
                    close_old_connections()
            try:
                if n := correo.leer_pendientes():
                    escribir(f'Facturas por mail leídas: {n}.')
            except Exception as error:  # Si no se adelanta, se leen cuando alguien las abre.
                registro.error('La tanda no pudo leer las facturas por mail (%s).', type(error).__name__)
                close_old_connections()
            try:
                noticias.actualizar(timezone.now())
            except Exception as error:  # Un título de diario no puede frenar el respaldo ni los mails.
                registro.error('La tanda no pudo guardar las noticias (%s).', type(error).__name__)
                close_old_connections()
            try:
                call_command('clearsessions')  # Las sesiones vencidas no se borran solas.
            except Exception as error:
                registro.error('La tanda no pudo borrar las sesiones vencidas (%s).', type(error).__name__)
                close_old_connections()
            if mensaje := afuera.diario(timezone.now()):
                escribir(mensaje)
            problemas = problemas_de_bajadas(timezone.now()) | problemas_de_envios(timezone.now())
            if problema := afuera.problema(timezone.now()):
                problemas[None, 'respaldo'] = problema
            mensaje, avisado = avisar(problemas, timezone.now())
            escribir(mensaje)
            bien = bien and avisado
            mensaje, avisado = avisar_equipos_nuevos(timezone.now())
            if mensaje:
                escribir(mensaje)
            bien = bien and avisado
            try:
                mensaje, salio = resumen_mail.mandar(timezone.now())
                if mensaje:
                    escribir(mensaje)
                bien = bien and salio
            except Exception as error:  # Es una comodidad: no puede tirar abajo la tanda.
                registro.error('La tanda no pudo armar el resumen del día (%s).', type(error).__name__)
                close_old_connections()
        except Exception as error:
            registro.error('La tanda se cortó (%s).', type(error).__name__)
            escribir('La tanda se cortó antes de terminar.')
            bien = False
        # Una fuente en falla ya se avisó por mail. Si además marcara falla acá, el servicio de afuera quedaría
        # en rojo y no se enteraría si después se cae el servidor.
        mensaje, senal = dar_senal(bien)
        escribir(mensaje)
        return bien and senal

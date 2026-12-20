import os
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from django.db.models import Count, Func, Sum, BigIntegerField
from datos.models import Cliente, Original
from datos.verificacion import bytes_original


class Command(BaseCommand):
    help = 'Lista los originales privados o extrae uno después de comprobarlo.'

    def add_arguments(self, parser):
        parser.add_argument('--cliente', required=True)
        parser.add_argument('--fuente')
        parser.add_argument('--limite', type=int, default=50)
        parser.add_argument('--extraer', type=int)
        parser.add_argument('--destino')

    def handle(self, cliente, fuente, limite, extraer, destino, **opciones):
        if limite < 1 or bool(extraer) != bool(destino):
            raise CommandError('Usá un límite positivo y --extraer junto con --destino.')
        if not Cliente.objects.filter(codigo=cliente).exists():
            raise CommandError('El cliente no existe.')
        # El contenido se trae solo al extraer: son muchos archivos y pesan.
        consulta = Original.objects.filter(cliente__codigo=cliente)
        if fuente:
            consulta = consulta.filter(fuente=fuente)
        if extraer:
            original = consulta.filter(pk=extraer).first()
            if original is None:
                raise CommandError('El original no existe para este cliente.')
            ruta = Path(destino).expanduser().absolute()
            # Revisamos también el camino resuelto: un enlace no debe llevar datos al repo.
            for camino in (ruta, ruta.resolve()):
                if any((padre / '.git').exists() for padre in camino.parents):
                    raise CommandError('No se extraen datos privados dentro de un repositorio git.')
            try:
                contenido = bytes_original(original)
                fd = os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                try:
                    with os.fdopen(fd, 'wb') as salida:
                        salida.write(contenido)
                except BaseException:
                    ruta.unlink()
                    raise
            except (OSError, ValueError):
                raise CommandError('No se pudo extraer: revisá el original y un destino nuevo fuera de git.') from None
            self.stdout.write('Original comprobado y extraído con permisos 600.')
            return
        for original in consulta.defer('contenido').order_by('-pk')[:limite]:
            ultima = original.corrida_set.order_by('-inicio', '-pk').first()
            uso = f'{ultima.pk} ({ultima.estado})' if ultima else 'sin corrida'
            self.stdout.write(f'{original.pk} | {original.fuente} | {timezone.localtime(original.primera_vez).isoformat()} | '
                              f'última corrida {uso} | {original.tamano} bytes | {original.sha256[:12]}')
        resumen = consulta.aggregate(cantidad=Count('pk'), comprimidos=Sum(Func('contenido', function='OCTET_LENGTH', output_field=BigIntegerField())))
        self.stdout.write(f"Total: {resumen['cantidad']} originales, {resumen['comprimidos'] or 0} bytes comprimidos.")
        if resumen['cantidad'] > limite:
            self.stdout.write('Hay más originales; aumentá --limite para verlos.')

import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Count, Max

from datos import memoria, permisos
from datos.bajadas import candado
from datos.models import Cliente, Guardado

# Dónde deja cada cosa el sistema de la Mac, y con qué nombre anota hasta dónde llegó.
ORIGENES = {
    'mercadolibre': ('mercadolibre/cache', 'mercadopago/liquidaciones/ultima-mercadolibre.json'),
    'mercadolibre_publicidad': ('mercadolibre/publicidad', None),
    'mercadopago': ('mercadopago/liquidaciones', None),
    'mercadopago_saldo': ('mercadopago_saldo/reportes', None),
    'tiendanube': ('tiendanube/cache', 'tiendanube/cache/ultima.json'),
}


class Command(BaseCommand):
    help = 'Lo que las bajadas recuerdan entre una y otra. "traer" copia lo que ya bajó la Mac, sin tocarlo.'

    def add_arguments(self, parser):
        parser.add_argument('accion', choices=['ver', 'traer'])
        parser.add_argument('--cliente', required=True)
        parser.add_argument('--carpeta', help='La carpeta .run del cliente en la Mac.')

    def handle(self, accion, cliente, carpeta=None, **opciones):
        cliente = Cliente.objects.filter(codigo=cliente, activo=True).first()
        if not cliente:
            raise CommandError('El cliente no existe o está inactivo.')
        if accion == 'traer':
            origen = Path(carpeta or '').expanduser()
            if not carpeta or not origen.is_dir():
                raise CommandError('Indicá con --carpeta una carpeta que exista.')
            self.comprobar_cuentas(cliente, origen)
            for fuente, (lugar, marca) in ORIGENES.items():
                self.traer(cliente, fuente, origen / lugar, origen / marca if marca else None)
        for f in Guardado.objects.filter(cliente=cliente).values('fuente').annotate(n=Count('id'), ultimo=Max('actualizado')).order_by('fuente'):
            self.stdout.write(f"{f['fuente']}: {f['n']} archivos guardados.")

    def comprobar_cuentas(self, cliente, origen):
        """La carpeta tiene que ser de las mismas cuentas que autorizó este cliente."""
        vendedores = set()
        for ruta in (origen / 'mercadolibre/cache').glob('orden-*.json'):
            vendedores.add(str((json.loads(ruta.read_text()).get('seller') or {}).get('id') or ''))
        tienda = origen / 'tiendanube/cache/ultima.json'
        tiendas = {str(json.loads(tienda.read_text()).get('store_id') or '')} if tienda.exists() else set()
        atar = {}
        for fuente, cuentas in (('mercadolibre', vendedores - {''}), ('tiendanube', tiendas - {''})):
            permiso = permisos.leer(cliente, fuente)
            conocidas = {permisos.cuenta(permiso)} if permiso else set()
            if atada := memoria.leer_propio(cliente, fuente, memoria.CUENTA).get(fuente):
                conocidas.add(atada)
            if len(cuentas | conocidas) > 1:
                raise CommandError(f'{permisos.NOMBRES[fuente]}: esa carpeta es de otra cuenta. No se guardó nada.')
            if cuentas:
                atar[fuente] = cuentas.pop()
        # Recién cuando todas coinciden: si una fallara, no queda ninguna anotada.
        with transaction.atomic():
            for fuente, cuenta in atar.items():
                memoria.atar(cliente, fuente, {fuente: cuenta})
        if (origen / 'mercadopago').is_dir():
            self.stdout.write('Mercado Pago: sus archivos no dicen de qué cuenta son. Fijate que la carpeta sea de este cliente.')

    def traer(self, cliente, fuente, carpeta, marca):
        if not carpeta.is_dir():
            return
        with candado(cliente, fuente) as tomado:
            if not tomado:
                raise CommandError(f'{fuente}: hay una bajada trabajando; probá de nuevo cuando termine.')
            # Primero la marca: si justo entra una bajada en la Mac, a lo sumo se vuelve a mirar un tramo de más.
            avance = json.loads(marca.read_text()) if marca and marca.exists() else None
            archivos = [r for r in sorted(carpeta.iterdir()) if memoria.NOMBRE.fullmatch(r.name) and not r.name.startswith('ultima')]
            if fuente.startswith('mercadopago'):
                archivos = [r for r in archivos if r.name in memoria.vigentes({a.name for a in archivos})]
            try:
                memoria.guardar(cliente, fuente, ((r.name, r.read_bytes()) for r in archivos))
                if avance:
                    memoria.guardar_marca(cliente, fuente, avance)
            except (ValueError, KeyError, OSError):
                raise CommandError(f'{fuente}: hay un archivo con un formato inesperado. No se guardó nada de esa fuente.') from None

from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from datos import afuera, respaldo
from datos.auditoria import registrar


class Command(BaseCommand):
    help = 'Crea un respaldo cifrado, prueba que se pueda recuperar o lo restaura en una base vacía.'

    def add_arguments(self, parser):
        acciones = parser.add_subparsers(dest='accion', required=True)
        acciones.add_parser('crear', help='Copia toda la base en un archivo cifrado.').add_argument('--carpeta', required=True)
        acciones.add_parser('probar', help='Lo restaura aparte y lo compara; no toca la base en uso.').add_argument('--archivo', required=True)
        acciones.add_parser('restaurar', help='Lo prueba aparte y, si es igual, lo restaura en FINAUTO_DB_DESTINO_URL, si está vacía.').add_argument('--archivo', required=True)

        acciones.add_parser('afuera', help='Lo crea, lo prueba y lo sube al almacenamiento de afuera.')
        traer = acciones.add_parser('traer', help='Baja un respaldo de afuera y prueba que se pueda recuperar.')
        traer.add_argument('--carpeta', required=True)
        traer.add_argument('--nombre', help='Si falta, el último.')

    def handle(self, accion, carpeta=None, archivo=None, nombre=None, **opciones):
        try:
            if accion == 'afuera':
                self.stdout.write('Respaldo guardado afuera y comprobado: ' + afuera.hacer() + '.')
                return
            if accion == 'traer':
                archivo, accion = self.traer(carpeta, nombre), 'probar'
            if accion == 'crear':
                ruta, inventario = respaldo.crear(connection.get_connection_params(), carpeta)
                registrar('respaldo_creado', filas=self.filas(inventario), detalle={'archivo': ruta.name})
                self.stdout.write(f'Respaldo creado: {ruta}')
                self.stdout.write(f"{len(inventario['tablas'])} tablas, {self.filas(inventario)} filas. "
                                  'Falta comprobarlo con: respaldo probar')
                return
            destino = respaldo.conexion_destino() if accion == 'restaurar' else None
            # Siempre primero en una base que se tira: si el respaldo no sirve, la definitiva ni se toca.
            inventario, diferencias = respaldo.probar(archivo)
            if destino and not diferencias:
                inventario, diferencias = respaldo.restaurar(archivo, destino)
        except respaldo.ErrorRespaldo as error:
            raise CommandError(str(error)) from None
        for diferencia in diferencias:
            self.stdout.write(diferencia)
        if diferencias:
            raise CommandError('Lo restaurado NO es igual al original: no uses este respaldo.')
        if accion == 'restaurar':
            self.stdout.write('Falta darle permiso al usuario de la plataforma en esa base: usuario_base --nombre ... (los permisos no viajan en el respaldo).')
        self.stdout.write(f"Respaldo del {inventario['creado'][:16].replace('T', ' ')}: se restauró y es igual al original. "
                          f"{len(inventario['tablas'])} tablas, {self.filas(inventario)} filas.")

    def traer(self, carpeta, nombre):
        destino = respaldo.carpeta_privada(carpeta)
        if not nombre:  # Con el nombre alcanza: no hace falta permiso para ver la lista.
            nombres = afuera.listar()
            if not nombres:
                raise CommandError('Todavía no hay respaldos afuera.')
            nombre = nombres[-1]
        ruta = afuera.bajar(nombre, destino)
        self.stdout.write(f'Bajado: {ruta}')
        return ruta

    @staticmethod
    def filas(inventario):
        return sum(cantidad for cantidad, _ in inventario['tablas'].values())

import re
from urllib.parse import urlencode, urlsplit

from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from datos.acceso import PANTALLAS, es_del_equipo
from datos.auditoria import registrar
from datos.models import Cliente, Membresia


class Command(BaseCommand):
    help = 'Personas de un cliente que entran a ver lo suyo. La contraseña la elige cada una, con un link que vence y sirve una sola vez.'

    def add_arguments(self, parser):
        acciones = parser.add_subparsers(dest='accion', required=True)
        a = acciones.add_parser('alta')
        a.add_argument('--cliente', required=True)
        a.add_argument('--usuario', required=True)
        a.add_argument('--rol', required=True, choices=PANTALLAS)
        a.add_argument('--direccion', required=True, help='Dónde está la plataforma. Por ejemplo: https://plataforma.ejemplo.com')
        a.add_argument('--es-la-misma-persona', action='store_true', help='Para sumarle este cliente a un usuario que ya existe: entra con la contraseña que ya tiene.')
        a = acciones.add_parser('clave', help='Un link nuevo, para quien se olvidó la contraseña.')
        a.add_argument('--usuario', required=True)
        a.add_argument('--direccion', required=True)
        a = acciones.add_parser('baja')
        a.add_argument('--cliente', required=True)
        a.add_argument('--usuario', required=True)
        a = acciones.add_parser('ver')
        a.add_argument('--cliente', required=True)

    def link(self, persona, direccion):
        partes = urlsplit(direccion)
        if partes.scheme != 'https' and partes.hostname not in ('127.0.0.1', 'localhost'):
            raise CommandError('La dirección tiene que empezar con https://.')
        # Va después del «?» porque el registro de pedidos del servidor no guarda esa parte.
        datos = urlencode({'u': urlsafe_base64_encode(force_bytes(persona.pk)), 't': default_token_generator.make_token(persona)})
        return f"{partes.scheme}://{partes.netloc}{reverse('clave')}?{datos}"

    @transaction.atomic
    def handle(self, accion, usuario='', cliente='', rol='', direccion='', **opciones):
        modelo, destino = get_user_model(), None
        if cliente:
            destino = Cliente.objects.filter(codigo=cliente, activo=True).first()
            if destino is None:
                raise CommandError('El cliente no existe o está inactivo.')
        if accion == 'ver':
            for x in Membresia.objects.filter(cliente=destino).select_related('usuario').order_by('usuario__username'):
                estado = 'sin contraseña todavía' if not x.usuario.has_usable_password() else 'nunca entró' if not x.usuario.last_login else f'último ingreso {x.usuario.last_login:%d/%m/%Y}'
                self.stdout.write(f'{x.usuario.username}: {x.get_rol_display().lower()}, {estado}.')
            return
        persona = modelo.objects.filter(username=usuario).first()
        if accion == 'alta':
            if not re.fullmatch(r'[a-z0-9._-]{3,50}', usuario):
                raise CommandError('El usuario va en minúsculas, sin espacios ni acentos: letras, números, punto o guion.')
            nueva = persona is None
            if not nueva and es_del_equipo(persona):
                raise CommandError('Ese usuario es del equipo de finauto: no se usa para un cliente.')
            if not nueva and not opciones['es_la_misma_persona'] and not Membresia.objects.filter(cliente=destino, usuario=persona).exists():
                # Dos personas de clientes distintos pueden llamarse igual: sin preguntar, una vería lo de la otra.
                otros = ', '.join(Membresia.objects.filter(usuario=persona).order_by('cliente__codigo').values_list('cliente__codigo', flat=True))
                raise CommandError(f"Ese usuario ya existe y {'entra a: ' + otros if otros else 'hoy no entra a ningún cliente'}. Si es la misma persona, agregá --es-la-misma-persona. Si no, elegí otro usuario.")
            if nueva:
                persona = modelo(username=usuario)
                persona.set_unusable_password()
                persona.save()
            _, sumada = Membresia.objects.update_or_create(cliente=destino, usuario=persona, defaults={'rol': rol})
            registrar('acceso_habilitado', cliente_id=destino.pk, modelo='membresia', filas=1, detalle={'usuario': usuario, 'rol': rol})
            self.stdout.write(f"{'Acceso creado' if sumada else 'Rol actualizado'}: ve {', '.join(sorted(PANTALLAS[rol]))}.")
            if not nueva and persona.has_usable_password():
                self.stdout.write('Ya tenía contraseña: entra con la misma.')
                return
        elif persona is None:
            raise CommandError('No existe esa persona.')
        elif accion == 'baja':
            if not Membresia.objects.filter(cliente=destino, usuario=persona).delete()[0]:
                raise CommandError('Esa persona no tenía acceso a este cliente.')
            registrar('acceso_quitado', cliente_id=destino.pk, modelo='membresia', filas=1, detalle={'usuario': usuario})
            self.stdout.write('Ya no ve nada de este cliente, aunque tenga la página abierta.')
            return
        elif not persona.is_active:
            raise CommandError('Esa persona está desactivada.')
        elif es_del_equipo(persona):
            raise CommandError('Ese usuario es del equipo de finauto: su contraseña se cambia con changepassword.')
        registrar('link_de_clave', detalle={'usuario': usuario})
        self.stdout.write('Mandale este link solo a esa persona. Sirve una vez y vence en 3 días:')
        self.stdout.write(self.link(persona, direccion))

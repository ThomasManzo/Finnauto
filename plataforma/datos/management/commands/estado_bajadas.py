from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from datos.estado_bajadas import contar_colores, panel_bajadas
from datos.models import Cliente


def fecha_texto(fecha):
    return fecha.strftime("%d/%m/%Y") if fecha else "—"


def hora_texto(instante):
    return timezone.localtime(instante, timezone.get_default_timezone()).strftime("%d/%m/%Y %H:%M")


class Command(BaseCommand):
    help = "Muestra cómo están las bajadas y las importaciones (hora de Buenos Aires)."

    def add_arguments(self, parser):
        parser.add_argument("--cliente", help="Código del cliente a consultar.")

    def handle(self, *, cliente, **opciones):
        clientes = Cliente.objects.all()
        if cliente:
            clientes = clientes.filter(codigo=cliente)
        panel = panel_bajadas(list(clientes.values("id", "codigo", "nombre")))
        if cliente and not panel:
            raise CommandError("No se encontró el cliente indicado.")
        if not panel:
            self.stdout.write("Todavía no hay clientes.")

        for bloque in panel:
            self.stdout.write(f'\n{bloque["cliente"]["nombre"]}')
            self.stdout.write(
                "Fuente | Semáforo | Por qué | Última bajada (Buenos Aires) | Hasta | "
                "Última importación (Buenos Aires) | Último dato en la base"
            )
            for fuente in bloque["fuentes"]:
                bajada = fuente.bajada
                ultima = f"{hora_texto(bajada.fin)} · {bajada.get_estado_display()}" if bajada else "Sin control"
                for indice, archivo in enumerate(fuente.archivos):
                    corrida = archivo.importacion
                    importacion = f"{hora_texto(corrida.fin)} · {archivo.resultado}" if corrida else archivo.resultado
                    fila = (
                        fuente.nombre, fuente.color, fuente.motivo or "—", ultima, fecha_texto(fuente.hasta),
                    ) if indice == 0 else ("", "", "", "", "")
                    # El motivo del control puede traer saltos de línea. La tabla usa una línea por archivo.
                    fila = (*fila, f"{archivo.nombre} · {importacion}", fecha_texto(archivo.ultimo_dato))
                    self.stdout.write(" | ".join(" ".join(celda.split()) for celda in fila))
            if not bloque["fuentes"]:
                self.stdout.write("Todavía no hay fuentes registradas.")

        if contar_colores(panel)["rojo"]:
            raise CommandError("Hay fuentes en rojo.", returncode=1)

from importlib import import_module
from django.db import migrations

# Conservamos la función anterior exacta para que la vuelta atrás no cambie sus reglas.
ANTERIOR = import_module('datos.migrations.0008_registro_historial').Migration.operations[0].sql
ANTERIOR = ANTERIOR.split('CREATE TRIGGER')[0].replace('CREATE FUNCTION', 'CREATE OR REPLACE FUNCTION')
NUEVA = ANTERIOR.replace("'publicidadmensual', 'cotizacion')", "'publicidadmensual', 'cotizacion', 'carga')")


class Migration(migrations.Migration):
    dependencies = [('datos', '0013_carga')]
    operations = [migrations.RunSQL(
        f'ALTER TABLE datos_carga ADD CONSTRAINT carga_{campo}_mismo_cliente '
        f'FOREIGN KEY (cliente_id, {campo}_id) REFERENCES datos_corrida (cliente_id, id)',
        f'ALTER TABLE datos_carga DROP CONSTRAINT carga_{campo}_mismo_cliente',
    ) for campo in ('corrida_alta', 'corrida_cambio', 'corrida_baja')] + [
        migrations.RunSQL(NUEVA, ANTERIOR),
        migrations.RunSQL(
            "CREATE TRIGGER proteger_historial BEFORE DELETE OR UPDATE OF id, cliente_id ON datos_carga "
            "FOR EACH ROW EXECUTE FUNCTION datos_proteger_historial('carga');",
            'DROP TRIGGER proteger_historial ON datos_carga;',
        ),
    ]

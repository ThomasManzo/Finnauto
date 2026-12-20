from django.db import migrations

MODELOS = ('cotizacion', 'flexmensual', 'liberacion', 'movimiento', 'publicidaddiaria',
           'publicidadmensual', 'saldodiario', 'venta')
VINCULOS = [('corrida', 'original', 'original'), ('cambio', 'corrida', 'corrida')]
VINCULOS += [(modelo, campo, 'corrida') for modelo in MODELOS
             for campo in ('corrida_alta', 'corrida_cambio', 'corrida_baja')]


class Migration(migrations.Migration):
    dependencies = [('datos', '0005_cambio_original_alter_cotizacion_managers_and_more')]
    operations = [migrations.RunSQL(
        f'ALTER TABLE datos_{hijo} ADD CONSTRAINT {hijo}_{campo}_mismo_cliente '
        f'FOREIGN KEY (cliente_id, {campo}_id) REFERENCES datos_{padre} (cliente_id, id)',
        f'ALTER TABLE datos_{hijo} DROP CONSTRAINT {hijo}_{campo}_mismo_cliente',
    ) for hijo, campo, padre in VINCULOS]

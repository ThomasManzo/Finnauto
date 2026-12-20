from django.db import migrations

MODELOS = ('cotizacion', 'flexmensual', 'liberacion', 'movimiento', 'publicidaddiaria',
           'publicidadmensual', 'saldodiario', 'venta')


class Migration(migrations.Migration):
    dependencies = [('datos', '0008_registro_historial')]
    operations = [migrations.RunSQL('''
        CREATE FUNCTION datos_rechazar_mutacion() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'El original y el historial son inmutables' USING ERRCODE = '23514';
        END;
        $$ LANGUAGE plpgsql;
        CREATE TRIGGER original_inmutable BEFORE UPDATE OR DELETE ON datos_original
        FOR EACH ROW EXECUTE FUNCTION datos_rechazar_mutacion();
        CREATE TRIGGER cambio_inmutable BEFORE UPDATE OR DELETE ON datos_cambio
        FOR EACH ROW EXECUTE FUNCTION datos_rechazar_mutacion();
        CREATE FUNCTION datos_proteger_historial() RETURNS trigger AS $$
        BEGIN
            -- Corregir un importe está bien. Cambiar el número o el cliente deja al historial sin dueño.
            IF TG_OP = 'UPDATE' THEN
                IF NEW.id = OLD.id AND NEW.cliente_id = OLD.cliente_id THEN
                    RETURN NEW;
                END IF;
            END IF;
            IF EXISTS (SELECT 1 FROM datos_cambio
                       WHERE tipo = TG_ARGV[0] AND registro = OLD.id) THEN
                RAISE EXCEPTION 'El registro tiene historial' USING ERRCODE = '23503';
            END IF;
            IF TG_OP = 'UPDATE' THEN
                RETURN NEW;
            END IF;
            RETURN OLD;
        END;
        $$ LANGUAGE plpgsql;
        CREATE INDEX cambio_registro_idx ON datos_cambio (tipo, registro);
    ''', '''
        DROP TRIGGER original_inmutable ON datos_original;
        DROP TRIGGER cambio_inmutable ON datos_cambio;
        DROP FUNCTION datos_rechazar_mutacion();
        DROP FUNCTION datos_proteger_historial() CASCADE;
        DROP INDEX cambio_registro_idx;
    ''')] + [migrations.RunSQL(
        f"CREATE TRIGGER proteger_historial BEFORE DELETE OR UPDATE OF id, cliente_id ON datos_{modelo} "
        f"FOR EACH ROW EXECUTE FUNCTION datos_proteger_historial('{modelo}');",
        f'DROP TRIGGER IF EXISTS proteger_historial ON datos_{modelo};',
    ) for modelo in MODELOS]

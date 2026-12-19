from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [('datos', '0007_alter_cambio_cliente_alter_original_cliente')]
    operations = [migrations.RunSQL('''
        CREATE FUNCTION datos_validar_registro_historial() RETURNS trigger AS $$
        DECLARE pertenece boolean;
        BEGIN
            IF NEW.tipo NOT IN ('movimiento', 'saldodiario', 'venta', 'publicidaddiaria',
                               'liberacion', 'flexmensual', 'publicidadmensual', 'cotizacion') THEN
                RAISE EXCEPTION 'Tipo de registro de historial inválido' USING ERRCODE = '23503';
            END IF;
            EXECUTE format('SELECT EXISTS (SELECT 1 FROM %I WHERE id = $1 AND cliente_id = $2)',
                           'datos_' || NEW.tipo) INTO pertenece USING NEW.registro, NEW.cliente_id;
            IF NOT pertenece THEN
                RAISE EXCEPTION 'El registro del historial pertenece a otro cliente o no existe'
                    USING ERRCODE = '23503';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        CREATE TRIGGER datos_historial_cliente BEFORE INSERT OR UPDATE ON datos_cambio
        FOR EACH ROW EXECUTE FUNCTION datos_validar_registro_historial();
    ''', '''
        DROP TRIGGER datos_historial_cliente ON datos_cambio;
        DROP FUNCTION datos_validar_registro_historial();
    ''')]

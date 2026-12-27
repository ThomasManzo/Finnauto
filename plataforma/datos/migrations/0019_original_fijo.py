from django.db import migrations


class Migration(migrations.Migration):
    """Una importación queda atada para siempre al archivo del que salió. El control de las bajadas es la excepción: es una sola fila que se renueva."""
    dependencies = [('datos', '0018_quienes_recibieron')]
    operations = [migrations.RunSQL('''
        CREATE FUNCTION datos_original_fijo() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'La importación conserva su original' USING ERRCODE = '23514';
        END;
        $$ LANGUAGE plpgsql;
        CREATE TRIGGER original_fijo BEFORE UPDATE ON datos_corrida FOR EACH ROW
        WHEN (OLD.original_id IS NOT NULL AND NOT OLD.es_control AND
              (NEW.id, NEW.cliente_id, NEW.fuente, NEW.es_control, NEW.original_id)
              IS DISTINCT FROM (OLD.id, OLD.cliente_id, OLD.fuente, OLD.es_control, OLD.original_id))
        EXECUTE FUNCTION datos_original_fijo();
        CREATE TRIGGER original_no_borrar BEFORE DELETE ON datos_corrida FOR EACH ROW
        WHEN (OLD.original_id IS NOT NULL AND NOT OLD.es_control) EXECUTE FUNCTION datos_original_fijo();
    ''', '''
        DROP TRIGGER original_no_borrar ON datos_corrida;
        DROP TRIGGER original_fijo ON datos_corrida;
        DROP FUNCTION datos_original_fijo();
    ''')]

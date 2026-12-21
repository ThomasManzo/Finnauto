from django.db import migrations


def grupo_finauto(apps, schema_editor):
    alias = schema_editor.connection.alias
    tipo, _ = apps.get_model('contenttypes', 'ContentType').objects.using(alias).get_or_create(
        app_label='datos', model='cliente')
    grupo, _ = apps.get_model('auth', 'Group').objects.using(alias).get_or_create(name='Finauto')
    for nombre in ('ver_todos_los_clientes', 'administrar_todos_los_clientes'):
        permiso, _ = apps.get_model('auth', 'Permission').objects.using(alias).get_or_create(
            content_type=tipo, codename=nombre, defaults={'name': nombre.replace('_', ' ')})
        grupo.permissions.add(permiso)


def quitar_permisos(apps, schema_editor):
    grupo = apps.get_model('auth', 'Group').objects.using(schema_editor.connection.alias).filter(name='Finauto').first()
    if grupo:
        grupo.permissions.remove(*apps.get_model('auth', 'Permission').objects.using(schema_editor.connection.alias).filter(
            content_type__app_label='datos', content_type__model='cliente',
            codename__in=['ver_todos_los_clientes', 'administrar_todos_los_clientes']))


class Migration(migrations.Migration):
    dependencies = [('datos', '0010_seguridad_base'), ('auth', '0012_alter_user_first_name_max_length')]
    operations = [
        migrations.RunPython(grupo_finauto, quitar_permisos),
        migrations.RunSQL('''
            CREATE FUNCTION datos_acceso_inmutable() RETURNS trigger AS $$
            BEGIN
                RAISE EXCEPTION 'El registro de accesos es inmutable' USING ERRCODE = '23514';
            END;
            $$ LANGUAGE plpgsql;
            CREATE TRIGGER acceso_inmutable BEFORE UPDATE OR DELETE ON datos_registroacceso
                FOR EACH ROW EXECUTE FUNCTION datos_acceso_inmutable();
            CREATE TRIGGER acceso_no_truncate BEFORE TRUNCATE ON datos_registroacceso
                FOR EACH STATEMENT EXECUTE FUNCTION datos_acceso_inmutable();
        ''', '''
            DROP TRIGGER acceso_no_truncate ON datos_registroacceso;
            DROP TRIGGER acceso_inmutable ON datos_registroacceso;
            DROP FUNCTION datos_acceso_inmutable();
        '''),
    ]

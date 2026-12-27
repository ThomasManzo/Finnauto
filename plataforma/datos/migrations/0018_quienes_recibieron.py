from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('datos', '0017_estado_del_producto')]
    operations = [migrations.AddField('aviso', 'recibieron', models.JSONField(default=list))]

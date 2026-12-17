from django.db import migrations

# La clave incluye el cliente de los dos lados. Así también se frena una mezcla
# si alguien carga en bloque o usa SQL, donde Django no valida cada objeto.
VINCULOS = (
    ("movimiento", "cuenta", "cuenta"),
    ("movimiento", "corrida", "corrida"),
    ("saldodiario", "cuenta", "cuenta"),
    ("liberacion", "cuenta", "cuenta"),
    ("ventaitem", "venta", "venta"),
)


class Migration(migrations.Migration):
    dependencies = [("datos", "0001_initial")]
    operations = [
        migrations.RunSQL(
            f"ALTER TABLE datos_{hijo} ADD CONSTRAINT {hijo}_{campo}_mismo_cliente "
            f"FOREIGN KEY (cliente_id, {campo}_id) REFERENCES datos_{padre} (cliente_id, id)",
            f"ALTER TABLE datos_{hijo} DROP CONSTRAINT {hijo}_{campo}_mismo_cliente",
        )
        for hijo, campo, padre in VINCULOS
    ]

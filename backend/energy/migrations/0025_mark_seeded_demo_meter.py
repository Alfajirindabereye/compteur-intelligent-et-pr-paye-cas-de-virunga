"""Marque le compteur de démonstration créé par les migrations (``is_demo=True``).

La migration 0003 crée le compteur VSF-DEMO-ALF-001 (abonné ALFAJIRI, code secret
public) AVANT que le champ ``is_demo`` n'existe (0004, défaut ``False``). Sur une base
neuve — donc en production — ce compte n'était pas reconnu comme démonstration :
``purge_demo`` l'épargnait et le contrôle ``energy.E001`` ne le signalait pas.
Seul le simulateur posait le marquage, ce qui masquait le problème en développement.
"""
from django.db import migrations

DEMO_METER_PREFIX = "VSF-DEMO-"


def mark_demo_meters(apps, schema_editor):
    Meter = apps.get_model("energy", "Meter")
    Meter.objects.filter(meter_id__startswith=DEMO_METER_PREFIX, is_demo=False).update(is_demo=True)


class Migration(migrations.Migration):

    dependencies = [("energy", "0024_manual_token_backup_of_recharge")]

    # Retour arrière sans effet : on ne « dé-marque » jamais un compte au code public.
    operations = [migrations.RunPython(mark_demo_meters, migrations.RunPython.noop)]

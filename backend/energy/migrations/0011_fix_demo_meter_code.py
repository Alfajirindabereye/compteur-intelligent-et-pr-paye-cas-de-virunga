"""Corrige le code compteur du compte ALFAJIRI (VSF-DEMO-ALF-001).

Le seed 0003 avait enregistré ``16985283257989916672`` ; le vrai code du
compteur de l'abonné est ``16985283225789916672``. Le code est mis à jour sur
le profil ``Subscriber`` (source de vérité de la connexion) et sur la copie
``Meter.subscriber_code``. Le PIN haché est conservé.
"""
from django.db import migrations

OLD_CODE = "16985283257989916672"
NEW_CODE = "16985283225789916672"


def forward(apps, schema_editor):
    Meter = apps.get_model("energy", "Meter")
    Subscriber = apps.get_model("energy", "Subscriber")
    if Subscriber.objects.filter(meter_code=NEW_CODE).exists():
        return
    Subscriber.objects.filter(meter_code=OLD_CODE).update(meter_code=NEW_CODE)
    Meter.objects.filter(subscriber_code=OLD_CODE).update(subscriber_code=NEW_CODE)


def backward(apps, schema_editor):
    Meter = apps.get_model("energy", "Meter")
    Subscriber = apps.get_model("energy", "Subscriber")
    Subscriber.objects.filter(meter_code=NEW_CODE).update(meter_code=OLD_CODE)
    Meter.objects.filter(subscriber_code=NEW_CODE).update(subscriber_code=OLD_CODE)


class Migration(migrations.Migration):
    dependencies = [("energy", "0010_backfill_subscribers_demo_pin")]
    operations = [migrations.RunPython(forward, backward)]

"""Profil ``Subscriber`` unique + PIN du compte de démonstration.

1. Tout compteur qui porte une identité d'abonné (anciens comptes, seed 0003)
   reçoit un profil ``Subscriber`` : c'est désormais la seule source de vérité
   du profil et le porteur du PIN haché. Sans PIN, le compte est « non activé »
   et l'abonné l'active via l'inscription.
2. Le compte de démonstration ALFAJIRI (compteur VSF-DEMO-ALF-001) reçoit le
   PIN de démonstration 1234, stocké HACHÉ (PBKDF2), jamais en clair.
"""
from django.contrib.auth.hashers import make_password
from django.db import migrations

DEMO_METER_CODE = "16985283257989916672"
DEMO_PIN = "1234"


def backfill(apps, schema_editor):
    Meter = apps.get_model("energy", "Meter")
    Subscriber = apps.get_model("energy", "Subscriber")
    for meter in Meter.objects.exclude(subscriber_code__isnull=True).exclude(subscriber_code=""):
        if Subscriber.objects.filter(meter=meter).exists():
            continue
        if not (meter.subscriber_first_name or meter.subscriber_last_name):
            continue
        Subscriber.objects.create(
            meter=meter,
            meter_code=meter.subscriber_code,
            first_name=meter.subscriber_first_name,
            last_name=meter.subscriber_last_name,
            email=meter.subscriber_email,
            whatsapp_phone=meter.subscriber_phone,
            address=meter.subscriber_address,
            sector=meter.sector,
            territory=meter.sector.territory if meter.sector_id else "",
        )
    Subscriber.objects.filter(meter_code=DEMO_METER_CODE, pin_hash="").update(pin_hash=make_password(DEMO_PIN))


def noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("energy", "0009_auth_pin_sessions_hmac_index"),
    ]

    operations = [migrations.RunPython(backfill, noop)]

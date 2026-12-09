"""Profil ``Subscriber`` unique + PIN du compte de démonstration.

1. Tout compteur qui porte une identité d'abonné (anciens comptes, seed 0003)
   reçoit un profil ``Subscriber`` : c'est désormais la seule source de vérité
   du profil et le porteur du PIN haché. Sans PIN, le compte est « non activé »
   et l'abonné l'active via l'inscription.

Révision du 9 décembre 2026 (sécurité) : le PIN de démonstration n'est plus écrit ici
(il ouvrait le compte de démonstration à quiconque le connaissait). Les codes de
démonstration se donnent avec ``manage.py creer_demo``. Les bases déjà migrées ne changent pas.
"""
from django.db import migrations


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


def noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("energy", "0009_auth_pin_sessions_hmac_index"),
    ]

    operations = [migrations.RunPython(backfill, noop)]

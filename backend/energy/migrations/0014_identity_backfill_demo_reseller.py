"""Données : clé de connexion nom|prénom, code secret démo et revendeur démo.

1. Chaque profil abonné reçoit sa clé ``name_key`` (connexion nom + prénom).
2. Un revendeur de démonstration APPROUVÉ est créé (``is_demo``) pour montrer
   le parcours de vente : Furaha KAHINDO, SANS code secret.

Révision du 9 décembre 2026 (sécurité) : aucun code secret n'est plus écrit ici. Les
codes de démonstration se donnent avec ``manage.py creer_demo`` (code saisi au clavier ou
lu dans une variable d'environnement, jamais écrit dans le code). Les bases déjà migrées
gardent leurs codes actuels.
"""
from django.db import migrations

from energy.accounts import name_key



def forwards(apps, schema_editor):
    Subscriber = apps.get_model("energy", "Subscriber")
    Reseller = apps.get_model("energy", "Reseller")
    for account in Subscriber.objects.all():
        account.name_key = name_key(account.last_name, account.first_name)
        fields = ["name_key"]
        if not account.city and account.territory:
            account.city = account.territory
            fields.append("city")
        account.save(update_fields=fields)
    if not Reseller.objects.filter(reseller_code="REV-DEMO01").exists():
        Reseller.objects.create(
            reseller_code="REV-DEMO01", username="reseller-REV-DEMO01",
            last_name="KAHINDO", first_name="Furaha", name_key=name_key("KAHINDO", "Furaha"),
            phone="+243993000111", business_name="Kahindo Énergie Services",
            business_doc_type="RCCM", business_doc_number="CD/GOM/RCCM/24-A-01234",
            shop_city="Goma", shop_locality="Himbi", shop_avenue="des Volcans", shop_number="21",
            shop_landmark="En face de la paroisse", sales_zone="Himbi, Katindo et Office (Goma)",
            secret_hash="", status="APPROVED",
            status_reason="Compte de démonstration", reviewed_by="seed", is_demo=True,
        )


def noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("energy", "0013_subscriber_identity_resellers"),
    ]

    operations = [migrations.RunPython(forwards, noop)]

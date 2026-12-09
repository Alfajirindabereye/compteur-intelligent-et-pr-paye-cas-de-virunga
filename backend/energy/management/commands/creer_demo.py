"""Donne un code secret aux comptes de démonstration (soutenance), sans jamais l'écrire dans le code.

    manage.py creer_demo                      # demande les deux codes au clavier
    manage.py creer_demo --abonne             # seulement l'abonné ALFAJIRI
    manage.py creer_demo --revendeur          # seulement le revendeur KAHINDO

Le code vient de la variable d'environnement ``VSE_DEMO_CODE_ABONNE`` /
``VSE_DEMO_CODE_REVENDEUR`` si elle est définie, sinon il est demandé au clavier (deux fois,
sans s'afficher). Il suit la règle habituelle (8 caractères, lettres, chiffres, un signe) et
il est stocké haché. Les comptes restent marqués ``is_demo`` : ``purge_demo`` les supprime
avant la mise en service, et le contrôle de déploiement ``energy.E001`` refuse la production
tant qu'ils existent.

Le compteur de démonstration est créé par les migrations (VSF-DEMO-ALF-001) ou par
``simulate_meter`` ; le revendeur de démonstration par la migration 0014.
"""
import getpass
import os

from django.core.management.base import BaseCommand, CommandError

from energy.accounts import secret_already_used_by_homonym, secret_code_problems, set_secret
from energy.models import Reseller, Subscriber

DEMO_METER_CODE = "16985283225789916672"
DEMO_RESELLER_CODE = "REV-DEMO01"


class Command(BaseCommand):
    help = "Donne un code secret (saisi, jamais écrit en dur) aux comptes de démonstration."

    def add_arguments(self, parser):
        parser.add_argument("--abonne", action="store_true", help="Seulement l'abonné de démonstration.")
        parser.add_argument("--revendeur", action="store_true", help="Seulement le revendeur de démonstration.")

    def handle(self, *args, **options):
        both = not options["abonne"] and not options["revendeur"]
        if both or options["abonne"]:
            account = Subscriber.objects.filter(meter_code=DEMO_METER_CODE, meter__is_demo=True).first()
            if account is None:
                raise CommandError("Abonné de démonstration introuvable (compteur VSF-DEMO-ALF-001) : lancez migrate.")
            self._give_code(account, "abonné", "VSE_DEMO_CODE_ABONNE", Subscriber)
        if both or options["revendeur"]:
            reseller = Reseller.objects.filter(reseller_code=DEMO_RESELLER_CODE, is_demo=True).first()
            if reseller is None:
                raise CommandError("Revendeur de démonstration introuvable : lancez migrate.")
            self._give_code(reseller, "revendeur", "VSE_DEMO_CODE_REVENDEUR", Reseller)

    def _give_code(self, account, label: str, env_name: str, model) -> None:
        code = os.getenv(env_name, "")
        if not code:
            code = getpass.getpass(f"Code secret du {label} de démonstration ({account.last_name} {account.first_name}) : ")
            if getpass.getpass("Le même code, encore une fois : ") != code:
                raise CommandError("Les deux saisies diffèrent : rien n'a changé.")
        problems = secret_code_problems(code, (account.last_name, account.first_name, getattr(account, "middle_name", "")))
        if problems:
            raise CommandError(problems[0])
        if secret_already_used_by_homonym(model, account.name_key, code, account.pk):
            raise CommandError("Un homonyme utilise déjà ce code : choisissez-en un autre.")
        set_secret(account, code)
        account.save(update_fields=["secret_hash", "failed_secret_attempts", "secret_locked_until", "updated_at"])
        self.stdout.write(self.style.SUCCESS(
            f"Code du {label} de démonstration enregistré (haché). Il n'est affiché nulle part."))

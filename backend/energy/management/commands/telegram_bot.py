"""Bot Telegram : relie les abonnés qui ouvrent leur lien, puis reste à l'écoute.

    python manage.py telegram_bot                            # à laisser tourner (Ctrl+C pour arrêter)
    python manage.py telegram_bot --link VSF-DEMO-ALF-001    # affiche le lien de liaison d'un compteur
    python manage.py telegram_bot --once                     # traite les messages en attente puis s'arrête

Relève les messages par « long polling » (getUpdates) : aucune adresse publique ni
webhook n'est nécessaire, cela fonctionne derrière n'importe quelle box ou ngrok.
Les ALERTES, elles, partent du serveur Django même si ce bot est arrêté : il ne sert
qu'à enregistrer (ou retirer) les discussions reliées.
"""
import time

from django.core.management.base import BaseCommand, CommandError

from energy import telegram
from energy.models import Meter
from energy.notifications import DeliveryError, _telegram_configured, telegram_call

POLL_SECONDS = 25


class Command(BaseCommand):
    help = "Bot Telegram des alertes : liaison des abonnés (/start) et retrait (/stop)."

    def add_arguments(self, parser):
        parser.add_argument("--link", default="", metavar="COMPTEUR", help="Affiche le lien de liaison de ce compteur.")
        parser.add_argument("--once", action="store_true", help="Traite les messages en attente puis s'arrête.")

    def bot_identity(self) -> str:
        try:
            status_code, body, _ = telegram_call("getMe", {})
        except DeliveryError as exc:
            raise CommandError(f"Telegram injoignable : {exc}") from exc
        if status_code == 401 or not body.get("ok"):
            raise CommandError("TELEGRAM_BOT_TOKEN refusé par Telegram : copiez à nouveau le jeton donné par @BotFather.")
        username = (body.get("result") or {}).get("username", "")
        configured = telegram.bot_username()
        if configured and configured.lower() != username.lower():
            self.stdout.write(self.style.WARNING(
                f"TELEGRAM_BOT_USERNAME vaut « {configured} » mais le jeton est celui de @{username} : corrigez backend/.env."))
        elif not configured:
            self.stdout.write(self.style.WARNING(
                f"Ajoutez TELEGRAM_BOT_USERNAME={username} dans backend/.env (le bouton « Relier Telegram » de "
                "l'espace abonné en a besoin), puis redémarrez le serveur."))
        return username

    def handle(self, *args, **options):
        if not _telegram_configured():
            raise CommandError("TELEGRAM_BOT_TOKEN absent de backend/.env : créez le bot avec @BotFather (voir docs/EXPLOITATION.md).")
        username = self.bot_identity()
        if options["link"]:
            self.print_link(options["link"], username)
            return
        self.stdout.write(self.style.SUCCESS(f"Bot @{username} à l'écoute (Ctrl+C pour arrêter)."))
        offset = None
        try:
            while True:
                offset = self.poll(offset, wait=0 if options["once"] else POLL_SECONDS)
                if options["once"]:
                    if offset is not None:  # confirme à Telegram les messages traités
                        telegram_call("getUpdates", {"offset": offset, "timeout": 0}, retry=False)
                    return
        except KeyboardInterrupt:
            self.stdout.write("Bot arrêté.")

    def print_link(self, meter_id: str, username: str) -> None:
        meter = Meter.objects.filter(meter_id=meter_id).select_related("subscriber_account").first()
        subscriber = getattr(meter, "subscriber_account", None) if meter else None
        if subscriber is None:
            raise CommandError(f"Compteur {meter_id} introuvable ou sans compte abonné.")
        state = "déjà relié" if subscriber.telegram_chat_id else "pas encore relié"
        self.stdout.write(f"Compteur {meter_id} ({state}). Ouvrez ce lien sur le téléphone de l'abonné, puis appuyez sur DÉMARRER :")
        self.stdout.write(self.style.SUCCESS(telegram.deep_link(subscriber, username)))
        self.stdout.write("Laissez « manage.py telegram_bot » tourner pendant ce temps : il enregistre la liaison.")

    def poll(self, offset, wait: int):
        payload = {"timeout": wait, "allowed_updates": ["message"]}
        if offset is not None:
            payload["offset"] = offset
        try:
            status_code, body, _ = telegram_call("getUpdates", payload, retry=False, timeout=wait + 10)
        except (DeliveryError, OSError) as exc:
            self.stdout.write(self.style.WARNING(f"Telegram injoignable ({exc}) : nouvel essai dans 5 s."))
            time.sleep(5)
            return offset
        if status_code == 409:
            raise CommandError("Un webhook est déclaré pour ce bot : supprimez-le (deleteWebhook) ou arrêtez l'autre instance du bot.")
        if status_code >= 300 or not body.get("ok"):
            self.stdout.write(self.style.WARNING(f"Telegram HTTP {status_code} : {body.get('description', '')}"))
            time.sleep(5)
            return offset
        for update in body.get("result") or []:
            offset = int(update["update_id"]) + 1
            outcome = telegram.handle_update(update)
            self.stdout.write(f"message reçu : {outcome}")
        return offset

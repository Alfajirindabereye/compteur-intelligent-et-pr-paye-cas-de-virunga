"""Vérifie les VRAIES clés des prestataires en envoyant un message d'essai.

    python manage.py send_test_notification --phone +243990000000 --email moi@exemple.cd

Le résultat de chaque canal est affiché tel que rendu par le prestataire (et consigné
dans le journal des envois). Utile juste après avoir renseigné backend/.env.
"""
from django.core.management.base import BaseCommand, CommandError

from energy.notifications import _deliver, configured_channels, explain_error, to_e164


class Command(BaseCommand):
    help = "Envoie un message d'essai par e-mail, SMS et WhatsApp avec les clés configurées."

    def add_arguments(self, parser):
        parser.add_argument("--phone", default="", help="Numéro destinataire (SMS + WhatsApp).")
        parser.add_argument("--email", default="", help="Adresse e-mail destinataire.")

    def handle(self, *args, **options):
        phone = to_e164(options["phone"]) if options["phone"] else ""
        if options["phone"] and not phone:
            raise CommandError("Numéro invalide : utilisez le format +243…")
        if not phone and not options["email"]:
            raise CommandError("Indiquez --phone et/ou --email.")
        configured = configured_channels()
        body = "Message d'essai Virunga Smart Energy : vos notifications sont correctement configurées."
        targets = {"email": options["email"], "sms": phone, "whatsapp": phone}
        for channel, recipient in targets.items():
            if not recipient:
                continue
            if not configured[channel]:
                self.stdout.write(self.style.WARNING(f"{channel:9} non configuré (voir backend/.env.example)"))
                continue
            outcome = _deliver(channel, recipient, "Virunga Smart Energy — message d'essai", body, purpose="ESSAI")
            style = self.style.SUCCESS if outcome == "sent" else self.style.ERROR
            self.stdout.write(style(f"{channel:9} {recipient} : {outcome}"))
            hint = explain_error(outcome) if outcome != "sent" else ""
            if hint:
                self.stdout.write(self.style.WARNING(f"          -> {hint}"))

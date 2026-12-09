"""Vérifie les VRAIES clés des prestataires en envoyant un message d'essai.

    python manage.py send_test_notification --phone +243990000000 --email moi@exemple.cd
    python manage.py send_test_notification --meter VSF-DEMO-ALF-001

Avec --phone / --email : un message d'essai vers ces coordonnées.
Avec --meter : une ALERTE DE CRÉDIT d'essai (même texte et même chemin que les vraies alertes,
préférences de l'abonné comprises) vers les contacts enregistrés de ce compteur.

Le résultat de chaque canal est affiché tel que rendu par le prestataire (et consigné
dans le journal des envois). Utile juste après avoir renseigné backend/.env.
"""
from types import SimpleNamespace

from django.core.management.base import BaseCommand, CommandError

from energy.models import Meter
from energy.notifications import (
    _deliver,
    alert_message,
    configured_channels,
    contact_phones,
    explain_error,
    send_notification,
    to_e164,
)

NOT_CONFIGURED = "non configuré (voir backend/.env.example)"


class Command(BaseCommand):
    help = "Envoie un message d'essai (ou une alerte de crédit d'essai) par e-mail, SMS, WhatsApp et Telegram."

    def add_arguments(self, parser):
        parser.add_argument("--phone", default="", help="Numéro destinataire (SMS + WhatsApp).")
        parser.add_argument("--email", default="", help="Adresse e-mail destinataire.")
        parser.add_argument("--meter", default="", help="Compteur : alerte de crédit d'essai vers ses contacts.")

    def report(self, channel: str, recipient: str, outcome: str) -> None:
        style = self.style.SUCCESS if outcome == "sent" else self.style.ERROR
        self.stdout.write(style(f"{channel:9} {recipient + ' : ' if recipient else ''}{outcome}"))
        hint = explain_error(outcome) if outcome.startswith("error") else ""
        if hint:
            self.stdout.write(self.style.WARNING(f"          -> {hint}"))

    def handle(self, *args, **options):
        if options["meter"]:
            self.send_alert(options["meter"])
            return
        phone = to_e164(options["phone"]) if options["phone"] else ""
        if options["phone"] and not phone:
            raise CommandError("Numéro invalide : utilisez le format +243…")
        if not phone and not options["email"]:
            raise CommandError("Indiquez --phone et/ou --email, ou --meter.")
        configured = configured_channels()
        body = "Message d'essai Virunga Smart Energy : vos notifications sont correctement configurées."
        targets = {"email": options["email"], "sms": phone, "whatsapp": phone}
        for channel, recipient in targets.items():
            if not recipient:
                continue
            if not configured[channel]:
                self.stdout.write(self.style.WARNING(f"{channel:9} {NOT_CONFIGURED}"))
                continue
            self.report(channel, recipient, _deliver(channel, recipient, "Virunga Smart Energy — message d'essai",
                                                     body, purpose="ESSAI"))

    def send_alert(self, meter_id: str) -> None:
        meter = Meter.objects.filter(meter_id=meter_id).first()
        if meter is None:
            raise CommandError(f"Compteur {meter_id} introuvable.")
        alert = SimpleNamespace(kind="CREDIT_SEUIL_10",
                                message="ESSAI — Votre crédit est descendu à 10 % (message de test, aucun changement réel).")
        subject, body = alert_message(meter, alert)
        phones = contact_phones(meter)
        # Numéros masqués : seuls les 4 derniers chiffres sont affichés.
        shown = ", ".join("…" + phone[-4:] for phone in phones) or "aucun"
        self.stdout.write(f"Alerte d'essai pour {meter.meter_id} : WhatsApp/SMS vers {shown} ; "
                          f"e-mail {'renseigné' if meter.subscriber_email else 'absent'}")
        results = send_notification(meter, subject, body, purpose="ESSAI", respect_preferences=True)
        labels = {"not_configured": NOT_CONFIGURED, "no_contact": "aucun contact enregistré pour cet abonné",
                  "disabled": "coupé par l'abonné dans ses préférences d'alerte"}
        for channel, outcome in results.items():
            if channel == "telegram" and outcome == "no_contact":
                self.stdout.write(self.style.WARNING(
                    f"{channel:9} discussion non reliée : manage.py telegram_bot --link {meter.meter_id}"))
            elif outcome in labels:
                self.stdout.write(self.style.WARNING(f"{channel:9} {labels[outcome]}"))
            else:
                self.report(channel, "", outcome)

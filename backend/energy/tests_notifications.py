"""Envois réels (Meta / Twilio / SMTP) : contrats d'API, nouvelles tentatives, journal, préférences."""
import json
import os
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from energy import notifications
from energy.models import Meter, NotificationLog, Reseller, Sector, Subscriber

NO_PROVIDER = {name: "" for name in (
    "TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_SMS_FROM", "TWILIO_WHATSAPP_FROM",
    "TWILIO_MESSAGING_SERVICE_SID", "TWILIO_WHATSAPP_CONTENT_SID",
    "WHATSAPP_CLOUD_TOKEN", "WHATSAPP_PHONE_NUMBER_ID", "WHATSAPP_TEMPLATE_NAME", "WHATSAPP_API_VERSION")}
META = {**NO_PROVIDER, "WHATSAPP_CLOUD_TOKEN": "meta-token", "WHATSAPP_PHONE_NUMBER_ID": "1234",
        "WHATSAPP_TEMPLATE_NAME": "alerte_vse"}
TWILIO = {**NO_PROVIDER, "TWILIO_ACCOUNT_SID": "ACtest", "TWILIO_AUTH_TOKEN": "secret",
          "TWILIO_SMS_FROM": "+15005550006", "TWILIO_WHATSAPP_FROM": "+14155238886"}


def form(call):
    from urllib.parse import parse_qs
    return {key: values[0] for key, values in parse_qs(call.args[2].decode()).items()}


class NotificationDeliveryTests(TestCase):
    def setUp(self):
        sector = Sector.objects.create(name="Himbi", territory="Goma")
        self.meter = Meter.objects.create(meter_id="VSF-NOTIF-1", sector=sector, subscriber_phone="0993456789",
                                          subscriber_email="abonne@example.com", balance_kwh=Decimal("3"))

    def test_meta_template_parameter_has_no_newline_and_latest_api_version(self):
        with patch.dict(os.environ, META, clear=False), \
                patch.object(notifications, "_post", return_value=(200, {"messages": [{"id": "wamid.ABC"}]})) as post:
            results = notifications.send_notification(self.meter, "Sujet", "Bonjour,\nCrédit sous 10 %\n\tRechargez")
        self.assertEqual(results["whatsapp"], "sent")
        url, _, raw = post.call_args.args
        self.assertIn("/v26.0/1234/messages", url)
        parameter = json.loads(raw)["template"]["components"][0]["parameters"][0]["text"]
        self.assertNotIn("\n", parameter)
        self.assertNotIn("\t", parameter)
        log = NotificationLog.objects.get(channel="whatsapp")
        self.assertEqual((log.status, log.provider, log.provider_message_id), ("SENT", "meta", "wamid.ABC"))

    def test_twilio_content_template_and_messaging_service(self):
        env = {**TWILIO, "TWILIO_WHATSAPP_CONTENT_SID": "HX123", "TWILIO_MESSAGING_SERVICE_SID": "MG456"}
        with patch.dict(os.environ, env, clear=False), \
                patch.object(notifications, "_post", return_value=(201, {"sid": "SM1"})) as post:
            notifications.send_notification(self.meter, "Sujet", "Ligne 1\nLigne 2")
        sent = [form(call) for call in post.call_args_list]
        whatsapp = next(item for item in sent if item["To"].startswith("whatsapp:"))
        self.assertEqual(whatsapp["ContentSid"], "HX123")
        self.assertEqual(json.loads(whatsapp["ContentVariables"]), {"1": "Ligne 1 · Ligne 2"})
        self.assertNotIn("Body", whatsapp)
        sms = next(item for item in sent if not item["To"].startswith("whatsapp:"))
        self.assertEqual(sms["MessagingServiceSid"], "MG456")

    def test_transient_error_is_retried_then_permanent_error_is_reported(self):
        with patch.dict(os.environ, {**TWILIO, "TWILIO_WHATSAPP_FROM": ""}, clear=False), \
                patch.object(notifications, "_post", side_effect=[(503, {}), (201, {"sid": "SM9"})]) as post:
            results = notifications.send_notification(self.meter, "Sujet", "Texte")
        self.assertEqual(results["sms"], "sent")
        self.assertEqual(post.call_count, 2)
        self.assertEqual(NotificationLog.objects.get(channel="sms").attempts, 2)
        with patch.dict(os.environ, {**TWILIO, "TWILIO_WHATSAPP_FROM": ""}, clear=False), \
                patch.object(notifications, "_post", return_value=(400, {"message": "Invalid 'To'"})) as post:
            results = notifications.send_notification(self.meter, "Sujet", "Texte")
        self.assertEqual(post.call_count, 1)  # erreur définitive : pas de nouvelle tentative
        self.assertTrue(results["sms"].startswith("error: Twilio HTTP 400"))
        self.assertEqual(NotificationLog.objects.filter(status="FAILED").count(), 1)

    @override_settings(EMAIL_HOST_USER="alertes@gmail.com", EMAIL_HOST_PASSWORD="app-password")
    def test_alert_preferences_are_respected_but_tokens_always_sent(self):
        Subscriber.objects.create(meter=self.meter, meter_code="1" * 20, last_name="KAMBALE", first_name="Amani",
                                  whatsapp_phone="+243993456789", email_alerts_enabled=False,
                                  whatsapp_alerts_enabled=False)
        self.meter.refresh_from_db()
        with patch.dict(os.environ, TWILIO, clear=False), \
                patch.object(notifications, "_post", return_value=(201, {"sid": "SM1"})):
            alert = notifications.send_notification(self.meter, "Alerte", "Crédit bas", respect_preferences=True)
            self.assertEqual((alert["email"], alert["whatsapp"], alert["sms"]), ("disabled", "disabled", "sent"))
            self.assertEqual(len(mail.outbox), 0)
            token = notifications.send_notification(self.meter, "Token", "1234-5678", purpose="TOKEN")
        self.assertEqual(token["email"], "sent")
        self.assertEqual(len(mail.outbox), 1)
        self.assertTrue(mail.outbox[0].extra_headers["Message-ID"].startswith("<"))


class TestAlertCommandTests(TestCase):
    """`send_test_notification --meter` : alerte d'essai par le chemin réel, numéros masqués."""

    def setUp(self):
        sector = Sector.objects.create(name="Himbi", territory="Goma")
        self.meter = Meter.objects.create(meter_id="VSF-NOTIF-2", sector=sector, subscriber_phone="0993456789",
                                          subscriber_email="", balance_kwh=Decimal("3"))

    def run_command(self):
        from io import StringIO

        from django.core.management import call_command
        out = StringIO()
        call_command("send_test_notification", "--meter", "VSF-NOTIF-2", stdout=out)
        return out.getvalue()

    def test_sandbox_whatsapp_alert_goes_to_the_subscriber_number(self):
        with patch.dict(os.environ, TWILIO, clear=False), \
                patch.object(notifications, "_post", return_value=(201, {"sid": "SM1"})) as post:
            output = self.run_command()
        sent = [form(call) for call in post.call_args_list]
        whatsapp = [fields for fields in sent if fields["To"].startswith("whatsapp:")]
        self.assertEqual(whatsapp[0]["To"], "whatsapp:+243993456789")
        self.assertEqual(whatsapp[0]["From"], "whatsapp:+14155238886")
        self.assertIn("crédit est descendu à 10 %", whatsapp[0]["Body"])
        self.assertIn("whatsapp", output)
        self.assertIn("…6789", output)
        self.assertNotIn("993456789", output)  # numéro complet jamais affiché

    def test_unconfigured_channels_are_reported(self):
        with patch.dict(os.environ, NO_PROVIDER, clear=False), \
                override_settings(EMAIL_HOST_USER="", EMAIL_HOST_PASSWORD=""):
            output = self.run_command()
        self.assertEqual(output.count("non configuré"), 3)


class ResellerNotificationTests(TestCase):
    def test_reseller_is_notified_of_the_admin_decision(self):
        reseller = Reseller.objects.get(is_demo=True)
        reseller.status = Reseller.STATUS_PENDING
        reseller.save()
        admin = get_user_model().objects.create_user("admin-test", password="x", is_staff=True)
        client = APIClient()
        client.force_authenticate(admin)
        with patch.dict(os.environ, {**TWILIO, "TWILIO_WHATSAPP_FROM": ""}, clear=False), \
                patch.object(notifications, "_post", return_value=(201, {"sid": "SM7"})) as post:
            response = client.post(f"/api/admin/resellers/{reseller.pk}/review/", {"action": "approve"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertIn("agréé", form(post.call_args)["Body"])
        log = NotificationLog.objects.get(reseller=reseller)
        self.assertEqual((log.purpose, log.status), ("REVENDEUR", "SENT"))
        journal = client.get("/api/admin/notifications/")
        self.assertEqual(journal.status_code, 200)
        self.assertEqual(journal.data["logs"][0]["recipient"], "+243993000111")
        self.assertEqual(APIClient().get("/api/admin/notifications/").status_code, 401)


class DeliveryWebhookTests(TestCase):
    def setUp(self):
        self.log = NotificationLog.objects.create(purpose="ALERTE", channel="whatsapp", provider="meta",
                                                  recipient="+243858862021", status="SENT", provider_message_id="wamid.X1")

    def meta_post(self, payload, secret="app-secret", signature=None):
        import hashlib
        import hmac as hmac_mod
        raw = json.dumps(payload).encode()
        signature = signature or "sha256=" + hmac_mod.new(secret.encode(), raw, hashlib.sha256).hexdigest()
        with patch.dict(os.environ, {"WHATSAPP_APP_SECRET": "app-secret"}, clear=False):
            return self.client.post("/api/webhooks/whatsapp/", raw, content_type="application/json",
                                    HTTP_X_HUB_SIGNATURE_256=signature)

    def status_payload(self, state, **extra):
        return {"entry": [{"changes": [{"value": {"statuses": [{"id": "wamid.X1", "status": state, **extra}]}}]}]}

    def test_meta_verification_and_signed_statuses(self):
        with patch.dict(os.environ, {"WHATSAPP_VERIFY_TOKEN": "verif-123"}, clear=False):
            ok = self.client.get("/api/webhooks/whatsapp/", {"hub.mode": "subscribe", "hub.verify_token": "verif-123", "hub.challenge": "42"})
            bad = self.client.get("/api/webhooks/whatsapp/", {"hub.mode": "subscribe", "hub.verify_token": "faux", "hub.challenge": "42"})
        self.assertEqual((ok.status_code, ok.content), (200, b"42"))
        self.assertEqual(bad.status_code, 403)
        self.assertEqual(self.meta_post(self.status_payload("delivered")).status_code, 200)
        self.assertEqual(self.meta_post(self.status_payload("read")).status_code, 200)
        self.meta_post(self.status_payload("delivered"))  # accusé en retard : n'écrase pas « read »
        self.log.refresh_from_db()
        self.assertEqual(self.log.delivery_status, "read")

    def test_unsigned_or_forged_meta_post_is_rejected(self):
        response = self.meta_post(self.status_payload("failed"), signature="sha256=faux")
        self.assertEqual(response.status_code, 403)
        self.log.refresh_from_db()
        self.assertEqual(self.log.delivery_status, "")

    def test_twilio_status_callback_signature(self):
        import base64
        import hashlib
        import hmac as hmac_mod
        self.log.provider_message_id = "SM42"
        self.log.save()
        url = "http://testserver/api/webhooks/twilio/status/"
        params = {"MessageSid": "SM42", "MessageStatus": "undelivered", "ErrorCode": "63016"}
        data = url + "".join(f"{k}{params[k]}" for k in sorted(params))
        signature = base64.b64encode(hmac_mod.new(b"tw-token", data.encode(), hashlib.sha1).digest()).decode()
        with patch.dict(os.environ, {"TWILIO_AUTH_TOKEN": "tw-token", "TWILIO_STATUS_CALLBACK_URL": ""}, clear=False):
            forged = self.client.post("/api/webhooks/twilio/status/", params, HTTP_X_TWILIO_SIGNATURE="faux")
            genuine = self.client.post("/api/webhooks/twilio/status/", params, HTTP_X_TWILIO_SIGNATURE=signature)
        self.assertEqual((forged.status_code, genuine.status_code), (403, 200))
        self.log.refresh_from_db()
        self.assertEqual((self.log.delivery_status, self.log.delivery_error), ("undelivered", "code 63016"))
        self.assertIn("24 h", notifications.explain_error("Twilio HTTP 400 : code 63016"))

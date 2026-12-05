"""Code de recharge à 20 chiffres, saisi au clavier numérique du compteur."""
import base64
from decimal import Decimal
from unittest.mock import patch

from django.core.cache import cache
from django.test import SimpleTestCase

from . import keypad_token
from .models import ManualToken, Meter, Recharge, Sector
from .services import canonical_json, issue_manual_token, meter_token_key, parse_manual_token
from .tests_security import SecurityBaseTest

KEY = keypad_token.meter_key("cle-des-tokens-du-serveur", "VSF-000001")


class KeypadTokenFormatTests(SimpleTestCase):
    """Le module que le firmware embarquerait : aucun accès à la base."""

    def test_code_is_20_digits_and_round_trips_to_the_watt_hour(self):
        for sequence, energy in [(1, Decimal("0.001")), (2, Decimal("2")), (3, Decimal("0.493")),
                                 (262143, Decimal("2000")), (77, Decimal("2097.151"))]:
            code = keypad_token.encode(KEY, sequence, energy)
            self.assertRegex(code, r"^\d{20}$")
            self.assertEqual(keypad_token.decode(KEY, code), (sequence, energy))

    def test_spaces_and_dashes_typed_by_the_user_are_ignored(self):
        code = keypad_token.encode(KEY, 5, Decimal("2"))
        self.assertEqual(keypad_token.group(code).count(" "), 4)               # « 1234 5678 9012 3456 7890 »
        self.assertEqual(keypad_token.decode(KEY, keypad_token.group(code)), (5, Decimal("2")))
        self.assertEqual(keypad_token.decode(KEY, code[:10] + "-" + code[10:]), (5, Decimal("2")))

    def test_successive_codes_do_not_reveal_sequence_or_energy(self):
        first, second = keypad_token.encode(KEY, 1, Decimal("2")), keypad_token.encode(KEY, 2, Decimal("2"))
        self.assertGreaterEqual(sum(a != b for a, b in zip(first, second, strict=True)), 10)

    def test_every_single_digit_typo_is_refused(self):
        code = keypad_token.encode(KEY, 9, Decimal("8"))
        for position in range(20):
            for delta in range(1, 10):
                typo = code[:position] + str((int(code[position]) + delta) % 10) + code[position + 1:]
                with self.assertRaises(keypad_token.KeypadTokenError):
                    keypad_token.decode(KEY, typo)

    def test_a_code_made_for_one_meter_is_refused_by_another(self):
        code = keypad_token.encode(KEY, 1, Decimal("2"))
        other = keypad_token.meter_key("cle-des-tokens-du-serveur", "VSF-000002")
        with self.assertRaises(keypad_token.KeypadTokenError):
            keypad_token.decode(other, code)

    def test_wrong_length_and_out_of_range_values_are_refused(self):
        for bad in ("", "1234", "1" * 19, "1" * 21, "99999999999999999999"):
            with self.assertRaises(keypad_token.KeypadTokenError):
                keypad_token.decode(KEY, bad)
        with self.assertRaises(keypad_token.KeypadTokenError):
            keypad_token.encode(KEY, 262144, Decimal("1"))
        with self.assertRaises(keypad_token.KeypadTokenError):
            keypad_token.encode(KEY, 1, Decimal("2097.152"))


class KeypadEntryTests(SecurityBaseTest):
    """Saisie au clavier côté serveur : clé du compteur, anti-rejeu, blocage après 5 erreurs."""

    def setUp(self):
        super().setUp()
        cache.clear()

    def type_code(self, code):
        return self.client.post("/api/recharges/manual/apply/", {"token": code}, format="json")

    def test_reseller_style_code_credits_once_even_typed_with_spaces(self):
        token, _ = issue_manual_token(self.meter, Decimal("2"))
        self.assertEqual(ManualToken.objects.get(token=token).energy_kwh, Decimal("2"))
        response = self.type_code(keypad_token.group(token))
        self.assertEqual(response.status_code, 202, response.data)
        self.meter.refresh_from_db()
        self.assertAlmostEqual(float(self.meter.balance_kwh), 18.42 + 2, places=3)
        self.assertEqual(self.type_code(token).status_code, 409)                     # anti-rejeu

    def test_code_of_another_meter_is_refused(self):
        other = Meter.objects.create(meter_id="VSF-000002", sector=Sector.objects.first(), subscriber_code="2" * 20)
        token, _ = issue_manual_token(other, Decimal("2"))
        response = self.type_code(token)
        self.assertEqual((response.status_code, response.data["detail"]),
                         (400, "Code de recharge invalide pour ce compteur."))
        self.meter.refresh_from_db()
        self.assertAlmostEqual(float(self.meter.balance_kwh), 18.42, places=3)

    def test_keypad_locks_after_five_wrong_codes_even_for_a_good_one(self):
        good, _ = issue_manual_token(self.meter, Decimal("2"))
        for attempt in range(5):
            wrong = self.type_code(f"{attempt:020d}")
            self.assertEqual(wrong.status_code, 400)
        self.assertEqual(wrong.data["remaining_attempts"], 0)
        locked = self.type_code(good)
        self.assertEqual((locked.status_code, locked.data["code"]), (429, "keypad_locked"))
        cache.clear()                                                                   # 15 min plus tard
        self.assertEqual(self.type_code(good).status_code, 202)

    def test_a_valid_code_never_issued_by_the_server_is_refused(self):
        forged = keypad_token.encode(meter_token_key(self.meter), 500, Decimal("50"))
        self.assertEqual(self.type_code(forged).status_code, 409)

    def test_tokens_sold_before_1_1_0_in_the_old_format_still_work(self):
        import hashlib
        import hmac
        from django.utils import timezone

        from .services import _token_secret

        payload = {"meter_id": self.meter.meter_id, "energy_kwh": 1.0, "sequence": 1,
                   "issued_at": timezone.now().isoformat()}
        body = base64.urlsafe_b64encode(canonical_json(payload)).decode("ascii").rstrip("=")
        legacy = f"VSE.{body}.{hmac.new(_token_secret().encode(), body.encode(), hashlib.sha256).hexdigest()}"
        ManualToken.objects.create(meter=self.meter, token=legacy, sequence=1, energy_kwh=Decimal("1"),
                                   issued_at=timezone.now())
        self.assertEqual(self.type_code(legacy).status_code, 202)
        self.assertEqual(Recharge.objects.filter(meter=self.meter, source="SAISIE_MANUELLE").count(), 1)

    def test_payment_backup_code_is_20_digits(self):
        recharge = Recharge.objects.create(meter=self.meter, source="APP_PAIEMENT", energy_kwh=Decimal("2"),
                                           status="PENDING", provider_reference="ref-1", amount=5000, currency="CDF")
        from .services import complete_pending_recharge

        with patch("energy.notifications.send_notification", return_value={}) as send, \
                self.captureOnCommitCallbacks(execute=True):
            complete_pending_recharge(recharge)
        code = ManualToken.objects.get(recharge=recharge).token
        self.assertRegex(code, r"^\d{20}$")
        self.assertIn(keypad_token.group(code), send.call_args.args[2])               # lisible : groupes de 4
        self.assertEqual(parse_manual_token(code, self.meter)[0]["energy_kwh"], 2.0)

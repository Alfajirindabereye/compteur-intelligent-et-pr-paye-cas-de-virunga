"""Tests de l'espace revendeur.

- inscription multipart : document de commerce obligatoire (vrai PDF/JPEG/PNG),
  photo d'emplacement et GPS facultatifs, statut « en attente » ;
- connexion nom + prénom + code secret, cookie séparé de l'abonné ;
- vente interdite tant que Virunga n'a pas agréé le revendeur ;
- vente : token signé valable, utilisable une seule fois par l'abonné ;
- administration : agrément, motif obligatoire pour suspendre, pièces privées.
"""
import shutil
import tempfile

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from .models import Meter, Recharge, Reseller, ResellerSale, Sector, Subscriber

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
METER_CODE = "55556666777788889999"
SECRET = "Bou#2026"


def registration(**overrides):
    data = {
        "last_name": "Mumbere", "middle_name": "", "first_name": "Furaha",
        "phone": "0993 222 333", "business_name": "Boutique Furaha",
        "business_doc_type": "RCCM", "business_doc_number": "CD/GOM/RCCM/25-B-777",
        "business_doc_file": SimpleUploadedFile("rccm.pdf", PDF, content_type="application/pdf"),
        "shop_city": "Goma", "shop_locality": "Katindo", "shop_avenue": "Mapendo", "shop_number": "8",
        "sales_zone": "Katindo et Mabanga Sud", "secret_code": SECRET,
    }
    data.update(overrides)
    return {key: value for key, value in data.items() if value is not None}


class ResellerTests(TestCase):
    def setUp(self):
        cache.clear()
        self.media = tempfile.mkdtemp()
        self.override = override_settings(MEDIA_ROOT=self.media)
        self.override.enable()
        self.client = APIClient()
        self.sector = Sector.objects.create(name="Goma — Katindo", territory="Goma")
        self.meter = Meter.objects.create(meter_id="VSF-REV-001", sector=self.sector, subscriber_code=METER_CODE,
                                          owner_open_id="meter-VSF-REV-001", balance_kwh=2)
        Subscriber.objects.create(meter=self.meter, meter_code=METER_CODE, last_name="Kambale", first_name="Amani",
                                  whatsapp_phone="+243990000001", city="Goma", locality="Katindo")

    def tearDown(self):
        self.override.disable()
        shutil.rmtree(self.media, ignore_errors=True)

    def register(self, **overrides):
        return self.client.post("/api/auth/reseller/register/", registration(**overrides), format="multipart")

    def approve(self, reseller):
        reseller.status = Reseller.STATUS_APPROVED
        reseller.save()

    def test_registration_is_pending_and_opens_a_reseller_session(self):
        response = self.register(latitude="-1.6792", longitude="29.2228",
                                 location_photo=SimpleUploadedFile("boutique.png", PNG, content_type="image/png"))
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["reseller"]["status"], "PENDING")
        self.assertFalse(response.data["reseller"]["can_sell"])
        self.assertIn("vse_reseller_refresh", response.cookies)
        reseller = Reseller.objects.get(is_demo=False)
        self.assertTrue(reseller.reseller_code.startswith("REV-"))
        self.assertEqual(reseller.phone, "+243993222333")
        self.assertTrue(reseller.business_doc_file.name.endswith(".pdf"))
        self.assertNotIn("rccm", reseller.business_doc_file.name)  # nom de fichier aléatoire
        self.assertTrue(reseller.location_photo.name.endswith(".png"))
        self.assertAlmostEqual(float(reseller.latitude), -1.6792)
        self.assertNotIn(SECRET, reseller.secret_hash)

    def test_optional_fields_can_be_omitted_but_the_document_cannot(self):
        ok = self.register(shop_locality="", shop_avenue="", shop_number="", latitude="", longitude="")
        self.assertEqual(ok.status_code, 201, ok.data)
        cache.clear()
        missing = self.register(business_doc_file=None, phone="0993 222 444", first_name="Autre")
        self.assertEqual(missing.status_code, 400)
        self.assertIn("business_doc_file", missing.data)
        cache.clear()
        fake = self.register(business_doc_file=SimpleUploadedFile("doc.pdf", b"MZ executable", content_type="application/pdf"),
                             phone="0993 222 555", first_name="Autre")
        self.assertEqual(fake.status_code, 400)
        for field in ("business_name", "business_doc_number", "shop_city", "sales_zone"):
            cache.clear()
            self.assertEqual(self.register(**{field: ""}, phone="0993 222 666").status_code, 400, field)

    def test_login_with_names_and_secret_then_session_refresh(self):
        self.register()
        login = APIClient().post("/api/auth/reseller/login/",
                                 {"last_name": "MUMBERE", "first_name": "furaha", "secret_code": SECRET}, format="json")
        self.assertEqual(login.status_code, 200)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {login.data['access_token']}")
        me = client.get("/api/reseller/me/")
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.data["reseller"]["business_name"], "Boutique Furaha")
        # Un revendeur n'a pas accès aux données d'un abonné.
        self.assertEqual(client.get("/api/dashboard/").status_code, 403)
        # Le cookie abonné ne rouvre pas une session revendeur (et inversement).
        refresh = APIClient()
        refresh.cookies["vse_reseller_refresh"] = login.cookies["vse_reseller_refresh"].value
        self.assertEqual(refresh.post("/api/auth/reseller/refresh/", {}, format="json").status_code, 200)
        cross = APIClient().post("/api/auth/token/refresh/",
                                 {"refresh_token": login.cookies["vse_reseller_refresh"].value}, format="json")
        self.assertEqual(cross.status_code, 401)
        wrong = APIClient().post("/api/auth/reseller/login/",
                                 {"last_name": "Mumbere", "first_name": "Furaha", "secret_code": "Bad#0000"}, format="json")
        self.assertEqual(wrong.status_code, 401)
        self.assertEqual(wrong.data["detail"], "Identifiants incorrects.")
        self.assertNotIn("remaining_attempts", wrong.data)

    def test_pending_reseller_cannot_sell(self):
        response = self.register()
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access_token']}")
        sale = client.post("/api/reseller/sales/", {"secret_code": SECRET, "meter_code": METER_CODE, "amount_cdf": 5000}, format="json")
        self.assertEqual(sale.status_code, 403)
        self.assertEqual(sale.data["code"], "reseller_not_approved")
        self.assertFalse(ResellerSale.objects.exists())

    def test_approved_reseller_sells_a_token_the_subscriber_redeems_once(self):
        response = self.register()
        self.approve(Reseller.objects.get(is_demo=False))
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access_token']}")
        lookup = client.get(f"/api/reseller/meters/{METER_CODE}/")
        self.assertEqual(lookup.status_code, 200)
        self.assertEqual(lookup.data["holder"], "A. KAMBALE")
        self.assertEqual(client.get("/api/reseller/meters/00000000000000000000/").status_code, 404)

        sale = client.post("/api/reseller/sales/", {"secret_code": SECRET, "meter_code": METER_CODE, "amount_cdf": 5000,
                                                    "customer_phone": "0970 555 444"}, format="json")
        self.assertEqual(sale.status_code, 201, sale.data)
        self.assertEqual(sale.data["energy_kwh"], 8.0)  # 5000 CDF / 625 CDF par kWh
        self.assertRegex(sale.data["token"], r"^\d{20}$")
        self.assertEqual(sale.data["stats"]["today_count"], 1)
        self.assertEqual(sale.data["stats"]["today_amount_cdf"], 5000)

        # L'abonné saisit le token : crédit appliqué une seule fois.
        subscriber = APIClient()
        subscriber.force_authenticate(User.objects.create_user(username="meter-VSF-REV-001"))
        applied = subscriber.post("/api/recharges/manual/apply/", {"token": sale.data["token"]}, format="json")
        self.assertEqual(applied.status_code, 202, applied.data)
        self.assertEqual(Recharge.objects.get(meter=self.meter).source, "SAISIE_MANUELLE")
        replay = subscriber.post("/api/recharges/manual/apply/", {"token": sale.data["token"]}, format="json")
        self.assertEqual(replay.status_code, 409)
        history = client.get("/api/reseller/sales/")
        self.assertTrue(history.data["sales"][0]["token_used"])

        too_small = client.post("/api/reseller/sales/", {"secret_code": SECRET, "meter_code": METER_CODE, "amount_cdf": 100}, format="json")
        self.assertEqual(too_small.status_code, 400)

    def test_admin_reviews_resellers_and_alone_can_open_documents(self):
        self.register()
        reseller = Reseller.objects.get(is_demo=False)
        admin = User.objects.create_user(username="admin", password="x", is_staff=True)
        staff = APIClient()
        staff.force_authenticate(admin)
        listing = staff.get("/api/admin/resellers/")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.data["resellers"][0]["reseller_code"], reseller.reseller_code)
        document = staff.get(f"/api/admin/resellers/{reseller.id}/files/document/")
        self.assertEqual(document.status_code, 200)
        self.assertEqual(b"".join(document.streaming_content), PDF)
        self.assertEqual(staff.get(f"/api/admin/resellers/{reseller.id}/files/photo/").status_code, 404)

        no_reason = staff.post(f"/api/admin/resellers/{reseller.id}/review/", {"action": "suspend"}, format="json")
        self.assertEqual(no_reason.status_code, 400)
        approved = staff.post(f"/api/admin/resellers/{reseller.id}/review/", {"action": "approve"}, format="json")
        self.assertEqual(approved.status_code, 200)
        self.assertTrue(approved.data["can_sell"])

        # Un non-administrateur (abonné ou revendeur) ne voit ni la liste ni les pièces.
        outsider = APIClient()
        outsider.force_authenticate(User.objects.get(username=reseller.username))
        self.assertEqual(outsider.get("/api/admin/resellers/").status_code, 403)
        self.assertEqual(outsider.get(f"/api/admin/resellers/{reseller.id}/files/document/").status_code, 403)

    # --- Sécurisation de la vente (session ouverte ne suffit pas) -------------------------
    def approved_client(self):
        response = self.register()
        self.approve(Reseller.objects.get(is_demo=False))
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access_token']}")
        return client

    def test_sale_requires_the_secret_code_and_locks_after_five_errors(self):
        client = self.approved_client()
        sale = {"meter_code": METER_CODE, "amount_cdf": 5000, "send_whatsapp": False}
        missing = client.post("/api/reseller/sales/", sale, format="json")
        self.assertEqual(missing.status_code, 400)
        self.assertIn("secret_code", missing.data)
        for attempt in range(4):
            wrong = client.post("/api/reseller/sales/", {**sale, "secret_code": "Bad#0000"}, format="json")
            self.assertEqual(wrong.status_code, 401)
            self.assertEqual(wrong.data["remaining_attempts"], 4 - attempt)
        locked = client.post("/api/reseller/sales/", {**sale, "secret_code": "Bad#0000"}, format="json")
        self.assertEqual(locked.status_code, 423)
        # Même le bon code est refusé pendant le blocage ; aucune vente, aucun token émis.
        self.assertEqual(client.post("/api/reseller/sales/", {**sale, "secret_code": SECRET}, format="json").status_code, 423)
        self.assertFalse(ResellerSale.objects.exists())

    def test_history_hides_tokens_already_typed_on_the_meter(self):
        client = self.approved_client()
        sold = client.post("/api/reseller/sales/", {"meter_code": METER_CODE, "amount_cdf": 5000,
                                                    "send_whatsapp": False, "secret_code": SECRET}, format="json")
        self.assertEqual(sold.status_code, 201, sold.data)
        self.assertIn("token", sold.data)
        self.assertIn("token", client.get("/api/reseller/sales/").data["sales"][0])  # pas encore utilisé
        from django.utils import timezone
        record = ResellerSale.objects.get().manual_token
        record.used_at = timezone.now()
        record.save(update_fields=["used_at"])
        row = client.get("/api/reseller/sales/").data["sales"][0]
        self.assertTrue(row["token_used"])
        self.assertNotIn("token", row)

    def test_meter_lookup_is_rate_limited(self):
        client = self.approved_client()
        statuses = [client.get(f"/api/reseller/meters/{METER_CODE}/").status_code for _ in range(31)]
        self.assertEqual(statuses[:30], [200] * 30)
        self.assertEqual(statuses[30], 429)

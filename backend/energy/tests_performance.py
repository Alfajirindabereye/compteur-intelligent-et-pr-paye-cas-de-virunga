"""Performance (audit du 4 décembre 2026).

- séries de consommation : agrégées par la base (≤ 2 relevés par heure) avec un résultat
  IDENTIQUE au calcul sur tous les relevés ;
- nombre de requêtes SQL du tableau de bord indépendant du volume de télémétrie ;
- pagination bornée et stable des listes qui grandissent sans limite ;
- envois aux prestataires hors du chemin de la réponse HTTP.
"""
import uuid
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from .consumption import daily_series, hourly_readings, hourly_series, weekly_consumption_breakdown
from .models import NewsArticle, NotificationLog, Telemetry
from .assistant import _average_daily_kwh, _peak_hour
from .services import _consumption_last_24h, consumption_between
from .tests_api import ApiTestBase


def add_readings(meter, count, step_seconds=300, start=None, kwh_step=0.02):
    """Relevés cumulés réguliers (énergie croissante), en une seule insertion groupée."""
    start = start or timezone.now() - timedelta(seconds=step_seconds * count)
    Telemetry.objects.bulk_create([
        Telemetry(meter=meter, message_id=str(uuid.uuid4()), applied_at=start + timedelta(seconds=step_seconds * index),
                  voltage_v=220, current_a=1, power_w=220, energy_kwh=Decimal("100") + Decimal(str(kwh_step)) * index,
                  balance_kwh=Decimal("10"), relay_status="ON", signal_gsm=70)
        for index in range(count)
    ])


class AggregatedSeriesTests(ApiTestBase):
    def setUp(self):
        super().setUp()
        # 3 jours toutes les 5 min, avec un trou de 4 h pour vérifier la répartition « estimated ».
        add_readings(self.meter, 600, start=timezone.now() - timedelta(days=3))
        Telemetry.objects.filter(meter=self.meter, applied_at__gte=timezone.now() - timedelta(hours=30),
                                 applied_at__lt=timezone.now() - timedelta(hours=26)).delete()

    def test_series_from_the_hourly_summary_equal_the_full_computation(self):
        since = timezone.now() - timedelta(days=3, hours=1)
        queryset = self.meter.telemetry.filter(applied_at__gte=since)
        full = list(queryset.order_by("applied_at"))
        summary = hourly_readings(queryset)
        self.assertLess(len(summary), len(full) / 5)
        self.assertEqual(hourly_series(summary, start=since), hourly_series(full, start=since))
        today = timezone.localdate()
        self.assertEqual(daily_series(summary, today - timedelta(days=3), today),
                         daily_series(full, today - timedelta(days=3), today))
        self.assertEqual(weekly_consumption_breakdown(summary), weekly_consumption_breakdown(full))

    def test_service_aggregates_match_the_readings(self):
        values = [float(v) for v in self.meter.telemetry.filter(applied_at__gte=timezone.now() - timedelta(hours=24))
                  .order_by("applied_at").values_list("energy_kwh", flat=True)]
        self.assertAlmostEqual(float(_consumption_last_24h(self.meter)), values[-1] - values[0], places=3)
        self.assertIsNotNone(_average_daily_kwh(self.meter))
        self.assertIsNotNone(_peak_hour(self.meter))
        start = timezone.now() - timedelta(hours=6)
        before = float(self.meter.telemetry.filter(applied_at__lt=start).order_by("-applied_at").first().energy_kwh)
        last = float(self.meter.telemetry.order_by("-applied_at").first().energy_kwh)
        self.assertAlmostEqual(consumption_between(self.meter, start), last - before, places=3)


class QueryCountTests(ApiTestBase):
    def count_dashboard_queries(self):
        with CaptureQueriesContext(connection) as queries:
            self.assertEqual(self.subscriber.get("/api/dashboard/").status_code, 200)
        return len(queries)

    def test_dashboard_queries_do_not_grow_with_telemetry(self):
        add_readings(self.meter, 50)
        self.count_dashboard_queries()  # premier appel : remplit les caches (crédit de référence, balayage)
        small = self.count_dashboard_queries()
        add_readings(self.meter, 2000, start=timezone.now() - timedelta(days=6))
        self.count_dashboard_queries()
        self.assertEqual(self.count_dashboard_queries(), small)


class PaginationTests(ApiTestBase):
    def test_notification_log_is_paginated_without_gaps(self):
        NotificationLog.objects.bulk_create([
            NotificationLog(purpose="ESSAI", channel="email", provider="smtp", recipient=f"a{i}@exemple.cd", status="SENT")
            for i in range(25)
        ])
        first = self.admin.get("/api/admin/notifications/?page=1&page_size=10").json()
        second = self.admin.get("/api/admin/notifications/?page=2&page_size=10").json()
        last = self.admin.get("/api/admin/notifications/?page=3&page_size=10").json()
        self.assertEqual(first["pagination"], {"page": 1, "page_size": 10, "count": 25, "pages": 3,
                                               "has_next": True, "has_previous": False})
        ids = [log["id"] for page in (first, second, last) for log in page["logs"]]
        self.assertEqual(len(ids), 25)
        self.assertEqual(len(set(ids)), 25)  # aucune ligne répétée ni oubliée

    def test_page_size_is_bounded_and_validated(self):
        self.assertEqual(self.admin.get("/api/admin/notifications/?page_size=5000").status_code, 400)
        self.assertEqual(self.admin.get("/api/admin/notifications/?page=0").status_code, 400)
        self.assertEqual(self.admin.get("/api/admin/notifications/?page=abc").status_code, 400)

    def test_list_endpoints_expose_pagination(self):
        self.assertIn("pagination", self.reseller_client.get("/api/reseller/sales/").json())
        resellers = self.admin.get("/api/admin/resellers/").json()
        self.assertIn("pagination", resellers)
        self.assertIn("pagination", self.admin.get("/api/admin/broadcasts/").json())

    def test_news_is_paginated(self):
        NewsArticle.objects.bulk_create([
            NewsArticle(title=f"Article {i}", summary="Résumé", is_published=True, published_at=timezone.now())
            for i in range(25)
        ])
        body = self.client.get("/api/news/").json()
        self.assertEqual(body["count"], 25)
        self.assertEqual(len(body["results"]), 20)
        self.assertIsNotNone(body["next"])


class BackgroundDeliveryTests(ApiTestBase):
    def test_customer_whatsapp_does_not_block_the_sale(self):
        calls = []
        with patch("energy.resellers.configured_channels", return_value={"whatsapp": True, "email": False, "sms": False}), \
                patch("energy.resellers.run_in_background", side_effect=lambda fn, *a, **k: calls.append(fn.__name__)):
            response = self.reseller_client.post("/api/reseller/sales/", {
                "meter_code": self.meter.subscriber_code, "amount_cdf": 5000,
                "customer_phone": "0970111222", "send_whatsapp": True, "secret_code": "Rev#2026",
            }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["delivery"]["customer"], "queued")
        self.assertIn("send_whatsapp_to", calls)

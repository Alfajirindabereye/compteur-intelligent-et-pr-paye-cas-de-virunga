import re
from pathlib import Path

from django.conf import settings
from django.contrib import admin
from django.http import FileResponse, Http404, HttpResponse
from django.urls import include, path, re_path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from rest_framework.routers import DefaultRouter

from energy.views import (
    AdminLoginView,
    AdminLogoutView,
    AdminRefreshView,
    SubscriberCodeForgotView,
    SubscriberCodeResetView,
    AlertAcknowledgeView,
    NotificationTestView,
    SubscriberProfileView,
    AdminOverviewView,
    AssistantView,
    BudgetView,
    ConsumptionView,
    DashboardViewSet,
    DeviceListView,
    EnergyPlanViewSet,
    FlutterwaveRedirectView,
    FlutterwaveWebhookView,
    ManualTokenApplyView,
    ManualTokenIssueView,
    NewsViewSet,
    PawaPayCallbackView,
    PawaPayDepositStatusView,
    PaymentInitiateView,
    ReceiptView,
    RelayCommandView,
    SubscriberLoginView,
    SubscriberRegisterView,
    SubscriberLogoutView,
    TelemetryBatchIngestView,
    TelemetryIngestView,
    TokenRefreshView,
)

from energy import admin_ai, openapi  # noqa: F401  (openapi : documentation des vues)
from energy.delivery_webhooks import meta_whatsapp_webhook, twilio_status_webhook
from energy.health import AdminNotificationLogView, HealthView
from energy.broadcasts import (
    AdminBroadcastActionView,
    AdminBroadcastDetailView,
    AdminBroadcastListView,
    SubscriberBroadcastView,
)
from energy.resellers import (
    AdminResellerFileView,
    AdminResellerListView,
    AdminResellerReviewView,
    ResellerLoginView,
    ResellerLogoutView,
    ResellerMeView,
    ResellerMeterLookupView,
    ResellerRefreshView,
    ResellerRegisterView,
    ResellerSalesView,
)

router = DefaultRouter()
router.register("dashboard", DashboardViewSet, basename="dashboard")
router.register("energy-plans", EnergyPlanViewSet, basename="energy-plan")
router.register("news", NewsViewSet, basename="news")


# Pages publiques proposées aux moteurs de recherche. Les espaces d'administration
# n'y figurent volontairement pas : ni dans le plan du site, ni dans robots.txt (y écrire
# leur adresse la révélerait). Ils sont protégés par l'en-tête « X-Robots-Tag: noindex,
# nofollow » (energy.security.SecurityHeadersMiddleware).
PUBLIC_PAGES = ("/", "/revendeur")


def robots_txt(request):
    lines = ["User-agent: *", "Disallow: /api/", "Disallow: /ws/", f"Sitemap: {request.build_absolute_uri('/sitemap.xml')}"]
    return HttpResponse("\n".join(lines) + "\n", content_type="text/plain; charset=utf-8")


def sitemap_xml(request):
    urls = "".join(f"<url><loc>{request.build_absolute_uri(page)}</loc></url>" for page in PUBLIC_PAGES)
    body = f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>\n'
    return HttpResponse(body, content_type="application/xml; charset=utf-8")


def frontend_file(request, file_name="index.html"):
    root = (Path(settings.BASE_DIR).parent / "dist" / "public").resolve()
    target = (root / file_name).resolve()
    if root not in target.parents and target != root:
        raise Http404
    if not target.exists() or not target.is_file():
        target = root / "index.html"
    if not target.exists():
        raise Http404
    return FileResponse(target.open("rb"))


urlpatterns = [
    path("api/health/", HealthView.as_view(), name="health"),
    path("api/admin/notifications/", AdminNotificationLogView.as_view(), name="admin-notifications"),
    path("api/webhooks/whatsapp/", meta_whatsapp_webhook, name="webhook-whatsapp"),
    path("api/webhooks/twilio/status/", twilio_status_webhook, name="webhook-twilio-status"),
    path("api/iot/telemetry", TelemetryIngestView.as_view(), name="iot-telemetry"),
    path("api/iot/telemetry/batch", TelemetryBatchIngestView.as_view(), name="iot-telemetry-batch"),
    path("api/auth/subscriber/login/", SubscriberLoginView.as_view(), name="subscriber-login"),
    path("api/auth/subscriber/register/", SubscriberRegisterView.as_view(), name="subscriber-register"),
    path("api/auth/admin/login/", AdminLoginView.as_view(), name="admin-login"),
    path("api/auth/admin/refresh/", AdminRefreshView.as_view(), name="admin-refresh"),
    path("api/auth/admin/logout/", AdminLogoutView.as_view(), name="admin-logout"),
    path("api/auth/subscriber/code-oublie/", SubscriberCodeForgotView.as_view(), name="subscriber-code-forgot"),
    path("api/auth/subscriber/nouveau-code/", SubscriberCodeResetView.as_view(), name="subscriber-code-reset"),
    path("api/auth/token/refresh/", TokenRefreshView.as_view(), name="token-refresh"),
    path("api/auth/subscriber/logout/", SubscriberLogoutView.as_view(), name="subscriber-logout"),
    path("api/recharges/manual/issue/", ManualTokenIssueView.as_view(), name="manual-token-issue"),
    path("api/recharges/manual/apply/", ManualTokenApplyView.as_view(), name="manual-token-apply"),
    path("api/payments/initiate/", PaymentInitiateView.as_view(), name="payment-initiate"),
    path("api/payments/flutterwave/webhook/", FlutterwaveWebhookView.as_view(), name="flutterwave-webhook"),
    path("api/payments/flutterwave/verify/", FlutterwaveRedirectView.as_view(), name="flutterwave-verify"),
    path("api/payments/pawapay/callback/", PawaPayCallbackView.as_view(), name="pawapay-callback"),
    path("api/payments/pawapay/status/<str:deposit_id>/", PawaPayDepositStatusView.as_view(), name="pawapay-status"),
    path("api/relay/commands/", RelayCommandView.as_view(), name="relay-commands"),
    path("api/assistant/", AssistantView.as_view(), name="assistant"),
    path("api/alerts/<int:alert_id>/ack/", AlertAcknowledgeView.as_view(), name="alert-ack"),
    path("api/profile/", SubscriberProfileView.as_view(), name="profile"),
    path("api/devices/", DeviceListView.as_view(), name="devices"),
    path("api/consumption/", ConsumptionView.as_view(), name="consumption"),
    path("api/notifications/test/", NotificationTestView.as_view(), name="notification-test"),
    path("api/budget/", BudgetView.as_view(), name="budget"),
    path("api/admin/overview/", AdminOverviewView.as_view(), name="admin-overview"),
    # IA de l'administration : lecture seule, l'humain décide (energy/admin_ai.py).
    path("api/admin/ia/a-verifier/", admin_ai.AdminAiReviewView.as_view(), name="admin-ai-review"),
    path("api/admin/ia/prevision/", admin_ai.AdminAiForecastView.as_view(), name="admin-ai-forecast"),
    path("api/admin/ia/resume/", admin_ai.AdminAiSummaryView.as_view(), name="admin-ai-summary"),
    path("api/admin/ia/question/", admin_ai.AdminAiQuestionView.as_view(), name="admin-ai-question"),
    path("api/admin/ia/brouillon/", admin_ai.AdminAiDraftView.as_view(), name="admin-ai-draft"),
    path("api/admin/ia/usage/", admin_ai.AdminAiUsageView.as_view(), name="admin-ai-usage"),
    path("api/admin/broadcasts/", AdminBroadcastListView.as_view(), name="admin-broadcasts"),
    path("api/admin/broadcasts/<int:broadcast_id>/", AdminBroadcastDetailView.as_view(), name="admin-broadcast"),
    path("api/admin/broadcasts/<int:broadcast_id>/action/", AdminBroadcastActionView.as_view(), name="admin-broadcast-action"),
    path("api/broadcasts/", SubscriberBroadcastView.as_view(), name="broadcasts"),
    # Espace revendeur
    path("api/auth/reseller/register/", ResellerRegisterView.as_view(), name="reseller-register"),
    path("api/auth/reseller/login/", ResellerLoginView.as_view(), name="reseller-login"),
    path("api/auth/reseller/refresh/", ResellerRefreshView.as_view(), name="reseller-refresh"),
    path("api/auth/reseller/logout/", ResellerLogoutView.as_view(), name="reseller-logout"),
    path("api/reseller/me/", ResellerMeView.as_view(), name="reseller-me"),
    path("api/reseller/meters/<str:meter_code>/", ResellerMeterLookupView.as_view(), name="reseller-meter-lookup"),
    path("api/reseller/sales/", ResellerSalesView.as_view(), name="reseller-sales"),
    path("api/admin/resellers/", AdminResellerListView.as_view(), name="admin-resellers"),
    path("api/admin/resellers/<int:reseller_id>/review/", AdminResellerReviewView.as_view(), name="admin-reseller-review"),
    path("api/admin/resellers/<int:reseller_id>/files/<str:kind>/", AdminResellerFileView.as_view(), name="admin-reseller-file"),
    path("api/receipts/<int:recharge_id>/", ReceiptView.as_view(), name="receipt"),
    path("api/", include(router.urls)),
    path("robots.txt", robots_txt, name="robots-txt"),
    path("sitemap.xml", sitemap_xml, name="sitemap-xml"),
    # Back-office d'exploitation Django (comptes is_staff), adresse réglable : ADMIN_URL_PATH
    # (défaut « gestion/ »). « /admin » reste l'espace React.
    path(settings.ADMIN_URL_PATH, admin.site.urls),
    re_path(rf"^(?!api/|ws/|{re.escape(settings.ADMIN_URL_PATH)}|static/)(?P<file_name>.*)$", frontend_file, name="frontend"),
]

# Route d'API inconnue ou erreur hors DRF : réponse JSON (et non une page HTML).
handler404 = "energy.exceptions.api_not_found"
handler500 = "energy.exceptions.api_server_error"

if settings.API_DOCS_PUBLIC:
    urlpatterns.insert(0, path("api/schema/", SpectacularAPIView.as_view(), name="api-schema"))
    urlpatterns.insert(1, path("api/docs/", SpectacularSwaggerView.as_view(url_name="api-schema"), name="api-docs"))

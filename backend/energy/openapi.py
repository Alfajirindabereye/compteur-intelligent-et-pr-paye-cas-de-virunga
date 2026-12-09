"""Documentation OpenAPI (``/api/docs/``) : corps attendus, paramètres, rubriques, authentification.

Les vues restent de simples ``APIView`` ; leur documentation est déclarée ici, en un
seul endroit, à partir des MÊMES serializers que ceux qui valident les requêtes : la
documentation ne peut donc pas diverger de la validation réelle.
Module importé par ``config/urls.py``.
"""
from drf_spectacular.extensions import OpenApiAuthenticationExtension
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view

from . import admin_ai, broadcasts, health, resellers, views
from . import serializers as s

IOT = "Compteur (IoT)"
AUTH = "Authentification"
SUBSCRIBER = "Abonné"
PAYMENTS = "Paiements"
RESELLER = "Revendeur"
ADMIN = "Administration"
SYSTEM = "Système"

JSON = OpenApiTypes.OBJECT


class VirungaJWTScheme(OpenApiAuthenticationExtension):
    target_class = "energy.authentication.VirungaJWTAuthentication"
    name = "BearerJWT"

    def get_security_definition(self, auto_schema):
        return {"type": "http", "scheme": "bearer", "bearerFormat": "JWT",
                "description": "Jeton d'accès (8 h) renvoyé par la connexion abonné, revendeur ou administrateur."}


def op(tag, summary, request=None, responses=JSON, **extra):
    return extend_schema(tags=[tag], summary=summary, request=request, responses=responses, **extra)


SIGNATURE_HEADER = OpenApiParameter("X-Virunga-Signature", str, OpenApiParameter.HEADER, required=True,
                                    description="HMAC-SHA256 (hexadécimal) des octets bruts du corps, clé du compteur.")

PAGE = [OpenApiParameter("page", int, description="Page demandée (1 par défaut)."),
        OpenApiParameter("page_size", int, description="Lignes par page (200 au plus).")]

IDEMPOTENCY_KEY = OpenApiParameter(
    "Idempotency-Key", str, OpenApiParameter.HEADER, required=False,
    description="Clé choisie par le client (1 à 64 caractères : lettres, chiffres, - ou _). Même clé = même commande "
                "(réessai sans doublon) ; réutilisée pour un autre état : 422.")
PLAN_ID = OpenApiParameter("id", int, OpenApiParameter.PATH, description="Identifiant du programme d'énergie.")

DOCUMENTATION = {
    # Compteur
    views.TelemetryIngestView: {"post": op(IOT, "Télémétrie en direct (signée HMAC)", s.TelemetryPayloadSerializer,
                                           parameters=[SIGNATURE_HEADER])},
    views.TelemetryBatchIngestView: {"post": op(IOT, "Lot de mesures gardées pendant une coupure (store & forward)", JSON,
                                                parameters=[SIGNATURE_HEADER])},
    # Authentification
    views.SubscriberLoginView: {"post": op(AUTH, "Connexion abonné (nom, prénom, code secret)", s.SubscriberLoginSerializer)},
    views.SubscriberRegisterView: {"post": op(AUTH, "Création du compte abonné (code compteur à 20 chiffres)",
                                              s.SubscriberRegisterSerializer)},
    views.AdminLoginView: {"post": op(AUTH, "Connexion du personnel (redirection décidée par le serveur)", s.AdminLoginSerializer)},
    views.AdminRefreshView: {"post": op(AUTH, "Renouvellement de session du personnel (cookie vse_admin_refresh)")},
    views.AdminLogoutView: {"post": op(AUTH, "Déconnexion du personnel (révoque la session)")},
    views.SubscriberCodeForgotView: {"post": op(AUTH, "Code oublié : lien envoyé aux contacts enregistrés (réponse neutre)",
                                                s.CodeForgotSerializer)},
    views.SubscriberCodeResetView: {"post": op(AUTH, "Nouveau code secret depuis le lien reçu (usage unique, 30 min)",
                                               s.CodeResetSerializer)},
    views.TokenRefreshView: {"post": op(AUTH, "Renouvellement de session abonné (cookie vse_refresh)", s.TokenRefreshSerializer)},
    views.SubscriberLogoutView: {"post": op(AUTH, "Déconnexion abonné (révoque le refresh token)")},
    resellers.ResellerRegisterView: {"post": op(AUTH, "Inscription revendeur (multipart, document de commerce)",
                                                {"multipart/form-data": s.ResellerRegisterSerializer})},
    resellers.ResellerLoginView: {"post": op(AUTH, "Connexion revendeur", s.NamedLoginSerializer)},
    resellers.ResellerRefreshView: {"post": op(AUTH, "Renouvellement de session revendeur", s.TokenRefreshSerializer)},
    resellers.ResellerLogoutView: {"post": op(AUTH, "Déconnexion revendeur")},
    # Abonné
    views.DashboardViewSet: {"list": op(SUBSCRIBER, "Instantané du tableau de bord")},
    views.ConsumptionView: {"get": op(SUBSCRIBER, "Série de consommation", parameters=[
        OpenApiParameter("period", str, enum=["24h", "7j", "30j", "custom"], description="Période (24h par défaut)."),
        OpenApiParameter("from", OpenApiTypes.DATE, description="Début (période custom, AAAA-MM-JJ)."),
        OpenApiParameter("to", OpenApiTypes.DATE, description="Fin incluse (période custom, 92 jours au plus)."),
    ])},
    views.BudgetView: {"get": op(SUBSCRIBER, "Plafond de consommation"),
                       "post": op(SUBSCRIBER, "Modifier le plafond de consommation", s.BudgetSerializer),
                       "delete": op(SUBSCRIBER, "Retirer le plafond de consommation", responses={204: None})},
    views.EnergyPlanViewSet: {"list": op(SUBSCRIBER, "Programmes d'énergie"),
                              "create": op(SUBSCRIBER, "Créer un programme d'énergie", s.EnergyPlanSerializer),
                              "partial_update": op(SUBSCRIBER, "Modifier un programme d'énergie", s.EnergyPlanSerializer,
                                                   parameters=[PLAN_ID]),
                              "destroy": op(SUBSCRIBER, "Supprimer un programme d'énergie", responses={204: None},
                                            parameters=[PLAN_ID])},
    views.SubscriberProfileView: {"get": op(SUBSCRIBER, "Coordonnées de contact"),
                                  "post": op(SUBSCRIBER, "Modifier les coordonnées de contact", s.SubscriberProfileSerializer)},
    views.DeviceListView: {"get": op(SUBSCRIBER, "Appareils connectés au compteur")},
    views.AlertAcknowledgeView: {"post": op(SUBSCRIBER, "Marquer une alerte comme lue")},
    views.RelayCommandView: {
        "get": op(SUBSCRIBER, "Historique des commandes de relais (paginé, avec les opérations de chacune)", parameters=PAGE),
        "post": op(SUBSCRIBER, "Couper ou rétablir le courant (202 créée, 200 déjà enregistrée, 409 crédit épuisé, 429 plus de 6 commandes par heure)", s.RelayCommandRequestSerializer,
                   parameters=[IDEMPOTENCY_KEY])},
    views.AssistantView: {"post": op(SUBSCRIBER, "Question à l'assistant", s.AssistantQuestionSerializer)},
    views.NotificationTestView: {"post": op(SUBSCRIBER, "Message d'essai sur les canaux configurés")},
    views.ManualTokenApplyView: {"post": op(SUBSCRIBER, "Saisir un token de recharge", s.ManualTokenApplySerializer)},
    views.ReceiptView: {"get": op(SUBSCRIBER, "Reçu PDF d'une recharge", responses={(200, "application/pdf"): OpenApiTypes.BINARY})},
    broadcasts.SubscriberBroadcastView: {"get": op(SUBSCRIBER, "Avis de coupure ou de maintenance du secteur")},
    # Paiements
    views.PaymentInitiateView: {"post": op(PAYMENTS, "Payer une recharge (PawaPay ou Flutterwave)", s.PaymentInitiateSerializer)},
    views.PawaPayDepositStatusView: {"get": op(PAYMENTS, "Statut d'un dépôt PawaPay")},
    views.PawaPayCallbackView: {"post": op(PAYMENTS, "Callback PawaPay (vérifié auprès de PawaPay)", JSON)},
    views.FlutterwaveWebhookView: {"post": op(PAYMENTS, "Webhook Flutterwave (en-tête verif-hash)", JSON)},
    views.FlutterwaveRedirectView: {"get": op(PAYMENTS, "Retour de la page de paiement Flutterwave",
                                              responses={(200, "text/html"): OpenApiTypes.STR}, parameters=[
                                                  OpenApiParameter("tx_ref", str), OpenApiParameter("transaction_id", str)])},
    # Revendeur
    resellers.ResellerMeView: {"get": op(RESELLER, "Profil et statistiques du revendeur")},
    resellers.ResellerMeterLookupView: {"get": op(RESELLER, "Vérifier un code compteur avant la vente")},
    resellers.ResellerSalesView: {"get": op(RESELLER, "Historique des ventes (paginé)", parameters=PAGE),
                                  "post": op(RESELLER, "Vendre du crédit (émet un token signé)", s.ResellerSaleSerializer)},
    # Administration
    views.AdminOverviewView: {"get": op(ADMIN, "Supervision du réseau")},
    views.ManualTokenIssueView: {"post": op(ADMIN, "Émettre un token de recharge", s.ManualTokenIssueSerializer)},
    resellers.AdminResellerListView: {"get": op(ADMIN, "Revendeurs et dossiers à vérifier (paginé)", parameters=PAGE)},
    resellers.AdminResellerReviewView: {"post": op(ADMIN, "Agréer, suspendre ou refuser un revendeur", s.ResellerReviewSerializer)},
    resellers.AdminResellerFileView: {"get": op(ADMIN, "Pièce jointe d'un revendeur", responses={200: OpenApiTypes.BINARY})},
    broadcasts.AdminBroadcastListView: {"get": op(ADMIN, "Avis d'exploitation (paginé)", parameters=PAGE),
                                        "post": op(ADMIN, "Rédiger un avis (brouillon IA)", broadcasts.BroadcastDraftSerializer)},
    broadcasts.AdminBroadcastDetailView: {"patch": op(ADMIN, "Corriger un brouillon", broadcasts.BroadcastEditSerializer),
                                          "delete": op(ADMIN, "Supprimer un brouillon", responses={204: None})},
    broadcasts.AdminBroadcastActionView: {"post": op(ADMIN, "Publier ou archiver un avis", broadcasts.BroadcastActionSerializer)},
    admin_ai.AdminAiReviewView: {"get": op(ADMIN, "IA : liste « à vérifier » triée par gravité (lecture seule)")},
    admin_ai.AdminAiForecastView: {"get": op(ADMIN, "IA : prévision de consommation sur 7 jours", parameters=[
        OpenApiParameter("meter", str, description="Identifiant du compteur (vide : tout le réseau).")])},
    admin_ai.AdminAiSummaryView: {"get": op(ADMIN, "IA : résumé du jour")},
    admin_ai.AdminAiQuestionView: {"post": op(ADMIN, "IA : question sur des statistiques prédéfinies",
                                              admin_ai.StatQuestionSerializer)},
    admin_ai.AdminAiDraftView: {"post": op(ADMIN, "IA : brouillon de message à un client (jamais envoyé)",
                                           admin_ai.DraftSerializer)},
    admin_ai.AdminAiUsageView: {"get": op(ADMIN, "IA : usage et coût mensuel estimé")},
    health.AdminNotificationLogView: {"get": op(ADMIN, "Journal des notifications envoyées (paginé)", parameters=[
        *PAGE, OpenApiParameter("status", str, enum=["SENT", "FAILED"], description="Filtrer par résultat.")])},
    # Système
    health.HealthView: {"get": op(SYSTEM, "État de l'application et de la base", auth=[])},
}

for view_class, methods in DOCUMENTATION.items():
    extend_schema_view(**methods)(view_class)

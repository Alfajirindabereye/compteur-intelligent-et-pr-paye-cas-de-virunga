"""Back-office d'exploitation (``ADMIN_URL_PATH``, défaut ``/gestion/``), réservé aux comptes ``is_staff``.

Règles :
- RÉFÉRENTIELS modifiables : secteurs, compteurs (installation), coordonnées des
  abonnés, plafonds, programmes, actualités, coordonnées des revendeurs ;
- HISTORIQUES en lecture seule et jamais supprimés depuis l'écran : télémétrie,
  recharges, tokens, paiements, ventes, alertes, commandes, journaux, sessions ;
- le SOLDE et les mesures d'un compteur ne se modifient jamais à la main : le solde
  ne change que par une recharge (traçable), les mesures par la télémétrie signée ;
- les codes secrets (hachés) ne sont jamais affichés ; un compte verrouillé se
  débloque par une action dédiée ;
- l'agrément des revendeurs et la publication des avis passent par l'espace
  administrateur de l'application (/admin), qui prévient les intéressés.
Les contraintes de la base (CHECK, UNIQUE, PROTECT) s'appliquent aussi ici : Django
les vérifie avant l'enregistrement et affiche un message clair.
"""
from django import forms
from django.contrib import admin, messages
from django.contrib.admin.forms import AdminAuthenticationForm
from django.utils import timezone

from .accounts import sync_meter_identity
from .models import (Alert, AuthSession, BudgetSetting, Broadcast, EnergyPlan, ManualToken, Meter, NewsArticle,
                     NotificationLog, PaymentEvent, Recharge, RelayCommand, RelayCommandEvent, Reseller, ResellerSale, Sector, Subscriber,
                     Telemetry)

# Intitulés neutres : la page de connexion ne décrit ni l'outil ni son contenu.
admin.site.site_header = "Virunga Smart Energy"
admin.site.site_title = "Virunga Smart Energy"
admin.site.index_title = "Référentiels et historiques"


class NeutralAdminLoginForm(AdminAuthenticationForm):
    """Connexion au back-office : un seul message, quelle que soit la cause de l'échec
    (mot de passe faux, compte inconnu, non administrateur, inactif ou bloqué après
    5 essais par ``LockoutModelBackend``), pour ne rien révéler des comptes."""

    error_messages = {
        **AdminAuthenticationForm.error_messages,
        "invalid_login": "Identifiants incorrects.",
        "inactive": "Identifiants incorrects.",
    }

    def confirm_login_allowed(self, user):
        if not user.is_active or not user.is_staff:
            raise forms.ValidationError(self.error_messages["invalid_login"], code="invalid_login")


admin.site.login_form = NeutralAdminLoginForm


class HistoryAdmin(admin.ModelAdmin):
    """Historique : consultation seulement (ni ajout, ni modification, ni suppression)."""

    list_per_page = 50

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


# ---------------------------------------------------------------------------
# Référentiels
# ---------------------------------------------------------------------------
@admin.register(Sector)
class SectorAdmin(admin.ModelAdmin):
    list_display = ("name", "territory", "meter_count")
    search_fields = ("name", "territory")
    ordering = ("name",)

    @admin.display(description="Compteurs")
    def meter_count(self, obj):
        return obj.meters.count()


class SubscriberInline(admin.StackedInline):
    model = Subscriber
    can_delete = False
    extra = 0
    max_num = 1
    fields = ("last_name", "middle_name", "first_name", "whatsapp_phone", "whatsapp_phone_2", "email", "address")
    readonly_fields = fields
    show_change_link = True

    def has_add_permission(self, request, obj=None):
        return False  # le compte est créé par l'abonné lui-même (inscription)


class MeterForm(forms.ModelForm):
    """La clé HMAC n'est jamais réaffichée : on peut seulement la définir ou la remplacer."""

    hmac_secret = forms.CharField(
        label="Clé HMAC du boîtier", required=False, strip=True, min_length=32,
        widget=forms.PasswordInput(render_value=False, attrs={"autocomplete": "new-password"}),
        help_text="Laisser vide pour conserver la clé actuelle (32 caractères minimum).")

    class Meta:
        model = Meter
        # Liste fermée : seuls les champs d'installation sont modifiables. L'état transmis par le
        # compteur (solde, relais, mesures) ne doit jamais le devenir, même si les fieldsets changent.
        fields = ("meter_id", "sector", "subscriber_code", "hmac_secret", "is_demo")

    def clean_hmac_secret(self):
        value = self.cleaned_data.get("hmac_secret", "")
        return value or (self.instance.hmac_secret if self.instance.pk else "")


@admin.register(Meter)
class MeterAdmin(admin.ModelAdmin):
    form = MeterForm
    list_display = ("meter_id", "sector", "subscriber_code", "device_status", "relay_status", "balance_kwh", "has_own_key", "updated_at", "is_demo")
    list_filter = ("device_status", "relay_status", "sector", "is_demo")
    search_fields = ("meter_id", "subscriber_code", "subscriber_last_name", "subscriber_first_name")
    list_select_related = ("sector",)
    inlines = [SubscriberInline]
    fieldsets = (
        ("Installation", {"fields": ("meter_id", "sector", "subscriber_code", "hmac_secret", "is_demo")}),
        ("État transmis par le compteur (lecture seule)", {"fields": (
            "device_status", "relay_status", "balance_kwh", "energy_kwh", "voltage_v", "current_a", "power_w",
            "signal_gsm", "firmware_version", "updated_at")}),
        ("Titulaire (copie du profil abonné)", {"fields": (
            "owner_open_id", "subscriber_last_name", "subscriber_first_name", "subscriber_phone", "subscriber_email",
            "subscriber_address")}),
    )
    readonly_fields = ("device_status", "relay_status", "balance_kwh", "energy_kwh", "voltage_v", "current_a", "power_w",
                       "signal_gsm", "firmware_version", "updated_at", "owner_open_id", "subscriber_last_name",
                       "subscriber_first_name", "subscriber_phone", "subscriber_email", "subscriber_address")

    @admin.display(boolean=True, description="Clé propre")
    def has_own_key(self, obj):
        return bool(obj.hmac_secret)

    def get_readonly_fields(self, request, obj=None):
        # L'identifiant d'un compteur installé ne change plus (clé primaire, référencée partout).
        return self.readonly_fields + (("meter_id",) if obj else ())


@admin.register(Subscriber)
class SubscriberAdmin(admin.ModelAdmin):
    list_display = ("last_name", "first_name", "meter_code", "whatsapp_phone", "city", "is_locked", "created_at")
    search_fields = ("last_name", "first_name", "middle_name", "meter_code", "whatsapp_phone", "whatsapp_phone_2")
    list_filter = ("city", "whatsapp_alerts_enabled", "email_alerts_enabled")
    list_select_related = ("meter",)
    fieldsets = (
        ("Identité", {"fields": ("meter", "meter_code", "last_name", "middle_name", "first_name")}),
        ("Contacts (alertes)", {"fields": ("whatsapp_phone", "responsible_1_name", "whatsapp_phone_2",
                                          "responsible_2_name", "email", "whatsapp_alerts_enabled", "email_alerts_enabled")}),
        ("Adresse", {"fields": ("city", "locality", "avenue", "parcel_number", "landmark", "address", "sector", "territory")}),
        ("Accès", {"fields": ("failed_secret_attempts", "secret_locked_until", "created_at", "updated_at")}),
    )
    readonly_fields = ("meter", "meter_code", "failed_secret_attempts", "secret_locked_until", "created_at", "updated_at")
    actions = ["unlock"]

    def has_add_permission(self, request):
        return False  # création par l'abonné (code compteur + code secret choisi par lui)

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(boolean=True, description="Verrouillé")
    def is_locked(self, obj):
        return bool(obj.secret_locked_until and obj.secret_locked_until > timezone.now())

    @admin.action(description="Déverrouiller les comptes sélectionnés")
    def unlock(self, request, queryset):
        count = queryset.update(failed_secret_attempts=0, secret_locked_until=None)
        self.message_user(request, f"{count} compte(s) déverrouillé(s).", messages.SUCCESS)

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        sync_meter_identity(obj)  # le compteur garde la copie à jour (alertes, reçus)


@admin.register(BudgetSetting)
class BudgetSettingAdmin(admin.ModelAdmin):
    list_display = ("meter", "limit_kwh", "warning_percentage")
    search_fields = ("meter__meter_id",)


@admin.register(EnergyPlan)
class EnergyPlanAdmin(admin.ModelAdmin):
    list_display = ("meter", "mode", "target_kwh", "start_hour", "end_hour", "warning_percentage", "is_active", "created_at")
    list_filter = ("mode", "is_active")
    search_fields = ("meter__meter_id",)


@admin.register(NewsArticle)
class NewsArticleAdmin(admin.ModelAdmin):
    list_display = ("title", "category", "territory", "is_published", "published_at")
    list_filter = ("is_published", "category")
    search_fields = ("title", "summary")


@admin.register(Reseller)
class ResellerAdmin(admin.ModelAdmin):
    list_display = ("business_name", "reseller_code", "last_name", "first_name", "phone", "status", "created_at")
    list_filter = ("status", "business_doc_type", "shop_city", "is_demo")
    search_fields = ("business_name", "reseller_code", "last_name", "first_name", "phone")
    exclude = ("secret_hash", "name_key")
    readonly_fields = ("reseller_code", "username", "status", "status_reason", "reviewed_by", "reviewed_at",
                       "failed_secret_attempts", "secret_locked_until", "business_doc_file", "location_photo",
                       "created_at", "updated_at")

    def has_add_permission(self, request):
        return False  # inscription par le revendeur (document de commerce joint)

    def has_delete_permission(self, request, obj=None):
        return False  # ses ventes doivent rester rattachées : suspendre plutôt que supprimer


# ---------------------------------------------------------------------------
# Historiques (lecture seule)
# ---------------------------------------------------------------------------
@admin.register(Telemetry)
class TelemetryAdmin(HistoryAdmin):
    list_display = ("meter", "applied_at", "synced_at", "energy_kwh", "balance_kwh", "power_w", "relay_status")
    list_filter = ("relay_status",)
    search_fields = ("meter__meter_id", "message_id")
    date_hierarchy = "applied_at"
    show_full_result_count = False  # table volumineuse : pas de COUNT(*) complet à chaque page


@admin.register(Recharge)
class RechargeAdmin(HistoryAdmin):
    list_display = ("id", "meter", "source", "energy_kwh", "status", "applied_at", "delivered_at", "provider_reference")
    list_filter = ("status", "source")
    search_fields = ("meter__meter_id", "provider_reference")
    date_hierarchy = "synced_at"


@admin.register(ManualToken)
class ManualTokenAdmin(HistoryAdmin):
    # Le token lui-même n'est pas affiché : un token non utilisé vaut de l'argent.
    list_display = ("meter", "sequence", "energy_kwh", "issued_at", "used_at")
    fields = ("meter", "sequence", "energy_kwh", "issued_at", "used_at")
    search_fields = ("meter__meter_id",)


@admin.register(PaymentEvent)
class PaymentEventAdmin(HistoryAdmin):
    list_display = ("event_id", "provider", "status", "received_at")
    list_filter = ("provider", "status")
    search_fields = ("event_id",)


@admin.register(ResellerSale)
class ResellerSaleAdmin(HistoryAdmin):
    list_display = ("created_at", "reseller", "meter", "amount_cdf", "energy_kwh", "customer_phone")
    search_fields = ("reseller__business_name", "meter__meter_id", "meter__subscriber_code")
    list_select_related = ("reseller", "meter")
    exclude = ("manual_token",)


@admin.register(Alert)
class AlertAdmin(HistoryAdmin):
    list_display = ("created_at", "meter", "kind", "severity", "acknowledged_at")
    list_filter = ("severity", "kind")
    search_fields = ("meter__meter_id", "kind", "message")


class RelayCommandEventInline(admin.TabularInline):
    """Historique de la commande, en lecture seule."""

    model = RelayCommandEvent
    fields = ("at", "status", "detail")
    readonly_fields = fields
    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(RelayCommand)
class RelayCommandAdmin(HistoryAdmin):
    list_display = ("created_at", "meter", "requested_state", "status", "delivery_count", "requested_by", "acknowledged_at")
    list_filter = ("status", "requested_state")
    search_fields = ("meter__meter_id", "uuid")
    readonly_fields = ("uuid", "meter", "requested_state", "status", "requested_by", "idempotency_key", "created_at",
                       "expires_at", "sent_at", "delivery_count", "received_at", "acknowledged_at")
    inlines = [RelayCommandEventInline]


@admin.register(Broadcast)
class BroadcastAdmin(HistoryAdmin):
    list_display = ("created_at", "kind", "title", "sector", "status", "published_at")
    list_filter = ("status", "kind")


@admin.register(NotificationLog)
class NotificationLogAdmin(HistoryAdmin):
    list_display = ("created_at", "purpose", "channel", "recipient", "status", "delivery_status")
    list_filter = ("status", "channel", "purpose")
    search_fields = ("recipient", "provider_message_id")


@admin.register(AuthSession)
class AuthSessionAdmin(HistoryAdmin):
    list_display = ("username", "created_at", "expires_at", "revoked_at", "revoked_reason")
    list_filter = ("revoked_reason",)
    search_fields = ("username",)
    exclude = ("jti",)
    actions = ["revoke"]

    @admin.action(description="Révoquer les sessions sélectionnées (déconnexion forcée)")
    def revoke(self, request, queryset):
        count = queryset.filter(revoked_at__isnull=True).update(revoked_at=timezone.now(), revoked_reason=AuthSession.REASON_LOGOUT)
        self.message_user(request, f"{count} session(s) révoquée(s).", messages.SUCCESS)

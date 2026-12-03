import uuid
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone
from rest_framework import serializers

from .models import NewsArticle, Recharge, Telemetry
from .notifications import to_e164


# Âge maximal d'une mesure : en direct, et rejouée depuis la mémoire du compteur (lot).
LIVE_MAX_AGE = timedelta(minutes=10)
BUFFERED_MAX_AGE = timedelta(days=7)
BATCH_MAX_RECORDS = 200


class TelemetryPayloadSerializer(serializers.Serializer):
    """Contrat de données imposé par le prompt d'ingénierie (validation stricte)."""

    message_id = serializers.UUIDField()
    meter_id = serializers.CharField(max_length=64)
    device_timestamp = serializers.DateTimeField()
    voltage = serializers.FloatField(min_value=0, max_value=300)
    current = serializers.FloatField(min_value=0, max_value=100)
    power = serializers.FloatField(min_value=0, max_value=30000)
    energy_consumed = serializers.FloatField(min_value=0, max_value=1000000)
    balance_kwh = serializers.FloatField(min_value=0, max_value=1000000)
    relay_status = serializers.BooleanField()
    signal_strength = serializers.IntegerField(min_value=0, max_value=100)
    device_status = serializers.ChoiceField(choices=["ONLINE", "OFFLINE"])
    firmware_version = serializers.CharField(max_length=32)
    # Optionnel : identifiants des recharges que le compteur a déjà intégrées à son solde
    # local (accusé de réception des crédits reçus dans une réponse précédente).
    credit_acks = serializers.ListField(child=serializers.IntegerField(min_value=1), required=False, max_length=50)

    def validate(self, attrs):
        # Cohérence physique : P <= V x I (tolérance 15 % pour facteur de puissance)
        if attrs["power"] > attrs["voltage"] * max(attrs["current"], 1) * 1.15:
            raise serializers.ValidationError("La puissance dépasse la cohérence tension-courant.")
        # Cohérence temporelle : pas de message trop ancien ni daté dans le futur. Une mesure en
        # direct doit dater de moins de 10 min ; une mesure stockée pendant une coupure réseau
        # (lot, store & forward) est acceptée jusqu'à ``max_age`` (contexte). Le rejeu reste
        # impossible : signature HMAC + ``message_id`` unique en base, sans limite de durée.
        now = timezone.now()
        max_age = self.context.get("max_age", LIVE_MAX_AGE)
        if attrs["device_timestamp"] < now - max_age:
            minutes = int(max_age.total_seconds() // 60)
            raise serializers.ValidationError(f"Message trop ancien (plus de {minutes} minutes).")
        if attrs["device_timestamp"] > now + timedelta(minutes=5):
            raise serializers.ValidationError("Message daté dans le futur.")
        if attrs["relay_status"] is False and attrs["balance_kwh"] > 0 and attrs["device_status"] == "ONLINE":
            # Un relais coupé avec un solde positif est plausible (isolement manuel) : on ne rejette pas,
            # mais on garde la trace dans le journal de rejet côté vue.
            pass
        return attrs


class TelemetrySerializer(serializers.ModelSerializer):
    class Meta:
        model = Telemetry
        fields = "__all__"


SECRET_FIELD_ERRORS = {"required": "Le code secret est requis.", "blank": "Le code secret est requis."}


def login_secret_field():
    # À la connexion on ne révèle pas la règle : tout code de 4 à 64 caractères est
    # comparé à l'empreinte (les anciens PIN restent donc valables).
    return serializers.CharField(min_length=4, max_length=64, trim_whitespace=False,
                                 error_messages={**SECRET_FIELD_ERRORS,
                                                 "min_length": "Code secret incorrect.",
                                                 "max_length": "Code secret incorrect."})


def phone_field(required=True, label="Le numéro WhatsApp"):
    extra = {} if required else {"required": False, "allow_blank": True, "default": ""}
    return serializers.CharField(max_length=24, trim_whitespace=True, **extra,
                                 error_messages={"required": f"{label} est requis.", "blank": f"{label} est requis."})


def _check_phone(value):
    if value and not to_e164(value):
        raise serializers.ValidationError("Numéro invalide : utilisez le format 0993 456 789 ou +243 993 456 789.")
    return value


def optional_text(max_length):
    return serializers.CharField(max_length=max_length, required=False, allow_blank=True, default="", trim_whitespace=True)


def required_text(max_length, message):
    return serializers.CharField(max_length=max_length, trim_whitespace=True,
                                 error_messages={"required": message, "blank": message})


class NamedLoginSerializer(serializers.Serializer):
    """Connexion : nom + prénom + code secret (abonné et revendeur)."""

    last_name = optional_text(80)
    first_name = optional_text(80)
    secret_code = login_secret_field()
    remember = serializers.BooleanField(required=False, default=True)

    def validate(self, attrs):
        if len(attrs.get("last_name", "")) < 2 or len(attrs.get("first_name", "")) < 2:
            raise serializers.ValidationError("Saisissez votre nom et votre prénom.")
        return attrs


class SubscriberLoginSerializer(NamedLoginSerializer):
    """Le code compteur reste accepté à la place du nom/prénom (compatibilité),
    mais l'interface n'en a plus besoin après la création du compte."""

    meter_code = serializers.RegexField(r"^\d{20}$", required=False,
                                        error_messages={"invalid": "Le code compteur doit contenir exactement 20 chiffres."})

    def validate(self, attrs):
        if attrs.get("meter_code"):
            return attrs
        return super().validate(attrs)


class IdentitySerializer(serializers.Serializer):
    """Identité commune (abonné, revendeur) + code secret à créer."""

    last_name = required_text(80, "Le nom est requis.")
    middle_name = optional_text(80)
    first_name = required_text(80, "Le prénom est requis.")
    secret_code = serializers.CharField(max_length=64, trim_whitespace=False, error_messages=SECRET_FIELD_ERRORS)

    def validate_identity(self, attrs):
        from .accounts import secret_code_problems

        if len(attrs["first_name"].strip()) < 2 or len(attrs["last_name"].strip()) < 2:
            raise serializers.ValidationError("Le nom et le prénom doivent contenir au moins deux caractères.")
        problems = secret_code_problems(attrs["secret_code"],
                                        (attrs["last_name"], attrs["first_name"], attrs.get("middle_name", "")))
        if problems:
            raise serializers.ValidationError({"secret_code": problems[0]})


class SubscriberRegisterSerializer(IdentitySerializer):
    """Création du compte abonné (première fois).

    Le code compteur à 20 chiffres est FOURNI par Virunga : il prouve la
    possession du compteur et n'est plus demandé ensuite. Deux numéros WhatsApp
    (deux responsables du ménage) reçoivent les alertes de crédit. L'e-mail,
    le postnom, le quartier/village, les noms des responsables et le point de
    repère sont facultatifs.
    """

    meter_code = serializers.RegexField(r"^\d{20}$", error_messages={"invalid": "Le code compteur doit contenir exactement 20 chiffres."})
    city = required_text(120, "La ville ou le territoire est requis.")
    locality = optional_text(120)
    avenue = required_text(120, "L'avenue est requise.")
    parcel_number = required_text(32, "Le numéro de parcelle est requis.")
    landmark = optional_text(160)
    sector = optional_text(128)
    phone = phone_field(label="Le numéro WhatsApp du 1er responsable")
    responsible_1_name = optional_text(120)
    phone_2 = phone_field(label="Le numéro WhatsApp du 2e responsable")
    responsible_2_name = optional_text(120)
    email = serializers.EmailField(required=False, allow_blank=True, default="")
    remember = serializers.BooleanField(required=False, default=True)

    def validate_phone(self, value):
        return _check_phone(value)

    def validate_phone_2(self, value):
        return _check_phone(value)

    def validate(self, attrs):
        self.validate_identity(attrs)
        if to_e164(attrs["phone"]) == to_e164(attrs["phone_2"]):
            raise serializers.ValidationError({"phone_2": "Les deux responsables doivent avoir des numéros différents."})
        return attrs


# Signatures réelles des fichiers acceptés (l'extension seule ne prouve rien).
UPLOAD_SIGNATURES = ((b"%PDF", "pdf"), (b"\xff\xd8\xff", "jpg"), (b"\x89PNG", "png"), (b"RIFF", "webp"))
MAX_UPLOAD_BYTES = 5 * 1024 * 1024


def check_upload(upload):
    """Pièce jointe : PDF, JPEG, PNG ou WebP, 5 Mo maximum."""
    if not upload:
        return upload
    if upload.size > MAX_UPLOAD_BYTES:
        raise serializers.ValidationError("Fichier trop lourd : 5 Mo maximum.")
    head = upload.read(12)
    upload.seek(0)
    kind = next((ext for magic, ext in UPLOAD_SIGNATURES if head.startswith(magic)), None)
    if kind == "webp" and head[8:12] != b"WEBP":
        kind = None
    if kind is None:
        raise serializers.ValidationError("Format non accepté : envoyez une photo (JPG, PNG, WebP) ou un PDF.")
    return upload


class ResellerRegisterSerializer(IdentitySerializer):
    """Inscription d'un revendeur (formulaire multipart avec pièces jointes).

    Obligatoire : identité, WhatsApp, nom du commerce, type + numéro + copie du
    document de commerce, ville du point de vente et zone de vente.
    Facultatif : postnom, 2e numéro, e-mail, pièce d'identité, détail de
    l'adresse, position GPS et photo de l'emplacement.
    """

    phone = phone_field(label="Le numéro WhatsApp")
    phone_2 = phone_field(required=False, label="Le second numéro")
    email = serializers.EmailField(required=False, allow_blank=True, default="")
    id_number = optional_text(64)
    business_name = required_text(120, "Le nom du commerce est requis.")
    business_doc_type = serializers.ChoiceField(choices=["RCCM", "ID_NAT", "PATENTE", "AUTORISATION", "AUTRE"],
                                                error_messages={"invalid_choice": "Type de document inconnu."})
    business_doc_number = required_text(64, "Le numéro du document de commerce est requis.")
    business_doc_file = serializers.FileField(error_messages={
        "required": "Joignez une photo ou un PDF du document de commerce.",
        "empty": "Le fichier envoyé est vide.",
        "invalid": "Joignez une photo ou un PDF du document de commerce.",
    })
    shop_city = required_text(120, "La ville ou le territoire du commerce est requis.")
    shop_locality = optional_text(120)
    shop_avenue = optional_text(120)
    shop_number = optional_text(32)
    shop_landmark = optional_text(160)
    sales_zone = required_text(255, "Indiquez où vous allez commencer à vendre.")
    latitude = serializers.FloatField(min_value=-90, max_value=90, required=False, allow_null=True)
    longitude = serializers.FloatField(min_value=-180, max_value=180, required=False, allow_null=True)
    location_photo = serializers.FileField(required=False, allow_null=True)
    remember = serializers.BooleanField(required=False, default=True)

    def validate_phone(self, value):
        return _check_phone(value)

    def validate_phone_2(self, value):
        return _check_phone(value)

    def validate_business_doc_file(self, value):
        return check_upload(value)

    def validate_location_photo(self, value):
        return check_upload(value)

    def to_internal_value(self, data):
        # Formulaire multipart : un champ GPS vide signifie « non renseigné ».
        if hasattr(data, "dict"):
            cleaned = {key: data.get(key) for key in data.keys()}
        else:
            cleaned = dict(data)
        for key in ("latitude", "longitude", "location_photo"):
            if cleaned.get(key) in ("", "null", "undefined"):
                cleaned.pop(key)
        return super().to_internal_value(cleaned)

    def validate(self, attrs):
        self.validate_identity(attrs)
        return attrs


class ResellerSaleSerializer(serializers.Serializer):
    meter_code = serializers.RegexField(r"^\d{20}$", error_messages={"invalid": "Le code compteur doit contenir exactement 20 chiffres."})
    amount_cdf = serializers.DecimalField(max_digits=14, decimal_places=0, min_value=Decimal("500"), max_value=Decimal("5000000"),
                                          error_messages={"min_value": "Montant minimum : 500 CDF.",
                                                          "max_value": "Montant maximum : 5 000 000 CDF par vente."})
    customer_phone = phone_field(required=False, label="Le numéro du client")
    send_whatsapp = serializers.BooleanField(required=False, default=True)

    def validate_customer_phone(self, value):
        return _check_phone(value)


class ResellerReviewSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=["approve", "suspend", "reject"])
    reason = optional_text(255)


class AdminLoginSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(max_length=128, trim_whitespace=False)


class SubscriberProfileSerializer(serializers.Serializer):
    """Coordonnées utilisées pour les alertes e-mail, SMS et WhatsApp."""

    email = serializers.EmailField(required=False, allow_blank=True)
    phone = serializers.CharField(max_length=24, required=False, allow_blank=True, trim_whitespace=True)
    phone_2 = serializers.CharField(max_length=24, required=False, allow_blank=True, trim_whitespace=True)
    address = serializers.CharField(max_length=255, required=False, allow_blank=True, trim_whitespace=True)

    def validate_phone_2(self, value):
        return _check_phone(value)

    def validate_phone(self, value):
        if value and not to_e164(value):
            raise serializers.ValidationError("Numéro invalide : utilisez le format 0993 456 789 ou +243 993 456 789.")
        return value


class TokenRefreshSerializer(serializers.Serializer):
    refresh_token = serializers.CharField(max_length=512, required=False, allow_blank=True, default="")


class ManualTokenIssueSerializer(serializers.Serializer):
    meter_id = serializers.CharField(max_length=64)
    energy_kwh = serializers.DecimalField(max_digits=14, decimal_places=3, min_value=Decimal("0.001"))


class ManualTokenApplySerializer(serializers.Serializer):
    token = serializers.CharField(max_length=256)


class PaymentInitiateSerializer(serializers.Serializer):
    provider = serializers.ChoiceField(choices=["pawapay", "flutterwave"])
    # Achat validé par le code secret de l'abonné (cahier des charges §3.2), vérifié côté serveur.
    secret_code = login_secret_field()
    amount_cdf = serializers.DecimalField(max_digits=14, decimal_places=0, min_value=Decimal("100"))
    # Pour PawaPay (mobile money) : numéro de téléphone de l'abonné + réseau choisi (Airtel/Orange/Vodacom).
    phone_number = serializers.CharField(max_length=24, required=False, allow_blank=True)
    network = serializers.ChoiceField(
        choices=[
            ("AIRTEL_COD", "Airtel"),
            ("ORANGE_COD", "Orange"),
            ("VODACOM_MPESA_COD", "Vodacom"),
        ],
        required=False,
        allow_blank=True,
        allow_null=True,
    )

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if attrs.get("provider") == "pawapay":
            phone = (attrs.get("phone_number") or "").strip()
            if not phone:
                raise serializers.ValidationError({"phone_number": "Numéro mobile money requis pour un paiement PawaPay."})
        return attrs


class RelayCommandRequestSerializer(serializers.Serializer):
    desired_state = serializers.ChoiceField(choices=["ON", "OFF"])


class NewsArticleSerializer(serializers.ModelSerializer):
    class Meta:
        model = NewsArticle
        fields = ["id", "title", "summary", "body", "category", "territory", "image_url", "source_url", "is_published", "published_at", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]

from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone
from rest_framework import serializers

from .models import EnergyPlan, NewsArticle
from .notifications import to_e164
from .tariff import MAX_AMOUNT_CDF, MAX_AMOUNT_USD, MAX_TOKEN_KWH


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
    # Optionnel : identifiants des commandes de relais exécutées (accusé de réception des
    # commandes reçues dans « relay_command »). Sans accusé, l'état du relais fait foi.
    command_acks = serializers.ListField(child=serializers.CharField(max_length=40), required=False, max_length=20)
    # Optionnel : identifiants des commandes REÇUES mais pas encore exécutées (statut RECEIVED,
    # utile si le firmware diffère l'action, ex. attente d'un courant faible pour couper).
    command_received = serializers.ListField(child=serializers.CharField(max_length=40), required=False, max_length=20)
    # Optionnel : numéros (séquences) des codes de recharge de 20 chiffres saisis au CLAVIER du
    # compteur et déjà crédités par lui, hors réseau. Répétés dans chaque mesure jusqu'à
    # l'accusé du serveur (« keypad_acks » dans la réponse).
    keypad_tokens = serializers.ListField(child=serializers.IntegerField(min_value=1, max_value=262_143),
                                          required=False, max_length=20)
    # Optionnel : contact d'ouverture du boîtier (vrai = capot ouvert, tentative de fraude possible).
    tamper = serializers.BooleanField(required=False)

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
        # Relais coupé avec un solde positif : plausible (isolement demandé par l'abonné), accepté.
        return attrs


SECRET_FIELD_ERRORS = {"required": "Le code secret est requis.", "blank": "Le code secret est requis."}


def login_secret_field():
    # À la connexion on ne révèle pas la règle : tout code de 4 à 64 caractères est
    # comparé à l'empreinte (les anciens PIN restent donc valables).
    return serializers.CharField(min_length=4, max_length=64, trim_whitespace=False,
                                 error_messages={**SECRET_FIELD_ERRORS,
                                                 "min_length": "Identifiants incorrects.",
                                                 "max_length": "Identifiants incorrects."})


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
    # « Se souvenir de moi » : décoché par défaut (cookie de session, fermé avec le navigateur).
    remember = serializers.BooleanField(required=False, default=False)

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
    # « Se souvenir de moi » : décoché par défaut (cookie de session, fermé avec le navigateur).
    remember = serializers.BooleanField(required=False, default=False)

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
    # « Se souvenir de moi » : décoché par défaut (cookie de session, fermé avec le navigateur).
    remember = serializers.BooleanField(required=False, default=False)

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
    amount_cdf = serializers.DecimalField(max_digits=14, decimal_places=0, min_value=Decimal("500"), max_value=MAX_AMOUNT_CDF,
                                          error_messages={"min_value": "Montant minimum : 500 CDF.",
                                                          "max_value": f"Montant maximum : {MAX_AMOUNT_CDF:,.0f} CDF par vente.".replace(",", " ")})
    customer_phone = phone_field(required=False, label="Le numéro du client")
    send_whatsapp = serializers.BooleanField(required=False, default=True)
    # Chaque vente crée de l'énergie : le revendeur confirme avec son code secret (même règle et
    # même blocage que le paiement abonné), une session restée ouverte ne suffit pas.
    secret_code = login_secret_field()

    def validate_customer_phone(self, value):
        return _check_phone(value)


class ResellerReviewSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=["approve", "suspend", "reject"])
    reason = optional_text(255)


class AdminLoginSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(max_length=128, trim_whitespace=False)
    # Page demandée avant la connexion (« ramener l'utilisateur ») : chemin du site seulement,
    # vérifié par le serveur (jamais une adresse extérieure).
    suivant = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")


class CodeForgotSerializer(serializers.Serializer):
    meter_code = serializers.RegexField(r"^\d{20}$", error_messages={
        "invalid": "Le code compteur doit contenir exactement 20 chiffres."})


class CodeResetSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=400)
    secret_code = serializers.CharField(min_length=8, max_length=8, trim_whitespace=False, error_messages=SECRET_FIELD_ERRORS)


class SubscriberProfileSerializer(serializers.Serializer):
    """Coordonnées utilisées pour les alertes e-mail, SMS et WhatsApp."""

    email = serializers.EmailField(required=False, allow_blank=True)
    phone = serializers.CharField(max_length=24, required=False, allow_blank=True, trim_whitespace=True)
    phone_2 = serializers.CharField(max_length=24, required=False, allow_blank=True, trim_whitespace=True)
    address = serializers.CharField(max_length=255, required=False, allow_blank=True, trim_whitespace=True)

    def validate_phone_2(self, value):
        return _check_phone(value)

    def validate_phone(self, value):
        return _check_phone(value)

    def validate(self, attrs):
        # Le numéro principal reçoit les alertes : il ne peut pas être effacé.
        if "phone" in attrs and not attrs["phone"]:
            raise serializers.ValidationError({"phone": "Le numéro WhatsApp du 1er responsable est requis."})
        phone, phone_2 = attrs.get("phone"), attrs.get("phone_2")
        if phone and phone_2 and to_e164(phone) == to_e164(phone_2):
            raise serializers.ValidationError({"phone_2": "Les deux responsables doivent avoir des numéros différents."})
        return attrs


class TokenRefreshSerializer(serializers.Serializer):
    refresh_token = serializers.CharField(max_length=512, required=False, allow_blank=True, default="")


# Plafonds d'une transaction (montant d'une vente revendeur, d'un paiement, d'un token).
# MAX_AMOUNT_CDF / MAX_AMOUNT_USD / MAX_TOKEN_KWH : energy/tariff.py (2 000 kWh = 1 250 000 FC = 500 US$).


class ManualTokenIssueSerializer(serializers.Serializer):
    meter_id = serializers.CharField(max_length=64)
    energy_kwh = serializers.DecimalField(max_digits=14, decimal_places=3, min_value=Decimal("0.001"), max_value=MAX_TOKEN_KWH,
                                          error_messages={"max_value": f"Un token ne peut pas dépasser {MAX_TOKEN_KWH:.0f} kWh."})


class ManualTokenApplySerializer(serializers.Serializer):
    token = serializers.CharField(max_length=256)


# Bornes d'un paiement en ligne, par devise (le maximum US$ équivaut au maximum FC au taux de change).
PAYMENT_BOUNDS = {"CDF": (Decimal("100"), MAX_AMOUNT_CDF), "USD": (Decimal("0.10"), MAX_AMOUNT_USD)}


class PaymentInitiateSerializer(serializers.Serializer):
    provider = serializers.ChoiceField(choices=["pawapay", "flutterwave"])
    # Achat validé par le code secret de l'abonné (cahier des charges §3.2), vérifié côté serveur.
    secret_code = login_secret_field()
    # Montant dans la devise choisie par l'abonné : francs congolais (CDF) ou dollars (USD).
    amount = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0.01"), required=False)
    currency = serializers.ChoiceField(choices=["CDF", "USD"], default="CDF")
    # Ancien champ (montant en FC), encore accepté : équivaut à amount + currency=CDF.
    amount_cdf = serializers.DecimalField(max_digits=14, decimal_places=0, min_value=Decimal("100"), max_value=MAX_AMOUNT_CDF,
                                          required=False,
                                          error_messages={"min_value": "Montant minimum : 100 CDF.",
                                                          "max_value": f"Montant maximum : {MAX_AMOUNT_CDF:,.0f} CDF par paiement.".replace(",", " ")})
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
        from .payments import display_amount, pawapay_amount_problem

        attrs = super().validate(attrs)
        if attrs.get("amount") is None:
            if attrs.get("amount_cdf") is None:
                raise serializers.ValidationError({"amount": "Indiquez le montant à payer."})
            attrs["amount"], attrs["currency"] = attrs["amount_cdf"], "CDF"
        amount, currency = attrs["amount"], attrs["currency"]
        low, high = PAYMENT_BOUNDS[currency]
        if amount < low or amount > high:
            raise serializers.ValidationError({"amount": f"Montant entre {display_amount(low, currency)} et "
                                                         f"{display_amount(high, currency)} par paiement."})
        if currency == "CDF" and amount != amount.to_integral_value():
            raise serializers.ValidationError({"amount": "Un paiement en francs congolais se fait sans centimes."})
        if attrs.get("provider") == "pawapay":
            phone = (attrs.get("phone_number") or "").strip()
            if not phone:
                raise serializers.ValidationError({"phone_number": "Numéro mobile money requis pour un paiement PawaPay."})
            if not attrs.get("network"):
                raise serializers.ValidationError({"network": "Choisissez le réseau mobile money."})
            problem = pawapay_amount_problem(amount, currency, attrs["network"])
            if problem:
                raise serializers.ValidationError({"amount": problem})
        return attrs


class RelayCommandRequestSerializer(serializers.Serializer):
    """Corps de la demande (documenté dans /api/docs/)."""

    desired_state = serializers.ChoiceField(choices=["ON", "OFF"])


class RelayCommandInputSerializer(RelayCommandRequestSerializer):
    """Corps + en-tête Idempotency-Key (voir RelayCommandView) ; vide = pas de clé."""

    idempotency_key = serializers.RegexField(
        r"^[A-Za-z0-9_-]{1,64}$", required=False, allow_blank=True, default="",
        error_messages={"invalid": "En-tête Idempotency-Key : 1 à 64 lettres, chiffres, « - » ou « _ »."})


class NewsArticleSerializer(serializers.ModelSerializer):
    class Meta:
        model = NewsArticle
        fields = ["id", "title", "summary", "body", "category", "territory", "image_url", "source_url", "is_published", "published_at", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


class AssistantQuestionSerializer(serializers.Serializer):
    question = serializers.CharField(min_length=2, max_length=1000, trim_whitespace=True, error_messages={
        "required": "Veuillez préciser votre question.", "blank": "Veuillez préciser votre question.",
        "min_length": "Veuillez préciser votre question.",
        "max_length": "Question trop longue (1 000 caractères au maximum).",
    })


def percentage_field(default=None):
    extra = {"default": default} if default is not None else {}
    return serializers.IntegerField(min_value=1, max_value=100, required=False, **extra, error_messages={
        "invalid": "Seuil d'avertissement invalide (pourcentage de 1 à 100).",
        # Messages des validateurs Django, formatés avec « % » : le signe pourcent est doublé.
        "min_value": "Seuil d'avertissement hors limites (1 à 100 %%).",
        "max_value": "Seuil d'avertissement hors limites (1 à 100 %%).",
    })


def kwh_field(label: str):
    return serializers.DecimalField(max_digits=12, decimal_places=3, min_value=Decimal("0.001"), max_value=Decimal("100000"),
                                    error_messages={
                                        "required": f"{label} requis.", "null": f"{label} requis.",
                                        "invalid": f"{label} invalide : indiquez un nombre de kWh.",
                                        "min_value": f"{label} hors limites (0–100 000 kWh).",
                                        "max_value": f"{label} hors limites (0–100 000 kWh).",
                                        "max_decimal_places": f"{label} : 3 décimales au plus.",
                                        "max_digits": f"{label} hors limites (0–100 000 kWh).",
                                    })


class BudgetSerializer(serializers.Serializer):
    limit_kwh = kwh_field("Plafond")
    warning_percentage = percentage_field()


HOUR_ERRORS = {"invalid": "Précisez l'heure de début et l'heure de fin (0 à 23).",
               "min_value": "Les heures doivent être comprises entre 0 et 23.",
               "max_value": "Les heures doivent être comprises entre 0 et 23."}


class EnergyPlanSerializer(serializers.Serializer):
    """Programme d'énergie : « je veux utiliser X kWh » aujourd'hui ou sur une plage horaire.

    Utilisé en création et en modification partielle (``partial=True`` +
    ``instance``) : les valeurs absentes sont reprises du programme existant
    avant de contrôler la cohérence de la plage horaire.
    """

    mode = serializers.ChoiceField(choices=[EnergyPlan.MODE_DAILY, EnergyPlan.MODE_WINDOW], required=False,
                                   error_messages={"invalid_choice": "Mode invalide (DAILY ou WINDOW)."})
    target_kwh = kwh_field("Objectif")
    warning_percentage = percentage_field()
    start_hour = serializers.IntegerField(min_value=0, max_value=23, required=False, allow_null=True, error_messages=HOUR_ERRORS)
    end_hour = serializers.IntegerField(min_value=0, max_value=23, required=False, allow_null=True, error_messages=HOUR_ERRORS)
    is_active = serializers.BooleanField(required=False, error_messages={"invalid": "Valeur attendue : vrai ou faux."})

    def to_internal_value(self, data):
        if hasattr(data, "get") and isinstance(data.get("mode"), str):
            data = {**data, "mode": data["mode"].upper()}
        return super().to_internal_value(data)

    def validate(self, attrs):
        plan = self.instance
        mode = attrs.get("mode") or (plan.mode if plan else EnergyPlan.MODE_DAILY)
        attrs["mode"] = mode
        if mode != EnergyPlan.MODE_WINDOW:
            attrs["start_hour"] = attrs["end_hour"] = None
            return attrs
        start = attrs.get("start_hour", plan.start_hour if plan else None)
        end = attrs.get("end_hour", plan.end_hour if plan else None)
        if start is None or end is None:
            raise serializers.ValidationError({"start_hour": HOUR_ERRORS["invalid"]})
        if start >= end:
            raise serializers.ValidationError({"start_hour": "L'heure de début doit précéder l'heure de fin "
                                                             "(une plage par jour, sans chevaucher minuit)."})
        attrs["start_hour"], attrs["end_hour"] = start, end
        return attrs


MAX_RANGE_DAYS = 92


class ConsumptionQuerySerializer(serializers.Serializer):
    """Paramètres de ``/api/consumption/`` : période prédéfinie ou dates AAAA-MM-JJ."""

    PERIODS = {"24h": "24h", "24": "24h", "7j": "7j", "7": "7j", "30j": "30j", "30": "30j", "custom": "custom"}

    period = serializers.CharField(required=False, default="24h")
    date_from = serializers.DateField(required=False, input_formats=["%Y-%m-%d"],
                                      error_messages={"invalid": "Dates attendues au format AAAA-MM-JJ (paramètres « from » et « to »)."})
    date_to = serializers.DateField(required=False, input_formats=["%Y-%m-%d"],
                                    error_messages={"invalid": "Dates attendues au format AAAA-MM-JJ (paramètres « from » et « to »)."})

    def to_internal_value(self, data):
        data = {key: value for key, value in {
            "period": (data.get("period") or "24h").strip().lower(),
            "date_from": (data.get("from") or "").strip() or None,
            "date_to": (data.get("to") or "").strip() or None,
        }.items() if value is not None}
        return super().to_internal_value(data)

    def validate_period(self, value):
        if value not in self.PERIODS:
            raise serializers.ValidationError("Période inconnue (valeurs : 24h, 7j, 30j, custom).")
        return self.PERIODS[value]

    def validate(self, attrs):
        if attrs["period"] != "custom":
            return attrs
        start: date | None = attrs.get("date_from")
        end: date | None = attrs.get("date_to")
        if start is None or end is None:
            raise serializers.ValidationError("Dates attendues au format AAAA-MM-JJ (paramètres « from » et « to »).")
        if end < start:
            raise serializers.ValidationError("La date de fin doit suivre la date de début.")
        if (end - start).days + 1 > MAX_RANGE_DAYS:
            raise serializers.ValidationError(f"Période limitée à {MAX_RANGE_DAYS} jours.")
        return attrs

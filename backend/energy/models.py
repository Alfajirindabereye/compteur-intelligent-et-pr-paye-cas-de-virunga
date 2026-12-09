import uuid

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Length
from django.db.models.lookups import Exact


def in_choices(field: str, values) -> Q:
    """Condition CHECK : la colonne ne prend que les valeurs prévues (énumération en base)."""
    return Q(**{f"{field}__in": list(values)})


class Sector(models.Model):
    name = models.CharField(max_length=128, unique=True)
    territory = models.CharField(max_length=128)

    def __str__(self) -> str:
        return self.name


class Meter(models.Model):
    meter_id = models.CharField(max_length=64, primary_key=True)
    sector = models.ForeignKey(Sector, on_delete=models.PROTECT, related_name="meters")
    owner_open_id = models.CharField(max_length=128, blank=True, db_index=True)
    subscriber_code = models.CharField(max_length=20, unique=True, null=True, blank=True)
    subscriber_first_name = models.CharField(max_length=80, blank=True)
    subscriber_last_name = models.CharField(max_length=80, blank=True)
    subscriber_email = models.EmailField(blank=True, default="")
    subscriber_phone = models.CharField(max_length=24, blank=True, default="")
    subscriber_address = models.CharField(max_length=255, blank=True, default="")
    voltage_v = models.DecimalField(max_digits=10, decimal_places=3, default=0)
    current_a = models.DecimalField(max_digits=10, decimal_places=3, default=0)
    power_w = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    energy_kwh = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    balance_kwh = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    relay_status = models.CharField(max_length=16, default="ON")
    signal_gsm = models.IntegerField(default=0)
    device_status = models.CharField(max_length=16, default="OFFLINE", db_index=True)
    firmware_version = models.CharField(max_length=32, blank=True, default="")
    is_demo = models.BooleanField(default=False)
    # Clé HMAC propre au boîtier (vide = clé globale VIRUNGA_IOT_HMAC_SECRET) : un
    # compteur compromis ne peut alors plus signer au nom des autres.
    hmac_secret = models.CharField(max_length=128, blank=True, default="")
    updated_at = models.DateTimeField(auto_now=True)
    # Battement de cœur : heure SERVEUR de la dernière télémétrie acceptée, et rien d'autre
    # (updated_at change aussi lors d'une recharge ou d'une commande : un compteur muet
    # paraissait alors en ligne). Base de la détection hors ligne (check_heartbeats).
    last_seen_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            # Balayage des compteurs muets : device_status = ONLINE et last_seen_at ancien.
            models.Index(fields=["device_status", "last_seen_at"], name="meter_last_seen_idx"),
        ]
        constraints = [
            # Un compte abonné (meter-<id>) ne possède qu'un compteur : sinon
            # require_subscriber_meter choisirait l'un d'eux au hasard.
            models.UniqueConstraint(fields=["owner_open_id"], condition=~Q(owner_open_id=""), name="uniq_meter_owner"),
            models.CheckConstraint(condition=in_choices("relay_status", ["ON", "OFF"]), name="meter_relay_status_valid"),
            models.CheckConstraint(condition=in_choices("device_status", ["ONLINE", "OFFLINE"]), name="meter_device_status_valid"),
            models.CheckConstraint(condition=Q(balance_kwh__gte=0), name="meter_balance_not_negative"),
            models.CheckConstraint(condition=Q(energy_kwh__gte=0, voltage_v__gte=0, current_a__gte=0, power_w__gte=0),
                                   name="meter_measures_not_negative"),
            models.CheckConstraint(condition=Q(signal_gsm__gte=0, signal_gsm__lte=100), name="meter_signal_range"),
        ]

    def __str__(self) -> str:
        return self.meter_id


class Subscriber(models.Model):
    """Profil de l'abonné créé par l'INSCRIPTION (module « Espace Abonné »).

    Le compteur est pré-provisionné par Virunga : l'inscription ne crée JAMAIS de
    ``Meter``, elle réclame un ``subscriber_code`` existant et le rattache au profil
    (identité + localisation + numéro WhatsApp + e-mail), conformément au schéma
    « User/Subscriber Model » demandé.

    Cette table est la source de vérité du profil ; les mêmes valeurs sont recopiées
    sur ``Meter`` (``subscriber_first_name``…) car le login, les alertes et l'API
    s'appuient historiquement sur ces champs. Les deux sont mis à jour ensemble.
    """

    meter = models.OneToOneField(Meter, on_delete=models.CASCADE, related_name="subscriber_account")
    # Code unique à 20 chiffres fourni par Virunga : sert à CRÉER le compte (il
    # prouve la possession du compteur). Les connexions suivantes se font par
    # nom + prénom + code secret.
    meter_code = models.CharField(max_length=20, unique=True)
    # Identité congolaise : nom, postnom (facultatif) et prénom.
    last_name = models.CharField(max_length=80)
    middle_name = models.CharField(max_length=80, blank=True, default="")
    first_name = models.CharField(max_length=80)
    # Clé de recherche « nom|prénom » normalisée (minuscules, sans accents) pour la connexion.
    name_key = models.CharField(max_length=170, db_index=True, blank=True, default="")
    email = models.EmailField(blank=True, default="")
    # Deux responsables du ménage joignables sur WhatsApp (alertes de crédit).
    whatsapp_phone = models.CharField(max_length=24)
    responsible_1_name = models.CharField(max_length=120, blank=True, default="")
    whatsapp_phone_2 = models.CharField(max_length=24, blank=True, default="")
    responsible_2_name = models.CharField(max_length=120, blank=True, default="")
    # Adresse complète (la chaîne ``address`` est recomposée à partir des champs détaillés).
    city = models.CharField("Ville ou territoire", max_length=120, blank=True, default="")
    locality = models.CharField("Commune, quartier ou village", max_length=120, blank=True, default="")
    avenue = models.CharField(max_length=120, blank=True, default="")
    parcel_number = models.CharField("Numéro de parcelle", max_length=32, blank=True, default="")
    landmark = models.CharField("Point de repère", max_length=160, blank=True, default="")
    address = models.CharField(max_length=255, blank=True, default="")
    sector = models.ForeignKey(Sector, on_delete=models.PROTECT, null=True, blank=True, related_name="subscribers")
    territory = models.CharField(max_length=128, blank=True, default="")
    # Code secret de 8 caractères (lettres + chiffres + signe) HACHÉ (PBKDF2 de Django) :
    # jamais stocké en clair. Vide = compte non encore activé.
    secret_hash = models.CharField(max_length=128, blank=True, default="")
    # Verrouillage après 5 codes erronés consécutifs (cf. accounts.verify_secret).
    failed_secret_attempts = models.PositiveSmallIntegerField(default=0)
    secret_locked_until = models.DateTimeField(null=True, blank=True)
    whatsapp_alerts_enabled = models.BooleanField(default=True)
    email_alerts_enabled = models.BooleanField(default=True)
    # Discussion Telegram reliée par le bot (lien t.me/<bot>?start=<code>, cf. telegram.py) ;
    # vide = non reliée. L'abonné la délie en envoyant /stop au bot.
    telegram_chat_id = models.CharField(max_length=32, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            # Deux responsables du ménage = deux numéros différents.
            models.CheckConstraint(condition=Q(whatsapp_phone_2="") | ~Q(whatsapp_phone_2=F("whatsapp_phone")),
                                   name="subscriber_distinct_phones"),
            # Longueur exacte (portable : SQLite sans REGEXP, outils externes, PostgreSQL) ;
            # les 20 CHIFFRES sont contrôlés par le serializer d'inscription.
            models.CheckConstraint(condition=Exact(Length("meter_code"), 20), name="subscriber_meter_code_length"),
        ]

    def __str__(self) -> str:
        return f"{self.first_name} {self.last_name} ({self.meter_code})"

    def clean(self):
        # Le code de création du compte est celui du compteur rattaché (copie contrôlée).
        if self.meter_id and self.meter.subscriber_code and self.meter_code != self.meter.subscriber_code:
            raise ValidationError({"meter_code": "Ce code ne correspond pas au compteur rattaché."})

    @property
    def full_name(self) -> str:
        return " ".join(part for part in (self.first_name, self.last_name, self.middle_name) if part)

    def save(self, *args, **kwargs):
        # Clé de connexion « nom|prénom » toujours tenue à jour.
        from .accounts import name_key

        self.name_key = name_key(self.last_name, self.first_name)
        update_fields = kwargs.get("update_fields")
        if update_fields is not None and ("last_name" in update_fields or "first_name" in update_fields):
            kwargs["update_fields"] = {*update_fields, "name_key"}
        if update_fields is None or "meter_code" in update_fields:
            self.clean()
        super().save(*args, **kwargs)


class Telemetry(models.Model):
    meter = models.ForeignKey(Meter, on_delete=models.CASCADE, related_name="telemetry")
    message_id = models.CharField(max_length=128, unique=True)
    applied_at = models.DateTimeField()
    synced_at = models.DateTimeField(auto_now_add=True)
    voltage_v = models.DecimalField(max_digits=10, decimal_places=3)
    current_a = models.DecimalField(max_digits=10, decimal_places=3)
    power_w = models.DecimalField(max_digits=12, decimal_places=3)
    energy_kwh = models.DecimalField(max_digits=14, decimal_places=3)
    balance_kwh = models.DecimalField(max_digits=14, decimal_places=3)
    relay_status = models.CharField(max_length=16)
    signal_gsm = models.IntegerField()

    class Meta:
        # Toutes les lectures (dashboard, séries, plans) filtrent un compteur sur une
        # plage de dates : sans cet index, chaque lecture parcourt toute la table
        # (~17 000 lignes par compteur et par jour à 5 s d'intervalle).
        indexes = [models.Index(fields=["meter", "applied_at"], name="telemetry_meter_time_idx")]
        constraints = [
            models.CheckConstraint(condition=in_choices("relay_status", ["ON", "OFF"]), name="telemetry_relay_status_valid"),
            models.CheckConstraint(condition=Q(energy_kwh__gte=0, balance_kwh__gte=0, voltage_v__gte=0, current_a__gte=0,
                                               power_w__gte=0), name="telemetry_measures_not_negative"),
            models.CheckConstraint(condition=Q(signal_gsm__gte=0, signal_gsm__lte=100), name="telemetry_signal_range"),
        ]


class BudgetSetting(models.Model):
    meter = models.OneToOneField(Meter, on_delete=models.CASCADE, related_name="budget")
    limit_kwh = models.DecimalField(max_digits=14, decimal_places=3)
    warning_percentage = models.PositiveSmallIntegerField(default=80)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(limit_kwh__gt=0), name="budget_limit_positive"),
            models.CheckConstraint(condition=Q(warning_percentage__gte=1, warning_percentage__lte=100), name="budget_warning_range"),
        ]


class EnergyPlan(models.Model):
    """Objectif de consommation défini par l'abonné (« je veux utiliser X kWh »).

    Deux usages :
    - ``DAILY`` : plafond pour la journée en cours (ex. « aujourd'hui, 10 kWh ») ;
    - ``WINDOW`` : plafond pour une plage horaire journalière (ex. « de 18 h à 22 h, 2 kWh »).

    Le suivi est recalculé à la lecture depuis les télémétries cumulées : si le
    compteur n'a rien transmis, la consommation du plan vaut 0 (aucune valeur
    inventée). Le plan ne coupe jamais l'alimentation : il avertit l'abonné, la
    coupure restant régie par le solde.
    """

    MODE_DAILY = "DAILY"
    MODE_WINDOW = "WINDOW"
    MODE_CHOICES = [(MODE_DAILY, MODE_DAILY), (MODE_WINDOW, MODE_WINDOW)]

    meter = models.ForeignKey(Meter, on_delete=models.CASCADE, related_name="energy_plans")
    mode = models.CharField(max_length=16, choices=MODE_CHOICES, default=MODE_DAILY)
    target_kwh = models.DecimalField(max_digits=14, decimal_places=3)
    warning_percentage = models.PositiveSmallIntegerField(default=80)
    # Heures pleines locales (0–23), renseignées uniquement en mode WINDOW.
    start_hour = models.PositiveSmallIntegerField(null=True, blank=True)
    end_hour = models.PositiveSmallIntegerField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.CheckConstraint(condition=Q(target_kwh__gt=0), name="plan_target_positive"),
            models.CheckConstraint(condition=Q(warning_percentage__gte=1, warning_percentage__lte=100), name="plan_warning_range"),
            # Journée : pas d'heures. Plage horaire : 0 <= début < fin <= 23.
            models.CheckConstraint(
                condition=Q(mode="DAILY", start_hour__isnull=True, end_hour__isnull=True)
                | Q(mode="WINDOW", start_hour__isnull=False, end_hour__lte=23, start_hour__lt=F("end_hour")),
                name="plan_hours_consistent",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.mode} {self.target_kwh} kWh ({self.meter_id})"


class Recharge(models.Model):
    SOURCE_APP = "APP_PAIEMENT"         # paiement en ligne (PawaPay, Flutterwave)
    SOURCE_MANUAL = "SAISIE_MANUELLE"   # token saisi au clavier du compteur
    SOURCE_CHOICES = [(SOURCE_APP, SOURCE_APP), (SOURCE_MANUAL, SOURCE_MANUAL)]
    STATUS_PENDING = "PENDING"
    STATUS_APPLIED = "APPLIED"
    STATUS_FAILED = "FAILED"
    STATUS_CHOICES = [(STATUS_PENDING, STATUS_PENDING), (STATUS_APPLIED, STATUS_APPLIED), (STATUS_FAILED, STATUS_FAILED)]
    # PROTECT : un compteur qui a un historique de recharges (pièces comptables) ne
    # peut pas être supprimé en emportant cet historique.
    meter = models.ForeignKey(Meter, on_delete=models.PROTECT, related_name="recharges")
    source = models.CharField(max_length=32, choices=SOURCE_CHOICES)
    energy_kwh = models.DecimalField(max_digits=14, decimal_places=3)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_APPLIED)
    applied_at = models.DateTimeField(null=True, blank=True)
    synced_at = models.DateTimeField(auto_now_add=True)
    # Instant où le crédit a été transmis au compteur (réponse de télémétrie).
    # Tant qu'il est nul, le solde local du compteur n'inclut pas encore cette recharge.
    delivered_at = models.DateTimeField(null=True, blank=True)
    provider_reference = models.CharField(max_length=128, blank=True, db_index=True)
    # Paiement en ligne : montant et devise CHOISIS par l'abonné (FC ou US$), puis montant et
    # devise CONFIRMÉS par le prestataire. Traçabilité complète en cas de contestation ; vides
    # pour les recharges qui ne viennent pas d'un paiement en ligne.
    CURRENCY_CHOICES = [("CDF", "Franc congolais"), ("USD", "Dollar américain")]
    amount = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    currency = models.CharField(max_length=3, choices=CURRENCY_CHOICES, blank=True, default="")
    paid_amount = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    paid_currency = models.CharField(max_length=3, choices=CURRENCY_CHOICES, blank=True, default="")

    class Meta:
        indexes = [models.Index(fields=["meter", "status", "applied_at"], name="recharge_meter_status_idx")]
        constraints = [
            # Une référence de paiement ne crédite jamais deux fois le même compteur.
            models.UniqueConstraint(fields=["meter", "provider_reference"], condition=~models.Q(provider_reference=""),
                                    name="uniq_recharge_meter_reference"),
            models.CheckConstraint(condition=models.Q(energy_kwh__gt=0), name="recharge_energy_positive"),
            models.CheckConstraint(condition=in_choices("status", ["PENDING", "APPLIED", "FAILED"]), name="recharge_status_valid"),
            models.CheckConstraint(condition=in_choices("source", ["APP_PAIEMENT", "SAISIE_MANUELLE"]), name="recharge_source_valid"),
            # Une recharge appliquée porte toujours sa date d'application.
            models.CheckConstraint(condition=~Q(status="APPLIED") | Q(applied_at__isnull=False), name="recharge_applied_has_date"),
            # Un montant a toujours une devise (et réciproquement), et il est positif.
            models.CheckConstraint(condition=in_choices("currency", ["", "CDF", "USD"]), name="recharge_currency_valid"),
            models.CheckConstraint(condition=in_choices("paid_currency", ["", "CDF", "USD"]), name="recharge_paid_currency_valid"),
            models.CheckConstraint(condition=(Q(amount__isnull=True) & Q(currency=""))
                                   | (Q(amount__gt=0) & ~Q(currency="")), name="recharge_amount_has_currency"),
            models.CheckConstraint(condition=(Q(paid_amount__isnull=True) & Q(paid_currency=""))
                                   | (Q(paid_amount__gte=0) & ~Q(paid_currency="")), name="recharge_paid_amount_has_currency"),
        ]


class ManualToken(models.Model):
    token = models.CharField(max_length=256, unique=True)
    # PROTECT : un token émis (vendu) reste traçable même si le compteur disparaît.
    meter = models.ForeignKey(Meter, on_delete=models.PROTECT, related_name="manual_tokens")
    sequence = models.PositiveBigIntegerField()
    energy_kwh = models.DecimalField(max_digits=14, decimal_places=3)
    issued_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    # Code de SECOURS d'un paiement en ligne : le même crédit que la recharge liée, à saisir au
    # clavier si le compteur ne le reçoit pas (coupure réseau). Un seul des deux chemins crédite
    # le compteur : jamais le crédit automatique ET le code.
    recharge = models.OneToOneField("Recharge", on_delete=models.PROTECT, null=True, blank=True,
                                    related_name="backup_token")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["meter", "sequence"], name="uniq_manual_token_meter_sequence"),
            models.CheckConstraint(condition=Q(energy_kwh__gt=0), name="manual_token_energy_positive"),
            models.CheckConstraint(condition=Q(sequence__gte=1), name="manual_token_sequence_positive"),
        ]


class PaymentEvent(models.Model):
    event_id = models.CharField(max_length=255, primary_key=True)
    provider = models.CharField(max_length=32)
    status = models.CharField(max_length=64)
    payload = models.JSONField(default=dict)
    received_at = models.DateTimeField(auto_now_add=True)


class Alert(models.Model):
    meter = models.ForeignKey(Meter, on_delete=models.CASCADE, related_name="alerts")
    kind = models.CharField(max_length=64)
    severity = models.CharField(max_length=16)
    message = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    acknowledged_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["meter", "acknowledged_at", "created_at"], name="alert_meter_open_idx"),
            models.Index(fields=["kind", "created_at"], name="alert_kind_time_idx"),
            # Déduplication à chaque télémétrie : « cette alerte existe-t-elle déjà pour ce compteur ? »
            models.Index(fields=["meter", "kind", "created_at"], name="alert_meter_kind_idx"),
        ]
        constraints = [
            models.CheckConstraint(condition=in_choices("severity", ["INFO", "WARNING", "CRITICAL"]), name="alert_severity_valid"),
        ]


class RelayCommand(models.Model):
    """Ordre de coupure / rétablissement demandé par l'abonné (cycle de vie : relay_commands.py).

    PENDING → SENT → RECEIVED → APPLIED, ou FAILED / EXPIRED ; SUPERSEDED si une demande plus
    récente la remplace. Chaque passage est inscrit dans RelayCommandEvent (historique).
    """

    PENDING = "PENDING"        # en attente : enregistrée, pas encore transmise au compteur
    SENT = "SENT"              # envoyée : partie dans une réponse au compteur
    RECEIVED = "RECEIVED"      # reçue : le compteur en a accusé réception (command_received)
    APPLIED = "APPLIED"        # exécutée : accusée par le compteur (command_acks) ou relais constaté
    FAILED = "FAILED"          # échouée : transmise plusieurs fois, jamais exécutée (relais en panne ?)
    EXPIRED = "EXPIRED"        # expirée : pas exécutée dans son délai de validité (compteur injoignable)
    SUPERSEDED = "SUPERSEDED"  # remplacée par une commande plus récente de l'abonné
    STATUSES = [PENDING, SENT, RECEIVED, APPLIED, FAILED, EXPIRED, SUPERSEDED]
    STATUS_CHOICES = [(value, value) for value in STATUSES]
    # Statuts « en cours » : au plus une commande de ce type par compteur.
    ACTIVE = [PENDING, SENT, RECEIVED]
    ON = "ON"
    OFF = "OFF"
    STATE_CHOICES = [(ON, ON), (OFF, OFF)]

    # Identifiant public unique, transmis au compteur et rappelé dans ses accusés.
    uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    meter = models.ForeignKey(Meter, on_delete=models.CASCADE, related_name="relay_commands")
    requested_state = models.CharField(max_length=3, choices=STATE_CHOICES)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=PENDING)
    requested_by = models.CharField(max_length=128)
    # Clé d'idempotence fournie par le client (en-tête Idempotency-Key) : un renvoi de la
    # même demande rend la commande déjà créée au lieu d'en créer une seconde.
    idempotency_key = models.CharField(max_length=64, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    # Au-delà, une commande non exécutée expire (le compteur était injoignable).
    expires_at = models.DateTimeField(null=True, blank=True)
    # Transmission au compteur : première réponse qui la contenait, et nombre de transmissions.
    sent_at = models.DateTimeField(null=True, blank=True)
    delivery_count = models.PositiveIntegerField(default=0)
    received_at = models.DateTimeField(null=True, blank=True)
    acknowledged_at = models.DateTimeField(null=True, blank=True)  # exécution

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["meter", "status"], name="relay_meter_status_idx")]
        constraints = [
            models.CheckConstraint(condition=in_choices("requested_state", ["ON", "OFF"]), name="relay_state_valid"),
            models.CheckConstraint(
                condition=in_choices("status", ["PENDING", "SENT", "RECEIVED", "APPLIED", "FAILED", "EXPIRED", "SUPERSEDED"]),
                name="relay_status_valid"),
            # Une seule commande en cours par compteur (la nouvelle remplace l'ancienne).
            models.UniqueConstraint(fields=["meter"], condition=Q(status__in=["PENDING", "SENT", "RECEIVED"]),
                                    name="uniq_relay_active_per_meter"),
            # Une clé d'idempotence ne désigne qu'une seule commande d'un compteur.
            models.UniqueConstraint(fields=["meter", "idempotency_key"], condition=~Q(idempotency_key=""),
                                    name="uniq_relay_idempotency_key"),
        ]

    def __str__(self):
        return f"{self.meter_id} {self.requested_state} {self.status} ({self.uuid})"


class RelayCommandEvent(models.Model):
    """Historique d'une commande de relais : une ligne par opération, jamais modifiée."""

    CREATED = "CREATED"
    STATUSES = ["CREATED", *RelayCommand.STATUSES]

    command = models.ForeignKey(RelayCommand, on_delete=models.CASCADE, related_name="events")
    # CREATED (demande enregistrée) ou le statut atteint (SENT : aussi chaque retransmission).
    status = models.CharField(max_length=16)
    at = models.DateTimeField()
    detail = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        ordering = ["at", "id"]
        indexes = [models.Index(fields=["command", "at"], name="relay_event_command_idx")]
        constraints = [
            models.CheckConstraint(
                condition=in_choices("status", ["CREATED", "PENDING", "SENT", "RECEIVED", "APPLIED", "FAILED", "EXPIRED", "SUPERSEDED"]),
                name="relay_event_status_valid"),
        ]


class NewsArticle(models.Model):
    title = models.CharField(max_length=180)
    summary = models.CharField(max_length=600)
    body = models.TextField(blank=True)
    category = models.CharField(max_length=80)
    territory = models.CharField(max_length=80)
    image_url = models.URLField(blank=True)
    source_url = models.URLField(blank=True)
    is_published = models.BooleanField(default=False)
    published_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-published_at", "-created_at"]


class AuthSession(models.Model):
    """Refresh token émis (connexion ou rotation), pour pouvoir le RÉVOQUER.

    Un JWT seul reste valable jusqu'à son expiration (7 jours) : sans cette table,
    « Se déconnecter » n'invalidait que le cookie du navigateur. Chaque refresh
    token porte un ``jti`` enregistré ici ; il n'est accepté qu'une seule fois.
    """

    REASON_ROTATION = "rotation"
    REASON_LOGOUT = "logout"
    REASON_REUSE = "reuse"

    jti = models.CharField(max_length=64, unique=True)
    username = models.CharField(max_length=150, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(db_index=True)  # purge des sessions expirées
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_reason = models.CharField(max_length=16, blank=True, default="")

    class Meta:
        constraints = [
            models.CheckConstraint(condition=in_choices("revoked_reason", ["", "rotation", "logout", "reuse"]),
                                   name="auth_session_reason_valid"),
        ]


class Reseller(models.Model):
    """Revendeur agréé : vend du crédit (tokens signés) aux abonnés.

    L'inscription est ouverte, mais un revendeur ne peut VENDRE qu'après
    vérification par Virunga (statut ``APPROVED``) du document de commerce
    (RCCM, Id. Nat., patente…) et de son emplacement. Les pièces jointes ne sont
    jamais servies publiquement : seul un administrateur peut les ouvrir.
    """

    STATUS_PENDING = "PENDING"
    STATUS_APPROVED = "APPROVED"
    STATUS_SUSPENDED = "SUSPENDED"
    STATUS_REJECTED = "REJECTED"
    STATUS_CHOICES = [(value, value) for value in (STATUS_PENDING, STATUS_APPROVED, STATUS_SUSPENDED, STATUS_REJECTED)]

    DOC_CHOICES = [
        ("RCCM", "Registre du commerce (RCCM)"),
        ("ID_NAT", "Identification nationale (Id. Nat.)"),
        ("PATENTE", "Patente / petit commerce"),
        ("AUTORISATION", "Autorisation d'ouverture (mairie / territoire)"),
        ("AUTRE", "Autre document officiel"),
    ]

    reseller_code = models.CharField(max_length=16, unique=True)
    username = models.CharField(max_length=150, unique=True)
    # Identité du commerçant
    last_name = models.CharField(max_length=80)
    middle_name = models.CharField(max_length=80, blank=True, default="")
    first_name = models.CharField(max_length=80)
    name_key = models.CharField(max_length=170, db_index=True, blank=True, default="")
    phone = models.CharField(max_length=24)
    phone_2 = models.CharField(max_length=24, blank=True, default="")
    email = models.EmailField(blank=True, default="")
    id_number = models.CharField("Numéro de pièce d'identité", max_length=64, blank=True, default="")
    # Commerce et document que seul le commerçant détient
    business_name = models.CharField(max_length=120)
    business_doc_type = models.CharField(max_length=16, choices=DOC_CHOICES)
    business_doc_number = models.CharField(max_length=64)
    business_doc_file = models.FileField(upload_to="resellers/documents/", blank=True)
    # Emplacement du point de vente
    shop_city = models.CharField(max_length=120)
    shop_locality = models.CharField(max_length=120, blank=True, default="")
    shop_avenue = models.CharField(max_length=120, blank=True, default="")
    shop_number = models.CharField(max_length=32, blank=True, default="")
    shop_landmark = models.CharField(max_length=160, blank=True, default="")
    sales_zone = models.CharField("Zone où il commence à vendre", max_length=255)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    location_photo = models.FileField(upload_to="resellers/locations/", blank=True)
    # Accès (même règle que l'abonné : code secret haché + verrouillage)
    secret_hash = models.CharField(max_length=128, blank=True, default="")
    failed_secret_attempts = models.PositiveSmallIntegerField(default=0)
    secret_locked_until = models.DateTimeField(null=True, blank=True)
    # Vérification par Virunga
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_PENDING)
    status_reason = models.CharField(max_length=255, blank=True, default="")
    reviewed_by = models.CharField(max_length=150, blank=True, default="")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    is_demo = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        # Un numéro WhatsApp = un revendeur (contrôlé aussi à l'inscription, avec un message clair).
        constraints = [
            models.UniqueConstraint(fields=["phone"], name="uniq_reseller_phone"),
            models.CheckConstraint(condition=in_choices("status", ["PENDING", "APPROVED", "SUSPENDED", "REJECTED"]),
                                   name="reseller_status_valid"),
            models.CheckConstraint(condition=in_choices("business_doc_type", ["RCCM", "ID_NAT", "PATENTE", "AUTORISATION", "AUTRE"]),
                                   name="reseller_doc_type_valid"),
            models.CheckConstraint(condition=Q(latitude__isnull=True) | Q(latitude__gte=-90, latitude__lte=90),
                                   name="reseller_latitude_range"),
            models.CheckConstraint(condition=Q(longitude__isnull=True) | Q(longitude__gte=-180, longitude__lte=180),
                                   name="reseller_longitude_range"),
        ]

    def __str__(self) -> str:
        return f"{self.business_name} — {self.first_name} {self.last_name} ({self.reseller_code})"

    @property
    def full_name(self) -> str:
        return " ".join(part for part in (self.first_name, self.last_name, self.middle_name) if part)

    def save(self, *args, **kwargs):
        # Clé de connexion « nom|prénom » toujours tenue à jour.
        from .accounts import name_key

        self.name_key = name_key(self.last_name, self.first_name)
        update_fields = kwargs.get("update_fields")
        if update_fields is not None and ("last_name" in update_fields or "first_name" in update_fields):
            kwargs["update_fields"] = {*update_fields, "name_key"}
        super().save(*args, **kwargs)

    @property
    def shop_address(self) -> str:
        street = " ".join(part for part in (self.shop_avenue and f"Av. {self.shop_avenue}",
                                            self.shop_number and f"n° {self.shop_number}") if part)
        return ", ".join(part for part in (street, self.shop_locality, self.shop_city) if part)


class ResellerSale(models.Model):
    """Vente de crédit par un revendeur : un token signé émis pour un compteur."""

    reseller = models.ForeignKey(Reseller, on_delete=models.PROTECT, related_name="sales")
    meter = models.ForeignKey(Meter, on_delete=models.PROTECT, related_name="reseller_sales")
    manual_token = models.OneToOneField(ManualToken, on_delete=models.PROTECT, related_name="sale")
    amount_cdf = models.DecimalField(max_digits=14, decimal_places=0)
    energy_kwh = models.DecimalField(max_digits=14, decimal_places=3)
    customer_phone = models.CharField(max_length=24, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        # Statistiques du revendeur (ventes du jour, des 7 derniers jours).
        indexes = [models.Index(fields=["reseller", "created_at"], name="sale_reseller_time_idx")]
        constraints = [
            models.CheckConstraint(condition=Q(amount_cdf__gt=0), name="sale_amount_positive"),
            models.CheckConstraint(condition=Q(energy_kwh__gt=0), name="sale_energy_positive"),
        ]

    def clean(self):
        # La vente et son token désignent le même compteur.
        if self.manual_token_id and self.meter_id and self.manual_token.meter_id != self.meter_id:
            raise ValidationError({"meter": "Le token vendu appartient à un autre compteur."})

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)


class Broadcast(models.Model):
    """Message de diffusion (coupure programmée, maintenance, information).

    L'administrateur fournit une information brute ; l'agent IA rédige un
    brouillon (DRAFT) que l'administrateur relit, corrige puis publie.
    Seuls les messages publiés sont visibles par les abonnés, filtrés par
    secteur (aucun secteur = tout le réseau).
    """

    KIND_OUTAGE = "COUPURE"
    KIND_MAINTENANCE = "MAINTENANCE"
    KIND_INFO = "INFORMATION"
    KIND_CHOICES = [(KIND_OUTAGE, "Coupure programmée"), (KIND_MAINTENANCE, "Maintenance"), (KIND_INFO, "Information")]
    STATUS_DRAFT = "DRAFT"
    STATUS_PUBLISHED = "PUBLISHED"
    STATUS_ARCHIVED = "ARCHIVED"
    STATUS_CHOICES = [(STATUS_DRAFT, "Brouillon"), (STATUS_PUBLISHED, "Publié"), (STATUS_ARCHIVED, "Archivé")]

    kind = models.CharField(max_length=16, choices=KIND_CHOICES, default=KIND_INFO)
    sector = models.ForeignKey(Sector, null=True, blank=True, on_delete=models.SET_NULL, related_name="broadcasts")
    raw_input = models.TextField()
    title = models.CharField(max_length=160)
    body = models.TextField()
    starts_at = models.DateTimeField(null=True, blank=True)
    ends_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_DRAFT, db_index=True)
    drafted_by_engine = models.CharField(max_length=32, default="modele")
    created_by = models.CharField(max_length=150)
    created_at = models.DateTimeField(auto_now_add=True)
    published_by = models.CharField(max_length=150, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(condition=in_choices("kind", ["COUPURE", "MAINTENANCE", "INFORMATION"]), name="broadcast_kind_valid"),
            models.CheckConstraint(condition=in_choices("status", ["DRAFT", "PUBLISHED", "ARCHIVED"]), name="broadcast_status_valid"),
            models.CheckConstraint(condition=Q(starts_at__isnull=True) | Q(ends_at__isnull=True) | Q(ends_at__gte=F("starts_at")),
                                   name="broadcast_period_ordered"),
            # Un avis publié porte sa date de publication.
            models.CheckConstraint(condition=Q(status="DRAFT") | Q(published_at__isnull=False), name="broadcast_published_has_date"),
        ]


class NotificationLog(models.Model):
    """Journal de CHAQUE envoi (e-mail, SMS, WhatsApp) : preuve de livraison et diagnostic.

    ``provider_message_id`` est l'identifiant rendu par le prestataire (SID Twilio,
    wamid Meta, Message-ID SMTP) : il permet de retrouver le message chez lui.
    """

    STATUS_SENT = "SENT"
    STATUS_FAILED = "FAILED"
    STATUS_CHOICES = [(STATUS_SENT, STATUS_SENT), (STATUS_FAILED, STATUS_FAILED)]

    # SET_NULL : le journal des envois est une piste d'audit, il survit à la suppression
    # du compteur ou du revendeur (le destinataire reste lisible dans « recipient »).
    meter = models.ForeignKey(Meter, null=True, blank=True, on_delete=models.SET_NULL, related_name="notification_logs")
    reseller = models.ForeignKey("Reseller", null=True, blank=True, on_delete=models.SET_NULL, related_name="notification_logs")
    alert = models.ForeignKey(Alert, null=True, blank=True, on_delete=models.SET_NULL, related_name="notification_logs")
    purpose = models.CharField(max_length=32)  # ALERTE, TOKEN, ESSAI, REVENDEUR…
    channel = models.CharField(max_length=16)  # email / sms / whatsapp
    provider = models.CharField(max_length=16)  # smtp / twilio / meta
    recipient = models.CharField(max_length=254)
    status = models.CharField(max_length=8, choices=STATUS_CHOICES, db_index=True)
    provider_message_id = models.CharField(max_length=128, blank=True, default="", db_index=True)
    error = models.CharField(max_length=500, blank=True, default="")
    attempts = models.PositiveSmallIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    # Accusé du prestataire reçu par webhook : sent / delivered / read / failed / undelivered.
    delivery_status = models.CharField(max_length=16, blank=True, default="")
    delivery_error = models.CharField(max_length=300, blank=True, default="")
    delivery_updated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["meter", "created_at"], name="notiflog_meter_time_idx")]
        constraints = [
            models.CheckConstraint(condition=in_choices("status", ["SENT", "FAILED"]), name="notiflog_status_valid"),
        ]


AI_PURPOSES = ("ABONNE", "ADMIN_AVIS", "ADMIN_QUESTION", "ADMIN_BROUILLON")
AI_ENGINES = ("LOCAL", "DEEPSEEK", "SECOURS")
AI_OUTCOMES = ("REPONDU", "REFUSE", "REPLI")


class AiUsage(models.Model):
    """Journal de l'IA : UNE ligne par question, SANS donnée personnelle.

    Ni la question, ni la réponse, ni l'abonné ne sont gardés : seulement l'usage (qui
    appelle : abonné ou administration), le moteur, le résultat, l'intention reconnue et les
    tokens facturés par DeepSeek. Sert au coût mensuel estimé affiché dans l'administration.
    """

    PURPOSES = AI_PURPOSES
    ENGINES = AI_ENGINES
    OUTCOMES = AI_OUTCOMES

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    purpose = models.CharField(max_length=16, choices=[(value, value) for value in AI_PURPOSES])
    engine = models.CharField(max_length=8, choices=[(value, value) for value in AI_ENGINES])
    outcome = models.CharField(max_length=8, choices=[(value, value) for value in AI_OUTCOMES])
    intent = models.CharField(max_length=40, blank=True, default="")
    prompt_tokens = models.PositiveIntegerField(default=0)
    completion_tokens = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(condition=in_choices("purpose", AI_PURPOSES), name="aiusage_purpose_valid"),
            models.CheckConstraint(condition=in_choices("engine", AI_ENGINES), name="aiusage_engine_valid"),
            models.CheckConstraint(condition=in_choices("outcome", AI_OUTCOMES), name="aiusage_outcome_valid"),
        ]

from django.db import models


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
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.first_name} {self.last_name} ({self.meter_code})"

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


class BudgetSetting(models.Model):
    meter = models.OneToOneField(Meter, on_delete=models.CASCADE, related_name="budget")
    limit_kwh = models.DecimalField(max_digits=14, decimal_places=3)
    warning_percentage = models.PositiveSmallIntegerField(default=80)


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

    def __str__(self) -> str:
        return f"{self.mode} {self.target_kwh} kWh ({self.meter_id})"


class Recharge(models.Model):
    SOURCE_CHOICES = [("APP_PAIEMENT", "APP_PAIEMENT"), ("SAISIE_MANUELLE", "SAISIE_MANUELLE")]
    STATUS_PENDING = "PENDING"
    STATUS_APPLIED = "APPLIED"
    STATUS_FAILED = "FAILED"
    STATUS_CHOICES = [(STATUS_PENDING, STATUS_PENDING), (STATUS_APPLIED, STATUS_APPLIED), (STATUS_FAILED, STATUS_FAILED)]
    meter = models.ForeignKey(Meter, on_delete=models.CASCADE, related_name="recharges")
    source = models.CharField(max_length=32, choices=SOURCE_CHOICES)
    energy_kwh = models.DecimalField(max_digits=14, decimal_places=3)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_APPLIED)
    applied_at = models.DateTimeField(null=True, blank=True)
    synced_at = models.DateTimeField(auto_now_add=True)
    # Instant où le crédit a été transmis au compteur (réponse de télémétrie).
    # Tant qu'il est nul, le solde local du compteur n'inclut pas encore cette recharge.
    delivered_at = models.DateTimeField(null=True, blank=True)
    provider_reference = models.CharField(max_length=128, blank=True, db_index=True)

    class Meta:
        indexes = [models.Index(fields=["meter", "status", "applied_at"], name="recharge_meter_status_idx")]
        constraints = [
            # Une référence de paiement ne crédite jamais deux fois le même compteur.
            models.UniqueConstraint(fields=["meter", "provider_reference"], condition=~models.Q(provider_reference=""),
                                    name="uniq_recharge_meter_reference"),
            models.CheckConstraint(condition=models.Q(energy_kwh__gt=0), name="recharge_energy_positive"),
        ]


class ManualToken(models.Model):
    token = models.CharField(max_length=256, unique=True)
    meter = models.ForeignKey(Meter, on_delete=models.CASCADE, related_name="manual_tokens")
    sequence = models.PositiveBigIntegerField()
    energy_kwh = models.DecimalField(max_digits=14, decimal_places=3)
    issued_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["meter", "sequence"], name="uniq_manual_token_meter_sequence"),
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
        ]


class RelayCommand(models.Model):
    PENDING = "PENDING"
    APPLIED = "APPLIED"
    SUPERSEDED = "SUPERSEDED"
    STATUS_CHOICES = [(PENDING, PENDING), (APPLIED, APPLIED), (SUPERSEDED, SUPERSEDED)]
    ON = "ON"
    OFF = "OFF"
    STATE_CHOICES = [(ON, ON), (OFF, OFF)]

    meter = models.ForeignKey(Meter, on_delete=models.CASCADE, related_name="relay_commands")
    requested_state = models.CharField(max_length=3, choices=STATE_CHOICES)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=PENDING)
    requested_by = models.CharField(max_length=128)
    created_at = models.DateTimeField(auto_now_add=True)
    acknowledged_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]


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
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_reason = models.CharField(max_length=16, blank=True, default="")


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


class NotificationLog(models.Model):
    """Journal de CHAQUE envoi (e-mail, SMS, WhatsApp) : preuve de livraison et diagnostic.

    ``provider_message_id`` est l'identifiant rendu par le prestataire (SID Twilio,
    wamid Meta, Message-ID SMTP) : il permet de retrouver le message chez lui.
    """

    STATUS_SENT = "SENT"
    STATUS_FAILED = "FAILED"
    STATUS_CHOICES = [(STATUS_SENT, STATUS_SENT), (STATUS_FAILED, STATUS_FAILED)]

    meter = models.ForeignKey(Meter, null=True, blank=True, on_delete=models.CASCADE, related_name="notification_logs")
    reseller = models.ForeignKey("Reseller", null=True, blank=True, on_delete=models.CASCADE, related_name="notification_logs")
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

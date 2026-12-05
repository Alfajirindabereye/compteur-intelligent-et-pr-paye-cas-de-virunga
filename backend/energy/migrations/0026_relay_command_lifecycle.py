"""Commandes de relais : identifiant unique, idempotence, statuts complets, historique.

- ``uuid`` : identifiant public unique (rempli pour les commandes existantes) ;
- ``idempotency_key`` (unique par compteur quand elle est fournie), ``expires_at``,
  ``received_at`` ;
- statuts SENT (envoyée), RECEIVED (reçue) et EXPIRED (expirée) ; une seule commande
  « en cours » (PENDING, SENT ou RECEIVED) par compteur ;
- ``RelayCommandEvent`` : historique de chaque commande. Celui des commandes existantes
  est reconstitué à partir de leurs dates (création, 1er envoi, exécution).

Retour arrière : SENT / RECEIVED redeviennent PENDING et EXPIRED devient FAILED avant que
les anciennes contraintes ne soient rétablies.
"""
import uuid
from datetime import timedelta

from django.db import migrations, models
from django.db.models import Q

ACTIVE = ["PENDING", "SENT", "RECEIVED"]
STATUSES = ["PENDING", "SENT", "RECEIVED", "APPLIED", "FAILED", "EXPIRED", "SUPERSEDED"]


def fill_existing(apps, schema_editor):
    RelayCommand = apps.get_model("energy", "RelayCommand")
    Event = apps.get_model("energy", "RelayCommandEvent")
    for command in RelayCommand.objects.all().iterator():
        command.uuid = uuid.uuid4()
        command.expires_at = command.created_at + timedelta(hours=24)
        if command.status == "PENDING" and command.sent_at:
            command.status = "SENT"
        command.save(update_fields=["uuid", "expires_at", "status"])
        events = [Event(command=command, status="CREATED", at=command.created_at,
                        detail=f"Demande enregistrée par {command.requested_by} (reprise de l'historique).")]
        # Jamais avant la création (horloges décalées) : l'historique reste chronologique.
        if command.sent_at:
            events.append(Event(command=command, status="SENT", at=max(command.sent_at, command.created_at),
                                detail="Transmise au compteur."))
        if command.status == "APPLIED" and command.acknowledged_at:
            events.append(Event(command=command, status="APPLIED", at=max(command.acknowledged_at, command.created_at),
                                detail="Exécutée."))
        elif command.status in ("FAILED", "SUPERSEDED"):
            events.append(Event(command=command, status=command.status, at=command.acknowledged_at or command.created_at,
                                detail="Statut repris de l'historique (date exacte inconnue)."))
        Event.objects.bulk_create(events)


def back_to_old_statuses(apps, schema_editor):
    RelayCommand = apps.get_model("energy", "RelayCommand")
    RelayCommand.objects.filter(status__in=["SENT", "RECEIVED"]).update(status="PENDING")
    RelayCommand.objects.filter(status="EXPIRED").update(status="FAILED")


class Migration(migrations.Migration):

    dependencies = [("energy", "0025_mark_seeded_demo_meter")]

    operations = [
        migrations.RemoveConstraint(model_name="relaycommand", name="relay_status_valid"),
        migrations.RemoveConstraint(model_name="relaycommand", name="uniq_relay_pending_per_meter"),
        migrations.AddField(model_name="relaycommand", name="uuid", field=models.UUIDField(null=True, editable=False)),
        migrations.AddField(model_name="relaycommand", name="idempotency_key",
                            field=models.CharField(blank=True, default="", max_length=64)),
        migrations.AddField(model_name="relaycommand", name="expires_at", field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name="relaycommand", name="received_at", field=models.DateTimeField(blank=True, null=True)),
        migrations.AlterField(
            model_name="relaycommand", name="status",
            field=models.CharField(choices=[(s, s) for s in STATUSES], default="PENDING", max_length=16)),
        migrations.CreateModel(
            name="RelayCommandEvent",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("status", models.CharField(max_length=16)),
                ("at", models.DateTimeField()),
                ("detail", models.CharField(blank=True, default="", max_length=255)),
                ("command", models.ForeignKey(on_delete=models.deletion.CASCADE, related_name="events", to="energy.relaycommand")),
            ],
            options={
                "ordering": ["at", "id"],
                "indexes": [models.Index(fields=["command", "at"], name="relay_event_command_idx")],
                "constraints": [models.CheckConstraint(
                    condition=Q(status__in=["CREATED", *STATUSES]), name="relay_event_status_valid")],
            },
        ),
        migrations.RunPython(fill_existing, migrations.RunPython.noop),
        migrations.AlterField(model_name="relaycommand", name="uuid",
                              field=models.UUIDField(default=uuid.uuid4, editable=False, unique=True)),
        migrations.AddConstraint(
            model_name="relaycommand",
            constraint=models.CheckConstraint(condition=Q(status__in=STATUSES), name="relay_status_valid")),
        migrations.AddConstraint(
            model_name="relaycommand",
            constraint=models.UniqueConstraint(condition=Q(status__in=ACTIVE), fields=("meter",), name="uniq_relay_active_per_meter")),
        migrations.AddConstraint(
            model_name="relaycommand",
            constraint=models.UniqueConstraint(condition=~Q(idempotency_key=""), fields=("meter", "idempotency_key"),
                                               name="uniq_relay_idempotency_key")),
        # Exécutée en premier lors d'un retour arrière : les statuts nouveaux disparaissent
        # avant que l'ancienne contrainte ne soit rétablie.
        migrations.RunPython(migrations.RunPython.noop, back_to_old_statuses),
    ]

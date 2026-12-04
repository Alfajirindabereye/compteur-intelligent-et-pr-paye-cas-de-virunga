"""Séries de consommation calculées depuis les télémétries persistées.

L'énergie du compteur est CUMULÉE : la consommation d'une période est une différence
d'énergie cumulée. Aucune valeur n'est inventée : une période sans relevé vaut 0 kWh
(``no_data``) et un trou entre deux relevés est réparti et marqué ``estimated``.
"""
from datetime import date, datetime, time, timedelta
from typing import NamedTuple

from django.db import connection
from django.db.models import Max, Min
from django.db.models.functions import Substr, TruncHour
from django.utils import timezone


class Reading(NamedTuple):
    """Relevé réduit à ce qu'utilisent les séries (même attributs que ``Telemetry``)."""

    applied_at: datetime
    energy_kwh: float


def _hour_bucket():
    """Expression « heure locale du relevé » pour le regroupement.

    PostgreSQL : ``date_trunc`` natif. SQLite (développement) : ``TruncHour`` y appelle une
    fonction Python POUR CHAQUE LIGNE ; quand le fuseau est décalé d'un nombre entier
    d'heures (Goma : UTC+2, sans heure d'été), l'heure locale et l'heure UTC délimitent les
    mêmes tranches, donc on regroupe sur le texte stocké « AAAA-MM-JJ HH » (UTC), sans appel
    Python. Seuls les regroupements en dépendent, jamais les valeurs renvoyées.
    """
    offset = timezone.localtime().utcoffset()
    if connection.vendor == "sqlite" and offset is not None and offset.total_seconds() % 3600 == 0:
        return Substr("applied_at", 1, 13)
    return TruncHour("applied_at", tzinfo=timezone.get_current_timezone())


def hourly_readings(telemetry_queryset) -> list[Reading]:
    """Résumé horaire calculé PAR LA BASE : au plus 2 relevés par heure.

    L'énergie du compteur est cumulée (croissante) : dans une heure, le premier relevé
    porte l'énergie minimale et le dernier l'énergie maximale. Les séries horaires,
    journalières et hebdomadaires ne lisent que ces deux valeurs par heure : le résultat
    est identique à celui obtenu avec tous les relevés, mais 30 jours de mesures toutes
    les 5 s (≈ 500 000 lignes) deviennent ≈ 1 440 lignes, agrégées via l'index
    (compteur, applied_at) au lieu d'être chargées en mémoire.
    """
    buckets = (
        telemetry_queryset.order_by()
        .annotate(bucket=_hour_bucket())
        .values("bucket")
        .annotate(first_at=Min("applied_at"), last_at=Max("applied_at"),
                  low=Min("energy_kwh"), high=Max("energy_kwh"))
        .order_by("bucket")
    )
    readings: list[Reading] = []
    for row in buckets:
        readings.append(Reading(row["first_at"], float(row["low"])))
        if row["last_at"] != row["first_at"]:
            readings.append(Reading(row["last_at"], float(row["high"])))
    return readings


def local_day_start(day: date) -> datetime:
    """Minuit (heure locale) du jour donné, en date-heure avec fuseau : borne indexable."""
    return timezone.make_aware(datetime.combine(day, time.min))


DAILY_PERIODS = [
    ("Nuit", range(0, 6)),
    ("Matin", range(6, 12)),
    ("Après-midi", range(12, 18)),
    ("Soirée", range(18, 24)),
]

WEEKDAY_LABELS = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"]


def daily_consumption_breakdown(hourly_entries):
    """Répartit la consommation horaire en 4 périodes de la journée.

    Les données proviennent des télémétries persistées (aucune valeur inventée) :
    chaque entrée horaire est affectée à sa période selon son heure.
    """
    totals = {name: 0.0 for name, _ in DAILY_PERIODS}
    for entry in hourly_entries:
        hour = int(entry.get("label", "00:00")[:2])
        for name, hours in DAILY_PERIODS:
            if hour in hours:
                totals[name] += float(entry.get("kwh", 0.0))
                break
    return [{"label": name, "kwh": round(value, 3)} for name, value in totals.items()]


def weekly_consumption_breakdown(telemetry_rows, reference=None):
    """Consommation par jour calendaire sur les 7 derniers jours.

    L'énergie cumulée du compteur ne fait qu'augmenter : la consommation d'un
    jour = énergie au dernier relevé du jour − énergie au premier relevé du
    jour. Les jours sans relevé sont renvoyés à 0 kWh (aucune donnée inventée).
    """
    reference = timezone.localtime(reference or timezone.now())
    by_day = {}
    for row in telemetry_rows:
        key = timezone.localtime(row.applied_at).strftime("%Y-%m-%d")
        energy = float(row.energy_kwh)
        low, high = by_day.get(key, (None, None))
        by_day[key] = (
            energy if low is None else min(low, energy),
            energy if high is None else max(high, energy),
        )
    breakdown = []
    for index in range(6, -1, -1):
        day = (reference - timedelta(days=index)).date()
        key = day.strftime("%Y-%m-%d")
        low, high = by_day.get(key, (None, None))
        kwh = 0.0 if low is None else round(max(high - low, 0.0), 3)
        breakdown.append({"label": WEEKDAY_LABELS[day.weekday()], "date": key, "kwh": kwh})
    return breakdown


def hourly_series(telemetry_rows, recharges=None, start=None, end=None):
    """Série horaire : consommation = différence d'énergie cumulée.

    L'énergie du compteur est cumulée ; la consommation d'une heure est la différence
    entre le dernier relevé de cette heure et le dernier relevé connu avant elle.

    Avec ``start``/``end``, toutes les heures de la fenêtre sont rendues, dans l'ordre,
    sur une échelle de temps régulière :
    - heure couverte par des relevés : consommation mesurée ;
    - heures sans relevé ENTRE deux relevés : l'énergie mesurée entre ces deux relevés
      (exacte, le compteur est cumulatif) est répartie également sur la période et ces
      heures sont marquées ``estimated: true`` (index estimé), au lieu d'un pic
      artificiel sur la première heure après le trou ;
    - heures sans relevé avant le premier ou après le dernier : 0 kWh, ``no_data: true``.
    """
    first_by_hour, last_by_hour = {}, {}
    for row in telemetry_rows:
        key = timezone.localtime(row.applied_at).replace(minute=0, second=0, microsecond=0)
        energy = float(row.energy_kwh)
        first_by_hour.setdefault(key, energy)
        last_by_hour[key] = energy
    recharge_by_hour = {}
    for recharge in recharges or []:
        if recharge.applied_at:
            key = timezone.localtime(recharge.applied_at).replace(minute=0, second=0, microsecond=0)
            recharge_by_hour[key] = recharge.source

    if start is not None:
        hour = timezone.localtime(start).replace(minute=0, second=0, microsecond=0)
        last = timezone.localtime(end or timezone.now()).replace(minute=0, second=0, microsecond=0)
        slots = []
        while hour <= last:
            slots.append(hour)
            hour += timedelta(hours=1)
    else:
        # Sans fenêtre : du premier au dernier relevé, sans trou dans l'échelle de temps.
        slots = []
        if last_by_hour:
            hour, last = min(last_by_hour), max(last_by_hour)
            while hour <= last:
                slots.append(hour)
                hour += timedelta(hours=1)

    values = {key: {"kwh": 0.0, "no_data": True} for key in slots}
    known = sorted(last_by_hour)
    for index, key in enumerate(known):
        if index == 0:
            # Premier relevé de la fenêtre : seule la consommation interne à l'heure est connue.
            values[key] = {"kwh": max(last_by_hour[key] - first_by_hour[key], 0.0)}
            continue
        previous = known[index - 1]
        span = int((key - previous).total_seconds() // 3600)  # heures couvertes depuis le relevé précédent
        energy = max(last_by_hour[key] - last_by_hour[previous], 0.0)
        if span <= 1:
            values[key] = {"kwh": energy}
            continue
        share = energy / span
        for step in range(1, span + 1):
            values[previous + timedelta(hours=step)] = {"kwh": share, "estimated": True}

    points = []
    for key in slots:
        value = values.get(key, {"kwh": 0.0, "no_data": True})
        entry = {"label": key.strftime("%H:00"), "date": key.strftime("%Y-%m-%d"), "kwh": round(value["kwh"], 3)}
        if value.get("no_data"):
            entry["no_data"] = True
        if value.get("estimated"):
            entry["estimated"] = True
        if key in recharge_by_hour:
            entry["recharge"] = recharge_by_hour[key]
        points.append(entry)
    return points


def daily_series(telemetry_rows, start_date, end_date, weekday_labels=False):
    """Série journalière entre deux dates incluses.

    Chaque jour = énergie au dernier relevé du jour − énergie au premier relevé.
    Un jour sans relevé vaut 0 kWh (aucune donnée inventée).
    """
    by_day = {}
    for row in telemetry_rows:
        key = timezone.localtime(row.applied_at).strftime("%Y-%m-%d")
        energy = float(row.energy_kwh)
        low, high = by_day.get(key, (None, None))
        by_day[key] = (
            energy if low is None else min(low, energy),
            energy if high is None else max(high, energy),
        )
    points = []
    for offset in range((end_date - start_date).days + 1):
        day = start_date + timedelta(days=offset)
        key = day.strftime("%Y-%m-%d")
        low, high = by_day.get(key, (None, None))
        kwh = 0.0 if low is None else round(max(high - low, 0.0), 3)
        points.append(
            {
                "label": WEEKDAY_LABELS[day.weekday()] if weekday_labels else day.strftime("%d/%m"),
                "date": key,
                "kwh": kwh,
            }
        )
    return points

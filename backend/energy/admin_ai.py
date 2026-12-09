"""IA côté administration : LECTURE SEULE, l'humain décide toujours.

- ``items_to_review`` : liste « à vérifier » triée par gravité, avec la raison (capot ouvert,
  consommation alors que le courant devrait être coupé, crédit apparu sans paiement, compteur
  longtemps hors ligne, pic de consommation) ;
- ``forecast`` : prévision de consommation sur 7 jours (régression linéaire sur 14 jours, ou
  moyenne mobile si l'historique est court), calculée à la main, sans dépendance ;
- ``daily_summary`` : résumé du jour (recharges, revenus en FC, alertes, compteurs hors ligne) ;
- ``answer_stat_question`` : questions en langage naturel, traduites vers des requêtes
  AGRÉGÉES prédéfinies (jamais de SQL libre ; DeepSeek, s'il est configuré, choisit seulement
  l'intention dans une liste fermée) ;
- ``draft_message`` : brouillon de message à un client, relu par l'administrateur, JAMAIS envoyé.

Rien ici ne coupe un compteur, ne crédite, ni n'envoie de message.
"""
from __future__ import annotations

import json
import logging
import os
import re
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db.models import Count, Max, Min, Q, Sum
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import Throttled
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from . import ai_usage
from .assistant import EMOJI, norm, num
from .consumption import local_day_start
from .models import Alert, Meter, Recharge, Reseller, ResellerSale, Telemetry
from .permissions import IsAdministrator
from .services import deepseek_chat
from .tariff import CDF_PER_KWH, CDF_PER_USD

logger = logging.getLogger(__name__)

SEVERITY_RANK = {"CRITIQUE": 0, "ELEVEE": 1, "MOYENNE": 2}
SPIKE_FACTOR = 3.0
SPIKE_MIN_KWH = 2.0
UNEXPLAINED_CREDIT_KWH = 1.0


def _llm_enabled() -> bool:
    return bool(settings.DEEPSEEK_API_KEY) and os.getenv("DJANGO_TESTING") != "true"


def _span(queryset) -> float:
    """Énergie consommée sur un ensemble de mesures (index cumulé : max − min)."""
    span = queryset.aggregate(low=Min("energy_kwh"), high=Max("energy_kwh"), count=Count("id"))
    if span["count"] < 2:
        return 0.0
    return max(float(span["high"]) - float(span["low"]), 0.0)


# ---------------------------------------------------------------------------
# Liste « à vérifier »
# ---------------------------------------------------------------------------
def _item(severity, meter, kind, reason, since=None) -> dict:
    return {
        "severity": severity,
        "kind": kind,
        "meter_id": meter.meter_id,
        "sector": meter.sector.name if meter.sector_id else "",
        "reason": reason,
        "since": since.isoformat() if since else None,
    }


def items_to_review(now=None, limit: int = 100) -> list[dict]:
    now = now or timezone.now()
    items = []

    # 1. Capot ouvert non traité : signe de fraude possible.
    for alert in Alert.objects.filter(kind="BOITIER_OUVERT", acknowledged_at__isnull=True).select_related("meter__sector")[:50]:
        items.append(_item("CRITIQUE", alert.meter, "CAPOT_OUVERT",
                           "Capot du compteur ouvert, alerte non traitée : visite à prévoir (fraude possible).",
                           alert.created_at))

    # 2. Puissance mesurée alors que le courant devrait être coupé (solde nul ou relais ouvert).
    suspicious = (Telemetry.objects.filter(applied_at__gte=now - timedelta(hours=24), power_w__gt=50)
                  .filter(Q(balance_kwh__lte=0) | Q(relay_status="OFF"))
                  .values("meter").annotate(count=Count("id"), first=Min("applied_at")))
    meters = Meter.objects.select_related("sector").in_bulk([row["meter"] for row in suspicious])
    for row in suspicious:
        meter = meters.get(row["meter"])
        if meter:
            items.append(_item("CRITIQUE", meter, "ENERGIE_SANS_CREDIT",
                               f"{row['count']} mesure(s) de consommation en 24 h alors que le courant devait être coupé "
                               "(solde nul ou relais ouvert) : dérivation possible.", row["first"]))

    window_start = now - timedelta(days=7)
    active = (Meter.objects.select_related("sector")
              .filter(telemetry__applied_at__gte=window_start).distinct()[:500])
    for meter in active:
        readings = meter.telemetry.filter(applied_at__gte=window_start)
        first = readings.order_by("applied_at").first()
        last = readings.order_by("-applied_at").first()
        if first and last and first.pk != last.pk:
            # 3. Crédit apparu sans paiement : solde final > solde initial + recharges − consommation.
            consumed = max(float(last.energy_kwh) - float(first.energy_kwh), 0.0)
            recharged = float(meter.recharges.filter(status=Recharge.STATUS_APPLIED, applied_at__gt=first.applied_at,
                                                     applied_at__lte=last.applied_at)
                              .aggregate(total=Sum("energy_kwh"))["total"] or 0)
            expected = float(first.balance_kwh) + recharged - consumed
            unexplained = float(last.balance_kwh) - expected
            if unexplained > max(UNEXPLAINED_CREDIT_KWH, 0.1 * max(expected, 0)):
                items.append(_item("ELEVEE", meter, "CREDIT_SANS_PAIEMENT",
                                   f"{num(unexplained)} kWh de crédit apparus sur 7 jours sans recharge correspondante.",
                                   first.applied_at))
        # 5. Pic : dernières 24 h > 3 × la moyenne des 6 jours précédents.
        last_day = _span(meter.telemetry.filter(applied_at__gte=now - timedelta(hours=24)))
        before = _span(meter.telemetry.filter(applied_at__gte=window_start, applied_at__lt=now - timedelta(hours=24))) / 6
        if last_day >= SPIKE_MIN_KWH and before > 0 and last_day > SPIKE_FACTOR * before:
            items.append(_item("MOYENNE", meter, "PIC_CONSOMMATION",
                               f"{num(last_day)} kWh en 24 h contre {num(before)} kWh par jour d'habitude "
                               f"(× {num(last_day / before, 1)}).", now - timedelta(hours=24)))

    # 4. Compteur longtemps silencieux.
    for meter in Meter.objects.select_related("sector").filter(last_seen_at__lt=now - timedelta(hours=24))[:200]:
        hours = (now - meter.last_seen_at).total_seconds() / 3600
        severity = "ELEVEE" if hours >= 72 else "MOYENNE"
        items.append(_item(severity, meter, "HORS_LIGNE_LONGTEMPS",
                           f"Aucune mesure depuis {num(hours / 24, 1)} jour(s) : réseau, panne ou compteur débranché.",
                           meter.last_seen_at))

    items.sort(key=lambda item: (SEVERITY_RANK[item["severity"]], item["since"] or ""))
    return items[:limit]


# ---------------------------------------------------------------------------
# Prévision sur 7 jours
# ---------------------------------------------------------------------------
def daily_history(meter: Meter | None = None, days: int = 14, today=None) -> list[dict]:
    today = today or timezone.localdate()
    rows = []
    for offset in range(days, 0, -1):
        day = today - timedelta(days=offset)
        start, end = local_day_start(day), local_day_start(day + timedelta(days=1))
        queryset = Telemetry.objects.filter(applied_at__gte=start, applied_at__lt=end)
        if meter is not None:
            total = _span(queryset.filter(meter=meter))
        else:
            spans = queryset.values("meter").annotate(low=Min("energy_kwh"), high=Max("energy_kwh"), n=Count("id"))
            total = sum(max(float(row["high"]) - float(row["low"]), 0.0) for row in spans if row["n"] >= 2)
        rows.append({"date": day.isoformat(), "kwh": round(total, 3)})
    return rows


def forecast(meter: Meter | None = None, horizon: int = 7, today=None) -> dict:
    today = today or timezone.localdate()
    history = daily_history(meter, 14, today)
    points = [(index, row["kwh"]) for index, row in enumerate(history) if row["kwh"] > 0]
    if len(points) < 2:
        return {"method": "historique insuffisant", "history": history, "forecast": [], "total_kwh": None}
    if len(points) >= 7:
        count = len(points)
        mean_x = sum(x for x, _ in points) / count
        mean_y = sum(y for _, y in points) / count
        var = sum((x - mean_x) ** 2 for x, _ in points)
        slope = sum((x - mean_x) * (y - mean_y) for x, y in points) / var if var else 0.0
        intercept = mean_y - slope * mean_x
        method = "régression linéaire sur 14 jours"

        def predict(index):
            return max(intercept + slope * index, 0.0)
    else:
        average = sum(y for _, y in points[-7:]) / len(points[-7:])
        method = "moyenne des derniers jours"

        def predict(index):
            return average
    rows = []
    for step in range(1, horizon + 1):
        value = predict(len(history) - 1 + step)
        rows.append({"date": (today + timedelta(days=step - 1)).isoformat(), "kwh": round(value, 3),
                     "fc": round(value * float(CDF_PER_KWH))})
    total = sum(row["kwh"] for row in rows)
    return {"method": method, "history": history, "forecast": rows, "total_kwh": round(total, 3),
            "total_fc": round(total * float(CDF_PER_KWH))}


# ---------------------------------------------------------------------------
# Statistiques agrégées (réutilisées par le résumé et les questions)
# ---------------------------------------------------------------------------
def _period(name: str, now=None):
    now = now or timezone.now()
    today = timezone.localdate(now)
    if name == "hier":
        return local_day_start(today - timedelta(days=1)), local_day_start(today), "hier"
    if name == "semaine":
        return now - timedelta(days=7), now, "sur 7 jours"
    if name == "mois":
        return now - timedelta(days=30), now, "sur 30 jours"
    return local_day_start(today), now, "aujourd'hui"


def revenue(start, end) -> dict:
    online = Recharge.objects.filter(status=Recharge.STATUS_APPLIED, applied_at__gte=start, applied_at__lt=end,
                                     amount__isnull=False)
    cdf = online.filter(currency="CDF").aggregate(total=Sum("amount"))["total"] or Decimal("0")
    usd = online.filter(currency="USD").aggregate(total=Sum("amount"))["total"] or Decimal("0")
    resellers = ResellerSale.objects.filter(created_at__gte=start, created_at__lt=end).aggregate(
        total=Sum("amount_cdf"), count=Count("id"), kwh=Sum("energy_kwh"))
    reseller_cdf = resellers["total"] or Decimal("0")
    return {
        "total_fc": float(cdf + usd * CDF_PER_USD + reseller_cdf),
        "online_fc": float(cdf + usd * CDF_PER_USD),
        "resellers_fc": float(reseller_cdf),
        "reseller_sales": resellers["count"],
    }


def recharges_stats(start, end) -> dict:
    applied = Recharge.objects.filter(status=Recharge.STATUS_APPLIED, applied_at__gte=start, applied_at__lt=end)
    data = applied.aggregate(count=Count("id"), kwh=Sum("energy_kwh"))
    return {"count": data["count"], "kwh": float(data["kwh"] or 0)}


def alerts_stats(start, end) -> dict:
    rows = Alert.objects.filter(created_at__gte=start, created_at__lt=end).values("severity").annotate(n=Count("id"))
    by_severity = {row["severity"]: row["n"] for row in rows}
    return {"total": sum(by_severity.values()), "by_severity": by_severity}


def offline_meters() -> int:
    return Meter.objects.filter(device_status="OFFLINE").count()


def daily_summary(now=None) -> dict:
    now = now or timezone.now()
    start, end, _ = _period("aujourdhui", now)
    money = revenue(start, end)
    recharges = recharges_stats(start, end)
    alerts = alerts_stats(start, end)
    offline = offline_meters()
    total_meters = Meter.objects.count()
    critical = alerts["by_severity"].get("CRITICAL", 0)
    to_review = items_to_review(now)
    text = (
        f"Aujourd'hui : {recharges['count']} recharge(s) pour {num(recharges['kwh'])} kWh, "
        f"{num(money['total_fc'], 0)} FC encaissés ({num(money['online_fc'], 0)} FC en ligne, "
        f"{num(money['resellers_fc'], 0)} FC chez les revendeurs). "
        f"{alerts['total']} alerte(s) dont {critical} critique(s). "
        f"{offline} compteur(s) hors ligne sur {total_meters}. "
        f"{len(to_review)} point(s) à vérifier"
        + (f", dont {sum(1 for item in to_review if item['severity'] == 'CRITIQUE')} critique(s)." if to_review else ".")
    )
    return {"date": timezone.localdate(now).isoformat(), "text": text, "revenue": money, "recharges": recharges,
            "alerts": alerts, "offline_meters": offline, "total_meters": total_meters, "to_review": len(to_review)}


# ---------------------------------------------------------------------------
# Questions en langage naturel → requêtes agrégées prédéfinies (jamais de SQL libre)
# ---------------------------------------------------------------------------
STAT_INTENTS = {
    "revenus": "Revenus encaissés (FC) sur une période",
    "recharges": "Nombre de recharges et kWh vendus sur une période",
    "alertes": "Nombre d'alertes (et critiques) sur une période",
    "hors_ligne": "Compteurs hors ligne en ce moment",
    "compteurs": "Nombre de compteurs et d'abonnés",
    "secteurs": "Secteur qui consomme le plus sur 7 jours",
    "revendeurs": "Revendeurs en attente de vérification",
    "a_verifier": "Points à vérifier (anomalies)",
}
STAT_EXAMPLES = (
    "Combien avons-nous encaissé aujourd'hui ?", "Combien de recharges cette semaine ?",
    "Combien de compteurs sont hors ligne ?", "Quel secteur consomme le plus ?",
    "Combien d'alertes critiques hier ?", "Combien de revendeurs attendent une vérification ?",
)


def _keyword_intent(question: str) -> tuple[str | None, str]:
    text = norm(question)
    period = "aujourdhui"
    if "hier" in text:
        period = "hier"
    elif re.search(r"semaine|7 jours|sept jours", text):
        period = "semaine"
    elif re.search(r"\bmois\b|30 jours", text):
        period = "mois"
    rules = (
        ("revenus", r"revenu|recette|encaiss|chiffre d'affaire|argent|gagne|\bfc\b"),
        ("hors_ligne", r"hors ligne|deconnect|silencieu|ne communiqu"),
        ("revendeurs", r"revendeur"),
        ("secteurs", r"secteur|quartier|zone"),
        ("alertes", r"alerte|anomal|incident"),
        ("a_verifier", r"verifier|fraude|suspect"),
        ("recharges", r"recharge|vendu|vente|kwh"),
        ("compteurs", r"combien de compteurs|abonnes|nombre de compteurs|clients"),
    )
    for intent, pattern in rules:
        if re.search(pattern, text):
            return intent, period
    return None, period


def _llm_intent(question: str) -> tuple[str | None, str] | None:
    """DeepSeek choisit SEULEMENT une intention dans la liste fermée (aucune requête générée)."""
    choices = "\n".join(f"- {key} : {label}" for key, label in STAT_INTENTS.items())
    system = ("Classe la question d'un administrateur dans UNE intention de la liste, et une période parmi "
              "aujourdhui, hier, semaine, mois. Réponds uniquement en JSON : {\"intent\": \"…\", \"periode\": \"…\"}. "
              f"Si aucune intention ne convient, intent = null.\n{choices}")
    try:
        raw = deepseek_chat(system, question, api_key=settings.DEEPSEEK_API_KEY, base_url=settings.DEEPSEEK_BASE_URL,
                            model=settings.DEEPSEEK_MODEL, timeout=settings.DEEPSEEK_TIMEOUT, max_tokens=60,
                            purpose="ADMIN_QUESTION")
        data = json.loads(re.search(r"\{.*\}", raw, re.S).group(0))
    except Exception:
        logger.warning("Classement DeepSeek indisponible : mots-clés", exc_info=True)
        return None
    intent = data.get("intent")
    period = data.get("periode") if data.get("periode") in ("aujourdhui", "hier", "semaine", "mois") else "aujourdhui"
    return (intent if intent in STAT_INTENTS else None), period


def answer_stat_question(question: str) -> dict:
    engine = "rules"
    intent, period = _keyword_intent(question)
    if intent is None and _llm_enabled():
        chosen = _llm_intent(question)
        if chosen:
            intent, period = chosen
            engine = "deepseek"
    if intent is None:
        ai_usage.record("ADMIN_QUESTION", "LOCAL", "REFUSE", "inconnu")
        return {"intent": None, "engine": engine, "answer": "Je réponds seulement aux questions sur les statistiques "
                "prévues. Exemples : " + " ; ".join(f"« {example} »" for example in STAT_EXAMPLES), "data": None}
    start, end, label = _period(period)
    if intent == "revenus":
        data = revenue(start, end)
        text = (f"Revenus {label} : {num(data['total_fc'], 0)} FC ({num(data['online_fc'], 0)} FC en ligne, "
                f"{num(data['resellers_fc'], 0)} FC chez les revendeurs, {data['reseller_sales']} vente(s)).")
    elif intent == "recharges":
        data = recharges_stats(start, end)
        text = f"Recharges {label} : {data['count']}, pour {num(data['kwh'])} kWh."
    elif intent == "alertes":
        data = alerts_stats(start, end)
        text = (f"Alertes {label} : {data['total']}, dont {data['by_severity'].get('CRITICAL', 0)} critique(s) et "
                f"{data['by_severity'].get('WARNING', 0)} avertissement(s).")
    elif intent == "hors_ligne":
        data = {"offline": offline_meters(), "total": Meter.objects.count()}
        text = f"{data['offline']} compteur(s) hors ligne sur {data['total']}."
    elif intent == "compteurs":
        data = {"meters": Meter.objects.count(), "real": Meter.objects.filter(is_demo=False).count()}
        text = f"{data['meters']} compteur(s) enregistrés, dont {data['real']} réel(s) (hors démonstration)."
    elif intent == "secteurs":
        since = timezone.now() - timedelta(days=7)
        spans = (Telemetry.objects.filter(applied_at__gte=since).values("meter__sector__name", "meter")
                 .annotate(low=Min("energy_kwh"), high=Max("energy_kwh")))
        per_sector = {}
        for row in spans:
            per_sector[row["meter__sector__name"]] = per_sector.get(row["meter__sector__name"], 0.0) + max(
                float(row["high"]) - float(row["low"]), 0.0)
        ranking = sorted(per_sector.items(), key=lambda item: -item[1])[:5]
        data = {"sectors": [{"sector": name, "kwh": round(kwh, 3)} for name, kwh in ranking]}
        text = ("Consommation sur 7 jours par secteur : " + " ; ".join(f"{name} {num(kwh)} kWh" for name, kwh in ranking)
                if ranking else "Aucune mesure sur les 7 derniers jours.")
    elif intent == "revendeurs":
        data = {"pending": Reseller.objects.filter(status=Reseller.STATUS_PENDING).count()}
        text = f"{data['pending']} revendeur(s) attendent une vérification."
    else:
        items = items_to_review()
        data = {"count": len(items), "critical": sum(1 for item in items if item["severity"] == "CRITIQUE")}
        text = f"{data['count']} point(s) à vérifier, dont {data['critical']} critique(s) : voir la liste « À vérifier »."
    if engine == "rules":
        ai_usage.record("ADMIN_QUESTION", "LOCAL", "REPONDU", intent)
    return {"intent": intent, "engine": engine, "period": period, "answer": text, "data": data}


# ---------------------------------------------------------------------------
# Brouillons de messages aux clients (jamais envoyés par l'IA)
# ---------------------------------------------------------------------------
DRAFT_KINDS = {
    "CREDIT_BAS": "Crédit bas",
    "HORS_LIGNE": "Compteur hors ligne",
    "VERIFICATION": "Visite de vérification",
    "PANNE_SECTEUR": "Panne dans le secteur",
    "LIBRE": "Message libre",
}


def template_message(kind: str, meter: Meter | None, note: str) -> str:
    name = (meter.subscriber_first_name or "").strip() if meter else ""
    hello = f"Bonjour {name}," if name else "Bonjour,"
    note = note.strip().rstrip(".")
    if kind == "CREDIT_BAS" and meter:
        body = (f"le crédit de votre compteur {meter.meter_id} est de {num(meter.balance_kwh)} kWh. Pour éviter la "
                "coupure, rechargez par M-Pesa, Airtel Money, Orange Money, carte ou chez un revendeur agréé.")
    elif kind == "HORS_LIGNE" and meter:
        last = timezone.localtime(meter.last_seen_at).strftime("%d/%m/%Y à %H:%M") if meter.last_seen_at else "un moment"
        body = (f"votre compteur {meter.meter_id} ne nous envoie plus de mesures depuis le {last}. Il continue de "
                "fonctionner. Si le courant est absent, répondez à ce message et un agent vous rappellera.")
    elif kind == "VERIFICATION" and meter:
        body = (f"un agent de Virunga Smart Energy passera vérifier votre compteur {meter.meter_id}. Il portera son "
                "badge ; ne laissez personne d'autre ouvrir le compteur.")
    elif kind == "PANNE_SECTEUR":
        body = "une panne touche actuellement votre secteur. Nos équipes interviennent ; le courant reviendra dès la réparation."
    else:
        body = "nous vous contactons au sujet de votre compteur."
    if note:
        body += f" {note}."
    return f"{hello} {body} Asante, Virunga Smart Energy."


def draft_message(kind: str, meter: Meter | None, note: str = "") -> dict:
    text = template_message(kind, meter, note)
    engine = "rules"
    if _llm_enabled():
        system = ("Réécris ce message d'un fournisseur d'électricité à un client de Goma : français simple, poli, "
                  "vouvoiement, 400 caractères au plus, aucun emoji. Garde EXACTEMENT les faits (noms, chiffres, "
                  "dates) ; n'ajoute aucune promesse, aucun délai ni aucun numéro. Réponds seulement par le message.")
        try:
            rewritten = deepseek_chat(system, text, api_key=settings.DEEPSEEK_API_KEY, base_url=settings.DEEPSEEK_BASE_URL,
                                      model=settings.DEEPSEEK_MODEL, timeout=settings.DEEPSEEK_TIMEOUT, max_tokens=250,
                                      purpose="ADMIN_BROUILLON")
            text, engine = EMOJI.sub("", rewritten).strip()[:600], "deepseek"
        except Exception:
            logger.warning("Brouillon DeepSeek indisponible : modèle local", exc_info=True)
    if engine == "rules":
        ai_usage.record("ADMIN_BROUILLON", "LOCAL", "REPONDU", kind)
    return {"kind": kind, "engine": engine, "text": text, "sent": False,
            "note": "Brouillon : relisez-le, corrigez-le puis envoyez-le vous-même. L'IA n'envoie rien."}


# ---------------------------------------------------------------------------
# Vues HTTP (administrateurs seulement)
# ---------------------------------------------------------------------------
class ForecastQuerySerializer(serializers.Serializer):
    meter = serializers.CharField(max_length=64, required=False, allow_blank=True)


class StatQuestionSerializer(serializers.Serializer):
    question = serializers.CharField(max_length=300, trim_whitespace=True)


class DraftSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=list(DRAFT_KINDS))
    meter_id = serializers.CharField(max_length=64, required=False, allow_blank=True)
    note = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")

    def validate(self, attrs):
        meter_id = (attrs.get("meter_id") or "").strip()
        attrs["meter"] = None
        if meter_id:
            meter = Meter.objects.filter(meter_id=meter_id).first()
            if meter is None:
                raise serializers.ValidationError({"meter_id": "Compteur introuvable."})
            attrs["meter"] = meter
        elif attrs["kind"] in ("CREDIT_BAS", "HORS_LIGNE", "VERIFICATION"):
            raise serializers.ValidationError({"meter_id": "Indiquez le compteur concerné."})
        return attrs


def _meter_or_none(meter_id: str):
    meter_id = (meter_id or "").strip()
    if not meter_id:
        return None
    meter = Meter.objects.filter(meter_id=meter_id).first()
    if meter is None:
        raise serializers.ValidationError({"meter": "Compteur introuvable."})
    return meter


class _AdminAiThrottled(APIView):
    permission_classes = [IsAdministrator]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "assistant"

    def check_quota(self, request):
        wait = ai_usage.consume_daily_quota(f"admin:{request.user.pk}")
        if wait is not None:
            raise Throttled(wait=wait, detail="Nombre de demandes à l'IA atteint pour aujourd'hui.")


class AdminAiReviewView(APIView):
    """Liste « à vérifier », triée par gravité (lecture seule)."""

    permission_classes = [IsAdministrator]

    def get(self, request):
        return Response({"items": items_to_review(), "generated_at": timezone.now().isoformat()})


class AdminAiForecastView(APIView):
    """Prévision de consommation sur 7 jours, du réseau ou d'un compteur (?meter=)."""

    permission_classes = [IsAdministrator]

    def get(self, request):
        query = ForecastQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        meter = _meter_or_none(query.validated_data.get("meter", ""))
        data = forecast(meter)
        data["scope"] = meter.meter_id if meter else "réseau"
        return Response(data)


class AdminAiSummaryView(APIView):
    """Résumé automatique du jour."""

    permission_classes = [IsAdministrator]

    def get(self, request):
        return Response(daily_summary())


class AdminAiQuestionView(_AdminAiThrottled):
    """Question en langage naturel sur des statistiques prédéfinies (jamais de SQL libre)."""

    def post(self, request):
        serializer = StatQuestionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        self.check_quota(request)
        return Response(answer_stat_question(serializer.validated_data["question"]))


class AdminAiDraftView(_AdminAiThrottled):
    """Brouillon de message à un client : rien n'est envoyé."""

    def post(self, request):
        serializer = DraftSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        self.check_quota(request)
        data = serializer.validated_data
        return Response(draft_message(data["kind"], data["meter"], data.get("note", "")))


class AdminAiUsageView(APIView):
    """Usage de l'IA et coût mensuel estimé."""

    permission_classes = [IsAdministrator]

    def get(self, request):
        return Response(ai_usage.monthly_summary())

"""Usage de l'IA : journal sans donnée personnelle, limite par utilisateur, coût estimé.

- ``record`` écrit une ligne ``AiUsage`` (usage, moteur, résultat, intention, tokens) ; jamais
  la question, la réponse ni l'identité de l'abonné.
- ``consume_daily_quota`` limite le nombre de questions par utilisateur et par jour (en plus
  de la limite par minute de DRF). La clé de cache est une empreinte, pas l'identifiant.
- ``monthly_summary`` estime le coût du mois à partir des tokens facturés par DeepSeek et des
  prix configurables (``DEEPSEEK_PRICE_INPUT_USD_PER_M`` / ``DEEPSEEK_PRICE_OUTPUT_USD_PER_M``).
"""
from __future__ import annotations

import calendar
import hashlib
import logging
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.conf import settings
from django.core.cache import cache
from django.db.models import Count, Q, Sum
from django.utils import timezone

from .models import AiUsage
from .tariff import CDF_PER_USD

logger = logging.getLogger(__name__)


def record(purpose: str, engine: str, outcome: str, intent: str = "", usage: dict | None = None) -> None:
    """Ajoute une ligne au journal ; une panne du journal ne casse jamais la réponse."""
    usage = usage or {}
    try:
        AiUsage.objects.create(
            purpose=purpose, engine=engine, outcome=outcome, intent=(intent or "")[:40],
            prompt_tokens=int(usage.get("prompt_tokens") or 0),
            completion_tokens=int(usage.get("completion_tokens") or 0),
        )
    except Exception:
        logger.warning("Journal de l'IA non écrit", exc_info=True)


def _seconds_until_midnight(now) -> int:
    local = timezone.localtime(now)
    tomorrow = timezone.make_aware(datetime.combine(local.date() + timedelta(days=1), time.min), local.tzinfo)
    return max(int((tomorrow - local).total_seconds()), 60)


def consume_daily_quota(user_key: str, now=None) -> int | None:
    """Compte une question pour ``user_key`` ; renvoie le délai d'attente (s) si la limite est atteinte."""
    limit = int(getattr(settings, "ASSISTANT_DAILY_LIMIT", 100))
    if limit <= 0:
        return None
    now = now or timezone.now()
    day = timezone.localtime(now).date().isoformat()
    digest = hashlib.sha256(f"{user_key}|{day}".encode()).hexdigest()[:32]
    key = f"vse:assistant-day:{digest}"
    ttl = _seconds_until_midnight(now)
    if cache.add(key, 1, ttl):
        return None
    try:
        count = cache.incr(key)
    except ValueError:  # clé expirée entre-temps
        cache.set(key, 1, ttl)
        return None
    return ttl if count > limit else None


def _price(name: str, default: str) -> Decimal:
    try:
        return Decimal(str(getattr(settings, name, default)))
    except Exception:
        return Decimal(default)


def cost_usd(prompt_tokens: int, completion_tokens: int) -> Decimal:
    price_in = _price("DEEPSEEK_PRICE_INPUT_USD_PER_M", "0.28")
    price_out = _price("DEEPSEEK_PRICE_OUTPUT_USD_PER_M", "0.42")
    return (Decimal(prompt_tokens) * price_in + Decimal(completion_tokens) * price_out) / Decimal(1_000_000)


def monthly_summary(now=None) -> dict:
    """Usage et coût estimé du mois en cours (et projection sur le mois entier)."""
    now = now or timezone.now()
    local = timezone.localtime(now)
    start = timezone.make_aware(datetime.combine(local.date().replace(day=1), time.min), local.tzinfo)
    rows = AiUsage.objects.filter(created_at__gte=start)
    totals = rows.aggregate(
        questions=Count("id"),
        deepseek=Count("id", filter=Q(engine="DEEPSEEK")),
        local=Count("id", filter=Q(engine="LOCAL")),
        fallback=Count("id", filter=Q(engine="SECOURS")),
        refused=Count("id", filter=Q(outcome="REFUSE")),
        prompt=Sum("prompt_tokens"),
        completion=Sum("completion_tokens"),
    )
    prompt = totals["prompt"] or 0
    completion = totals["completion"] or 0
    spent = cost_usd(prompt, completion)
    days_in_month = calendar.monthrange(local.year, local.month)[1]
    elapsed = max((now - start).total_seconds() / 86400, 1 / 24)
    projection = spent / Decimal(str(elapsed)) * days_in_month
    by_purpose = dict(rows.values_list("purpose").annotate(n=Count("id")).values_list("purpose", "n"))
    return {
        "month": local.strftime("%Y-%m"),
        "questions": totals["questions"],
        "by_engine": {"deepseek": totals["deepseek"], "local": totals["local"], "secours": totals["fallback"]},
        "by_purpose": by_purpose,
        "refused": totals["refused"],
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "cost_usd": float(round(spent, 4)),
        "cost_cdf": float(round(spent * CDF_PER_USD, 0)),
        "projected_month_usd": float(round(projection, 2)),
        "projected_month_cdf": float(round(projection * CDF_PER_USD, 0)),
        "prices_usd_per_million": {
            "input": float(_price("DEEPSEEK_PRICE_INPUT_USD_PER_M", "0.28")),
            "output": float(_price("DEEPSEEK_PRICE_OUTPUT_USD_PER_M", "0.42")),
        },
        "daily_limit_per_user": int(getattr(settings, "ASSISTANT_DAILY_LIMIT", 100)),
        "llm_configured": bool(settings.DEEPSEEK_API_KEY),
        "model": settings.DEEPSEEK_MODEL,
    }

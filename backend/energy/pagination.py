"""Pagination des listes qui grandissent sans limite (ventes, journal des envois, avis, revendeurs, actualités).

Paramètres ``?page=`` (à partir de 1) et ``?page_size=`` (borné), validés par un serializer
comme toute chaîne de requête. La réponse garde sa clé habituelle (``sales``, ``logs``…)
et y ajoute ``pagination`` : les clients existants continuent de fonctionner et la page 1
reste le comportement par défaut. L'ordre est toujours complété par la clé primaire : une
page n'oublie ni ne répète aucune ligne quand deux lignes ont la même date.
"""
from rest_framework import serializers
from rest_framework.pagination import PageNumberPagination

MAX_PAGE_SIZE = 200


class PageQuerySerializer(serializers.Serializer):
    page = serializers.IntegerField(min_value=1, max_value=100_000, required=False, default=1)
    page_size = serializers.IntegerField(min_value=1, max_value=MAX_PAGE_SIZE, required=False)


def paginate(request, queryset, default_size: int = 50) -> tuple[list, dict]:
    """Découpe ``queryset`` (déjà ordonné) en une page : ``(lignes, métadonnées)``.

    Deux requêtes SQL bornées (``COUNT`` + ``LIMIT/OFFSET``), quel que soit le volume.
    Une page au-delà de la dernière renvoie une liste vide (et non une erreur).
    """
    query = PageQuerySerializer(data=request.query_params)
    query.is_valid(raise_exception=True)
    page = query.validated_data["page"]
    size = query.validated_data.get("page_size") or default_size
    count = queryset.count()
    start = (page - 1) * size
    rows = list(queryset[start:start + size])
    pages = max((count + size - 1) // size, 1)
    return rows, {
        "page": page,
        "page_size": size,
        "count": count,
        "pages": pages,
        "has_next": page < pages,
        "has_previous": page > 1,
    }


class StandardPagination(PageNumberPagination):
    """Pour les ViewSets DRF (actualités) : ``{count, next, previous, results}``."""

    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100

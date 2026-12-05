import json
from urllib.parse import parse_qs

import jwt
from channels.generic.websocket import AsyncWebsocketConsumer

from .authentication import jwt_secret
from .services import ADMIN_REFRESH_GROUP, meter_group


def _groups_for_token(token: str) -> list[str]:
    """Groupes autorisés par un jeton d'ACCÈS valide (jamais un refresh token).

    - abonné : uniquement le groupe de SON compteur (claim ``meter_id``) ;
    - administrateur : le groupe de supervision (tous les compteurs) ;
    - sans jeton valide : aucun groupe (connexion refusée par ``connect``).
    """
    if not token:
        return []
    try:
        payload = jwt.decode(token, jwt_secret(), algorithms=["HS256"], options={"require": ["exp", "sub"]})
    except jwt.PyJWTError:
        return []
    if payload.get("typ") == "refresh":
        return []
    if payload.get("domain_role") == "administrateur":
        return [ADMIN_REFRESH_GROUP]
    if payload.get("meter_id"):
        return [meter_group(payload["meter_id"])]
    return []


class MeterTelemetryConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        query = parse_qs(self.scope.get("query_string", b"").decode("utf-8", "ignore"))
        self.groups_joined = _groups_for_token((query.get("token") or [""])[0])
        if not self.groups_joined:
            # Sans jeton d'accès valide : poignée de main refusée (403). Une socket anonyme ne
            # recevrait jamais rien ; l'accepter ne servirait qu'à occuper le serveur.
            await self.close(code=4401)
            return
        for group in self.groups_joined:
            await self.channel_layer.group_add(group, self.channel_name)
        await self.accept()
        await self.send(text_data=json.dumps({
            "type": "connection.ready",
            "transport": "Django Channels WebSocket",
            "ingestion": "HTTPS POST signé toutes les 5 secondes",
            "mqtt": False,
            "subscribed": bool(self.groups_joined),
        }))

    async def disconnect(self, close_code):
        for group in getattr(self, "groups_joined", []):
            await self.channel_layer.group_discard(group, self.channel_name)

    async def telemetry_refresh(self, event):
        await self.send(text_data=json.dumps({
            "type": "telemetry.refresh",
            "message_id": event.get("message_id"),
            "meter_id": event.get("meter_id"),
        }))

    async def receive(self, text_data=None, bytes_data=None):
        await self.send(text_data=json.dumps({
            "type": "telemetry.refresh",
            "message": "Le client doit lire le dernier état accepté par l’API HTTPS.",
        }))

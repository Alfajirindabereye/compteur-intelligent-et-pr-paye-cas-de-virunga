import os

# Ordre imposé : configurer puis initialiser Django AVANT d'importer le routage
# WebSocket (qui importe les modèles). Lancé directement par Daphne (conteneur de
# production), l'ancien ordre plantait au démarrage ; « manage.py runserver »
# initialisait Django avant de charger ce fichier, ce qui masquait l'erreur.
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

from django.core.asgi import get_asgi_application  # noqa: E402

django_asgi_app = get_asgi_application()

from channels.routing import ProtocolTypeRouter, URLRouter  # noqa: E402
from channels.security.websocket import AllowedHostsOriginValidator  # noqa: E402

from energy.routing import websocket_urlpatterns  # noqa: E402

application = ProtocolTypeRouter({
    "http": django_asgi_app,
    # Origine vérifiée (ALLOWED_HOSTS) : une page d'un autre site ne peut pas ouvrir le socket.
    "websocket": AllowedHostsOriginValidator(URLRouter(websocket_urlpatterns)),
})

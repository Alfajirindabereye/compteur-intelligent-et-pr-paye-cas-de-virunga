import os
from channels.routing import ProtocolTypeRouter, URLRouter
from channels.security.websocket import AllowedHostsOriginValidator
from django.core.asgi import get_asgi_application
from energy.routing import websocket_urlpatterns

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

django_asgi_app = get_asgi_application()
application = ProtocolTypeRouter({
    "http": django_asgi_app,
    # Origine vérifiée (ALLOWED_HOSTS) : une page d'un autre site ne peut pas ouvrir le socket.
    "websocket": AllowedHostsOriginValidator(URLRouter(websocket_urlpatterns)),
})

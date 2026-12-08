// Tunnel ngrok gratuit (démonstration) : sans cookie ngrok, une requête venue d'un navigateur
// reçoit la page d'avertissement HTML d'ngrok au lieu du JSON de Django. L'en-tête
// « ngrok-skip-browser-warning » l'évite. Il n'est ajouté qu'aux appels /api/ de la même
// origine, et seulement quand la page est servie par un domaine ngrok : rien ne change en
// local ni en production. Requête de même origine : pas de requête préalable CORS.

const NGROK_DOMAINS = [".ngrok-free.dev", ".ngrok-free.app", ".ngrok.app", ".ngrok.dev", ".ngrok.io"];
const HEADER = "ngrok-skip-browser-warning";

export function isNgrokHost(hostname: string): boolean {
  return NGROK_DOMAINS.some(domain => hostname.endsWith(domain));
}

function isSameOriginApi(input: RequestInfo | URL, origin: string): boolean {
  const raw = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
  try {
    const url = new URL(raw, origin);
    return url.origin === origin && url.pathname.startsWith("/api/");
  } catch {
    return false;
  }
}

export function installNgrokWarningBypass(target: Window = window): boolean {
  if (!isNgrokHost(target.location.hostname)) return false;
  const original = target.fetch.bind(target);
  const origin = target.location.origin;
  target.fetch = (input: RequestInfo | URL, init?: RequestInit) => {
    if (!isSameOriginApi(input, origin)) return original(input, init);
    const headers = new Headers(init?.headers ?? (input instanceof Request ? input.headers : undefined));
    headers.set(HEADER, "1");
    return original(input, { ...init, headers });
  };
  return true;
}

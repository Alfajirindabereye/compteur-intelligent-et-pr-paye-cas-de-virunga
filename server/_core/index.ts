import "dotenv/config";
import express from "express";
import { createServer, request as httpRequest } from "http";
import net from "net";
import { createExpressMiddleware } from "@trpc/server/adapters/express";
import { registerOAuthRoutes } from "./oauth";
import { registerStorageProxy } from "./storageProxy";
import { appRouter } from "../routers";
import { createContext } from "./context";
import { serveStatic, setupVite } from "./vite";
import {
  detectAnomalies,
  ingestTelemetry,
  telemetrySchema,
  verifyTelemetrySignature,
} from "../energy";
import { recordPaymentEvent, recordTelemetry } from "../db";

function isPortAvailable(port: number): Promise<boolean> {
  return new Promise(resolve => {
    const server = net.createServer();
    server.listen(port, () => {
      server.close(() => resolve(true));
    });
    server.on("error", () => resolve(false));
  });
}

async function findAvailablePort(startPort: number = 3000): Promise<number> {
  for (let port = startPort; port < startPort + 20; port++) {
    if (await isPortAvailable(port)) {
      return port;
    }
  }
  throw new Error(`No available port found starting from ${startPort}`);
}

const DJANGO_TARGET = process.env.VIRUNGA_API_TARGET || "http://127.0.0.1:8000";

/**
 * En développement (« npm run dev »), l'interface est servie par Vite mais
 * toutes les données viennent de Django : /api et /ws sont relayés vers
 * VIRUNGA_API_TARGET (par défaut http://127.0.0.1:8000). Aucune donnée n'est
 * dupliquée côté Node — Django reste la source unique. Le tRPC historique
 * (« /api/trpc ») n'est pas relayé.
 */
function registerDjangoProxy(
  app: express.Express,
  server: ReturnType<typeof createServer>
) {
  const target = new URL(DJANGO_TARGET);
  const port = Number(target.port || (target.protocol === "https:" ? 443 : 80));
  const forward = (req: any, res: any) => {
    const upstream = httpRequest(
      {
        hostname: target.hostname,
        port,
        path: req.originalUrl || req.url,
        method: req.method,
        headers: { ...req.headers, host: target.host },
      },
      upstreamResponse => {
        res.writeHead(
          upstreamResponse.statusCode ?? 502,
          upstreamResponse.headers
        );
        upstreamResponse.pipe(res);
      }
    );
    upstream.on("error", () => {
      if (!res.headersSent) {
        res.writeHead(502, {
          "content-type": "application/json; charset=utf-8",
        });
      }
      res.end(
        JSON.stringify({
          detail: `Interface Django injoignable sur ${target.origin}. Démarrez le serveur Django (port 8000) puis réessayez.`,
        })
      );
    });
    req.pipe(upstream);
  };

  app.use((req: any, res: any, next: any) => {
    const url: string = req.originalUrl || req.url || "";
    if (!url.startsWith("/api/") && !url.startsWith("/ws/")) return next();
    if (url.startsWith("/api/trpc")) return next();
    return forward(req, res);
  });

  // WebSocket de télémétrie : relais brut vers Django.
  server.on("upgrade", (req: any, socket: any, head: Buffer) => {
    const url: string = req.url || "";
    if (!url.startsWith("/ws/")) return;
    const upstream = net.connect(port, target.hostname, () => {
      const headers = Object.entries({ ...req.headers, host: target.host })
        .map(([key, value]) => `${key}: ${value}`)
        .join("\r\n");
      upstream.write(`GET ${url} HTTP/1.1\r\n${headers}\r\n\r\n`);
      if (head && head.length) upstream.write(head);
      upstream.pipe(socket);
      socket.pipe(upstream);
    });
    upstream.on("error", () => socket.destroy());
  });
}

async function startServer() {
  const app = express();
  const server = createServer(app);
  // Le relais est monté avant les analyseurs de corps de requête pour que les
  // appels /api partent vers Django sans être consommés par Express.
  if (process.env.NODE_ENV === "development") {
    registerDjangoProxy(app, server);
  }
  // Configure body parser with larger size limit for file uploads
  app.use(express.json({ limit: "50mb" }));
  app.use(express.urlencoded({ limit: "50mb", extended: true }));
  registerStorageProxy(app);
  registerOAuthRoutes(app);
  app.post("/api/payments/flutterwave/webhook", async (req, res) => {
    const configuredHash = process.env.FLW_SECRET_HASH;
    const providedHash = req.header("flutterwave-signature");
    if (!configuredHash || !providedHash || providedHash !== configuredHash)
      return res.status(401).json({ received: false });
    const eventId = String(req.body?.webhook_id ?? req.body?.data?.id ?? "");
    if (!eventId)
      return res
        .status(400)
        .json({ received: false, error: "Identifiant webhook manquant." });
    await recordPaymentEvent({
      id: `flutterwave:${eventId}`,
      provider: "FLUTTERWAVE",
      status: String(req.body?.data?.status ?? req.body?.type ?? "RECEIVED"),
      payload: req.body,
    });
    return res.status(200).json({ received: true });
  });
  app.post("/api/iot/telemetry", async (_req, res) => {
    if (process.env.NODE_ENV === "production") {
      return res.status(410).json({ accepted: false, error: "Endpoint désactivé en production : utiliser Django /api/iot/telemetry." });
    }
    return res.status(410).json({ accepted: false, error: "Endpoint Node réservé au preview ; utiliser Django /api/iot/telemetry." });
  });
  // tRPC API
  app.use(
    "/api/trpc",
    createExpressMiddleware({
      router: appRouter,
      createContext,
    })
  );
  // development mode uses Vite, production mode uses static files
  if (process.env.NODE_ENV === "development") {
    await setupVite(app, server);
  } else {
    serveStatic(app);
  }

  const preferredPort = parseInt(process.env.PORT || "3000");
  const port = await findAvailablePort(preferredPort);

  if (port !== preferredPort) {
    console.log(`Port ${preferredPort} is busy, using port ${port} instead`);
  }

  server.listen(port, () => {
    console.log(`Server running on http://localhost:${port}/`);
  });
}

startServer().catch(console.error);

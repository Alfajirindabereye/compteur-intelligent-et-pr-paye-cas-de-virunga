import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./index.css";
import { installNgrokWarningBypass } from "./lib/ngrokWarning";

installNgrokWarningBypass(); // tunnel ngrok gratuit seulement (sans effet ailleurs)

// Toutes les données viennent de l'API Django (client typé : lib/djangoEnergy.ts).
// L'ancien client tRPC du modèle de départ (connexion OAuth externe, jeton recopié dans
// sessionStorage) a été retiré : aucune page ne l'utilisait et il ouvrait une porte
// de connexion automatique.
const queryClient = new QueryClient();

createRoot(document.getElementById("root")!).render(
  <QueryClientProvider client={queryClient}>
    <App />
  </QueryClientProvider>
);

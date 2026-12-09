# Démonstration devant le jury : alertes et coupure (Wokwi)

Le compteur simulé dans Wokwi parle à l'application réelle (backend Django + tunnel) par le même
protocole que le vrai boîtier. On achète une **toute petite recharge (500 FC = 0,8 kWh)**, on
allume les grosses charges, et le jury voit en quelques minutes les alertes 15 / 10 / 5 / 3 / 1 %,
la coupure à 0 kWh, puis le rétablissement après une nouvelle recharge.

## Accélérer la consommation (curseur de la puce PZEM)

Wokwi tourne à environ **8 % de la vitesse réelle** : 1 seconde simulée ≈ 12 secondes réelles.
Pour voir les alertes sans attendre, cliquer sur la puce PZEM et régler **« Accélération de la
consommation (x) »** (1 à 3 600 ; **×60 par défaut** dans `diagram.json`). Seul l'index d'énergie
avance plus vite : la puissance affichée reste celle des appareils (P = U·I, exigé par le serveur).
×1 = temps réel, comme le vrai PZEM.

Durée réelle ≈ kWh × 3 600 000 ÷ (watts × x) × 12 secondes. Exemples :

| Crédit | Charges | x | Coupure après (temps réel, environ) |
|---|---|---|---|
| 500 FC (0,8 kWh) | Ampoule + télévision (250 W) | 240 | 10 min |
| 500 FC (0,8 kWh) | Fer seul (2 000 W) | 60 | 5 min |
| 20 kWh | Fer seul (2 000 W) | 3 600 | 2 min |
| 20 kWh | Ampoule + télévision (250 W) | 3 600 | 17 min |

Plus c'est rapide, plus les seuils proches tombent dans la même mesure : les alertes sont quand
même toutes créées et envoyées, mais ensemble.

## Durées (en temps simulé, accélération ×1)

Tarif : 625 FC/kWh (40 kWh = 25 000 FC = 10 US$), donc 500 FC = **0,800 kWh**. Une mesure toutes les 5 secondes simulées,
envoyée aussitôt. Diviser les durées par l'accélération choisie, puis multiplier par 12 environ
pour le temps réel dans Wokwi.

| Charges allumées | Puissance | 15 % | 10 % | 5 % | 3 % | 1 % | **Coupure** |
|---|---|---|---|---|---|---|---|
| Ampoule + télévision + fer + curseur à 20 A | ≈ 6 650 W | 6 min 08 | 6 min 30 | 6 min 51 | 7 min 00 | 7 min 09 | **7 min 13** |
| Ampoule + télévision + fer | 2 250 W | 18 min 08 | 19 min 12 | 20 min 16 | 20 min 42 | 21 min 07 | **21 min 20** |
| Fer seul | 2 000 W | 20 min 24 | 21 min 36 | 22 min 48 | 23 min 17 | 23 min 46 | **24 min 00** |

Durées comptées depuis l'arrivée de la recharge sur le compteur. Chaque alerte arrive au plus
5 s après le seuil (rythme des mesures) ; avec toutes les charges, deux seuils proches (3 % et
1 %) peuvent arriver dans la même mesure : les deux alertes sont quand même créées et envoyées.
Au-dessus de 5 000 W, l'alerte « Surconsommation » s'ajoute.

**Démonstration complète avec toutes les charges : environ 10 minutes simulées (accélération ×1) ; régler l'accélération pour l'adapter au temps disponible.**

- 15 s : premier achat de 500 FC, crédit reçu par le compteur.
- 10 s : mise en route des appareils.
- 7 min 13 : descente du crédit, avec les 5 alertes puis la coupure.
- 30 s : nouvel achat et rétablissement.
- Environ 1 min : explications.

## Avant le jury (répétition, 15 minutes avant)

1. Backend et tunnel lancés dans vos fenêtres. Tunnel ngrok (deux points d'entrée : https pour
   le navigateur, http pour Wokwi ; voir `firmware/README.md`), depuis la racine du projet :

   ```bash
   ngrok start --all --config "%LOCALAPPDATA%\ngrok\ngrok.yml" --config deploy\ngrok-demo.yml
   ```

   Si l'adresse du tunnel a changé :

   ```bash
   cd backend
   .venv\Scripts\python manage.py firmware_config --meter VSF-DEMO-ALF-001 --server http://<adresse>.ngrok-free.dev
   cd ..
   python firmware/wokwi/preparer_web.py
   ```

   puis réimporter `firmware/wokwi/web/config_compteur.h` dans le projet wokwi.com.
2. Ne pas faire tourner `simulate_meter` sur `VSF-DEMO-ALF-001` en même temps : un seul compteur
   par identifiant.
3. Démarrer la simulation Wokwi une première fois. Le compteur Wokwi démarre à **0 kWh** (sa
   mémoire est vierge à chaque lancement) : l'application aligne le solde sur lui (le compteur
   fait autorité) et le montre coupé. Les alertes de cette remise à zéro arrivent maintenant,
   pas devant le jury : les acquitter dans l'application.
4. Vérifier : écran `Solde   0.000kWh` / `COUPE: rechargez`, LED rouge fixe ; dans
   l'application (compte ALFAJIRI), solde 0 kWh et courant coupé.
5. Préparer le moyen de recharge :
   - **dans l'application** : bouton **500 FC**. Le paiement mobile money demande des clés PawaPay
     (bac à sable) dans `backend/.env` ; sans elles, l'application répond « paiement
     indisponible ». **En bac à sable, seuls les numéros de test PawaPay sont acceptés** (un vrai
     numéro est refusé : « pas de compte mobile money ») : Orange `243893456789`, Airtel
     `243973456789`, Vodacom `243813456789`. Pour Vodacom, 500 FC minimum ;
   - **par carte** (Flutterwave, mode test) : la page de paiement Flutterwave s'ouvre ;
   - **par code** (fonctionne toujours) : espace administrateur → code de recharge de **0,8 kWh**
     pour `VSF-DEMO-ALF-001`, ou espace revendeur (`KAHINDO`) → vente de **500 FC**. Préparer
     2 codes (un par recharge) ; chaque code ne sert qu'une fois.

## Devant le jury

1. **Présenter** côte à côte Wokwi (compteur, 3 appareils, puce PZEM) et l'application ouverte
   sur le tableau de bord de l'abonné. Le compteur est coupé, solde 0 kWh.
2. **Recharger 500 FC** : bouton 500 FC dans l'application, ou taper le code de 20 chiffres au
   clavier Wokwi puis `#`. En 5 s au plus : `Recharge recue` / `+0.200 kWh`, bips, LED verte,
   relais fermé ; l'application affiche 0,800 kWh et le courant rétabli.
3. **Allumer** l'ampoule, la télévision et le fer (interrupteurs : leurs LED s'allument), puis
   cliquer sur la puce PZEM et pousser **« Charge supplémentaire »** à **20 A**. L'écran affiche
   ≈ 6 650 W ; l'application montre la puissance en direct.
4. **Commenter la descente** (≈ 6 min à ×1) : la courbe et le solde baissent en direct.
5. **Alertes** de 6 min 08 à 7 min 09 (à ×1) : 15 %, 10 %, 5 %, 3 %, 1 %. À chacune :
   - dans l'application, une nouvelle alerte ; elle est aussi envoyée par WhatsApp / e-mail si
     les prestataires sont configurés (journal : `/api/admin/notifications/`) ;
   - sur le compteur, `Credit a 10%` / `Rechargez vite` et 3 bips ; la LED rouge clignote
     sous 15 %.
6. **Coupure** à 7 min 13 (à ×1) :
   - le compteur affiche `Credit epuise` / `Courant coupe` ;
   - le relais s'ouvre, la LED rouge est fixe et les LED des appareils s'éteignent ;
   - l'application montre un solde de 0 kWh, le courant coupé et l'alerte « Solde épuisé ».

   Insister : le compteur coupe **seul**, même sans réseau.
7. **Rétablissement** : nouvelle recharge de 500 FC (application ou second code). En 5 s au plus,
   le courant revient (LED verte, appareils rallumés) et l'application le montre.
   - Pour rejouer la descente : laisser les charges allumées.
   - Pour finir : éteindre les appareils.

## En cas de souci

| Symptôme | Cause probable |
|---|---|
| `--` en fin de 2e ligne (touche B : `Hors reseau`), rien dans l'application | Tunnel arrêté ou adresse changée (relancer `firmware_config` + `preparer_web.py`) |
| Application « Hors ligne » alors que la console montre `[ENVOI] … acceptée(s)` | Envois trop espacés par la lenteur de Wokwi : `VIRUNGA_HEARTBEAT_TIMEOUT_SECONDS=360` dans `backend/.env` (6 min ; 120 s par défaut en production), puis redémarrer le backend |
| Paiement mobile money refusé (« pas de compte mobile money ») | Bac à sable PawaPay : utiliser un numéro de test (voir « Avant le jury », étape 5) |
| Application « Hors ligne » pendant que Wokwi tourne | Lire la console Wokwi : `[RESEAU] Wi-Fi … connecté`, puis `[ENVOI] … acceptée(s)` attendus. Sinon `[RESEAU] connexion … impossible : <raison TLS>` ou `[SERVEUR] HTTP <code> : <motif>` donnent la cause |
| Console : `task_wdt: … IDLE0 (CPU 0) … reseau` puis `Rebooting...`, ou `esp_task_wdt_reset(…): task not found` en boucle | Ancien `sketch.ino` : le recopier (la version actuelle reconfigure le chien de garde dans Wokwi : 60 s, tâches IDLE non surveillées) |
| `[TLS] négociation échouée` | La ligne suivante donne la raison (mbedTLS). Le compteur Wokwi alterne suites RSA (calcul léger) et suites par défaut ; `[TLS] négociation réussie en … s` attendu |
| Moniteur série : échec HTTP 401 | Ancienne clé : réimporter `config_compteur.h` à jour |
| Moniteur série : échec HTTP 0 | Le serveur ne répond pas (backend ou tunnel arrêté) |
| Console : `partition "spiffs" could not be found` | `partitions.csv` absent du projet wokwi.com : l'importer. En attendant, le compteur passe en **mode RAM** (accueil `Energy (RAM)`) et envoie quand même ses mesures |
| `PZEM muet` | Puce PZEM absente du projet (fichiers `pzem-004t.chip.*`) ou mal reliée (TX→35, RX←23) |
| Pas de WhatsApp | Prestataire non configuré : l'alerte reste visible dans l'application |

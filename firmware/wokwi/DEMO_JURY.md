# Démonstration devant le jury : alertes et coupure (Wokwi)

Le compteur simulé dans Wokwi parle à l'application réelle (backend Django + tunnel) par le même
protocole que le vrai boîtier. On achète une **toute petite recharge (500 FC = 0,8 kWh)**, on
allume les grosses charges, et le jury voit en quelques minutes les alertes 15 / 10 / 5 / 3 / 1 %,
la coupure à 0 kWh, puis le rétablissement après une nouvelle recharge.

## Profil de consommation (curseur de la puce PZEM)

Cliquer sur la puce PZEM et régler **« Profil »** (**2 = Démo par défaut** dans `diagram.json`) :

| Profil | Débit (temps simulé) | Usage |
|---|---|---|
| 0 Réel | puissance réelle des appareils, comme le vrai PZEM | vérification technique |
| 1 Lent | 0,5 kWh par minute | petite recharge (500 FC), alertes bien séparées |
| 2 Démo | 1 kWh par minute | recharge de 5 à 20 kWh |
| 3 Rapide | 2 kWh par minute | démonstration très courte |

Seul l'index d'énergie va plus vite ; la puissance, la tension et le courant affichés restent ceux
des appareils (P ≤ U·I, exigé par le serveur). En profil accéléré, le débit **ne dépend plus** des
appareils allumés ni du curseur « Charge supplémentaire » : le solde descend régulièrement, sans
chute brutale (au plus 0,25 kWh par mesure). Aucun appareil allumé : rien ne s'use.

Le serveur envoie **au plus une alerte de crédit par mesure** : si une mesure franchit plusieurs
seuils, seule la plus grave part (les seuils au-dessus sont considérés comme traités). L'alerte de
coupure (« Solde épuisé ») part toujours tout de suite.

Durées en **temps simulé** (une mesure toutes les 5 s simulées). Wokwi tourne souvent plus
lentement que le temps réel : la vitesse est affichée en haut de la simulation (par exemple
« 50 % » = durées doublées).

| Recharge | Lent | Démo | Rapide |
|---|---|---|---|
| 500 FC (0,8 kWh) | 1 min 36 | 48 s | 24 s |
| 5 kWh | 10 min | 5 min | 2 min 30 |
| 10 kWh | 20 min | 10 min | 5 min |
| 20 kWh | 40 min | 20 min | 10 min |

Écart entre deux alertes en Démo : 5 kWh → 15 s, 15 s, 6 s, 6 s ; 10 kWh → 30 s, 30 s, 12 s,
12 s ; 20 kWh → 60 s, 60 s, 24 s, 24 s. Quand l'écart est plus court qu'une mesure (petite
recharge en Démo ou Rapide), une alerte arrive à la mesure suivante et un seuil peut être sauté :
pour montrer les cinq alertes avec 500 FC, choisir le profil **Lent**, ou recharger 5 kWh en Démo.

## Durées (en temps simulé, profil 0 Réel)

Tarif : 625 FC/kWh (40 kWh = 25 000 FC = 10 US$), donc 500 FC = **0,800 kWh**. Une mesure toutes les 5 secondes simulées,
envoyée aussitôt. En profil Réel, la puissance des appareils compte (tableau ci-dessous).

| Charges allumées | Puissance | 15 % | 10 % | 5 % | 3 % | 1 % | **Coupure** |
|---|---|---|---|---|---|---|---|
| Ampoule + télévision + fer + curseur à 20 A | ≈ 6 650 W | 6 min 08 | 6 min 30 | 6 min 51 | 7 min 00 | 7 min 09 | **7 min 13** |
| Ampoule + télévision + fer | 2 250 W | 18 min 08 | 19 min 12 | 20 min 16 | 20 min 42 | 21 min 07 | **21 min 20** |
| Fer seul | 2 000 W | 20 min 24 | 21 min 36 | 22 min 48 | 23 min 17 | 23 min 46 | **24 min 00** |

Durées comptées depuis l'arrivée de la recharge sur le compteur. Chaque alerte arrive au plus
5 s après le seuil (rythme des mesures) ; si deux seuils proches (3 % et 1 %) tombent dans la
même mesure, seule l'alerte la plus grave (1 %) part.
Au-dessus de 5 000 W, l'alerte « Surconsommation » s'ajoute.

**Démonstration complète avec toutes les charges : environ 10 minutes simulées en profil Réel ; les profils Lent, Démo et Rapide raccourcissent la descente (tableau plus haut).**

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
4. **Commenter la descente** (≈ 6 min en profil Réel, ≈ 1 min 30 en Lent) : la courbe et le solde baissent en direct.
5. **Alertes** de 6 min 08 à 7 min 09 (profil Réel) : 15 %, 10 %, 5 %, 3 %, 1 %, une par mesure au plus. À chacune :
   - dans l'application, une nouvelle alerte ; elle est aussi envoyée par WhatsApp / e-mail si
     les prestataires sont configurés (journal : `/api/admin/notifications/`) ;
   - sur le compteur, `Credit a 10%` / `Rechargez vite` et 3 bips ; la LED rouge clignote
     sous 15 %.
6. **Coupure** à 7 min 13 (profil Réel) :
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

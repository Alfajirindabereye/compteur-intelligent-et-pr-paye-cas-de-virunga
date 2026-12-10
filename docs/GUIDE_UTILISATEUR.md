# Guide utilisateur

Virunga Smart Energy a trois espaces : **abonné** (`/`), **revendeur** (`/revendeur`) et
**administrateur** (`/admin`, plus le back-office à l'adresse `ADMIN_URL_PATH`). L'interface
existe en français, anglais et swahili (bouton de langue en haut de page), en thème clair ou
sombre.

L'espace revendeur se trouve en **pied de page**, rubrique **Espace professionnel**
(« Espace revendeur », « Devenir revendeur »). Aucun lien de la page ne mène à
l'administration : ses adresses se tapent à la main.

Les montants et dates s'écrivent partout de la même façon : « 20,15 kWh », « 50 363 FC »,
« 20,15 US$ », « 09/12/2026 14:35 ». Un état n'est jamais signalé par la seule couleur :
une icône et un texte l'accompagnent (ex. « Coupé », « Crédit bas »).

## 1. Abonné

### Créer son compte (une seule fois)

1. Sur la page d'accueil : **Espace Abonné** → **Créer mon compte**.
2. Saisir le **code du compteur** (20 chiffres, sur la plaque du compteur ou la facture).
3. Identité : nom, post-nom (facultatif), prénom.
4. Adresse : ville ou territoire, quartier, avenue, numéro de parcelle.
5. **Deux numéros WhatsApp** de responsables du foyer (ils doivent être différents) : ils
   reçoivent les alertes et les tokens.
6. Choisir un **code secret** de 8 caractères avec au moins une lettre, un chiffre et un
   symbole (ex. `Kiv@2580`). Il ne sera plus jamais affiché : le retenir.

### Se connecter

**Espace Abonné** → nom, prénom et code secret. La case « Se souvenir de moi » est **décochée**
par défaut : le code secret est alors redemandé à chaque ouverture de l'espace abonné (même
sans fermer le navigateur). Cochée, la session dure 30 jours sur cet appareil (à laisser
décochée sur un téléphone partagé). En cas d'erreur, le message est
toujours « Identifiants incorrects. ». Après **5 essais faux**, le compte est bloqué 15 minutes.

L'accueil est public (abonnés, revendeurs, visiteurs) : il ne montre aucune donnée de compteur.
Même avec « Se souvenir de moi », l'espace abonné ne s'ouvre qu'en cliquant sur **Espace Abonné**.

**Code oublié ?** (sous le bouton « Se connecter ») : saisir le code du compteur (20 chiffres).
Si une adresse e-mail ou un compte Telegram est lié au compteur, un lien y arrive ; il sert
une seule fois et reste valable 30 minutes. Il permet de choisir un nouveau code (8 caractères :
lettres, chiffres, un signe) ; toutes les sessions ouvertes sont alors fermées. Sans e-mail ni
Telegram : contacter un agent ou son revendeur (pièce d'identité).

**Espace personnel** (personnel de la plateforme) : petit lien gris en bas de la page d'accueil,
après « Projet académique… ». Il ouvre `/connexion?espace=personnel` (identifiant + mot de passe) ;
le serveur envoie ensuite le personnel vers l'administration, les autres comptes vers l'accueil.

### Le tableau de bord

Le bandeau **Mon compteur**, en haut, donne l'essentiel :

- **Solde disponible** en kWh, son équivalent en francs congolais et en dollars ;
- **Niveau de crédit** et **autonomie** estimée au rythme de consommation actuel ;
- état du **courant** (fourni ou coupé), de la **liaison** avec le compteur et du signal GSM ;
- boutons **Recharger** et **Couper / Rétablir le courant**.

Le menu de gauche (ou le bouton ☰ sur téléphone) ouvre les autres pages :

| Page | Contenu |
| --- | --- |
| Temps réel | puissance, tension, courant ; commande du relais |
| Consommation | jour, semaine, mois ; répartition par tranche horaire ; prévision |
| Programme d'énergie | objectif de kWh et plafond de budget, avec alerte |
| Historique | relevés jour par jour, rapport téléchargeable (CSV) |
| Recharges | recharger, historique des recharges |
| Factures | reçus PDF de chaque recharge |
| Alertes | alertes en cours, à marquer comme lues |
| Paramètres | e-mail, numéros WhatsApp, choix des notifications, message d'essai |

### Recharger

**Recharger**, choisir la devise — **francs (FC)** ou **dollars (US$)**, au choix de chacun —
puis le montant (40 kWh = 25 000 FC = 10 US$, soit 625 FC ou 0,25 US$ le kWh), puis le moyen de paiement :

- **Mobile money** (Airtel Money, Orange Money, M-Pesa) : saisir le montant, le numéro et le
  réseau, confirmer avec le code secret, puis **valider le paiement sur son téléphone**
  (message de l'opérateur). Le crédit arrive dès que l'opérateur confirme.
- **Carte bancaire** (Visa, Mastercard) : saisir le montant, confirmer avec le code secret ;
  une page sécurisée Flutterwave s'ouvre. Après paiement, une page confirme le crédit.
- **Chez un revendeur agréé** : donner le code du compteur ; le token arrive par WhatsApp.

Aucun crédit n'est ajouté tant que le prestataire n'a pas confirmé le paiement, et aucun
montant n'est débité si le service ne répond pas (le message le dit ; réessayer quelques
minutes plus tard).

**Après chaque paiement confirmé**, un message « paiement reçu » part par e-mail, SMS et
WhatsApp (même si les alertes sont coupées) : montant payé, kWh crédités, nouveau solde,
référence, et un **code de secours**. Le crédit entre **de lui-même** dans le compteur ; le
code ne sert que si le compteur ne l'a pas reçu (coupure réseau) : le saisir alors au
clavier (*Recharger → Mode secours*). Ce crédit n'est compté qu'**une fois** : si le
compteur l'a déjà reçu, le code est refusé ; s'il est saisi d'abord, rien n'est ajouté en
double. L'historique des recharges affiche le montant payé, en FC ou en US$.

### Alertes

Une alerte part (tableau de bord, WhatsApp, e-mail selon vos choix) quand le crédit descend
à **15 %, 10 %, 5 %, 3 % puis 1 %** de la dernière recharge, si le compteur ne communique
plus, ou en cas de consommation anormale. Une seule alerte de crédit part par mesure : si le
crédit chute de plusieurs seuils d'un coup, vous recevez seulement la plus importante. Le courant est coupé automatiquement à 0 kWh et
rétabli après la recharge suivante.

**Telegram (gratuit)** : dans Paramètres, touchez « Relier Telegram (gratuit) », puis
« Démarrer » dans Telegram. Les alertes et confirmations de paiement arrivent aussi dans
cette discussion. Envoyez `/stop` au bot pour ne plus les recevoir.

### Couper le courant à distance

**Couper le courant** puis confirmer : le compteur exécute l'ordre en quelques secondes. Le
courant reste coupé jusqu'à **Rétablir le courant**. Le solde, lui, n'est pas consommé.

Pendant le trajet de l'ordre, le panneau **Relais / Alimentation** affiche son statut :

| Statut | Signification |
| --- | --- |
| En attente | demande enregistrée, le compteur ne l'a pas encore reçue |
| Envoyée | transmise au compteur (renvoyée toutes les quelques secondes jusqu'à l'exécution) |
| Reçue | le compteur l'a reçue et va l'exécuter |
| Exécutée | le relais est dans l'état demandé |
| Échouée | transmise plusieurs fois sans effet : vérifier le relais ou réessayer |
| Expirée | le compteur, injoignable, ne l'a pas reçue en 24 h : elle n'est plus envoyée, la renouveler si besoin |
| Remplacée | une demande plus récente l'a remplacée |

Le bandeau indique l'état **réel** du courant, tel que le compteur l'a mesuré : tant que le
compteur n'a pas agi, il affiche « Coupure en cours » ou « Rétablissement en cours ».

Un clic répété ou une connexion qui coupe pendant l'envoi ne crée jamais deux demandes. Pour
protéger le relais et vos appareils, 6 demandes au plus par heure sont acceptées. Avec un
crédit épuisé, **Rétablir le courant** n'est pas proposé : rechargez, le courant revient
automatiquement.
**Historique des commandes**, sous le bouton, liste chaque demande avec son identifiant et
toutes ses étapes datées.

## 2. Revendeur

### Devenir revendeur

`/revendeur` (ou **Devenir revendeur** en pied de page de l'accueil, qui ouvre directement
l'inscription : `/revendeur#inscription`) → **Créer mon compte**, en 4 étapes : **Identité** ; **Commerce** (nom de la
boutique et **document de l'activité** — registre de commerce ou patente, obligatoire) ;
**Emplacement** (adresse, photo du point de vente et position GPS, facultatives) ;
**Code secret**. Le compte reste **en attente** jusqu'à la
vérification par Virunga Smart Energy ; une notification annonce la décision.

### Vendre du crédit

1. Se connecter (nom, prénom, code secret). L'espace revendeur ne s'ouvre **jamais tout
   seul** : chaque ouverture (bouton « Espace revendeur », « Devenir revendeur », retour de
   l'accueil, rechargement de la page) redemande nom, prénom et code, et la session laissée
   sur le navigateur est fermée. Aucun nom de revendeur n'est gardé ni pré-affiché : sur un
   poste partagé, personne ne voit le compte du revendeur précédent.
2. **Vendre** : code du compteur du client (20 chiffres), montant, numéro WhatsApp du client,
   puis **votre code secret** pour confirmer (redemandé à chaque vente ; 5 erreurs bloquent
   la vente 15 minutes). Sans activité pendant 15 minutes, l'espace se ferme tout seul.
3. Le token signé s'affiche et part sur le WhatsApp du client. Le crédit est appliqué au
   compteur à sa prochaine communication.
4. **Envoyer le reçu au client** : sous le code, trois boutons envoient un petit reçu (date,
   revendeur, compteur, montant, énergie, référence et code à 20 chiffres à taper au clavier
   du compteur en cas de perturbation du réseau) :
   - **Reçu par WhatsApp** : ouvre WhatsApp avec le reçu déjà écrit, vers le numéro du
     client s'il a été saisi, sinon WhatsApp demande le contact ;
   - **Reçu par Gmail** : ouvre la rédaction Gmail remplie (adresse du client si elle est
     saisie dans « E-mail du client ») ; le revendeur relit puis envoie ;
   - **Autre e-mail** : ouvre l'application e-mail du téléphone ou de l'ordinateur.
   Ces envois partent du téléphone du revendeur : ils marchent sans clé WhatsApp ni SMTP
   sur le serveur.

Le tableau de bord montre le total du jour, le nombre de ventes et l'historique complet
(**Voir les ventes plus anciennes**).

## 3. Administrateur

Connexion sur `/admin` avec un compte créé par `createsuperuser` (un compte nominatif par
personne, distinct des comptes abonné et revendeur). Toute erreur affiche le même message,
« Identifiants incorrects. » ; après 5 mots de passe faux, le compte est bloqué 15 minutes.
Sans activité pendant 30 minutes, la session se ferme d'elle-même. Le back-office Django se
trouve à l'adresse réglée par `ADMIN_URL_PATH` (défaut `/gestion/`, voir
`docs/ACCES_ET_SECRETS.md`).

| Tâche | Où |
| --- | --- |
| Superviser compteurs, alertes, communications | `/admin`, tableau de bord |
| Vérifier un revendeur (document, photo, GPS) puis approuver ou refuser | `/admin` → Revendeurs (les dossiers en attente sont en tête) |
| Voir ce qu'il faut vérifier (capot ouvert, énergie sans crédit, crédit sans paiement, pic, compteur muet), le résumé du jour, la prévision sur 7 jours, poser une question chiffrée, préparer un brouillon de message, suivre le coût de l'IA | `/admin` → « Aide à la décision (IA, lecture seule) ». L'IA ne coupe rien et n'envoie rien : le brouillon se copie et s'envoie à la main. |
| Publier un avis de coupure ou de maintenance | `/admin` → avis : saisir les faits, « Rédiger l'avis avec l'agent IA », relire, choisir le secteur, « Valider et publier » |
| Suivre les envois e-mail / SMS / WhatsApp | back-office (`ADMIN_URL_PATH`) → Notification logs (lecture seule) |
| Données de référence (secteurs, actualités, plans d'énergie) | back-office Django (`ADMIN_URL_PATH`, défaut `/gestion/`) |

Le solde d'un compteur ne se modifie jamais à la main : toute énergie entre par une recharge
tracée (paiement, revendeur ou token manuel).

### L'assistant (abonné)

Dans le tableau de bord, « Assistant IA » répond sur **votre** compteur : solde, consommation
(aujourd'hui, 24 h, 7 jours), alertes, paiements, jours restants, facture, et sur les
questions courantes (recharger par M-Pesa, Airtel Money, Orange Money ou carte, codes à 20
chiffres, alertes, coupure, tarifs, panne). Il ne recharge, ne coupe et ne modifie rien : il
propose un bouton (« Recharger », « Couper le courant »…) et c'est vous qui cliquez. Il refuse
les sujets sans rapport avec l'énergie et ne parle jamais d'un autre client. Sans connexion au
service en ligne, il répond depuis ses fiches avec la mention « Mode secours ». Limite : 100
questions par jour.

## 4. Questions fréquentes

| Question | Réponse |
| --- | --- |
| J'ai payé mais le solde n'a pas bougé | Le crédit est ajouté dès la confirmation du prestataire, puis livré au compteur à sa prochaine communication (moins d'une minute). Vérifier la page Recharges. |
| « Compteur hors ligne » | Le compteur n'a pas communiqué depuis 2 minutes (réseau GSM). Il garde ses mesures et les renvoie au retour du réseau ; rien n'est perdu. |
| Le courant est coupé alors que j'ai du crédit | Un isolement a été demandé depuis l'application : **Rétablir le courant**. |
| Je n'ai pas reçu de WhatsApp | Paramètres → vérifier les numéros, puis « Envoyer un message d'essai ». |

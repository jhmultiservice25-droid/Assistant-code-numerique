# Assistant WhatsApp du Code du numérique de la RDC — guide de mise en ligne

Vous n'avez **aucun code à écrire**. Vous allez : (1) obtenir une clé pour le modèle d'IA, (2) mettre ces fichiers sur Internet, (3) relier le tout à WhatsApp.
Comptez 2 à 4 heures la première fois. Les écrans de Meta, GitHub et Render changent parfois : si un libellé diffère, cherchez le plus proche, ou envoyez-moi une capture d'écran.

## Ce que contient le dossier
| Fichier | Rôle |
|---|---|
| `corpus.jsonl` | Les 4 documents découpés (645 passages). Le Code est découpé article par article. |
| `engine.py` | Le « cerveau » : recherche dans les textes + rédaction de la réponse avec citations + garde-fous |
| `server.py`, `handlers.py` | Le serveur : WhatsApp, page web, écran de projection, administration |
| `static/index.html` | La page de chat web (plan B si WhatsApp ne marche pas) |
| `static/live.html` | L'écran à projeter au festival (questions et réponses en direct) |
| `tools/build_corpus.py` | Pour régénérer le corpus si vous ajoutez un document |

## Étape 1 — La clé du modèle d'IA (≈ 20 min)
1. Créez un compte sur **console.anthropic.com**.
2. Menu *API keys* → *Create key* → copiez la clé (elle commence par `sk-ant-`). Gardez-la secrète.
3. Menu *Billing* : ajoutez un peu de crédit. **Vérifiez dès aujourd'hui que votre moyen de paiement (carte internationale ou carte virtuelle) est accepté** : c'est le seul point qui peut vous bloquer, ne l'attendez pas.

## Étape 2 — Mettre le projet en ligne (≈ 45 min)
1. Décompressez le zip sur votre ordinateur.
2. Créez un compte sur **github.com** → *New repository* → nom `assistant-code-numerique` → **Private** → *Create*.
3. Sur la page du dépôt : *uploading an existing file* → glissez **tout le contenu** du dossier décompressé (fichiers et dossiers `static` et `tools`) → *Commit changes*.
4. Créez un compte sur **render.com** → *New +* → *Web Service* → connectez GitHub → choisissez le dépôt.
   - Runtime : Python. Build : `pip install -r requirements.txt`. Start : `uvicorn server:app --host 0.0.0.0 --port $PORT` (déjà prérempli si Render lit `render.yaml`).
   - Choisissez un plan **payant d'entrée de gamme** : le plan gratuit s'endort après un moment d'inactivité et le premier message du festival risquerait d'attendre ou d'échouer.
5. Dans *Environment*, ajoutez ces variables (voir `.env.example`) :
   `ANTHROPIC_API_KEY`, `VERIFY_TOKEN` (un mot secret que vous inventez), `ADMIN_KEY` (un autre mot secret, long), `USER_SALT` (n'importe quelle longue phrase).
   Les trois suivantes (`WHATSAPP_TOKEN`, `PHONE_NUMBER_ID`, `APP_SECRET`) viennent de l'étape 3.
6. Lancez le déploiement. Quand Render affiche l'adresse (`https://xxxx.onrender.com`) :
   - `…/health` doit afficher `{"ok":true,"chunks":645}`.
   - `…/` doit afficher la page de chat. **Testez 5 questions ici avant de toucher à WhatsApp.**

## Étape 3 — WhatsApp (≈ 1 à 2 h, + délais de Meta)
1. Sur **developers.facebook.com** : *Mes apps* → *Créer une app* → type *Entreprise (Business)*.
2. Ajoutez le produit **WhatsApp** → *API Setup* (Configuration de l'API). Meta vous donne un **numéro de test**, un **Phone number ID** et un **jeton temporaire (24 h)**. Notez le Phone number ID dans Render (`PHONE_NUMBER_ID`) et le jeton dans `WHATSAPP_TOKEN`.
3. Dans *API Setup*, ajoutez comme destinataires les numéros WhatsApp autorisés à tester (le numéro de test n'écrit qu'à ces numéros).
4. *Configuration* du webhook :
   - URL de rappel : `https://xxxx.onrender.com/webhook`
   - Jeton de vérification : le même `VERIFY_TOKEN` que dans Render.
   - Cliquez *Vérifier et enregistrer*, puis abonnez-vous au champ **messages**.
5. `APP_SECRET` : *Paramètres de l'app → Général → Clé secrète de l'app*. Mettez-la dans Render (protège le webhook contre les faux messages).
6. Envoyez « Bonjour » au numéro de test depuis un numéro autorisé : l'accueil doit arriver.
7. **Jeton permanent** (obligatoire avant le festival, le jeton temporaire expire en 24 h) : *Business Settings → Utilisateurs → Utilisateurs système* → créez-en un, attribuez-lui l'app et les permissions `whatsapp_business_messaging` et `whatsapp_business_management`, générez le jeton, remplacez `WHATSAPP_TOKEN` dans Render.

### Le vrai numéro pour le public (à lancer aujourd'hui, les délais ne dépendent pas de vous)
Dans *API Setup* → *Ajouter un numéro de téléphone*. Le numéro **ne doit pas être actif dans l'application WhatsApp** (ni WhatsApp Business app). Meta valide aussi le nom d'affichage ; la vérification de l'entreprise (au nom de l'institution) prend plus de temps et augmente les limites. Les limites et règles exactes se lisent dans la console Meta.

## Le jour du festival
- **Écran de projection** : ouvrez `https://xxxx.onrender.com/live` en plein écran. La page vous demandera la valeur de `ADMIN_KEY` ; saisissez-la dans la fenêtre d'authentification. La clé n'est plus placée dans l'URL. Les questions du public (WhatsApp et web) apparaissent en direct. Prévenez le public que les questions sont affichées.
- **QR code** : créez-le avec n'importe quel générateur, pour l'adresse `https://wa.me/NUMERO?text=Bonjour` (numéro au format international, sans « + »). Ajoutez aussi le QR de la page web.
- **Plan B** : vidéo enregistrée de la démo, et la page web si WhatsApp tombe.
- **Après chaque journée** : pour consulter les questions sans réponse, utilisez un client HTTP qui permet d'ajouter l'en-tête `Authorization`. Exemple avec `curl` : `curl -H "Authorization: Bearer VOTRE_ADMIN_KEY" "https://xxxx.onrender.com/admin/questions?only=not_found"`. Ne mettez jamais la clé dans l'URL, dans un document public ou dans un dépôt GitHub.

## À savoir
- Le bot répond **uniquement** à partir des 4 documents. Seul le **Code** est une loi ; le PSEN et la SNIA sont présentés comme *stratégies/projets* (« orientation, pas une obligation ») et le bot le dit.
- Il vérifie que les articles cités existent dans les passages retrouvés ; sinon il refuse de répondre plutôt que d'inventer.
- Les questions sont enregistrées **sans numéro de téléphone** (empreinte irréversible). Sur Render, ce journal est effacé à chaque nouveau déploiement : sauvegardez-le avant (via `/admin/questions`).
- Messages vocaux et langues locales ne sont pas encore pris en charge.


## Administration sécurisée (deux rôles)

Le tableau de bord est accessible à `/admin`.

- **Superadmin** : ajoute, remplace et supprime les documents PDF/TXT de la base documentaire. Après chaque modification, le moteur de recherche documentaire est reconstruit immédiatement ; le chatbot du site et le webhook WhatsApp utilisent le même index.
- **Admin** : consulte les statistiques de visiteurs et modifie les textes et les couleurs principales de l'interface publique. Il ne peut ni ajouter ni supprimer de documents.
- Les mots de passe ne sont jamais enregistrés en clair. Les variables `SUPERADMIN_PASSWORD_HASH` et `ADMIN_PASSWORD_HASH` contiennent des empreintes PBKDF2-SHA256 (600 000 itérations). Les sessions sont signées par `SESSION_SECRET` et stockées dans un cookie HttpOnly, Secure et SameSite=Strict.
- Les visiteurs sont comptés par identifiant aléatoire anonyme ; aucune adresse IP n'est enregistrée par cette fonctionnalité.
- Le stockage SQLite doit rester sur le disque persistant Render (`/var/data/admin.db`). Ne supprimez pas ce disque lors d'une mise à jour.

### Variables Render à configurer
`SUPERADMIN_USERNAME`, `SUPERADMIN_PASSWORD_HASH`, `ADMIN_USERNAME`, `ADMIN_PASSWORD_HASH`. Render génère automatiquement `SESSION_SECRET`. Le fichier `render.yaml` configure un disque persistant de 1 Go.

**Limites connues :** les PDF scannés (images sans couche texte) nécessitent un OCR et ne sont pas importés par cette version. Les statistiques historiques de visiteurs commencent à partir de l'activation de cette fonctionnalité. Les questions affichées dans le compteur dépendent du journal existant, qui n'est pas encore stocké sur le disque persistant.

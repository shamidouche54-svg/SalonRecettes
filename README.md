# Salon Recettes

Application web Django pour saisir les encaissements et suivre les recettes du salon par date et par coiffeur.

## Essayer sur un ordinateur

Python 3.11 ou 3.12 est recommandé. Dans le dossier extrait, sous macOS ou Linux :

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
export SALON_DEV=1
python manage.py migrate
python manage.py createsuperuser --username gerant@example.com --email gerant@example.com
python manage.py runserver
```

Sous Windows PowerShell, activez l’environnement avec `.\.venv\Scripts\Activate.ps1` et définissez `$env:SALON_DEV = "1"`.

Ouvrez http://localhost:8000. À la première connexion du gérant, ajoutez la clé affichée à une application TOTP et saisissez le code à six chiffres. En mode local, le terminal affiche les e-mails et leurs liens. Un coiffeur invité choisit son mot de passe puis se connecte et saisit une prestation.

## Installer pour le salon

Désactivez `SALON_DEV`. Renseignez `SALON_SECRET` avec une clé aléatoire permanente, `SALON_URL` avec l’origine HTTPS, puis configurez `SALON_SMTP_HOST`, `SALON_SMTP_PORT`, `SALON_SMTP_USER`, `SALON_SMTP_PASSWORD` et `SALON_FROM`. Le serveur SMTP doit accepter STARTTLS. Placez `SALON_DB` sur un stockage persistant et sauvegardez la base, qui contient les encaissements et les secrets TOTP.

Exécutez les migrations avant de lancer `gunicorn --bind 127.0.0.1:8000 salon.wsgi`. Placez un proxy HTTPS devant Gunicorn. Activez `SALON_TRUST_PROXY=1` seulement si ce proxy remplace systématiquement l’en-tête X-Forwarded-Proto et si le serveur Gunicorn est inaccessible directement. Demandez à l’hébergeur de masquer les URL de type /acces/ dans ses journaux afin de préserver les liens à usage unique.

Les sessions expirent après cinq minutes sans requête. Les invitations sont valables 24 heures et les liens de réinitialisation une heure. Les recettes sont ventilées selon le fuseau Europe/Paris. Le changement de mot de passe révoque les sessions existantes. Il ne réinitialise pas le second facteur du gérant.

## Vérification

```sh
SALON_DEV=1 python manage.py test
```

## Application Android

Le client Android ouvre l’application du salon dans une vue web intégrée, limitée à l’origine HTTPS saisie. Les comptes, l’authentification à deux facteurs du gérant et les encaissements sont gérés par Django. Saisissez l’adresse de votre serveur lors de la première ouverture de l’APK.

Sur GitHub, le workflow **Vérification et APK Android** lance les tests Django et produit l’artefact **SalonRecettes-Android-test**. Dans **Actions**, ouvrez une exécution réussie et téléchargez l’artefact. Après extraction, ouvrez le fichier APK sur Android. Ce build utilise une signature de développement et sert aux essais. Pour distribuer des mises à jour stables, utilisez un APK release signé à chaque version avec la même clé, conservée hors du dépôt.

Le tableau de bord du gérant se synchronise toutes les cinq secondes pendant qu’il est visible. L’actualisation est suspendue pendant une correction et elle ne prolonge pas la session.

## Déploiement avec Docker

Construisez l’image avec `docker build -t salon-recettes .`. Démarrez un conteneur avec les variables de production décrites plus haut, derrière un proxy HTTPS. Montez un volume persistant sous `/data` et définissez `SALON_DB=/data/salon.sqlite3`. Le démarrage applique les migrations. Créez ensuite le premier gérant avec `docker exec -it <conteneur> python manage.py createsuperuser` en utilisant son adresse e-mail comme identifiant et comme adresse de contact.

## Déploiement sur Render

Créez un Blueprint Render à partir du dépôt GitHub privé. Le fichier
`render.yaml` prévoit un service Starter et un disque persistant de 1 Go.
Render fournit l’adresse HTTPS et la clé secrète est générée dans le service.
Une fois le déploiement terminé, créez le compte gérant dans le Shell Render
avec `python manage.py createsuperuser`. Ajoutez les variables SMTP dans Render
pour activer les invitations et les réinitialisations par e-mail. Utilisez
l’adresse publique du service dans les deux interfaces, web et Android.

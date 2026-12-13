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

Les sessions expirent après 30 secondes d’inactivité. Les invitations sont valables 24 heures et les liens de réinitialisation une heure. Les recettes sont ventilées selon le fuseau Europe/Paris. Le changement de mot de passe révoque les sessions existantes. Il ne réinitialise pas le second facteur du gérant.

## Vérification

```sh
SALON_DEV=1 python manage.py test
```

## Application Android

Le client Android ouvre directement l’application Salon Recettes à l’adresse HTTPS de production. Les comptes, l’authentification à deux facteurs du gérant et les encaissements sont gérés par Django.

Sur GitHub, le workflow **Vérification et APK Android** lance les tests Django et produit l’artefact **SalonRecettes-Android-test**. Dans **Actions**, ouvrez une exécution réussie et téléchargez l’artefact. Après extraction, ouvrez le fichier APK sur Android. Ce build utilise une signature de développement et sert aux essais. Pour distribuer des mises à jour stables, utilisez un APK release signé à chaque version avec la même clé, conservée hors du dépôt.

Le tableau de bord du gérant se synchronise toutes les cinq secondes pendant qu’il est visible. L’actualisation est suspendue pendant une correction et elle ne prolonge pas la session.

## Déploiement avec Docker

Construisez l’image avec `docker build -t salon-recettes .`. Démarrez un conteneur avec les variables de production décrites plus haut, derrière un proxy HTTPS. Montez un volume persistant sous `/data` et définissez `SALON_DB=/data/salon.sqlite3`. Le démarrage applique les migrations. Créez ensuite le premier gérant avec `docker exec -it <conteneur> python manage.py createsuperuser` en utilisant son adresse e-mail comme identifiant et comme adresse de contact.

## Déploiement gratuit sur Render et Neon

Créez un projet PostgreSQL Neon dans une région européenne et renseignez
sa chaîne de connexion dans le secret `DATABASE_URL` du Blueprint Render.
Le service exige une connexion PostgreSQL chiffrée et applique les migrations
au démarrage. Il ne revient pas à SQLite si le secret est absent.

Dans Render, ajoutez `SALON_ADMIN_EMAIL` et le secret `SALON_ADMIN_PASSWORD`
pour créer le premier gérant au prochain démarrage. Retirez le secret
d’initialisation après la première connexion et activez le TOTP. Lorsque le
gérant existe, les variables ne changent pas son mot de passe.

Pour envoyer les invitations et les réinitialisations, ajoutez le secret
`SALON_RESEND_API_KEY` et définissez `SALON_FROM` sur une adresse d’un domaine
vérifié auprès de Resend. Le client contacte l’API par HTTPS.

L’adresse HTTPS fournie par Render est intégrée à l’APK et reste accessible dans un navigateur.


### E-mails via Brevo

Dans Brevo, validez une adresse d’expédition et créez une clé API pour l’envoi
transactionnel. Dans les variables d’environnement Render, ajoutez le secret
`SALON_BREVO_API_KEY` et définissez `SALON_FROM` sur l’adresse vérifiée.
Redéployez pour activer les invitations et les réinitialisations par HTTPS.
Brevo peut réécrire temporairement l’adresse d’envoi pour un domaine public.

### Rappels de fidélité

Le gérant peut déclencher les rappels échus sous Fidélité. Chaque type de
rappel s’active séparément sur la fiche client. La coupe offerte déclenche un
rappel à partir de J+21 tant qu’elle reste disponible. Sinon le rappel
d’inactivité est dû à J+28 après la dernière activité de la carte.

Pour l’exécution quotidienne, configurez le même secret aléatoire
`SALON_REMINDER_TOKEN` dans les variables du service Render et les secrets
GitHub Actions. Le workflow Rappels de fidélité appelle le serveur via HTTPS.

Pour utiliser les SMS, définissez `SALON_BREVO_SMS_SENDER` dans Render,
conservez la clé Brevo et vérifiez que le compte dispose de crédits SMS.
Sélectionnez SMS dans la fiche du client et activez les rappels souhaités.

### Abonnement mensuel Stripe

Créez dans Stripe un prix récurrent mensuel, puis renseignez dans Render
`STRIPE_SECRET_KEY`, `STRIPE_PRICE_ID` et `STRIPE_WEBHOOK_SECRET`. Déclarez
l’endpoint `https://salon-recettes.onrender.com/stripe/webhook/` dans Stripe et
abonnez-le aux événements `checkout.session.completed`,
`customer.subscription.created`, `customer.subscription.updated` et
`customer.subscription.deleted`. Stripe Checkout collecte le moyen de paiement
et Stripe Billing gère les renouvellements. Le serveur n’active l’accès qu’après
réception de l’état d’abonnement signé par Stripe. Après la période d’essai, un
abonnement impayé ou expiré bloque les pages métier et laisse accessible la page
Abonnement pour régulariser. Les identifiants Stripe sont des secrets et ne
doivent pas être ajoutés au dépôt.

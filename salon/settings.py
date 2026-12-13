import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DEBUG = os.getenv("SALON_DEV") == "1"
SECRET_KEY = os.getenv("SALON_SECRET") or ("local-development-only" if DEBUG else "")
if not SECRET_KEY:
    raise RuntimeError("Définir SALON_SECRET avant le démarrage.")
PUBLIC_URL = (os.getenv("SALON_URL") or os.getenv("RENDER_EXTERNAL_URL") or
              ("http://localhost:8000" if DEBUG else "")).rstrip("/")
if not DEBUG and not PUBLIC_URL.startswith("https://"):
    raise RuntimeError("SALON_URL doit être une URL HTTPS.")
from urllib.parse import urlsplit
ALLOWED_HOSTS = [urlsplit(PUBLIC_URL).hostname, *(["127.0.0.1", "localhost"] if DEBUG else [])]
ROOT_URLCONF = "salon.urls"
INSTALLED_APPS = ["django.contrib.auth", "django.contrib.contenttypes", "django.contrib.sessions", "salon"]
MIDDLEWARE = ["django.middleware.security.SecurityMiddleware", "django.contrib.sessions.middleware.SessionMiddleware",
              "django.middleware.common.CommonMiddleware", "django.middleware.csrf.CsrfViewMiddleware",
              "django.contrib.auth.middleware.AuthenticationMiddleware"]
TEMPLATES = [{"BACKEND": "django.template.backends.django.DjangoTemplates", "APP_DIRS": True,
              "OPTIONS": {"context_processors": ["django.template.context_processors.request",
                                                  "django.contrib.auth.context_processors.auth"]}}]
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3",
                         "NAME": os.getenv("SALON_DB", str(BASE_DIR / "salon.sqlite3")),
                         "OPTIONS": {"timeout": 20, "transaction_mode": "IMMEDIATE"}}}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LANGUAGE_CODE = "fr"
TIME_ZONE = "Europe/Paris"
USE_TZ = True
PASSWORD_HASHERS = ["django.contrib.auth.hashers.Argon2PasswordHasher"]
AUTH_PASSWORD_VALIDATORS = [{"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
                             "OPTIONS": {"min_length": 12}},
                            {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"}]
LOGIN_URL = "/connexion/"
SESSION_COOKIE_AGE = 30
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = SECURE_SSL_REDIRECT = not DEBUG
SECURE_HSTS_SECONDS = 31536000 if not DEBUG else 0
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https") if os.getenv("SALON_TRUST_PROXY") == "1" else None
EMAIL_BACKEND = ("django.core.mail.backends.console.EmailBackend" if DEBUG else
                 "django.core.mail.backends.smtp.EmailBackend")
EMAIL_HOST = os.getenv("SALON_SMTP_HOST", "")
EMAIL_PORT = int(os.getenv("SALON_SMTP_PORT", "587"))
EMAIL_USE_TLS = True
EMAIL_HOST_USER = os.getenv("SALON_SMTP_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("SALON_SMTP_PASSWORD", "")
EMAIL_TIMEOUT = 10
DEFAULT_FROM_EMAIL = os.getenv("SALON_FROM", "salon@localhost")

database_url = os.getenv("DATABASE_URL")
if os.getenv("SALON_REQUIRE_POSTGRES") == "1" and not database_url:
    raise RuntimeError("Configurer DATABASE_URL avant le déploiement.")
if database_url:
    import dj_database_url

    database = dj_database_url.parse(database_url, ssl_require=True)
    if database["ENGINE"] != "django.db.backends.postgresql":
        raise RuntimeError("DATABASE_URL doit pointer vers PostgreSQL.")
    DATABASES["default"] = database
if os.getenv("SALON_BREVO_API_KEY"):
    EMAIL_BACKEND = "salon.email.BrevoBackend"
elif os.getenv("SALON_RESEND_API_KEY"):
    EMAIL_BACKEND = "salon.email.ResendBackend"

CSRF_FAILURE_VIEW = "salon.views.csrf_failure"
STRIPE_SECRET_KEY = os.getenv("STRIPE_SECRET_KEY", "")
STRIPE_PRICE_ID = os.getenv("STRIPE_PRICE_ID", "")
STRIPE_WEBHOOK_SECRET = os.getenv("STRIPE_WEBHOOK_SECRET", "")
SUBSCRIPTION_TRIAL_DAYS = int(os.getenv("SUBSCRIPTION_TRIAL_DAYS", "14"))

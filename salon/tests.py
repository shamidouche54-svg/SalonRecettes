import re
import uuid

import pyotp
from django.contrib.auth import get_user_model
from django.core import mail
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from datetime import timedelta
from .models import AccessLink, Correction, Service

@override_settings(ALLOWED_HOSTS=["testserver"], EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class SalonTests(TestCase):
    def setUp(self):
        self.password = "Unique password for test 36"
        users = get_user_model().objects
        self.admin = users.create_superuser("admin@example.com", "admin@example.com", self.password)
        self.stylist = users.create_user("a@example.com", password=self.password, first_name="Alice")
        self.other = users.create_user("b@example.com", password=self.password, first_name="Benoît")

    def sign_in(self, client, user):
        return client.post("/connexion/", {"email": user.username, "password": self.password})

    def manager(self):
        client = Client()
        self.assertRedirects(self.sign_in(client, self.admin), "/verification/", fetch_redirect_response=False)
        self.assertEqual(client.get("/").status_code, 302)
        enrollment = client.get("/verification/")
        self.assertContains(enrollment, "data:image/svg+xml;base64,")
        self.assertIn("no-store", enrollment.headers["Cache-Control"])
        setup = enrollment.context["setup_key"]
        self.assertEqual(client.post("/verification/", {"code": "invalid"}).status_code, 200)
        self.assertEqual(client.post("/verification/", {"code": pyotp.TOTP(setup).now()}).status_code, 302)
        self.assertEqual(client.get("/").status_code, 200)
        return client

    def test_isolation_totals_and_correction(self):
        self.sign_in(self.client, self.stylist)
        request_id = str(uuid.uuid4())
        for _ in range(2):
            self.client.post("/prestations/", {"amount": "23,50", "request_id": request_id})
        self.assertEqual(Service.objects.count(), 1)
        Service.objects.create(stylist=self.other, cents=4500, request_id=uuid.uuid4())
        entry = Service.objects.get(stylist=self.stylist)
        url = f"/prestations/{entry.pk}/correction/"
        self.assertContains(self.client.get("/"), "23,50 €")
        self.assertNotContains(self.client.get("/"), "45,00 €")
        self.assertEqual(self.client.post(url, {"amount": "25"}).status_code, 403)
        manager = self.manager()
        self.assertContains(manager.get("/"), "68,50 €")
        self.assertEqual(manager.post(url, {"amount": "25", "previous": "2350"}).status_code, 302)
        event = Correction.objects.get()
        self.assertEqual((event.before, event.after, event.actor), (2350, 2500, self.admin))
        self.assertContains(manager.get("/"), "70,00 €")
        self.assertContains(manager.get("/?date=2000-01-01"), "Aucune prestation")

    def test_invite_reset_and_disable(self):
        manager = self.manager()
        response = manager.post("/comptes/", {"name": "Camille", "email": "c@example.com"})
        self.assertContains(response, "Invitation envoyée")
        path = re.search(r"/acces/[\w-]+/", mail.outbox[-1].body)[0]
        self.assertEqual(self.client.post(path, {"password": self.password}).status_code, 302)
        self.assertContains(self.client.get(path), "Lien indisponible")
        user = get_user_model().objects.get(username="c@example.com")
        self.sign_in(self.client, user)
        self.assertEqual(self.client.get("/").status_code, 200)
        self.client.post("/oubli/", {"email": user.username})
        expired = re.search(r"/acces/[\w-]+/", mail.outbox[-1].body)[0]
        AccessLink.objects.filter(user=user).update(expires=timezone.now()-timedelta(seconds=1))
        self.assertContains(self.client.get(expired), "Lien indisponible")
        self.client.post("/oubli/", {"email": user.username})
        reset = re.search(r"/acces/[\w-]+/", mail.outbox[-1].body)[0]
        self.assertEqual(self.client.post(reset, {"password": "New unique password for tests 92"}).status_code, 302)
        self.assertEqual(self.client.get("/").status_code, 302)
        self.client.post("/connexion/", {"email": user.username, "password": "New unique password for tests 92"})
        self.assertEqual(self.client.get("/").status_code, 200)
        manager.post(f"/comptes/{user.pk}/", {"action": "disable"})
        self.assertEqual(self.client.get("/").status_code, 302)

    def test_live_refresh_returns_current_data_without_extending_session(self):
        manager = self.manager()
        Service.objects.create(stylist=self.stylist, cents=1700, request_id=uuid.uuid4())
        response = manager.get("/", headers={"X-Salon-Refresh": "1"})
        self.assertContains(response, 'id="receipts"')
        self.assertContains(response, "17,00 €")
        self.assertNotIn("sessionid", response.cookies)
        self.assertIn("no-store", response.headers["Cache-Control"])

    def test_interaction_renews_a_live_session_but_cannot_revive_it(self):
        from django.contrib.sessions.models import Session

        self.sign_in(self.client, self.stylist)
        session_key = self.client.cookies["sessionid"].value
        sessions = Session.objects.filter(session_key=session_key)
        sessions.update(expire_date=timezone.now() + timedelta(seconds=5))
        self.assertEqual(self.client.get("/session/activite/").status_code, 405)
        self.assertEqual(self.client.post("/session/activite/").status_code, 204)
        renewed = sessions.get().expire_date - timezone.now()
        self.assertGreater(renewed, timedelta(seconds=29))
        self.assertLessEqual(renewed, timedelta(seconds=30))
        sessions.update(expire_date=timezone.now() - timedelta(seconds=1))
        self.assertRedirects(self.client.post("/session/activite/"), "/connexion/")

    def test_csrf_recovery_keeps_protection_and_refreshes_cookie(self):
        client = Client(enforce_csrf_checks=True)
        invalid = client.post("/connexion/", {"email": self.stylist.username})
        self.assertContains(invalid, "Reprendre la connexion", status_code=403)
        self.assertIn("csrftoken", invalid.cookies)
        self.assertIn("no-store", invalid.headers["Cache-Control"])
        client.get("/connexion/")
        token = client.cookies["csrftoken"].value
        response = client.post("/connexion/", {"email": self.stylist.username, "password": self.password,
                                                "csrfmiddlewaretoken": token})
        self.assertEqual(response.status_code, 302)

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend", EMAIL_HOST="")
    def test_manager_can_invite_without_configured_email(self):
        manager = self.manager()
        new_account = manager.post("/comptes/", {"name": "Lina", "email": "lina@example.com"})
        self.assertContains(new_account, "Lien d’activation")
        self.assertIn("no-store", new_account.headers["Cache-Control"])
        first = re.search(r"/acces/[\w-]+/", new_account.context["invitation"])[0]
        user = get_user_model().objects.get(username="lina@example.com")
        self.assertFalse(user.is_active)
        refreshed = manager.post(f"/comptes/{user.pk}/", {"action": "invite"})
        latest = re.search(r"/acces/[\w-]+/", refreshed.context["invitation"])[0]
        self.assertContains(self.client.get(first), "Lien indisponible")
        self.assertEqual(self.client.post(latest, {"password": self.password}).status_code, 302)
        user.refresh_from_db()
        self.assertTrue(user.is_active)
        self.assertContains(self.client.get(latest), "Lien indisponible")

    def test_manager_analytics_filters_and_customer_history(self):
        manager = self.manager()
        visit = Service.objects.create(stylist=self.stylist, cents=2350, request_id=uuid.uuid4())
        Service.objects.create(stylist=self.other, cents=4500, request_id=uuid.uuid4())
        self.assertContains(manager.get("/analyses/"), "68,50 €")
        analytics = manager.get(f"/analyses/?period=30&metric=count&stylist={self.stylist.pk}")
        self.assertContains(analytics, "Prestations par jour")
        self.assertEqual(len(analytics.context["day_bars"]), 30)
        self.assertEqual(analytics.context["total"], "23,50 €")
        self.assertEqual(analytics.context["count"], 1)

        saved = manager.post("/clients/nouveau/", {"name": "Mélanie", "phone": "0600000000", "notes": "Frange"})
        self.assertEqual(saved.status_code, 302)
        url = saved.headers["Location"]
        self.assertContains(manager.get("/clients/?q=0600"), "Mélanie")
        self.assertEqual(manager.post(url + "prestations/", {"service": visit.pk, "action": "link"}).status_code, 302)
        self.assertContains(manager.get(url), "23,50 €")
        self.assertContains(manager.get(url), "Frange")
        self.sign_in(self.client, self.stylist)
        for restricted in ("/analyses/", "/clients/", url):
            self.assertEqual(self.client.get(restricted).status_code, 403)
        self.assertEqual(self.client.post(url + "prestations/", {"service": visit.pk}).status_code, 403)
        manager.post(url + "prestations/", {"service": visit.pk, "action": "unlink"})
        visit.refresh_from_db()
        self.assertIsNone(visit.customer_id)
        self.assertEqual(visit.cents, 2350)

    @override_settings(EMAIL_BACKEND="salon.email.BrevoBackend", DEFAULT_FROM_EMAIL="Salon Recettes <salon@example.com>")
    def test_brevo_invitation_uses_https_and_verified_sender(self):
        import json
        from unittest.mock import patch

        manager = self.manager()
        with patch.dict("os.environ", {"SALON_BREVO_API_KEY": "test-key"}), patch("salon.email.urlopen") as send:
            response = manager.post("/comptes/", {"name": "Lina", "email": "lina@example.com"})
        self.assertContains(response, "Invitation envoyée.")
        request = send.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.brevo.com/v3/smtp/email")
        self.assertEqual(request.get_header("Api-key"), "test-key")
        payload = json.loads(request.data)
        self.assertEqual(payload["sender"], {"email": "salon@example.com", "name": "Salon Recettes"})
        self.assertEqual(payload["to"], [{"email": "lina@example.com"}])
        self.assertIn("/acces/", payload["textContent"])

    def test_daily_reconciliation_flags_gaps_and_uncategorized_entries(self):
        manager = self.manager()
        today = timezone.localdate().isoformat()
        Service.objects.create(stylist=self.stylist, cents=2500, request_id=uuid.uuid4(),
                                       payment_method="cash")
        pending = Service.objects.create(stylist=self.other, cents=1800, request_id=uuid.uuid4())
        self.sign_in(self.client, self.stylist)
        self.assertEqual(self.client.get("/cloture/").status_code, 403)
        values = {"date": today, "card": "18,00", "cash": "20,00", "other": "0", "notes": "Relevé de test"}
        self.assertEqual(manager.post("/cloture/", values).status_code, 302)
        page = manager.get("/cloture/")
        self.assertContains(page, "18,00 € sans mode")
        self.assertContains(page, "5,00 €")
        self.assertNotContains(page, "Les montants concordent")
        edit = {"amount": "18", "previous": "1800", "payment_method": "card", "previous_method": "unknown"}
        self.assertEqual(manager.post(f"/prestations/{pending.pk}/correction/", edit).status_code, 302)
        self.assertEqual(Correction.objects.get(service=pending).after_method, "card")
        self.assertNotContains(manager.get("/cloture/"), "sans mode")
        values["cash"] = "25,00"
        self.assertEqual(manager.post("/cloture/", values).status_code, 302)
        self.assertContains(manager.get("/cloture/"), "Les montants concordent")

    def test_catalogue_price_snapshot_and_discount_reason(self):
        from .models import CatalogItem

        manager = self.manager()
        self.assertEqual(manager.post("/catalogue/", {
            "name": "Coupe + barbe", "price": "25,50", "active": "on", "position": "0",
        }).status_code, 302)
        item = CatalogItem.objects.get(name="Coupe + barbe")
        self.sign_in(self.client, self.stylist)
        self.assertContains(self.client.get("/"), "Coupe + barbe")
        self.assertEqual(self.client.get("/catalogue/").status_code, 403)

        preset = {"request_id": str(uuid.uuid4()), "catalog_item": item.selection, "payment_method": "card"}
        self.assertEqual(self.client.post("/prestations/", preset).status_code, 302)
        first = Service.objects.get(request_id=preset["request_id"])
        self.assertEqual((first.cents, first.catalog_price_cents), (2550, 2550))

        discount = {**preset, "request_id": str(uuid.uuid4()), "amount": "20,00"}
        page = self.client.post("/prestations/", discount)
        self.assertContains(page, "Indiquez le motif")
        self.assertContains(page, 'value="20,00"')
        self.assertEqual(self.client.post("/prestations/", {**discount, "price_note": "Offre duo"}).status_code, 302)
        reduced = Service.objects.get(request_id=discount["request_id"])
        self.assertEqual((reduced.cents, reduced.catalog_price_cents, reduced.price_note), (2000, 2550, "Offre duo"))

        item.name = "Formule classique"
        item.cents = 3000
        item.save()
        self.assertContains(self.client.post("/prestations/", {**preset, "request_id": str(uuid.uuid4())}),
                            "Cette prestation a changé")
        first.refresh_from_db()
        self.assertEqual((first.catalog_name, first.catalog_price_cents), ("Coupe + barbe", 2550))
        item.active = False
        item.save()
        self.assertNotContains(self.client.get("/"), 'data-price="30.00"')

    def test_loyalty_card_six_paid_visits_one_reward_and_private_history(self):
        from .models import Customer, LoyaltyCard, LoyaltyEvent

        manager = self.manager()
        customer = Customer.objects.create(name="Client confidentiel", email="test-client@example.com",
                                           loyalty_email_opt_in=True)
        path = f"/fidelite/cartes/{customer.pk}/"
        self.assertEqual(manager.post(path).status_code, 302)
        card = LoyaltyCard.objects.get(customer=customer)
        card_page = manager.get(path)
        self.assertContains(card_page, "data:image/svg+xml;base64,")
        self.assertContains(card_page, card.code)
        self.assertIn("no-store", card_page.headers["Cache-Control"])

        self.sign_in(self.client, self.stylist)
        self.assertEqual(self.client.get(path).status_code, 403)
        self.assertEqual(self.client.get("/fidelite/cartes/").status_code, 403)
        scan = self.client.post("/fidelite/", {"code": card.code})
        self.assertNotContains(scan, customer.name)
        self.assertContains(scan, "0/6 points")

        foreign = Service.objects.create(stylist=self.other, cents=1500, request_id=uuid.uuid4())
        paid = {"code": card.code, "cycle": "0", "action": "paid"}
        self.assertContains(self.client.post("/fidelite/valider/", {**paid, "service": foreign.pk}),
                            "ne peut plus être associée")

        reward = {"code": card.code, "cycle": "0", "action": "reward"}
        self.assertContains(self.client.post("/fidelite/valider/", reward), "n’est plus disponible")
        for index in range(6):
            service = Service.objects.create(stylist=self.stylist, cents=1500, request_id=uuid.uuid4())
            payload = {**paid, "service": service.pk}
            with self.captureOnCommitCallbacks(execute=True):
                self.assertContains(self.client.post("/fidelite/valider/", payload), "Passage enregistré.")
            self.assertEqual(len(mail.outbox), 0)
            if index == 0:
                self.assertContains(self.client.post("/fidelite/valider/", payload),
                                    "ne peut plus être associée")
        card.refresh_from_db()
        self.assertEqual(card.points, 6)
        self.assertContains(manager.get(path), "6/6 points")
        manager.post(path, {"action": "reminder"})
        self.assertEqual(len(mail.outbox), 0)
        card.events.update(created=timezone.now() - timedelta(days=21))
        manager.post(path, {"action": "reminder"})
        self.assertContains(manager.get(path), "Rappel transmis au service E-mail")
        self.assertEqual(mail.outbox[-1].to, ["test-client@example.com"])
        self.assertEqual(mail.outbox[-1].subject, "Votre prochaine coupe est offerte")
        manager.post(path, {"action": "reminder"})
        self.assertEqual(len(mail.outbox), 1)
        reward_screen = self.client.post("/fidelite/", {"code": card.code})
        self.assertContains(reward_screen, "Valider la coupe offerte")
        self.assertNotContains(reward_screen, customer.name)
        self.assertContains(self.client.post("/fidelite/valider/", reward), "Coupe offerte validée.")
        self.assertContains(self.client.post("/fidelite/valider/", reward), "déjà été traitée")
        card.refresh_from_db()
        self.assertEqual((card.points, card.rewards_used, card.events.count()), (0, 1, 7))
        self.assertEqual(LoyaltyEvent.objects.filter(kind="reward", service__isnull=True).count(), 1)
        self.assertEqual(Service.objects.count(), 7)

    def test_loyalty_reminder_respects_customer_choice_and_can_retry(self):
        from unittest.mock import patch
        from salon.loyalty_views import send_reward_reminder
        from salon.models import Customer, LoyaltyCard, LoyaltyEvent, LoyaltyReminder

        customer = Customer.objects.create(name="Client", email="test-client@example.com")
        card = LoyaltyCard.objects.create(customer=customer, points=6)
        reached = LoyaltyEvent.objects.create(card=card, stylist=self.stylist, kind=LoyaltyEvent.Kind.PAID)
        LoyaltyEvent.objects.filter(pk=reached.pk).update(created=timezone.now() - timedelta(days=21))
        send_reward_reminder(card.pk, 0)
        self.assertFalse(LoyaltyReminder.objects.exists())
        self.assertEqual(len(mail.outbox), 0)
        customer.loyalty_email_opt_in = True
        customer.save(update_fields=["loyalty_email_opt_in"])
        with patch("salon.loyalty_views.send_mail", side_effect=OSError):
            send_reward_reminder(card.pk, 0)
        reminder = LoyaltyReminder.objects.get(card=card, cycle=0)
        self.assertEqual(reminder.status, LoyaltyReminder.Status.FAILED)
        send_reward_reminder(card.pk, 0)
        reminder.refresh_from_db()
        self.assertEqual(reminder.status, LoyaltyReminder.Status.SENT)
        self.assertEqual(len(mail.outbox), 1)

    def test_receipt_shortcut_scans_and_credits_the_selected_visit(self):
        from .models import Customer, LoyaltyCard

        self.sign_in(self.client, self.stylist)
        card = LoyaltyCard.objects.create(customer=Customer.objects.create(name="Client fidélité"))
        request_id = str(uuid.uuid4())
        receipt = self.client.post("/prestations/", {
            "request_id": request_id, "amount": "25", "payment_method": "card", "next": "loyalty",
        })
        service = Service.objects.get(request_id=request_id)
        scan_url = f"/fidelite/?prestation={service.pk}"
        self.assertRedirects(receipt, scan_url, fetch_redirect_response=False)
        self.assertContains(self.client.post(scan_url, {"code": card.code}), "Ajouter 1 point")
        self.assertContains(self.client.post("/fidelite/valider/", {
            "action": "paid", "cycle": "0", "code": card.code, "service": service.pk,
        }), "1/6 points")
        self.assertNotContains(self.client.post(scan_url, {"code": card.code}), "Ajouter 1 point")
        other = Service.objects.create(stylist=self.other, cents=1800, request_id=uuid.uuid4())
        self.assertNotContains(self.client.post(f"/fidelite/?prestation={other.pk}", {"code": card.code}),
                               "Ajouter 1 point")

    def test_inactivity_reminder_waits_since_last_scan_and_sends_only_once(self):
        from unittest.mock import patch
        from salon.models import Customer, LoyaltyCard

        customer = Customer.objects.create(name="Client", email="test-client@example.com", loyalty_inactivity_opt_in=True)
        card = LoyaltyCard.objects.create(customer=customer)
        now = timezone.now()
        LoyaltyCard.objects.filter(pk=card.pk).update(created=now-timedelta(days=29), last_scan_at=now-timedelta(days=27))
        url = "/fidelite/rappels/planifies/"
        with patch.dict("os.environ", {"SALON_REMINDER_TOKEN": "test-token"}):
            self.assertEqual(self.client.post(url).status_code, 403)
            headers = {"Authorization": "Bearer test-token"}
            self.assertEqual(self.client.post(url, headers=headers).json(), {"sent": 0})
            LoyaltyCard.objects.filter(pk=card.pk).update(last_scan_at=now-timedelta(days=28))
            self.assertEqual(self.client.post(url, headers=headers).json(), {"sent": 1})
            self.assertEqual(self.client.post(url, headers=headers).json(), {"sent": 0})
        self.assertEqual(mail.outbox[-1].subject, "Un rappel de votre carte de fidélité")

    def test_loyalty_sms_uses_mobile_number_without_email(self):
        import json
        from unittest.mock import patch
        from salon.loyalty_views import send_inactivity_reminder
        from salon.models import Customer, LoyaltyCard

        customer = Customer.objects.create(name="Client", first_name="Lina", phone="06 00 00 00 00",
                                           reminder_channel="sms", loyalty_inactivity_opt_in=True)
        card = LoyaltyCard.objects.create(customer=customer)
        LoyaltyCard.objects.filter(pk=card.pk).update(created=timezone.now() - timedelta(days=28))
        with patch.dict("os.environ", {"SALON_BREVO_SMS_SENDER": "Salon", "SALON_BREVO_API_KEY": "test-key"}), patch("salon.loyalty_views.urlopen") as send:
            self.assertTrue(send_inactivity_reminder(card.pk))
            self.assertFalse(send_inactivity_reminder(card.pk))
        self.assertEqual(send.call_count, 1)
        request = send.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.brevo.com/v3/transactionalSMS/send")
        self.assertEqual(json.loads(request.data)["recipient"], "+33600000000")
        self.assertContains(self.manager().get(f"/fidelite/cartes/{customer.pk}/"), "Lina")

    def test_dashboard_insights_use_selected_day_and_team_totals(self):
        manager = self.manager()
        first = Service.objects.create(stylist=self.stylist, cents=2000, request_id=uuid.uuid4())
        Service.objects.create(stylist=self.other, cents=3000, request_id=uuid.uuid4())
        Service.objects.filter(pk=first.pk).update(created=timezone.now() - timedelta(days=1))
        response = manager.get("/")
        self.assertContains(response, "Vue d’ensemble")
        self.assertContains(response, "30,00 €")
        self.assertEqual(response.context["average"], "30,00 €")
        self.assertEqual(sum(slot["percent"] for slot in response.context["hour_bars"]), 100)
        self.assertEqual(response.context["team_breakdown"][0]["name"], "Benoît")
        self.assertEqual(response.context["team_breakdown"][0]["percent"], 100)
        past = manager.get("/", {"date": timezone.localdate() - timedelta(days=1)})
        self.assertEqual(past.context["average"], "20,00 €")
        self.assertEqual(past.context["team_breakdown"][0]["name"], "Alice")
        self.sign_in(self.client, self.stylist)
        self.assertNotContains(self.client.get("/"), "Répartition par coiffeur")

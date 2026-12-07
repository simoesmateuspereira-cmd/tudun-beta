import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import IdentityProfile, PremiumOrder


def _fake_pix(*args, **kwargs):
    return {"payment_id": 123456, "qr_code": "00020126580014br.gov.bcb.pix", "qr_base64": "aW1n"}


def _paid_for(ref):
    def _fake(*args, **kwargs):
        return {"status": "approved", "external_reference": str(ref)}
    return _fake


def _pending_for(ref):
    def _fake(*args, **kwargs):
        return {"status": "pending", "external_reference": str(ref)}
    return _fake


@override_settings(MP_ACCESS_TOKEN="TEST-TOKEN", SITE_BASE_URL="https://tudun.example.com")
class PremiumPaymentTestCase(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user("pagador", "pagador@example.invalid", "Senha-Ficticia-123")
        self.staff = User.objects.create_user("staff-pag", "staffp@example.invalid", "Senha-Ficticia-123", is_staff=True)
        IdentityProfile.objects.create(user=self.user)
        self.order = PremiumOrder.objects.create(user=self.user, amount="19.90")

    def test_checkout_creates_pix_and_shows_qr(self):
        with patch("identity.views.create_pix_payment", side_effect=_fake_pix) as mocked:
            self.client.force_login(self.user)
            response = self.client.get(reverse("identity:premium_checkout", kwargs={"order_id": self.order.pk}))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(mocked.called)
        self.assertContains(response, "Pix copia e cola")
        self.order.refresh_from_db()
        self.assertEqual(self.order.provider_ref, "123456")
        self.assertEqual(self.order.provider, "mercadopago")

    def test_checkout_reuses_existing_payment(self):
        self.order.provider_ref = "999"
        self.order.save()
        with patch("identity.views.fetch_payment", side_effect=_pending_for(self.order.pk)):
            with patch("identity.views.create_pix_payment", side_effect=_fake_pix) as mocked:
                self.client.force_login(self.user)
                response = self.client.get(reverse("identity:premium_checkout", kwargs={"order_id": self.order.pk}))
        self.assertFalse(mocked.called)
        self.assertEqual(response.status_code, 200)

    def test_check_button_activates_premium_when_approved(self):
        self.order.provider_ref = "123456"
        self.order.provider = "mercadopago"
        self.order.save()
        with patch("identity.views.fetch_payment", side_effect=_paid_for(self.order.pk)):
            self.client.force_login(self.user)
            self.client.post(
                reverse("identity:premium_checkout", kwargs={"order_id": self.order.pk}),
                {"check": "1"},
            )
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, PremiumOrder.Status.PAID)
        self.user.identity_profile.refresh_from_db()
        self.assertTrue(self.user.identity_profile.is_premium)

    def test_check_button_keeps_pending_when_not_paid(self):
        self.order.provider_ref = "123456"
        self.order.save()
        with patch("identity.views.fetch_payment", side_effect=_pending_for(self.order.pk)):
            self.client.force_login(self.user)
            self.client.post(
                reverse("identity:premium_checkout", kwargs={"order_id": self.order.pk}),
                {"check": "1"},
            )
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, PremiumOrder.Status.PENDING)

    def test_webhook_activates_premium(self):
        payload = {"type": "payment", "data": {"id": "123456"}}
        with patch("identity.views.fetch_payment", side_effect=_paid_for(self.order.pk)):
            response = self.client.post(
                reverse("identity:premium_webhook"),
                data=json.dumps(payload),
                content_type="application/json",
            )
        self.assertEqual(response.status_code, 200)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, PremiumOrder.Status.PAID)
        self.assertTrue(IdentityProfile.objects.get(user=self.user).is_premium)

    def test_webhook_ignores_non_payment_topics(self):
        response = self.client.post(
            reverse("identity:premium_webhook"),
            data=json.dumps({"type": "merchant_order", "data": {"id": "1"}}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, PremiumOrder.Status.PENDING)

    def test_webhook_rejects_mismatched_reference(self):
        payload = {"type": "payment", "data": {"id": "123456"}}
        with patch("identity.views.fetch_payment", side_effect=_paid_for(self.order.pk + 100000)):
            self.client.post(
                reverse("identity:premium_webhook"),
                data=json.dumps(payload),
                content_type="application/json",
            )
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, PremiumOrder.Status.PENDING)

    def test_checkout_manual_mode_without_token(self):
        with override_settings(MP_ACCESS_TOKEN=""):
            with patch.dict("os.environ", {}, clear=False):
                import os
                old = os.environ.pop("MP_ACCESS_TOKEN", None)
                try:
                    self.client.force_login(self.user)
                    response = self.client.get(
                        reverse("identity:premium_checkout", kwargs={"order_id": self.order.pk})
                    )
                    self.assertContains(response, "confirmado manualmente")
                finally:
                    if old:
                        os.environ["MP_ACCESS_TOKEN"] = old

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from .models import IdentityProfile

PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB\x60\x82"
)


class ProfileEditTestCase(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user("perfil-user", "perfil@example.invalid", "Senha-Ficticia-123")
        self.profile = IdentityProfile.objects.create(user=self.user)

    def test_profile_edit_saves_bio_and_relationship(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("identity:profile_edit"),
            {"bio": "Sou novo por aqui.", "relationship_status": "solteiro"},
        )
        self.assertEqual(response.status_code, 302)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.bio, "Sou novo por aqui.")
        self.assertEqual(self.profile.relationship_status, "solteiro")

    def test_profile_edit_saves_avatar(self):
        self.client.force_login(self.user)
        avatar = SimpleUploadedFile("eu.png", PNG_BYTES, content_type="image/png")
        self.client.post(
            reverse("identity:profile_edit"),
            {"bio": "", "relationship_status": "", "avatar": avatar},
        )
        self.profile.refresh_from_db()
        self.assertIsNotNone(self.profile.avatar_data)
        self.assertEqual(self.profile.avatar_content_type, "image/png")

    def test_avatar_view_serves_image(self):
        self.profile.avatar_data = PNG_BYTES
        self.profile.avatar_content_type = "image/png"
        self.profile.avatar_size = len(PNG_BYTES)
        self.profile.save()
        self.client.force_login(self.user)
        response = self.client.get(reverse("identity:avatar", kwargs={"user_id": self.user.pk}))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/png")

    def test_avatar_view_404_without_avatar(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("identity:avatar", kwargs={"user_id": self.user.pk}))
        self.assertEqual(response.status_code, 404)

    def test_invalid_avatar_type_rejected(self):
        self.client.force_login(self.user)
        fake = SimpleUploadedFile("eu.png", b"%PDF fake", content_type="image/png")
        self.client.post(
            reverse("identity:profile_edit"),
            {"bio": "", "relationship_status": "", "avatar": fake},
        )
        self.profile.refresh_from_db()
        self.assertIsNone(self.profile.avatar_data)

    def test_profile_edit_requires_login(self):
        response = self.client.get(reverse("identity:profile_edit"))
        self.assertEqual(response.status_code, 302)


class PremiumVisitsTestCase(TestCase):
    def setUp(self):
        User = get_user_model()
        self.owner = User.objects.create_user("dono-premium", "dono@example.invalid", "Senha-Ficticia-123")
        self.visitor = User.objects.create_user("visitante-premium", "visitante@example.invalid", "Senha-Ficticia-123")
        self.owner_profile = IdentityProfile.objects.create(user=self.owner, is_premium=True)

    def _make_visit(self):
        from identity.models import ProfileView
        from django.utils import timezone

        return ProfileView.objects.create(viewer=self.visitor, profile_owner=self.owner)

    def test_premium_sees_visitors_list(self):
        self._make_visit()
        self.client.force_login(self.owner)
        response = self.client.get(reverse("identity:profile_edit"))
        self.assertContains(response, "visitante-premium")

    def test_non_premium_sees_only_count(self):
        self.owner_profile.is_premium = False
        self.owner_profile.save()
        self._make_visit()
        self.client.force_login(self.owner)
        response = self.client.get(reverse("identity:profile_edit"))
        self.assertContains(response, "1 pessoa")
        self.assertNotContains(response, "visitante-premium")
        self.assertContains(response, "TUDUN Premium")

import io

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Community, Event, EventRSVP, Membership, Post, PostVideo


def tiny_mp4_bytes():
    return b"\x00\x00\x00\x18ftypisom\x00\x00\x00\x00isomiso2mp41"


def tiny_webm_bytes():
    return b"\x1a\x45\xdf\xa3\x93\x42\x82\x88matroska"


class SocialTestCase(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_user("admin-social", "admin.social@example.invalid", "Senha-Ficticia-123")
        self.member = User.objects.create_user("membro-social", "membro.social@example.invalid", "Senha-Ficticia-123")
        self.other = User.objects.create_user("outro-social", "outro.social@example.invalid", "Senha-Ficticia-123")
        self.outsider = User.objects.create_user("externo-social", "externo.social@example.invalid", "Senha-Ficticia-123")
        self.community = Community.objects.create(name="Comunidade Social", slug="social-teste", created_by=self.admin)
        for user, role in ((self.admin, Membership.Role.ADMIN), (self.member, Membership.Role.MEMBER), (self.other, Membership.Role.MEMBER)):
            Membership.objects.create(
                community=self.community,
                user=user,
                role=role,
                status=Membership.Status.ACTIVE,
                joined_at=timezone.now(),
            )
        now = timezone.now()
        self.event = Event.objects.create(
            community=self.community,
            created_by=self.admin,
            title="Encontro Social",
            slug="encontro-social",
            description="Um encontro para todos.",
            category="Encontro",
            location="Casa TUDUN",
            starts_at=now + timezone.timedelta(days=7),
            ends_at=now + timezone.timedelta(days=7, hours=2),
            capacity=50,
            price=0,
            included_in_membership=True,
            status=Event.Status.AVAILABLE,
        )

    # ---------- RSVP ----------

    def test_member_confirms_going(self):
        self.client.force_login(self.member)
        response = self.client.post(
            reverse("communities:event_rsvp", kwargs={"slug": self.community.slug, "event_slug": self.event.slug}),
            {"status": "going"},
        )
        self.assertEqual(response.status_code, 302)
        rsvp = EventRSVP.objects.get(event=self.event, user=self.member)
        self.assertEqual(rsvp.status, EventRSVP.Status.GOING)

    def test_member_can_change_to_not_going(self):
        EventRSVP.objects.create(event=self.event, user=self.member, status=EventRSVP.Status.GOING)
        self.client.force_login(self.member)
        self.client.post(
            reverse("communities:event_rsvp", kwargs={"slug": self.community.slug, "event_slug": self.event.slug}),
            {"status": "not_going"},
        )
        rsvp = EventRSVP.objects.get(event=self.event, user=self.member)
        self.assertEqual(rsvp.status, EventRSVP.Status.NOT_GOING)
        self.assertEqual(EventRSVP.objects.count(), 1)

    def test_member_can_withdraw_rsvp(self):
        EventRSVP.objects.create(event=self.event, user=self.member, status=EventRSVP.Status.GOING)
        self.client.force_login(self.member)
        self.client.post(
            reverse("communities:event_rsvp", kwargs={"slug": self.community.slug, "event_slug": self.event.slug}),
            {"status": ""},
        )
        self.assertEqual(EventRSVP.objects.count(), 0)

    def test_outsider_cannot_rsvp(self):
        self.client.force_login(self.outsider)
        self.client.post(
            reverse("communities:event_rsvp", kwargs={"slug": self.community.slug, "event_slug": self.event.slug}),
            {"status": "going"},
        )
        self.assertEqual(EventRSVP.objects.count(), 0)

    def test_event_detail_lists_going_and_not_going_for_premium(self):
        from identity.models import IdentityProfile

        IdentityProfile.objects.create(user=self.member, is_premium=True)
        EventRSVP.objects.create(event=self.event, user=self.member, status=EventRSVP.Status.GOING)
        EventRSVP.objects.create(event=self.event, user=self.other, status=EventRSVP.Status.NOT_GOING)
        self.client.force_login(self.member)
        response = self.client.get(
            reverse("communities:event_detail", kwargs={"slug": self.community.slug, "event_slug": self.event.slug})
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "membro-social")
        self.assertContains(response, "outro-social")
        self.assertContains(response, "Quem vai")
        self.assertContains(response, "Quem não vai")
        self.assertContains(response, "1 pessoa")

    def test_event_detail_hides_guest_names_from_non_premium(self):
        EventRSVP.objects.create(event=self.event, user=self.other, status=EventRSVP.Status.GOING)
        self.client.force_login(self.member)
        response = self.client.get(
            reverse("communities:event_detail", kwargs={"slug": self.community.slug, "event_slug": self.event.slug})
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "outro-social")
        self.assertContains(response, "1 pessoa")
        self.assertContains(response, "TUDUN Premium")

    def test_event_detail_shows_guest_names_to_moderator(self):
        EventRSVP.objects.create(event=self.event, user=self.other, status=EventRSVP.Status.GOING)
        moderator = get_user_model().objects.create_user(
            "moder-social", "moder.social@example.invalid", "Senha-Ficticia-123"
        )
        Membership.objects.create(
            community=self.community, user=moderator, role=Membership.Role.MODERATOR,
            status=Membership.Status.ACTIVE, joined_at=timezone.now(),
        )
        self.client.force_login(moderator)
        response = self.client.get(
            reverse("communities:event_detail", kwargs={"slug": self.community.slug, "event_slug": self.event.slug})
        )
        self.assertContains(response, "outro-social")

    def test_profile_view_is_recorded(self):
        from identity.models import ProfileView

        self.client.force_login(self.other)
        self.client.get(
            reverse("communities:member_profile", kwargs={"slug": self.community.slug, "user_id": self.member.pk})
        )
        visit = ProfileView.objects.get(profile_owner=self.member)
        self.assertEqual(visit.viewer, self.other)
        self.assertEqual(visit.community, self.community)

    def test_profile_view_deduped_within_24h(self):
        from identity.models import ProfileView

        self.client.force_login(self.other)
        url = reverse("communities:member_profile", kwargs={"slug": self.community.slug, "user_id": self.member.pk})
        self.client.get(url)
        self.client.get(url)
        self.assertEqual(ProfileView.objects.count(), 1)

    def test_own_profile_view_not_recorded(self):
        from identity.models import ProfileView

        self.client.force_login(self.member)
        self.client.get(
            reverse("communities:member_profile", kwargs={"slug": self.community.slug, "user_id": self.member.pk})
        )
        self.assertEqual(ProfileView.objects.count(), 0)

    def test_rsvp_rejected_for_cancelled_event(self):
        self.event.status = Event.Status.CANCELLED
        self.event.save()
        self.client.force_login(self.member)
        self.client.post(
            reverse("communities:event_rsvp", kwargs={"slug": self.community.slug, "event_slug": self.event.slug}),
            {"status": "going"},
        )
        self.assertEqual(EventRSVP.objects.count(), 0)

    # ---------- Vídeo ----------

    def test_post_with_video_creates_postvideo(self):
        self.client.force_login(self.member)
        video = SimpleUploadedFile("clip.mp4", tiny_mp4_bytes(), content_type="video/mp4")
        self.client.post(
            reverse("communities:post_create", kwargs={"slug": self.community.slug}),
            {"body": "Vídeo da conquista!", "video": video},
        )
        post = Post.objects.get()
        self.assertTrue(hasattr(post, "video"))
        self.assertEqual(post.video.content_type, "video/mp4")

    def test_feed_renders_video_tag(self):
        post = Post.objects.create(community=self.community, author=self.member, body="Com vídeo")
        PostVideo.objects.create(post=post, data=tiny_mp4_bytes(), content_type="video/mp4", size=len(tiny_mp4_bytes()))
        self.client.force_login(self.member)
        response = self.client.get(reverse("communities:feed", kwargs={"slug": self.community.slug}))
        self.assertContains(response, "<video")

    def test_member_can_view_video(self):
        post = Post.objects.create(community=self.community, author=self.member, body="Com vídeo")
        PostVideo.objects.create(post=post, data=tiny_webm_bytes(), content_type="video/webm", size=len(tiny_webm_bytes()))
        self.client.force_login(self.member)
        response = self.client.get(
            reverse("communities:post_video", kwargs={"slug": self.community.slug, "post_id": post.pk})
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "video/webm")

    def test_invalid_video_type_rejected(self):
        self.client.force_login(self.member)
        fake = SimpleUploadedFile("doc.mp4", b"%PDF-1.4 fake", content_type="video/mp4")
        self.client.post(
            reverse("communities:post_create", kwargs={"slug": self.community.slug}),
            {"body": "Tentando PDF como vídeo", "video": fake},
        )
        self.assertEqual(Post.objects.count(), 0)

    # ---------- Perfil público ----------

    def test_member_profile_page_shows_posts_and_relationship(self):
        from identity.models import IdentityProfile

        profile = IdentityProfile.objects.create(user=self.member)
        profile.relationship_status = "solteiro"
        profile.bio = "Amo corridas e café."
        profile.save()
        Post.objects.create(community=self.community, author=self.member, body="Minha jornada começou!")
        self.client.force_login(self.other)
        response = self.client.get(
            reverse("communities:member_profile", kwargs={"slug": self.community.slug, "user_id": self.member.pk})
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "membro-social")
        self.assertContains(response, "Solteiro(a)")
        self.assertContains(response, "Amo corridas e café.")
        self.assertContains(response, "Minha jornada começou!")

    def test_member_profile_hidden_from_outsider(self):
        self.client.force_login(self.outsider)
        response = self.client.get(
            reverse("communities:member_profile", kwargs={"slug": self.community.slug, "user_id": self.member.pk})
        )
        self.assertEqual(response.status_code, 403)

    def test_feed_links_author_to_profile(self):
        Post.objects.create(community=self.community, author=self.member, body="Olá comunidade")
        self.client.force_login(self.other)
        response = self.client.get(reverse("communities:feed", kwargs={"slug": self.community.slug}))
        url = reverse("communities:member_profile", kwargs={"slug": self.community.slug, "user_id": self.member.pk})
        self.assertContains(response, url)

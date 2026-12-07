from django.conf import settings
from django.db import models


class IdentityProfile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="identity_profile")
    email_verified_at = models.DateTimeField(null=True, blank=True)
    verification_sent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "perfil de identidade"
        verbose_name_plural = "perfis de identidade"

    @property
    def email_is_verified(self):
        return self.email_verified_at is not None

    def __str__(self):
        return f"Identidade de {self.user}"

    RELATIONSHIP_CHOICES = [
        ("", "Não informado"),
        ("solteiro", "Solteiro(a)"),
        ("namorando", "Namorando"),
        ("noivo", "Noivo(a)"),
        ("casado", "Casado(a)"),
        ("uniao_estavel", "Em união estável"),
        ("separado", "Separado(a)"),
        ("divorciado", "Divorciado(a)"),
        ("viuvo", "Viúvo(a)"),
    ]
    AVATAR_MAX_BYTES = 2 * 1024 * 1024

    relationship_status = models.CharField(
        "situação de relacionamento", max_length=20, choices=RELATIONSHIP_CHOICES, blank=True, default=""
    )
    bio = models.TextField("sobre mim", max_length=500, blank=True, default="")
    avatar_data = models.BinaryField("avatar", null=True, blank=True)
    avatar_content_type = models.CharField("tipo do avatar", max_length=30, blank=True, default="")
    avatar_size = models.PositiveIntegerField("tamanho do avatar", null=True, blank=True)

    def get_relationship_display_or_none(self):
        return self.relationship_status or None

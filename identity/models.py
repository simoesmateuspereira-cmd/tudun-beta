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
    is_premium = models.BooleanField(
        "TUDUN Premium",
        default=False,
        help_text="Libera quem viu o perfil e a lista de presença dos eventos.",
    )

    def get_relationship_display_or_none(self):
        return self.relationship_status or None


class ProfileView(models.Model):
    """Registro de quem visualizou o perfil público de um membro."""
    viewer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile_visits_made"
    )
    profile_owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile_visits_received"
    )
    community = models.ForeignKey(
        "communities.Community", on_delete=models.CASCADE, related_name="profile_views", null=True, blank=True
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "visita ao perfil"
        verbose_name_plural = "visitas aos perfis"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["profile_owner", "-created_at"]),
        ]

    def __str__(self):
        return f"{self.viewer} viu o perfil de {self.profile_owner}"


class PremiumOrder(models.Model):
    """Pedido de assinatura TUDUN Premium. Integração com gateway entra no checkout."""

    class Status(models.TextChoices):
        PENDING = "pending", "Aguardando pagamento"
        PAID = "paid", "Pago"
        CANCELLED = "cancelled", "Cancelado"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="premium_orders")
    amount = models.DecimalField("valor", max_digits=10, decimal_places=2)
    status = models.CharField("situação", max_length=12, choices=Status.choices, default=Status.PENDING)
    provider = models.CharField("provedor de pagamento", max_length=30, blank=True, default="")
    provider_ref = models.CharField("referência externa", max_length=120, blank=True, default="")
    paid_at = models.DateTimeField("pago em", null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "pedido de assinatura premium"
        verbose_name_plural = "pedidos de assinatura premium"
        ordering = ["-created_at"]

    def __str__(self):
        return f"Pedido Premium #{self.pk} de {self.user} ({self.get_status_display()})"

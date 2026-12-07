from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm


class SignUpForm(UserCreationForm):
    email = forms.EmailField(label="E-mail", required=True)

    class Meta(UserCreationForm.Meta):
        model = get_user_model()
        fields = ("username", "email")
        labels = {"username": "Usuário"}

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if get_user_model().objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("Já existe uma conta com este e-mail.")
        return email

    def save(self, commit=True):
        user = super().save(commit=False)
        user.email = self.cleaned_data["email"]
        if commit:
            user.save()
        return user


class ProfileForm(forms.Form):
    bio = forms.CharField(
        label="Sobre mim",
        required=False,
        max_length=500,
        widget=forms.Textarea(attrs={"rows": 4, "placeholder": "Conte um pouco sobre você…"}),
    )
    relationship_status = forms.ChoiceField(
        label="Situação de relacionamento",
        required=False,
        choices=[
            ("", "Não informado"),
            ("solteiro", "Solteiro(a)"),
            ("namorando", "Namorando"),
            ("noivo", "Noivo(a)"),
            ("casado", "Casado(a)"),
            ("uniao_estavel", "Em união estável"),
            ("separado", "Separado(a)"),
            ("divorciado", "Divorciado(a)"),
            ("viuvo", "Viúvo(a)"),
        ],
    )
    avatar = forms.ImageField(
        label="Foto de perfil",
        required=False,
        help_text="PNG, JPEG ou WebP de até 2 MB.",
    )

    def clean_avatar(self):
        avatar = self.cleaned_data.get("avatar")
        if avatar is None:
            return None
        raw = avatar.read()
        if not raw:
            raise forms.ValidationError("O arquivo está vazio.")
        if len(raw) > 2 * 1024 * 1024:
            raise forms.ValidationError("A foto ultrapassa 2 MB. Envie um arquivo menor.")
        head = bytes(raw[:16])
        if head[:4] == bytes([0x89]) + b"PNG":
            content_type = "image/png"
        elif head[:3] == bytes([0xFF, 0xD8, 0xFF]):
            content_type = "image/jpeg"
        elif head[:4] == b"RIFF" and head[8:12] == b"WEBP":
            content_type = "image/webp"
        else:
            raise forms.ValidationError("Formato não suportado. Envie PNG, JPEG ou WebP.")
        return {"raw": raw, "content_type": content_type, "size": len(raw)}


class TokenForm(forms.Form):
    token = forms.CharField(
        label="Código de autenticação ou recuperação",
        min_length=6,
        max_length=32,
        widget=forms.TextInput(attrs={"autocomplete": "one-time-code", "inputmode": "numeric"}),
    )

    def clean_token(self):
        return self.cleaned_data["token"].replace(" ", "").strip()

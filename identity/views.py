import base64
import io
import logging
from datetime import timedelta

import qrcode
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView, LogoutView
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from django_otp import login as otp_login
from django_otp import match_token
from django_otp.plugins.otp_static.models import StaticDevice, StaticToken
from django_otp.plugins.otp_totp.models import TOTPDevice

from communities.services import FlowError, accept_invitation, get_invitation_by_token

from .forms import ProfileForm, SignUpForm, TokenForm
from .middleware import user_requires_mfa
from .ratelimit import rate_limit
from .models import PremiumOrder, ProfileView
from .payments import PaymentError, create_pix_payment, fetch_payment, is_configured
from .services import (
    email_is_verified,
    mark_premium_order_paid,
    premium_price,
    profile_for,
    send_verification_email,
    subscribe_premium,
    verify_email_token,
)


logger = logging.getLogger("identity.security")


def _profile_for(user):
    profile = getattr(user, "identity_profile", None)
    if profile is None:
        from .models import IdentityProfile

        profile = IdentityProfile.objects.create(user=user)
    return profile


@login_required
def profile_edit(request):
    profile = _profile_for(request.user)
    initial = {
        "bio": profile.bio,
        "relationship_status": profile.relationship_status,
    }
    form = ProfileForm(request.POST or None, request.FILES or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        profile.bio = form.cleaned_data["bio"].strip()
        profile.relationship_status = form.cleaned_data["relationship_status"]
        avatar = form.cleaned_data.get("avatar")
        if avatar is not None:
            profile.avatar_data = avatar["raw"]
            profile.avatar_content_type = avatar["content_type"]
            profile.avatar_size = avatar["size"]
        profile.save()
        messages.success(request, "Perfil atualizado.")
        return redirect("identity:profile_edit")
    cutoff = timezone.now() - timedelta(days=30)
    visits = ProfileView.objects.filter(profile_owner=request.user, created_at__gte=cutoff).select_related(
        "viewer", "viewer__identity_profile", "community"
    )[:50]
    return render(
        request,
        "identity/profile_edit.html",
        {
            "form": form,
            "profile": profile,
            "visits": visits if profile.is_premium else None,
            "visits_count": ProfileView.objects.filter(profile_owner=request.user, created_at__gte=cutoff).count(),
        },
    )


@login_required
def avatar(request, user_id):
    from django.contrib.auth import get_user_model

    target = get_object_or_404(get_user_model(), pk=user_id)
    profile = getattr(target, "identity_profile", None)
    if profile is None or profile.avatar_data is None:
        from django.http import Http404

        raise Http404("Avatar não encontrado.")
    response = HttpResponse(bytes(profile.avatar_data), content_type=profile.avatar_content_type)
    response["Cache-Control"] = "private, max-age=3600"
    return response


class SignInView(LoginView):
    template_name = "identity/login.html"
    redirect_authenticated_user = True


class SignOutView(LogoutView):
    next_page = reverse_lazy("communities:home")


def _invitation_is_usable(invitation):
    if invitation is None:
        return False
    return (
        invitation.revoked_at is None
        and invitation.accepted_at is None
        and invitation.expired_at is None
        and invitation.expires_at > timezone.now()
    )


@rate_limit(rate="5/m")
def signup(request):
    if request.user.is_authenticated:
        return redirect("communities:home")

    raw_token = request.POST.get("invite_token") or request.GET.get("convite") or ""
    invitation = get_invitation_by_token(raw_token)
    if not _invitation_is_usable(invitation):
        return render(request, "identity/signup_closed.html", status=403)

    form = SignUpForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            user = form.save()
        except IntegrityError:
            form.add_error("email", "Já existe uma conta com este e-mail.")
        else:
            profile_for(user)
            try:
                membership = accept_invitation(raw_token=raw_token, user=user)
            except FlowError as exc:
                user.delete()
                form.add_error(None, str(exc))
            else:
                login(request, user)
                try:
                    send_verification_email(user=user, request=request)
                except Exception:
                    logger.exception("Falha no envio de verificação para user_id=%s", user.pk)
                    messages.warning(request, "Conta criada, mas o envio do e-mail de confirmação falhou. Use a opção de reenvio.")
                else:
                    messages.success(request, f"Bem-vindo(a) à {membership.community.name}! Confira a caixa de e-mail para confirmar o endereço.")
                return redirect("communities:detail", slug=membership.community.slug)
    return render(
        request,
        "identity/signup.html",
        {"form": form, "invite_token": raw_token, "community": invitation.community},
    )


@login_required
def verification_pending(request):
    if email_is_verified(request.user):
        return redirect("communities:home")
    return render(request, "identity/verification_pending.html")


@login_required
@require_POST
@rate_limit(rate="3/m", key="user_or_ip")
def resend_verification(request):
    if email_is_verified(request.user):
        messages.info(request, "Seu e-mail já está confirmado.")
        return redirect("communities:home")
    try:
        send_verification_email(user=request.user, request=request)
    except Exception:
        logger.exception("Falha no reenvio de verificação para user_id=%s", request.user.pk)
        messages.error(request, "Não foi possível reenviar agora. Tente novamente mais tarde.")
    else:
        messages.success(request, "Nova verificação enviada.")
    return redirect("identity:verification_pending")


def verify_email(request, token):
    try:
        user, already_verified = verify_email_token(token)
    except signing.SignatureExpired:
        messages.error(request, "Este link de verificação expirou. Entre na conta e solicite um novo.")
    except signing.BadSignature:
        messages.error(request, "Este link de verificação é inválido ou não corresponde mais à conta.")
    else:
        messages.info(request, "Seu e-mail já estava confirmado.") if already_verified else messages.success(
            request, "E-mail confirmado com sucesso."
        )
        return redirect("communities:home" if request.user.is_authenticated else "identity:login")
    return redirect("identity:verification_pending" if request.user.is_authenticated else "identity:login")


def privacy(request):
    return render(request, "identity/privacy.html")


def _new_recovery_codes(user):
    StaticDevice.objects.filter(user=user).delete()
    device = StaticDevice.objects.create(user=user, name="Códigos de recuperação", confirmed=True)
    codes = [StaticToken.random_token() for _ in range(10)]
    for code in codes:
        device.token_set.create(token=code)
    return codes


def _qr_data_uri(config_url):
    image = qrcode.make(config_url)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


@login_required
@rate_limit(rate="10/m", key="user_or_ip")
def mfa_gate(request):
    user = request.user
    if not user_requires_mfa(user) or user.is_verified():
        return redirect("communities:home")

    confirmed_device = TOTPDevice.objects.filter(user=user, confirmed=True).first()
    form = TokenForm(request.POST or None)
    setup_mode = confirmed_device is None
    setup_device = None
    qr_data_uri = None

    if setup_mode:
        setup_device = TOTPDevice.objects.filter(user=user, confirmed=False).first()
        if setup_device is None:
            setup_device = TOTPDevice.objects.create(user=user, name="Aplicativo autenticador", confirmed=False)
        qr_data_uri = _qr_data_uri(setup_device.config_url)

    if request.method == "POST" and form.is_valid():
        token = form.cleaned_data["token"]
        if setup_mode:
            if setup_device.verify_token(token):
                setup_device.confirmed = True
                setup_device.save()
                request.session["mfa_recovery_codes"] = _new_recovery_codes(user)
                otp_login(request, setup_device)
                messages.success(request, "MFA ativado. Guarde os códigos de recuperação.")
                return redirect("identity:mfa_recovery")
            messages.error(request, "Código inválido. Confira o aplicativo e tente novamente.")
        else:
            device = match_token(user, token)
            if device:
                otp_login(request, device)
                messages.success(request, "Identidade confirmada.")
                return redirect("communities:home")
            messages.error(request, "Código inválido ou já utilizado.")

    return render(
        request,
        "identity/mfa.html",
        {
            "form": form,
            "setup_mode": setup_mode,
            "qr_data_uri": qr_data_uri,
            "setup_device": setup_device,
        },
    )


@login_required
def mfa_recovery(request):
    codes = request.session.get("mfa_recovery_codes")
    if not codes:
        return redirect("communities:home")
    if request.method == "POST":
        request.session.pop("mfa_recovery_codes", None)
        messages.success(request, "Códigos de recuperação confirmados.")
        return redirect("communities:home")
    return render(request, "identity/recovery.html", {"codes": codes})


@login_required
def mfa_reissue_recovery(request):
    if request.method != "POST" or not request.user.is_verified() or not user_requires_mfa(request.user):
        return redirect("identity:mfa")
    request.session["mfa_recovery_codes"] = _new_recovery_codes(request.user)
    messages.warning(request, "Os códigos anteriores foram invalidados.")
    return redirect("identity:mfa_recovery")


@login_required
def premium_plans(request):
    profile = _profile_for(request.user)
    pending_order = PremiumOrder.objects.filter(user=request.user, status=PremiumOrder.Status.PENDING).first()
    return render(
        request,
        "identity/premium_plans.html",
        {
            "price": premium_price(),
            "profile": profile,
            "pending_order": pending_order,
        },
    )


@login_required
@rate_limit(rate="10/m", key="user_or_ip")
def premium_subscribe(request):
    if request.method != "POST":
        return redirect("identity:premium_plans")
    order = subscribe_premium(user=request.user)
    return redirect("identity:premium_checkout", order_id=order.pk)


@login_required
def premium_checkout(request, order_id):
    order = get_object_or_404(PremiumOrder, pk=order_id)
    if order.user_id != request.user.pk and not request.user.is_staff:
        raise PermissionDenied
    if request.method == "POST" and request.POST.get("simulate") == "1" and request.user.is_staff:
        mark_premium_order_paid(order=order, provider="simulacao")
        messages.success(request, f"Pedido #{order.pk} marcado como pago. Premium ativado para {order.user.username}.")
        return redirect("identity:premium_checkout", order_id=order.pk)
    if request.method == "POST" and request.POST.get("check") == "1":
        _sync_order_with_gateway(order)
        if order.status == order.Status.PAID:
            messages.success(request, "Pagamento confirmado! Seu Premium está ativo.")
        else:
            messages.info(request, "Pagamento ainda não identificado. Se já pagou, aguarde alguns segundos e verifique novamente.")
        return redirect("identity:premium_checkout", order_id=order.pk)
    pix = None
    pix_error = None
    if order.status == order.Status.PENDING and is_configured():
        if order.provider_ref:
            try:
                pix = _sync_order_with_gateway(order) or _load_pix(order)
            except PaymentError as exc:
                pix_error = str(exc)
        else:
            try:
                pix = create_pix_payment(order=order)
                order.provider = "mercadopago"
                order.provider_ref = str(pix["payment_id"])
                order.save(update_fields=["provider", "provider_ref", "updated_at"])
            except PaymentError as exc:
                pix_error = str(exc)
    return render(
        request,
        "identity/premium_checkout.html",
        {"order": order, "pix": pix, "pix_error": pix_error, "gateway_configured": is_configured()},
    )


def _load_pix(order):
    """Recarrega o QR de um pagamento existente não consultável sem re-criar."""
    return None


def _sync_order_with_gateway(order):
    """Se o pedido tem provider_ref, consulta o Mercado Pago e sincroniza o status."""
    if not order.provider_ref or order.status == order.Status.PAID:
        return None
    info = fetch_payment(order.provider_ref)
    if info["status"] == "approved" and info["external_reference"] == str(order.pk):
        mark_premium_order_paid(order=order, provider="mercadopago", provider_ref=order.provider_ref)
    return None


@csrf_exempt
@require_POST
def premium_webhook(request):
    """Webhook do Mercado Pago: confirma pagamentos Pix automaticamente."""
    import json

    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except json.JSONDecodeError:
        return HttpResponse("invalid", status=400)
    payment_id = None
    if isinstance(payload, dict):
        topic = payload.get("type") or payload.get("topic") or ""
        if "payment" in str(topic):
            payment_id = (payload.get("data") or {}).get("id")
    if payment_id is None and request.GET.get("id") and "payment" in str(request.GET.get("topic", "")):
        payment_id = request.GET["id"]
    if not payment_id:
        return HttpResponse("ignored", status=200)
    try:
        info = fetch_payment(str(payment_id))
    except PaymentError:
        return HttpResponse("error", status=502)
    if info["status"] == "approved" and info["external_reference"].isdigit():
        order = PremiumOrder.objects.filter(pk=int(info["external_reference"])).first()
        if order and order.status != order.Status.PAID:
            mark_premium_order_paid(order=order, provider="mercadopago", provider_ref=str(payment_id))
            logger.info("Webhook: pedido %s pago via MP (%s)", order.pk, payment_id)
    return HttpResponse("ok", status=200)

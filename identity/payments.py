"""Integração Mercado Pago (Pix) para a assinatura TUDUN Premium.

Credenciais via variável de ambiente MP_ACCESS_TOKEN (ou settings.MP_ACCESS_TOKEN).
Quando não configurado, o checkout opera em modo manual (confirmação pela equipe).
"""

import logging
import os

from django.conf import settings

logger = logging.getLogger("identity.payments")


class PaymentError(Exception):
    pass


def is_configured():
    return bool(_token())


def _token():
    return (getattr(settings, "MP_ACCESS_TOKEN", "") or os.environ.get("MP_ACCESS_TOKEN", "")).strip()


def _sdk():
    import mercadopago

    return mercadopago.SDK(_token())


def _webhook_url():
    base = (getattr(settings, "SITE_BASE_URL", "") or os.environ.get("SITE_BASE_URL", "")).strip().rstrip("/")
    if not base:
        return None
    return f"{base}/identidade/premium/webhook/"


def create_pix_payment(*, order):
    """Cria um pagamento Pix e retorna {payment_id, qr_code, qr_base64}."""
    if not is_configured():
        raise PaymentError("Mercado Pago não configurado.")
    payment_data = {
        "transaction_amount": float(order.amount),
        "description": f"TUDUN Premium · Pedido #{order.pk}",
        "payment_method_id": "pix",
        "external_reference": str(order.pk),
        "payer": {"email": order.user.email or f"usuario{order.pk}@tudun.app"},
    }
    webhook = _webhook_url()
    if webhook:
        payment_data["notification_url"] = webhook
    response = _sdk().payment().create(payment_data)
    status = response.get("status")
    if status not in (200, 201):
        logger.error("MP create failed: %s", response.get("response"))
        raise PaymentError("Não foi possível gerar o pagamento. Tente novamente.")
    body = response.get("response", {})
    try:
        tx = body["point_of_interaction"]["transaction_data"]
        return {
            "payment_id": body["id"],
            "qr_code": tx["qr_code"],
            "qr_base64": tx["qr_code_base64"],
        }
    except (KeyError, TypeError):
        logger.error("MP response sem QR: %s", body)
        raise PaymentError("Resposta inesperada do Mercado Pago.")


def fetch_payment(payment_id):
    """Consulta um pagamento no Mercado Pago. Retorna {status, external_reference}."""
    if not is_configured():
        raise PaymentError("Mercado Pago não configurado.")
    response = _sdk().payment().get(payment_id)
    if response.get("status") != 200:
        logger.error("MP get failed: %s", response.get("response"))
        raise PaymentError("Não foi possível consultar o pagamento.")
    body = response.get("response", {})
    return {
        "status": body.get("status"),
        "external_reference": str(body.get("external_reference") or ""),
    }

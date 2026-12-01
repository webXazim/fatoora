from __future__ import annotations

import hashlib
import html
import json
import uuid
from urllib.parse import urlencode

from django.conf import settings
from django.core.exceptions import ValidationError
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from apps.billing.models import BillingPaymentCheckout, BillingProviderWebhookEvent
from apps.billing.moyasar import (
    PROVIDER,
    configuration,
    fetch_payment,
    fetch_token,
    payment_method_event,
    retain_verified_payment,
    to_minor_units,
    validate_checkout_payment,
    validate_token,
)
from apps.billing.payment_provider import (
    process_provider_event,
    retain_normalized_provider_event,
    verify_handoff_signature,
)


def _error(exc: ValidationError, status=400):
    if hasattr(exc, "message_dict"):
        return JsonResponse({"error": exc.message_dict}, status=status)
    return JsonResponse({"error": exc.messages}, status=status)


def _billing_return_url(extra: dict[str, str] | None = None) -> str:
    base = str(getattr(settings, "DOCGEN_FRONTEND_BASE_URL", "") or "").strip().rstrip("/")
    query = urlencode(extra or {})
    return f"{base}/billing" + (f"?{query}" if query else "")


def _verify(request, *, purpose: str, identity: str):
    verify_handoff_signature(
        provider=PROVIDER,
        purpose=purpose,
        identity=identity,
        expires=request.GET.get("handoff_expires") or request.POST.get("handoff_expires"),
        signature=request.GET.get("handoff_signature") or request.POST.get("handoff_signature") or "",
    )


def _csp(response: HttpResponse, *, tokenization=False) -> HttpResponse:
    cfg = configuration()
    script_origin = cfg.form_js_url.split("/", 3)[:3]
    style_origin = cfg.form_css_url.split("/", 3)[:3]
    script = "/".join(script_origin) if len(script_origin) == 3 else "https://cdn.moyasar.com"
    style = "/".join(style_origin) if len(style_origin) == 3 else "https://cdn.moyasar.com"
    connect = "https://api.moyasar.com" if tokenization else "https://api.moyasar.com"
    response["Content-Security-Policy"] = (
        "default-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'; "
        f"script-src 'unsafe-inline' {script}; style-src 'unsafe-inline' {style}; "
        f"connect-src 'self' {connect}; img-src data:; font-src data:;"
    )
    response["Cache-Control"] = "no-store"
    response["Referrer-Policy"] = "no-referrer"
    return response


def _page(title: str, body: str, *, tokenization=False) -> HttpResponse:
    response = HttpResponse(
        "<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{html.escape(title)}</title></head><body>{body}</body></html>",
        content_type="text/html; charset=utf-8",
    )
    return _csp(response, tokenization=tokenization)


@require_GET
def moyasar_checkout_page(request):
    checkout_id = str(request.GET.get("checkout_id") or "").strip()
    try:
        _verify(request, purpose="checkout", identity=checkout_id)
        checkout = BillingPaymentCheckout.objects.select_related("billing_account", "subscription").get(pk=checkout_id, provider=PROVIDER)
        if timezone.now() >= checkout.expires_at:
            raise ValidationError({"checkout": "This Billing checkout has expired."})
        cfg = configuration()
        if not cfg.configured:
            raise ValidationError({"moyasar": "Moyasar is not configured."})
        if checkout.provider_checkout_id:
            return _page(
                "Payment already started",
                "<main><h1>Payment already started</h1><p>This checkout already has a provider payment reference. Return to Billing to view its current status.</p>"
                f"<p><a href='{html.escape(_billing_return_url({'checkout': str(checkout.pk)}))}'>Return to Billing</a></p></main>",
            )
        callback = f"{str(getattr(settings, 'DOCGEN_PUBLIC_BASE_URL', '')).rstrip('/')}/api/v1/billing/payment-billing/moyasar/checkout/return/?" + urlencode({
            "checkout_id": str(checkout.pk),
            "handoff_expires": request.GET.get("handoff_expires") or "",
            "handoff_signature": request.GET.get("handoff_signature") or "",
        })
        claim_url = f"{str(getattr(settings, 'DOCGEN_PUBLIC_BASE_URL', '')).rstrip('/')}/api/v1/billing/payment-billing/moyasar/checkout/claim/"
        config = {
            "element": ".mysr-form",
            "amount": to_minor_units(checkout.total, checkout.currency),
            "currency": checkout.currency,
            "description": f"Billing change — {checkout.operation}"[:255],
            "publishable_api_key": cfg.publishable_key,
            "callback_url": callback,
            "methods": ["creditcard"],
            "metadata": {
                "billing_kind": "checkout",
                "billing_account_id": str(checkout.billing_account_id),
                "subscription_id": str(checkout.subscription_id),
                "checkout_id": str(checkout.pk),
            },
            "credit_card": {"save_card": True},
        }
        handoff = {
            "checkout_id": str(checkout.pk),
            "handoff_expires": request.GET.get("handoff_expires") or "",
            "handoff_signature": request.GET.get("handoff_signature") or "",
        }
        js = f"""
<link rel='stylesheet' href='{html.escape(cfg.form_css_url)}'>
<main><h1>Secure payment</h1><p>Card details are submitted directly to Moyasar and are never sent to this server.</p><div class='mysr-form'></div></main>
<script src='{html.escape(cfg.form_js_url)}'></script>
<script>
const billingHandoff={json.dumps(handoff)};
const options={json.dumps(config)};
options.on_completed=async function(payment){{
  try {{ await fetch({json.dumps(claim_url)}, {{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{...billingHandoff,payment_id:payment.id}})}}); }} catch (_) {{}}
}};
Moyasar.init(options);
</script>"""
        return _page("Secure payment", js)
    except (ValidationError, BillingPaymentCheckout.DoesNotExist) as exc:
        if isinstance(exc, BillingPaymentCheckout.DoesNotExist):
            exc = ValidationError({"checkout": "Billing checkout was not found."})
        return _error(exc)


@csrf_exempt
@require_POST
def moyasar_checkout_claim(request):
    try:
        payload = json.loads(request.body.decode("utf-8"))
        checkout_id = str(payload.get("checkout_id") or "").strip()
        verify_handoff_signature(provider=PROVIDER, purpose="checkout", identity=checkout_id, expires=payload.get("handoff_expires"), signature=payload.get("handoff_signature") or "")
        checkout = BillingPaymentCheckout.objects.select_related("billing_account").get(pk=checkout_id, provider=PROVIDER)
        payment = fetch_payment(str(payload.get("payment_id") or ""))
        validate_checkout_payment(payment, checkout=checkout)
        payment_id = str(payment.get("id") or "")
        if checkout.provider_checkout_id and checkout.provider_checkout_id != payment_id:
            raise ValidationError({"checkout": "A different Moyasar payment is already bound to this checkout."})
        if not checkout.provider_checkout_id:
            checkout.provider_checkout_id = payment_id
            checkout.revision += 1
            checkout.save(update_fields=["provider_checkout_id", "revision", "updated_at"])
        return JsonResponse({"accepted": True, "paymentId": payment_id})
    except (ValueError, UnicodeDecodeError, ValidationError, BillingPaymentCheckout.DoesNotExist) as exc:
        if isinstance(exc, (ValueError, UnicodeDecodeError)):
            exc = ValidationError({"payload": "Checkout claim body must be valid JSON."})
        elif isinstance(exc, BillingPaymentCheckout.DoesNotExist):
            exc = ValidationError({"checkout": "Billing checkout was not found."})
        return _error(exc)


@require_GET
def moyasar_checkout_return(request):
    checkout_id = str(request.GET.get("checkout_id") or "").strip()
    try:
        _verify(request, purpose="checkout", identity=checkout_id)
        checkout = BillingPaymentCheckout.objects.select_related("billing_account").get(pk=checkout_id, provider=PROVIDER)
        payment_id = str(request.GET.get("id") or request.GET.get("payment_id") or checkout.provider_checkout_id or "").strip()
        if payment_id:
            payment = fetch_payment(payment_id)
            validate_checkout_payment(payment, checkout=checkout)
            if not checkout.provider_checkout_id:
                checkout.provider_checkout_id = payment_id
                checkout.revision += 1
                checkout.save(update_fields=["provider_checkout_id", "revision", "updated_at"])
            retain_verified_payment(payment, event_id=f"checkout-return:{payment_id}:{payment.get('status')}", process=True)
    except (ValidationError, BillingPaymentCheckout.DoesNotExist):
        return redirect(_billing_return_url({"payment": "review"}))
    return redirect(_billing_return_url({"checkout": checkout_id, "provider": PROVIDER}))


@require_GET
def moyasar_payment_method_page(request):
    account_id = str(request.GET.get("billing_account_id") or "").strip()
    try:
        _verify(request, purpose="payment-method", identity=account_id)
        cfg = configuration()
        if not cfg.configured:
            raise ValidationError({"moyasar": "Moyasar is not configured."})
        nonce = str(uuid.uuid4())
        callback = f"{str(getattr(settings, 'DOCGEN_PUBLIC_BASE_URL', '')).rstrip('/')}/api/v1/billing/payment-billing/moyasar/payment-method/return/?" + urlencode({
            "billing_account_id": account_id,
            "handoff_expires": request.GET.get("handoff_expires") or "",
            "handoff_signature": request.GET.get("handoff_signature") or "",
            "claim_nonce": nonce,
        })
        claim_url = f"{str(getattr(settings, 'DOCGEN_PUBLIC_BASE_URL', '')).rstrip('/')}/api/v1/billing/payment-billing/moyasar/payment-method/claim/"
        handoff = {"billing_account_id": account_id, "handoff_expires": request.GET.get("handoff_expires") or "", "handoff_signature": request.GET.get("handoff_signature") or "", "claim_nonce": nonce}
        body = f"""
<main><h1>Update payment method</h1><p>Card fields below are submitted directly from your browser to Moyasar. This server never receives the PAN or CVC.</p>
<form id='card-form' autocomplete='off'>
<label>Name on card <input id='cc-name' autocomplete='cc-name' required></label><br>
<label>Card number <input id='cc-number' inputmode='numeric' autocomplete='cc-number' required></label><br>
<label>Expiry month <input id='cc-month' inputmode='numeric' autocomplete='cc-exp-month' required></label><br>
<label>Expiry year <input id='cc-year' inputmode='numeric' autocomplete='cc-exp-year' required></label><br>
<label>CVC <input id='cc-cvc' type='password' inputmode='numeric' autocomplete='cc-csc' required></label><br>
<button type='submit'>Verify card</button><p id='status'></p></form></main>
<script>
const handoff={json.dumps(handoff)};
document.getElementById('card-form').addEventListener('submit', async (ev)=>{{
 ev.preventDefault(); const status=document.getElementById('status'); status.textContent='Verifying…';
 const body=new URLSearchParams();
 body.set('callback_url',{json.dumps(callback)}); body.set('source[type]','creditcard');
 body.set('source[name]',document.getElementById('cc-name').value); body.set('source[number]',document.getElementById('cc-number').value.replace(/\\s/g,''));
 body.set('source[month]',document.getElementById('cc-month').value); body.set('source[year]',document.getElementById('cc-year').value); body.set('source[cvc]',document.getElementById('cc-cvc').value);
 body.set('metadata[billing_account_id]',handoff.billing_account_id);
 const r=await fetch('https://api.moyasar.com/v1/tokens',{{method:'POST',headers:{{'Authorization':'Basic '+btoa({json.dumps(cfg.publishable_key)}+':'),'Content-Type':'application/x-www-form-urlencoded','Accept':'application/json'}},body}});
 const token=await r.json(); if(!r.ok||!token.id){{status.textContent=token.message||'Card verification could not start.';return;}}
 await fetch({json.dumps(claim_url)},{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{...handoff,token_id:token.id}})}});
 if(token.verification_url){{window.location.assign(token.verification_url);}} else {{window.location.assign({json.dumps(callback)});}}
}});
</script>"""
        return _page("Update payment method", body, tokenization=True)
    except ValidationError as exc:
        return _error(exc)


@csrf_exempt
@require_POST
def moyasar_payment_method_claim(request):
    try:
        payload = json.loads(request.body.decode("utf-8"))
        account_id = str(payload.get("billing_account_id") or "").strip()
        verify_handoff_signature(provider=PROVIDER, purpose="payment-method", identity=account_id, expires=payload.get("handoff_expires"), signature=payload.get("handoff_signature") or "")
        nonce = str(payload.get("claim_nonce") or "").strip()
        if not nonce:
            raise ValidationError({"claim_nonce": "Payment-method claim nonce is required."})
        token = fetch_token(str(payload.get("token_id") or ""))
        validate_token(token, billing_account_id=account_id, require_active=False)
        normalized = {
            "id": f"token-claim:{nonce}", "type": "payment_method.pending", "occurredAt": timezone.now().isoformat(),
            "data": {"billingAccountId": account_id, "providerMethodId": str(token.get("id") or ""), "claimNonce": nonce},
        }
        event, _ = retain_normalized_provider_event(provider=PROVIDER, payload=normalized, metadata={"verification": "moyasar-secret-key-token-fetch"})
        return JsonResponse({"accepted": True, "claimEventId": str(event.pk)})
    except (ValueError, UnicodeDecodeError, ValidationError) as exc:
        if isinstance(exc, (ValueError, UnicodeDecodeError)):
            exc = ValidationError({"payload": "Payment-method claim body must be valid JSON."})
        return _error(exc)


@require_GET
def moyasar_payment_method_return(request):
    account_id = str(request.GET.get("billing_account_id") or "").strip()
    try:
        _verify(request, purpose="payment-method", identity=account_id)
        nonce = str(request.GET.get("claim_nonce") or "").strip()
        claim = BillingProviderWebhookEvent.objects.filter(provider=PROVIDER, provider_event_id=f"token-claim:{nonce}").first()
        if claim is None:
            raise ValidationError({"payment_method": "Payment-method claim evidence was not found."})
        data = claim.payload.get("data") if isinstance(claim.payload, dict) else {}
        token_id = str(data.get("providerMethodId") or "") if isinstance(data, dict) else ""
        token = fetch_token(token_id)
        validate_token(token, billing_account_id=account_id, require_active=True)
        normalized = payment_method_event(token=token, billing_account_id=account_id)
        event, _ = retain_normalized_provider_event(provider=PROVIDER, payload=normalized, metadata={"verification": "moyasar-secret-key-token-active"})
        process_provider_event(event.pk)
        return redirect(_billing_return_url({"payment_method": "updated", "provider": PROVIDER}))
    except ValidationError:
        return redirect(_billing_return_url({"payment_method": "review"}))

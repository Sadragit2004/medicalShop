import logging

import requests
from django.contrib import messages
from django.contrib.auth.views import redirect_to_login
from django.db import transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views import View
from django.views.decorators.csrf import csrf_exempt
from django.utils.decorators import method_decorator

from apps.order.models import Order
from apps.order.shop_cart import ShopCart
from .models import Peyment


logger = logging.getLogger(__name__)

MERCHANT_ID = "6fe93958-6832-4fbc-be2f-aa85e63233bd"

ZP_API_REQUEST = "https://api.zarinpal.com/pg/v4/payment/request.json"
ZP_API_VERIFY = "https://api.zarinpal.com/pg/v4/payment/verify.json"
ZP_API_STARTPAY = "https://www.zarinpal.com/pg/StartPay/{authority}"

CALLBACK_URL = "https://www.sayamedical.com/peyment/verify/"


def _login_redirect(request):
    return redirect_to_login(
        request.get_full_path(),
        login_url=reverse("user:send_mobile"),
    )


def _payment_error(request, message):
    messages.error(request, message)
    return redirect("order:cart_page")


def send_request(request, order_id):
    """Create the payment record and send the customer directly to ZarinPal."""

    if not request.user.is_authenticated:
        return _login_redirect(request)

    try:
        order = Order.objects.select_related(
            "customer",
            "address",
            "logistics",
        ).get(
            id=order_id,
            customer=request.user,
        )
    except Order.DoesNotExist:
        return _payment_error(request, "سفارش موردنظر پیدا نشد.")

    if order.isFinally or order.status in ("paid", "shipped", "delivered"):
        return _payment_error(request, "این سفارش قبلاً پرداخت شده است.")

    if not order.address_id or not order.logistics_id:
        return _payment_error(
            request,
            "اطلاعات آدرس یا شرکت حمل‌ونقل سفارش ناقص است.",
        )

    if not order.details.exists():
        return _payment_error(request, "سفارش فاقد محصول است.")

    try:
        amount_in_rial = order.get_payment_amount_rial()

        if amount_in_rial <= 0:
            raise ValueError("مبلغ سفارش معتبر نیست.")

    except Exception:
        logger.exception("Could not calculate order payment amount")
        return _payment_error(request, "محاسبه مبلغ سفارش انجام نشد.")

    payment = Peyment.objects.create(
        order=order,
        customer=request.user,
        amount=amount_in_rial,
        description=f"پرداخت سفارش {order.orderCode}",
        statusCode=0,
        isFinaly=False,
    )

    request_data = {
        "merchant_id": MERCHANT_ID,
        "amount": amount_in_rial,
        "callback_url": CALLBACK_URL,
        "description": f"پرداخت سفارش {order.orderCode} - سایا مدیکال",
        "metadata": {
            "email": getattr(request.user, "email", "") or "",
            "mobile": (
                order.recipient_phone
                or getattr(request.user, "mobileNumber", "")
                or ""
            ),
        },
    }

    try:
        response = requests.post(
            ZP_API_REQUEST,
            json=request_data,
            headers={
                "accept": "application/json",
                "content-type": "application/json",
            },
            timeout=30,
        )
        response_data = response.json()

    except requests.RequestException:
        logger.exception("ZarinPal payment request connection error")

        payment.statusCode = -3
        payment.save(update_fields=["statusCode", "updateAt"])

        return _payment_error(
            request,
            "ارتباط با درگاه پرداخت برقرار نشد. سبد خرید شما حفظ شده است.",
        )

    except ValueError:
        logger.exception("ZarinPal returned invalid JSON")

        payment.statusCode = -4
        payment.save(update_fields=["statusCode", "updateAt"])

        return _payment_error(request, "پاسخ درگاه پرداخت معتبر نبود.")

    gateway_data = response_data.get("data") or {}
    authority = gateway_data.get("authority")
    gateway_code = gateway_data.get("code")

    if response.status_code != 200 or not authority:
        payment.statusCode = (
            gateway_code if isinstance(gateway_code, int) else -2
        )
        payment.save(update_fields=["statusCode", "updateAt"])

        logger.error(
            "ZarinPal payment request failed. HTTP=%s response=%s",
            response.status_code,
            response_data,
        )

        return _payment_error(
            request,
            "در ایجاد درخواست پرداخت خطایی رخ داد. سبد خرید شما حفظ شده است.",
        )

    try:
        payment.authority = authority
        payment.save(update_fields=["authority", "updateAt"])

    except Exception:
        logger.exception("Could not persist ZarinPal authority")

        payment.statusCode = -5
        payment.save(update_fields=["statusCode", "updateAt"])

        return _payment_error(
            request,
            "ذخیره اطلاعات درگاه انجام نشد. لطفاً دوباره تلاش کنید.",
        )

    request.session["active_payment_id"] = payment.id
    request.session["active_payment_order_id"] = order.id
    request.session.set_expiry(60 * 60)
    request.session.modified = True

    gateway_response = redirect(
        ZP_API_STARTPAY.format(authority=authority)
    )

    gateway_response["Referrer-Policy"] = "strict-origin-when-cross-origin"

    return gateway_response


def payment_review(request, order_id):
    """Legacy URL: skip the old review screen and continue directly to the gateway."""
    return send_request(request, order_id)


@method_decorator(csrf_exempt, name="dispatch")
class Zarin_pal_view_verfiy(View):
    """Verify callbacks by the exact persisted authority; login/session is not required."""

    def get(self, request):
        status = request.GET.get("Status")
        authority = request.GET.get("Authority")

        if not status or not authority:
            return redirect(
                "peyment:show_verfiy_unmessage",
                message="اطلاعات بازگشتی درگاه ناقص است.",
            )

        payment = Peyment.objects.select_related(
            "order",
            "customer",
        ).filter(
            authority=authority,
        ).first()

        if not payment:
            logger.warning(
                "Unknown ZarinPal authority received: %s",
                authority,
            )

            return redirect(
                "peyment:show_verfiy_unmessage",
                message="تراکنش موردنظر در سیستم پیدا نشد.",
            )

        if payment.isFinaly:
            request.session["payment_success_order_id"] = payment.order_id

            return redirect(
                "peyment:show_sucess",
                message=f"پرداخت قبلاً تأیید شده است. کد رهگیری: {payment.refId or '-'}",
            )

        if status != "OK":
            payment.statusCode = -10
            payment.isFinaly = False
            payment.save(
                update_fields=["statusCode", "isFinaly", "updateAt"]
            )

            return redirect(
                "peyment:show_verfiy_unmessage",
                message="پرداخت توسط کاربر لغو شد.",
            )

        return self._verify_payment(request, payment)

    def _verify_payment(self, request, payment):
        payload = {
            "merchant_id": MERCHANT_ID,
            "amount": int(payment.amount),
            "authority": payment.authority,
        }

        try:
            response = requests.post(
                ZP_API_VERIFY,
                json=payload,
                headers={
                    "accept": "application/json",
                    "content-type": "application/json",
                },
                timeout=30,
            )
            response_data = response.json()

        except requests.RequestException:
            logger.exception("ZarinPal verification connection error")

            payment.statusCode = -3
            payment.save(update_fields=["statusCode", "updateAt"])

            return redirect(
                "peyment:show_verfiy_unmessage",
                message="ارتباط با درگاه برای تأیید پرداخت برقرار نشد.",
            )

        except ValueError:
            logger.exception("ZarinPal verification returned invalid JSON")

            payment.statusCode = -4
            payment.save(update_fields=["statusCode", "updateAt"])

            return redirect(
                "peyment:show_verfiy_unmessage",
                message="پاسخ تأیید درگاه معتبر نبود.",
            )

        gateway_data = response_data.get("data") or {}
        code = gateway_data.get("code")

        if response.status_code == 200 and code in (100, 101):
            return self._mark_paid(
                request,
                payment,
                gateway_data,
                code,
            )

        error_message = (
            gateway_data.get("message")
            or (response_data.get("errors") or {}).get("message")
            or "پرداخت توسط درگاه تأیید نشد."
        )

        payment.statusCode = code if isinstance(code, int) else -5
        payment.isFinaly = False
        payment.save(
            update_fields=["statusCode", "isFinaly", "updateAt"]
        )

        return redirect(
            "peyment:show_verfiy_unmessage",
            message=f"خطا در پرداخت: {error_message}",
        )

    def _mark_paid(self, request, payment, gateway_data, code):
        try:
            with transaction.atomic():
                locked_payment = Peyment.objects.select_for_update().get(
                    pk=payment.pk
                )

                locked_order = Order.objects.select_for_update().get(
                    pk=locked_payment.order_id
                )

                ref_id = gateway_data.get("ref_id")

                if ref_id:
                    locked_payment.refId = str(ref_id)

                locked_payment.statusCode = code
                locked_payment.isFinaly = True

                locked_payment.save(
                    update_fields=[
                        "refId",
                        "statusCode",
                        "isFinaly",
                        "updateAt",
                    ]
                )

                locked_order.isFinally = True
                locked_order.status = "paid"

                locked_order.save(
                    update_fields=[
                        "isFinally",
                        "status",
                        "updateDate",
                    ]
                )

            request.session["payment_success_order_id"] = payment.order_id

            active_order_id = request.session.get(
                "active_payment_order_id"
            )

            is_current_browser_checkout = (
                str(active_order_id) == str(payment.order_id)
            )

            request.session.pop("active_payment_id", None)

            if is_current_browser_checkout:
                request.session.pop(
                    "active_payment_order_id",
                    None,
                )

                ShopCart(request).delete_all_list()

                if str(
                    request.session.get("pending_checkout_order_id")
                ) == str(payment.order_id):
                    request.session.pop(
                        "pending_checkout_order_id",
                        None,
                    )

                request.session.pop("pending_guest_checkout", None)
                request.session.pop("cart_checkout_draft", None)

            request.session.modified = True

            return redirect(
                "peyment:show_sucess",
                message=f"پرداخت با موفقیت انجام شد. کد رهگیری: {locked_payment.refId or '-'}",
            )

        except Exception:
            logger.exception(
                "Could not finalize payment after successful verification"
            )

            return redirect(
                "peyment:show_verfiy_unmessage",
                message=(
                    "درگاه پرداخت را تأیید کرده، اما ثبت نتیجه در فروشگاه "
                    "با خطا روبه‌رو شده است. لطفاً با پشتیبانی تماس بگیرید."
                ),
            )


def show_verfiy_message(request, message):
    order = None
    order_id = request.session.get("payment_success_order_id")

    if order_id:
        order = Order.objects.filter(
            id=order_id
        ).select_related(
            "address",
            "address__state",
            "address__city",
            "logistics",
        ).first()

    if not order and request.user.is_authenticated:
        payment = Peyment.objects.filter(
            customer=request.user,
            isFinaly=True,
        ).select_related(
            "order"
        ).order_by("-createAt").first()

        order = payment.order if payment else None

    ref_id = ""

    if order:
        payment = Peyment.objects.filter(
            order=order,
            isFinaly=True,
        ).order_by("-createAt").first()

        ref_id = payment.refId if payment and payment.refId else ""

    return render(
        request,
        "peyment_app/peyment.html",
        {
            "message": message,
            "order": order,
            "ref_id": ref_id,
        },
    )


def show_verfiy_unmessage(request, message):
    return render(
        request,
        "peyment_app/unpeyment.html",
        {"message": message},
    )
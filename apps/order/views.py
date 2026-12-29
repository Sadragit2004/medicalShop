
import json
import logging
from decimal import Decimal, ROUND_HALF_UP

import utils

from django.contrib import messages
from django.contrib.auth.views import redirect_to_login
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View
from django.views.decorators.http import require_GET, require_POST
from django.views.decorators.csrf import csrf_exempt

from apps.product.models import Product
from .models import City, Logistics, Order, OrderDetail, State, UserAddress
from .cart_activity import log_cart_activity
from .logistics import (
    MATCH,
    NEEDS_ADDRESS,
    choose_default_logistics,
    is_logistics_allowed,
    location_status,
    weight_status,
)
from .coupons import (
    CART_COUPON_SESSION_KEY,
    clear_applied_coupon,
    get_applied_coupon,
    get_coupon_by_code,
    get_coupon_for_order,
    validate_coupon_for_user,
)
from .shop_cart import ShopCart


logger = logging.getLogger(__name__)

PENDING_GUEST_CHECKOUT_SESSION_KEY = "pending_guest_checkout"
PENDING_CHECKOUT_ORDER_SESSION_KEY = "pending_checkout_order_id"


# ============================================================
# Helpers
# ============================================================

def _clean_checkout_text(value):
    """متن خالی/None را به رشته خالی تبدیل می‌کند تا مقدار «None» ذخیره یا ارسال نشود."""
    if value is None:
        return ""

    text = str(value).strip()

    if text.lower() in ("none", "null"):
        return ""

    return text


def _normalize_digits(value):
    value = str(value or "")

    persian_digits = "۰۱۲۳۴۵۶۷۸۹"
    arabic_digits = "٠١٢٣٤٥٦٧٨٩"

    for index, digit in enumerate(persian_digits):
        value = value.replace(digit, str(index))

    for index, digit in enumerate(arabic_digits):
        value = value.replace(digit, str(index))

    return value


def _cart_products_total_toman(cart_total, discount=0):
    final_price, _tax = utils.price_by_delivery_tax(
        int(cart_total), discount or 0
    )

    return int(
        Decimal(str(final_price)).quantize(
            Decimal("1"),
            rounding=ROUND_HALF_UP,
        )
    )


def _get_provider_mode(provider):
    modes = [
        mode
        for mode, enabled in (
            ("free", provider.supports_free),
            ("cod", provider.supports_cod),
            ("calculated", provider.supports_calculated),
        )
        if enabled
    ]

    if len(modes) != 1:
        raise ValueError(
            f"تنظیمات روش ارسال شرکت «{provider.name}» صحیح نیست. "
            "مدیر باید دقیقاً یک روش ارسال را فعال کند."
        )

    return modes[0]


def _login_for_checkout(request):
    continue_url = reverse("order:continue_checkout")

    return redirect_to_login(
        continue_url,
        login_url=reverse("user:send_mobile"),
    )


def _parse_checkout_payload(post_data):
    return {
        "first_name": _clean_checkout_text(
            post_data.get("first_name")
        ),

        "last_name": _clean_checkout_text(
            post_data.get("last_name")
        ),

        "phone": _normalize_digits(
            _clean_checkout_text(post_data.get("phone"))
        ).strip(),

        "description": _clean_checkout_text(
            post_data.get("description")
        ),

        "address_mode": (
            post_data.get("address_mode") or "new"
        ).strip(),

        "selected_address": (
            post_data.get("selected_address") or ""
        ).strip(),

        "state_id": (
            post_data.get("state") or ""
        ).strip(),

        "city_id": (
            post_data.get("city") or ""
        ).strip(),

        "address_detail": (
            post_data.get("address_detail") or ""
        ).strip(),

        "postal_code": _normalize_digits(
            post_data.get("postal_code")
        ).strip(),

        "logistics_id": (
            post_data.get("logistics_id") or ""
        ).strip(),
    }


# ============================================================
# Checkout Validation
# ============================================================

def _validate_checkout_payload(payload, user):
    errors = []

    if not payload["first_name"]:
        errors.append("نام گیرنده")

    if not payload["last_name"]:
        errors.append("نام خانوادگی گیرنده")

    phone = payload["phone"]

    if not phone:
        errors.append("شماره تماس گیرنده")

    elif not phone.isdigit() or not 10 <= len(phone) <= 13:
        raise ValueError(
            "شماره تماس باید بین ۱۰ تا ۱۳ رقم باشد."
        )

    postal_code = payload["postal_code"]

    if postal_code and (
        not postal_code.isdigit()
        or len(postal_code) != 10
    ):
        raise ValueError(
            "کد پستی باید دقیقاً ۱۰ رقم باشد."
        )

    if (
        payload["address_mode"] == "saved"
        and user.is_authenticated
    ):
        if not payload["selected_address"]:
            errors.append("آدرس")

    else:
        if not payload["state_id"]:
            errors.append("استان")

        if not payload["city_id"]:
            errors.append("شهر")

        if not payload["address_detail"]:
            errors.append("آدرس دقیق")

    if not payload["logistics_id"]:
        errors.append("شرکت حمل‌ونقل")

    if errors:
        raise ValueError(
            "لطفاً این موارد را تکمیل کنید: "
            + "، ".join(errors)
        )

    try:
        provider_id = int(payload["logistics_id"])

    except (TypeError, ValueError):
        raise ValueError(
            "شرکت حمل‌ونقل انتخاب‌شده معتبر نیست."
        )

    provider = Logistics.objects.filter(
        id=provider_id,
        is_active=True,
    ).first()

    if not provider:
        raise ValueError(
            "شرکت حمل‌ونقل انتخاب‌شده فعال یا معتبر نیست."
        )

    mode = _get_provider_mode(provider)

    if (
        payload["address_mode"] == "saved"
        and user.is_authenticated
    ):
        address = UserAddress.objects.filter(
            id=payload["selected_address"],
            user=user,
        ).first()

        if not address:
            raise ValueError(
                "آدرس انتخاب‌شده معتبر نیست."
            )

    else:
        try:
            state_id = int(payload["state_id"])
            city_id = int(payload["city_id"])

        except (TypeError, ValueError):
            raise ValueError(
                "استان یا شهر انتخاب‌شده معتبر نیست."
            )

        state = State.objects.filter(
            id=state_id
        ).first()

        city = City.objects.filter(
            id=city_id,
            state_id=state_id,
        ).first()

        if not state or not city:
            raise ValueError(
                "استان یا شهر انتخاب‌شده معتبر نیست."
            )

    if mode == "calculated":

        if (
            payload["address_mode"] == "saved"
            and user.is_authenticated
        ):
            destination_lat, destination_lng = (
                address.coordinates()
            )

        else:
            destination_lat = city.lat
            destination_lng = city.lng

        if (
            destination_lat is None
            or destination_lng is None
        ):
            raise ValueError(
                "مختصات مقصد برای محاسبه هزینه ارسال ثبت نشده است."
            )

        if (
            provider.origin_lat is None
            or provider.origin_lng is None
        ):
            raise ValueError(
                "مختصات مبدأ این شرکت حمل‌ونقل ثبت نشده است."
            )

    return provider, mode


# ============================================================
# Resolve Order Address
# ============================================================

def _resolve_order_address(user, payload):

    if payload["address_mode"] == "saved":

        if not user.is_authenticated:
            raise ValueError(
                "برای استفاده از آدرس ذخیره‌شده باید وارد حساب کاربری شوید."
            )

        address = UserAddress.objects.filter(
            id=payload["selected_address"],
            user=user,
        ).select_related(
            "state",
            "city",
        ).first()

        if not address:
            raise ValueError(
                "آدرس انتخاب‌شده دیگر در دسترس نیست."
            )

        return address

    state = get_object_or_404(
        State,
        id=int(payload["state_id"]),
    )

    city = get_object_or_404(
        City,
        id=int(payload["city_id"]),
        state=state,
    )

    address_detail = payload["address_detail"].strip()
    postal_code = payload["postal_code"].strip() or None

    address = UserAddress.objects.filter(
        user=user,
        state=state,
        city=city,
        addressDetail=address_detail,
        postalCode=postal_code,
    ).first()

    if address:
        return address

    return UserAddress.objects.create(
        user=user,
        state=state,
        city=city,
        addressDetail=address_detail,
        postalCode=postal_code,
    )


def _normalise_selected_options(value):
    if value is None:
        return ""

    if isinstance(value, str):
        return value[:255]

    return json.dumps(
        value,
        ensure_ascii=False,
    )[:255]


# ============================================================
# Create Order From Cart
# ============================================================

def _create_or_update_order_from_cart(request, payload):
    user = request.user

    cart = ShopCart(request)
    cart_items = cart.get_cart_items()

    if not cart_items:
        raise ValueError(
            "سبد خرید شما خالی است."
        )

    provider, mode = _validate_checkout_payload(
        payload,
        user,
    )

    coupon = get_coupon_for_order(request)
    order_weight_kg = cart.get_total_weight_kg()

    with transaction.atomic():

        address = _resolve_order_address(
            user,
            payload,
        )

        if not is_logistics_allowed(
            provider,
            address.state_id,
            address.city_id,
            order_weight_kg,
        ):
            raise ValueError(
                "روش ارسال انتخاب‌شده برای این آدرس یا سفارش مناسب نیست."
            )

        order = Order(customer=user)

        order.address = address
        order.recipient_first_name = payload["first_name"]
        order.recipient_last_name = payload["last_name"]
        order.recipient_phone = payload["phone"]
        order.description = payload["description"]

        order.status = "pending"
        order.isFinally = False
        order.coupon = coupon
        order.discount = int(coupon.discount) if coupon else 0

        order.logistics = provider
        order.logistics_type = mode
        order.shipping_cost = 0

        order.save()

        created_details = 0

        for item in cart_items:

            product = Product.objects.select_related(
                "brand"
            ).filter(
                id=item["id"]
            ).first()

            if not product:
                raise ValueError(
                    f"محصول «{item.get('title', item['id'])}» دیگر موجود نیست."
                )

            quantity = int(item["quantity"])

            if quantity <= 0:
                raise ValueError(
                    f"تعداد محصول «{product.title}» معتبر نیست."
                )

            stock = getattr(
                product,
                "stock",
                None,
            )

            if stock is not None and quantity > stock:
                raise ValueError(
                    f"موجودی محصول «{product.title}» کافی نیست. "
                    f"موجودی فعلی: {stock}"
                )

            unit_price = int(
                Decimal(str(item["price"])).quantize(
                    Decimal("1"),
                    rounding=ROUND_HALF_UP,
                )
            )

            OrderDetail.objects.create(
                order=order,
                product=product,
                brand=product.brand,
                qty=quantity,
                price=unit_price,
                selectedOptions=_normalise_selected_options(
                    item.get("detail")
                ),
            )

            created_details += 1

        if not created_details:
            raise ValueError(
                "هیچ محصول معتبری برای ثبت سفارش وجود ندارد."
            )

        order.calculateShippingCost(save=False)

        order.save(
            update_fields=[
                "address",
                "recipient_first_name",
                "recipient_last_name",
                "recipient_phone",
                "description",
                "status",
                "isFinally",
                "logistics",
                "logistics_type",
                "shipping_cost",
                "logistics_base_price",
                "logistics_distance_km",
                "logistics_origin_lat",
                "logistics_origin_lng",
                "logistics_destination_lat",
                "logistics_destination_lng",
                "updateDate",
            ]
        )

    if payload["first_name"] and hasattr(user, "name"):
        user.name = payload["first_name"]

    if payload["last_name"] and hasattr(user, "family"):
        user.family = payload["last_name"]

    user.save()

    request.session[PENDING_CHECKOUT_ORDER_SESSION_KEY] = order.id

    clear_applied_coupon(request)

    request.session.pop(
        PENDING_GUEST_CHECKOUT_SESSION_KEY,
        None,
    )

    request.session.modified = True

    return order


# ============================================================
# Cart Summary
# ============================================================

@require_GET
def cart_summary(request):
    try:
        cart = ShopCart(request)

        return JsonResponse({
            "success": True,
            "cart_count": cart.count,
            "total_price": cart.calc_total_price(),
            "items": cart.get_cart_items(),
        })

    except Exception:
        logger.exception("Error in cart_summary")

        return JsonResponse({
            "success": False,
            "error": "خطا در خواندن سبد خرید.",
        }, status=500)


# ============================================================
# Cart Page / Checkout
# ============================================================

def cart_page(request):
    try:
        cart = ShopCart(request)

        if request.method == "POST":

            payload = _parse_checkout_payload(
                request.POST
            )

            if not request.user.is_authenticated:
                payload["address_mode"] = "new"

            try:
                _validate_checkout_payload(
                    payload,
                    request.user,
                )

            except ValueError as exc:

                messages.error(
                    request,
                    str(exc),
                )

                request.session["cart_checkout_draft"] = payload
                request.session.modified = True

                return redirect("order:cart_page")

            request.session["cart_checkout_draft"] = payload
            request.session.modified = True

            if not request.user.is_authenticated:

                request.session[
                    PENDING_GUEST_CHECKOUT_SESSION_KEY
                ] = payload

                request.session.set_expiry(
                    60 * 60 * 24
                )

                request.session.modified = True

                return _login_for_checkout(request)

            try:
                order = _create_or_update_order_from_cart(
                    request,
                    payload,
                )

                request.session.pop(
                    "cart_checkout_draft",
                    None,
                )

                messages.success(
                    request,
                    "اطلاعات سفارش ثبت شد. در حال انتقال به درگاه پرداخت هستید.",
                )

                return redirect(
                    "peyment:request",
                    order_id=order.id,
                )

            except ValueError as exc:

                messages.error(
                    request,
                    str(exc),
                )

                return redirect("order:cart_page")

            except Exception:

                logger.exception(
                    "Error creating order from cart"
                )

                messages.error(
                    request,
                    "ثبت سفارش ناموفق بود. سبد خرید شما حفظ شده است.",
                )

                return redirect("order:cart_page")

        # ----------------------------------------------------
        # GET
        # ----------------------------------------------------

        cart_items = cart.get_cart_items()
        total_price = cart.calc_total_price()

        if cart_items:
            applied_coupon = get_applied_coupon(request)
        else:
            clear_applied_coupon(request)
            applied_coupon = None

        cart_subtotal_toman = _cart_products_total_toman(
            total_price
        )

        products_total_toman = _cart_products_total_toman(
            total_price,
            applied_coupon.discount if applied_coupon else 0,
        )

        coupon_discount_toman = max(
            cart_subtotal_toman - products_total_toman,
            0,
        )

        checkout_data = {
            key: (
                _clean_checkout_text(value)
                if isinstance(value, str) or value is None
                else value
            )
            for key, value in (
                request.session.get(
                    "cart_checkout_draft",
                    {},
                ) or {}
            ).items()
        }

        if request.user.is_authenticated:

            addresses = list(
                UserAddress.objects.filter(
                    user=request.user
                )
                .select_related(
                    "state",
                    "city",
                )
                .order_by("-createdAt")
            )

        else:
            addresses = []

        logistics_options = list(
            Logistics.objects.filter(
                is_active=True
            ).order_by("name")
        )

        # Address selection

        saved_address_ids = {
            str(address.id)
            for address in addresses
        }

        requested_address_id = str(
            checkout_data.get("selected_address") or ""
        )

        # هیچ آدرسی به‌صورت پیش‌فرض انتخاب نمی‌شود؛ انتخاب با خود کاربر است.
        selected_address_id = (
            requested_address_id
            if requested_address_id in saved_address_ids
            else ""
        )

        address_mode = (
            "saved"
            if request.user.is_authenticated
            else "new"
        )

        # Logistics validation

        for provider in logistics_options:

            try:
                provider.checkout_mode = _get_provider_mode(
                    provider
                )

                provider.checkout_mode_valid = True
                provider.checkout_mode_error = ""

            except ValueError as exc:

                provider.checkout_mode = ""
                provider.checkout_mode_valid = False
                provider.checkout_mode_error = str(exc)

        valid_logistics_ids = [
            str(provider.id)
            for provider in logistics_options
            if provider.checkout_mode_valid
        ]

        requested_logistics_id = str(
            checkout_data.get("logistics_id") or ""
        )

        # هیچ روش ارسالی به‌صورت پیش‌فرض انتخاب نمی‌شود؛ انتخاب با خود کاربر است.
        selected_logistics_id = (
            requested_logistics_id
            if requested_logistics_id in valid_logistics_ids
            else ""
        )

        checkout_data["address_mode"] = address_mode
        checkout_data["selected_address"] = selected_address_id
        checkout_data["logistics_id"] = selected_logistics_id

        context = {
            "cart_items": cart_items,
            "total_price": total_price,
            "cart_count": cart.count,

            "products_total_toman": products_total_toman,

            "cart_subtotal_toman": cart_subtotal_toman,

            "applied_coupon": applied_coupon,
            "coupon_discount_toman": coupon_discount_toman,

            "user_addresses": addresses,
            "selected_address_id": selected_address_id,
            "address_mode": address_mode,

            "states": State.objects.all().order_by("name"),

            "logistics_options": logistics_options,
            "selected_logistics_id": selected_logistics_id,

            "checkout_data": checkout_data,

            "is_authenticated": request.user.is_authenticated,

            "profile_first_name": (
                _clean_checkout_text(
                    getattr(request.user, "name", "")
                )
                if request.user.is_authenticated
                else ""
            ),

            "profile_last_name": (
                _clean_checkout_text(
                    getattr(request.user, "family", "")
                )
                if request.user.is_authenticated
                else ""
            ),

            "profile_phone": (
                _clean_checkout_text(
                    getattr(request.user, "mobileNumber", "")
                )
                if request.user.is_authenticated
                else ""
            ),
        }

        return render(
            request,
            "order_app/cart_page.html",
            context,
        )

    except Exception:

        logger.exception("Error in cart_page")

        messages.error(
            request,
            "خطا در نمایش سبد خرید",
        )

        return redirect("main:index")


# ============================================================
# Cart Shipping Preview
# ============================================================

def _get_cart_preview_destination(data, user):
    address_mode = (
        data.get("address_mode") or "new"
    ).strip()

    if (
        address_mode == "saved"
        and user.is_authenticated
    ):
        address_id = data.get("address_id")

        if not address_id:
            return None

        address = UserAddress.objects.filter(
            id=address_id,
            user=user,
        ).select_related(
            "city"
        ).first()

        if not address:
            return None

        destination_lat, destination_lng = address.coordinates()

        return {
            "lat": destination_lat,
            "lng": destination_lng,
            "state_id": address.city.state_id,
            "city_id": address.city_id,
        }

    state_id = data.get("state_id")
    city_id = data.get("city_id")

    if not state_id or not city_id:
        return None

    try:
        city = City.objects.filter(
            id=int(city_id),
            state_id=int(state_id),
        ).first()

    except (TypeError, ValueError):
        return None

    if not city:
        return None

    return {
        "lat": city.lat,
        "lng": city.lng,
        "state_id": city.state_id,
        "city_id": city.id,
    }


def _build_cart_logistics_option(
    provider,
    products_total,
    destination,
    weight_kg,
):
    base = {
        "logistics_id": str(provider.id),
        "name": provider.display_title,
        "title": provider.display_title,
        "available": True,
        "suggested": False,
        "mode": "",
        "display": "",
        "shipping_cost_toman": None,
        "payable_total_toman": None,
        "message": "",
    }

    try:
        mode = _get_provider_mode(provider)

    except ValueError as exc:

        return {
            **base,
            "available": False,
            "display": "در دسترس نیست",
            "message": str(exc),
        }

    base["mode"] = mode

    state_id = destination["state_id"] if destination else None
    city_id = destination["city_id"] if destination else None

    place_status = location_status(provider, state_id, city_id)

    if place_status == NEEDS_ADDRESS:

        return {
            **base,
            "available": False,
            "display": "با انتخاب آدرس",
            "message": (
                "برای مشاهده این روش ارسال، ابتدا آدرس تحویل را انتخاب کنید."
            ),
        }

    if place_status != MATCH:

        return {
            **base,
            "available": False,
            "display": "در دسترس نیست",
            "message": (
                "این روش ارسال برای آدرس انتخاب‌شده در دسترس نیست."
            ),
        }

    if weight_status(provider, weight_kg) != MATCH:

        # Weight details are intentionally not exposed to the customer.
        return {
            **base,
            "available": False,
            "display": "در دسترس نیست",
            "message": (
                "این روش ارسال برای سفارش شما در دسترس نیست."
            ),
        }

    if mode == "free":

        return {
            **base,
            "display": "رایگان",
            "shipping_cost_toman": 0,
            "payable_total_toman": products_total,
            "message": (
                f"ارسال سفارش از طریق {provider.display_title} رایگان است."
            ),
        }

    if mode == "cod":

        return {
            **base,
            "display": "پس‌کرایه",
            "shipping_cost_toman": 0,
            "payable_total_toman": products_total,
            "message": (
                f"هزینه ارسال {provider.display_title} هنگام تحویل دریافت می‌شود "
                "و در مبلغ پرداخت آنلاین نیست."
            ),
        }

    if (
        not destination
        or destination["lat"] is None
        or destination["lng"] is None
    ):

        return {
            **base,
            "display": "پس از انتخاب آدرس",
            "message": (
                "برای محاسبه هزینه ارسال، آدرس و شهر مقصد را انتخاب کنید."
            ),
        }

    try:
        result = provider.calculate_cost(
            destination["lat"],
            destination["lng"],
        )

        shipping_cost = int(
            result["shipping_cost"]
        )

    except (TypeError, ValueError, KeyError) as exc:

        return {
            **base,
            "available": False,
            "display": "قابل محاسبه نیست",
            "message": (
                str(exc)
                or "هزینه ارسال این شرکت قابل محاسبه نیست."
            ),
        }

    return {
        **base,
        "display": f"{shipping_cost:,} تومان",
        "shipping_cost_toman": shipping_cost,
        "payable_total_toman": products_total + shipping_cost,
        "message": (
            f"هزینه ارسال {provider.display_title} بر اساس آدرس مقصد محاسبه شد."
        ),
    }


@require_POST
def cart_shipping_preview(request):
    try:
        data = json.loads(
            request.body or "{}"
        )

        cart = ShopCart(request)
        cart_total = cart.calc_total_price()

        if cart_total <= 0:
            return JsonResponse({
                "success": False,
                "error": "سبد خرید شما خالی است.",
            }, status=400)

        applied_coupon = get_applied_coupon(request)

        products_total_before_discount = _cart_products_total_toman(
            cart_total
        )

        products_total = _cart_products_total_toman(
            cart_total,
            applied_coupon.discount if applied_coupon else 0,
        )

        discount_toman = max(
            products_total_before_discount - products_total,
            0,
        )

        destination = _get_cart_preview_destination(
            data,
            request.user,
        )

        weight_kg = cart.get_total_weight_kg()

        providers = list(
            Logistics.objects.filter(
                is_active=True
            ).order_by("name")
        )

        options = [
            _build_cart_logistics_option(
                provider,
                products_total,
                destination,
                weight_kg,
            )
            for provider in providers
        ]

        eligible_ids = [
            option["logistics_id"]
            for option in options
            if option["available"]
        ]

        suggested_provider = choose_default_logistics(
            providers,
            eligible_ids,
        )

        suggested_id = (
            str(suggested_provider.id)
            if suggested_provider
            else ""
        )

        for option in options:
            option["suggested"] = (
                option["logistics_id"] == suggested_id
            )

        selected_id = str(
            data.get("logistics_id") or ""
        )

        selected_option = None

        if selected_id:

            selected_option = next(
                (
                    option
                    for option in options
                    if option["logistics_id"] == selected_id
                ),
                None,
            )

            if selected_option is None:
                return JsonResponse({
                    "success": False,
                    "error": (
                        "شرکت حمل‌ونقل انتخاب‌شده معتبر یا فعال نیست."
                    ),
                }, status=400)

        if selected_option:

            mode = selected_option["mode"] or None

            shipping_cost = selected_option[
                "shipping_cost_toman"
            ]

            payable_total = selected_option[
                "payable_total_toman"
            ]

            message = selected_option["message"]
            provider_name = selected_option["name"]

        else:

            mode = None
            shipping_cost = None
            payable_total = None

            message = "شرکت حمل‌ونقل را انتخاب کنید."
            provider_name = ""

        return JsonResponse({
            "success": True,
            "provider_name": provider_name,
            "suggested_logistics_id": suggested_id,
            "mode": mode,
            "products_total_toman": products_total,
            "products_total_before_discount_toman": products_total_before_discount,
            "discount_percent": (
                int(applied_coupon.discount) if applied_coupon else 0
            ),
            "discount_toman": discount_toman,
            "coupon_code": applied_coupon.copon if applied_coupon else "",
            "shipping_cost_toman": shipping_cost,
            "payable_total_toman": payable_total,

            "gateway_amount_rial": (
                payable_total * 10
                if payable_total is not None
                else None
            ),

            "message": message,
            "options": options,
            "selected_option": selected_option,
        })

    except json.JSONDecodeError:

        return JsonResponse({
            "success": False,
            "error": "اطلاعات ارسالی معتبر نیست.",
        }, status=400)

    except ValueError as exc:

        return JsonResponse({
            "success": False,
            "error": str(exc),
        }, status=400)

    except Exception:

        logger.exception(
            "Error in cart_shipping_preview"
        )

        return JsonResponse({
            "success": False,
            "error": "محاسبه هزینه ارسال انجام نشد.",
        }, status=500)


@require_POST
def apply_coupon(request):
    """اعمال کد تخفیف روی سبد خرید کاربر واردشده."""
    try:
        try:
            data = json.loads(request.body or b"{}")
        except (json.JSONDecodeError, UnicodeDecodeError):
            data = request.POST

        if not request.user.is_authenticated:
            return JsonResponse({
                "success": False,
                "error": "برای استفاده از کد تخفیف ابتدا وارد حساب کاربری شوید.",
            }, status=400)

        cart = ShopCart(request)
        cart_total = cart.calc_total_price()

        if cart_total <= 0:
            return JsonResponse({
                "success": False,
                "error": "سبد خرید شما خالی است.",
            }, status=400)

        code = data.get("code") or data.get("coupon_code") or ""
        coupon = get_coupon_by_code(code)
        validate_coupon_for_user(coupon, request.user)

        request.session[CART_COUPON_SESSION_KEY] = coupon.id
        request.session.modified = True

        return JsonResponse({
            "success": True,
            "message": (
                f"کوپن «{coupon.copon}» با {coupon.discount}٪ تخفیف اعمال شد."
            ),
            "coupon": {
                "code": coupon.copon,
                "discount_percent": int(coupon.discount),
            },
        })

    except ValueError as exc:
        return JsonResponse({
            "success": False,
            "error": str(exc),
        }, status=400)

    except Exception:
        logger.exception("Error in apply_coupon")
        return JsonResponse({
            "success": False,
            "error": "اعمال کد تخفیف انجام نشد.",
        }, status=500)


@require_POST
def remove_coupon(request):
    """حذف کد تخفیف اعمال‌شده از سبد خرید."""
    clear_applied_coupon(request)

    return JsonResponse({
        "success": True,
        "message": "کد تخفیف از سبد خرید حذف شد.",
    })


# ============================================================
# Cart Operations
# ============================================================

@csrf_exempt
@require_POST
def add_to_cart(request):
    try:
        data = json.loads(request.body)

        product_id = data.get("product_id")
        quantity = int(data.get("quantity", 1))
        sale_type_id = data.get("sale_type", 1)
        detail = data.get("detail", "")

        product = get_object_or_404(
            Product,
            id=product_id,
        )

        cart = ShopCart(request)

        cart.add_to_shop_cart(
            product,
            quantity,
            detail,
            sale_type_id,
        )

        # فقط برای مشاهده مدیر (بدون ارتباط با سفارش/حسابداری)
        log_cart_activity(request, product, quantity, sale_type_id)

        return JsonResponse({
            "success": True,
            "cart_count": cart.count,
            "total_price": cart.calc_total_price(),
            "items": cart.get_cart_items(),
            "message": "محصول به سبد خرید اضافه شد.",
        })

    except Exception as exc:

        logger.exception("Error in add_to_cart")

        return JsonResponse({
            "success": False,
            "error": str(exc),
        }, status=400)


@csrf_exempt
@require_POST
def remove_from_cart(request):
    try:
        data = json.loads(request.body)

        product_id = data.get("product_id")
        detail = data.get("detail", "")
        sale_type_id = data.get("sale_type")

        if sale_type_id is not None:
            sale_type_id = int(sale_type_id)

        product = get_object_or_404(
            Product,
            id=product_id,
        )

        cart = ShopCart(request)

        cart.delete_from_shop_cart(
            product,
            detail,
            sale_type_id,
        )

        return JsonResponse({
            "success": True,
            "cart_count": cart.count,
            "total_price": cart.calc_total_price(),
            "items": cart.get_cart_items(),
        })

    except Exception as exc:

        logger.exception("Error in remove_from_cart")

        return JsonResponse({
            "success": False,
            "error": str(exc),
        }, status=400)


@csrf_exempt
@require_POST
def update_cart_quantity(request):
    try:
        data = json.loads(request.body)

        product_id = int(data.get("product_id"))
        quantity = int(data.get("quantity", 1))
        detail = data.get("detail", "")
        sale_type_id = int(data.get("sale_type") or 1)

        cart = ShopCart(request)

        if quantity <= 0:

            product = get_object_or_404(
                Product,
                id=product_id,
            )

            cart.delete_from_shop_cart(
                product,
                detail,
                sale_type_id,
            )

        else:

            cart.update_quantity(
                product_id,
                quantity,
                detail,
                sale_type_id,
            )

        return JsonResponse({
            "success": True,
            "cart_count": cart.count,
            "total_price": cart.calc_total_price(),
            "items": cart.get_cart_items(),
        })

    except Exception as exc:

        logger.exception(
            "Error in update_cart_quantity"
        )

        return JsonResponse({
            "success": False,
            "error": str(exc),
        }, status=400)


@csrf_exempt
@require_POST
def clear_cart(request):
    try:
        ShopCart(request).delete_all_list()
        clear_applied_coupon(request)

        request.session.pop(
            PENDING_CHECKOUT_ORDER_SESSION_KEY,
            None,
        )

        request.session.pop(
            PENDING_GUEST_CHECKOUT_SESSION_KEY,
            None,
        )

        request.session.modified = True

        return JsonResponse({
            "success": True,
            "cart_count": 0,
            "total_price": 0,
            "items": [],
            "message": "سبد خرید پاک شد.",
        })

    except Exception:

        logger.exception("Error in clear_cart")

        return JsonResponse({
            "success": False,
            "error": "پاک کردن سبد خرید انجام نشد.",
        }, status=500)


@require_GET
def get_cart_count(request):
    try:
        cart = ShopCart(request)

        return JsonResponse({
            "success": True,
            "cart_count": cart.count,
            "total_price": cart.calc_total_price(),
        })

    except Exception:

        logger.exception("Error in get_cart_count")

        return JsonResponse({
            "success": False,
            "error": "خطا در خواندن تعداد سبد خرید.",
        }, status=500)


# ============================================================
# Continue Guest Checkout
# ============================================================

def continue_checkout(request):

    if not request.user.is_authenticated:
        return _login_for_checkout(request)

    payload = request.session.get(
        PENDING_GUEST_CHECKOUT_SESSION_KEY
    )

    if not payload:

        existing_order_id = request.session.get(
            PENDING_CHECKOUT_ORDER_SESSION_KEY
        )

        if existing_order_id:

            order = Order.objects.filter(
                id=existing_order_id,
                customer=request.user,
                isFinally=False,
            ).first()

            if order:
                return redirect(
                    "peyment:request",
                    order_id=order.id,
                )

        messages.info(
            request,
            "اطلاعات خرید مهمان پیدا نشد. لطفاً سبد خرید را تکمیل کنید.",
        )

        return redirect("order:cart_page")

    try:
        order = _create_or_update_order_from_cart(
            request,
            payload,
        )

        request.session.pop(
            "cart_checkout_draft",
            None,
        )

        messages.success(
            request,
            "ورود موفق بود. در حال انتقال سفارش به درگاه پرداخت هستید.",
        )

        return redirect(
            "peyment:request",
            order_id=order.id,
        )

    except ValueError as exc:

        messages.error(
            request,
            str(exc),
        )

        return redirect("order:cart_page")

    except Exception:

        logger.exception(
            "Error continuing guest checkout after login"
        )

        messages.error(
            request,
            "ادامه ثبت سفارش انجام نشد. اطلاعات سبد خرید حفظ شده است.",
        )

        return redirect("order:cart_page")


# ============================================================
# Legacy Create Order View
# ============================================================

class CreateOrderView(View):

    def get(self, request, *args, **kwargs):
        return redirect("order:cart_page")

    def post(self, request, *args, **kwargs):
        return redirect("order:cart_page")


# ============================================================
# Order Invoice
# ============================================================

def order_invoice(request, order_id):

    if not request.user.is_authenticated:
        return _login_for_checkout(request)

    order = get_object_or_404(
        Order,
        id=order_id,
        customer=request.user,
    )

    order_items = order.details.select_related(
        "product",
        "brand",
    )

    subtotal = order.getTotalPrice()

    discount_amount = (
        (subtotal * order.discount) // 100
        if order.discount
        else 0
    )

    return render(
        request,
        "order_app/invoice.html",
        {
            "order": order,
            "order_items": order_items,
            "total_items": order_items.count(),
            "total_qty": sum(
                item.qty
                for item in order_items
            ),
            "subtotal": subtotal,
            "discount_percent": order.discount,
            "discount_amount": discount_amount,
            "final_total": order.getFinalPrice(),
        },
    )


def checkout(request, order_id):
    return redirect("order:cart_page")


# ============================================================
# Cities By State
# ============================================================

@require_GET
def get_cities_by_state(request, state_id):
    try:
        cities = City.objects.filter(
            state_id=state_id
        ).order_by("name")

        return JsonResponse({
            "success": True,
            "cities": [
                {
                    "id": city.id,
                    "name": city.name,
                }
                for city in cities
            ],
        })

    except Exception:

        logger.exception(
            "Error in get_cities_by_state"
        )

        return JsonResponse({
            "success": False,
            "error": "دریافت شهرها انجام نشد.",
        }, status=500)


# ============================================================
# Create User Address - AJAX
# ============================================================

@require_POST
def create_user_address(request):

    if not request.user.is_authenticated:
        return JsonResponse({
            "success": False,
            "error": "برای ذخیره آدرس در حساب کاربری ابتدا وارد شوید.",
        }, status=401)

    try:
        state_id = int(
            request.POST.get("state")
        )

        city_id = int(
            request.POST.get("city")
        )

        address_detail = (
            request.POST.get("address_detail") or ""
        ).strip()

        postal_code = _normalize_digits(
            request.POST.get("postal_code")
        ).strip()

        if not address_detail:
            raise ValueError(
                "آدرس دقیق را وارد کنید."
            )

        if postal_code and (
            not postal_code.isdigit()
            or len(postal_code) != 10
        ):
            raise ValueError(
                "کد پستی باید دقیقاً ۱۰ رقم باشد."
            )

        state = State.objects.filter(
            id=state_id
        ).first()

        if not state:
            raise ValueError(
                "استان انتخاب‌شده معتبر نیست."
            )

        city = City.objects.filter(
            id=city_id,
            state=state,
        ).first()

        if not city:
            raise ValueError(
                "شهر انتخاب‌شده معتبر نیست."
            )

        address = UserAddress.objects.filter(
            user=request.user,
            state=state,
            city=city,
            addressDetail=address_detail,
            postalCode=postal_code or None,
        ).first() or UserAddress.objects.create(
            user=request.user,
            state=state,
            city=city,
            addressDetail=address_detail,
            postalCode=postal_code or None,
        )

        return JsonResponse({
            "success": True,
            "address_id": address.id,
            "state_name": state.name,
            "city_name": city.name,
            "address_detail": address_detail,
            "postal_code": postal_code,
        })

    except (TypeError, ValueError):

        return JsonResponse({
            "success": False,
            "error": "اطلاعات آدرس معتبر نیست.",
        }, status=400)

    except Exception:

        logger.exception(
            "Error in create_user_address"
        )

        return JsonResponse({
            "success": False,
            "error": "ثبت آدرس انجام نشد.",
        }, status=500)


# ============================================================
# Check Order Address
# ============================================================

@csrf_exempt
@require_POST
def api_check_order_address(request, order_id):

    if not request.user.is_authenticated:
        return JsonResponse({
            "success": False,
            "has_address": False,
            "error": "ابتدا وارد حساب کاربری شوید.",
        }, status=401)

    order = get_object_or_404(
        Order,
        id=order_id,
        customer=request.user,
    )

    selected_address_id = (
        request.POST.get("selected_address") or ""
    ).strip()

    if selected_address_id:

        address = UserAddress.objects.filter(
            id=selected_address_id,
            user=request.user,
        ).first()

        if address:
            order.address = address

            order.save(
                update_fields=[
                    "address",
                    "updateDate",
                ]
            )

    return JsonResponse({
        "success": bool(order.address_id),
        "has_address": bool(order.address_id),
        "address_id": order.address_id,

        "error": (
            "لطفاً آدرس تحویل را انتخاب کنید."
            if not order.address_id
            else ""
        ),
    })


# ============================================================
# Save Checkout Field
# ============================================================

@csrf_exempt
@require_POST
def ajax_save_checkout_info(request):
    try:
        data = json.loads(
            request.body or "{}"
        )

        draft = request.session.get(
            "cart_checkout_draft",
            {},
        )

        allowed_fields = {
            "first_name",
            "last_name",
            "phone",
            "description",
            "selected_address",
            "state_id",
            "city_id",
            "address_detail",
            "postal_code",
            "logistics_id",
            "address_mode",
        }

        field_name = data.get("field_name")

        if field_name not in allowed_fields:
            return JsonResponse({
                "success": False,
                "error": "فیلد قابل ذخیره نیست.",
            }, status=400)

        draft[field_name] = str(
            data.get("field_value", "")
        ).strip()

        request.session[
            "cart_checkout_draft"
        ] = draft

        request.session.modified = True

        return JsonResponse({
            "success": True,
            "message": "ذخیره شد.",
        })

    except json.JSONDecodeError:

        return JsonResponse({
            "success": False,
            "error": "فرمت داده نامعتبر است.",
        }, status=400)


# ============================================================
# Save All Checkout Info
# ============================================================

@csrf_exempt
@require_POST
def ajax_save_all_info(request):
    try:
        data = json.loads(
            request.body or "{}"
        )

        request.session[
            "cart_checkout_draft"
        ] = data

        request.session.modified = True

        return JsonResponse({
            "success": True,
            "message": "اطلاعات موقت سفارش ذخیره شد.",
        })

    except json.JSONDecodeError:

        return JsonResponse({
            "success": False,
            "error": "فرمت داده نامعتبر است.",
        }, status=400)

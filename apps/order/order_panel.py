import json
import re
import logging
from datetime import datetime, timedelta
from urllib.parse import urlparse, parse_qs, unquote

import jdatetime

from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.db.models import Count, Q, CharField, Sum, OuterRef, Subquery, Exists
from django.db.models.functions import Cast
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.views import View

from apps.main.models import UniqueVisit, PageVisit
from apps.order.models import City, Order, OrderDetail, State, UserAddress, CartActivity
from apps.product.models import Product, ProductSaleType
from apps.user.models.user import CustomUser

import utils


logger = logging.getLogger(__name__)


class AdminRequiredMixin(UserPassesTestMixin):
    """Allow access only to staff members and superusers."""

    login_url = reverse_lazy("account:send_mobile")
    redirect_field_name = "next"

    def test_func(self):
        user = self.request.user
        return user.is_authenticated and (
            user.is_staff or user.is_superuser
        )

    def handle_no_permission(self):
        if self.request.user.is_authenticated:
            return redirect("main:index")

        return redirect_to_login(
            self.request.get_full_path(),
            self.get_login_url(),
            self.get_redirect_field_name(),
        )


def _json_error(message, status=400):
    return JsonResponse({"success": False, "message": message}, status=status)


def _send_manual_order_created_sms(order):
    customer = order.customer
    customer_name = " ".join(
        part for part in (customer.name, customer.family) if part
    ).strip() or customer.mobileNumber

    try:
        product_count = (
            order.details.aggregate(total_quantity=Sum("qty"))["total_quantity"] or 0
        )
        amount_toman = int(order.get_order_total_price() / 10)

        result = utils.send_manual_order_invoice_sms(
            number=customer.mobileNumber,
            name=customer_name,
            amount=f"{amount_toman:,} تومان",
            order_id=str(order.pk),
            product_count=str(product_count),
        )

        if result is None:
            logger.warning(
                "Manual-order invoice SMS returned no result for order ID %s",
                order.pk,
            )

    except Exception:
        logger.exception(
            "Failed to send manual-order invoice SMS for order ID %s",
            order.pk,
        )


def _normalize_digits(value):
    if value is None:
        return ""

    translation = str.maketrans(
        "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩",
        "01234567890123456789",
    )

    return str(value).translate(translation).strip()


def _jalali_datetime(value):
    if not value:
        return "-"

    if timezone.is_aware(value):
        value = timezone.localtime(value).replace(tzinfo=None)

    return jdatetime.datetime.fromgregorian(
        datetime=value
    ).strftime("%Y/%m/%d %H:%M")


def _customer_addresses(user, exclude_id=None):
    addresses = user.addresses.all()

    if exclude_id is not None:
        addresses = addresses.exclude(pk=exclude_id)

    result = []

    for address in addresses:
        result.append({
            "id": address.id,
            "state": address.state.name,
            "city": address.city.name,
            "detail": address.addressDetail,
            "postal_code": address.postalCode or "-",
            "full": (
                f"{address.state.name}، "
                f"{address.city.name}، "
                f"{address.addressDetail}"
            ),
        })

    return result


def _order_shipping_method(order):
    """نمایش روش ارسال/لجستیک انتخاب‌شده مشتری برای لیست سفارشات."""
    logistics = order.logistics

    if not logistics:
        return "ثبت نشده"

    name = (logistics.name or "").strip() or "شرکت حمل‌ونقل"

    if order.logistics_type == "free":
        return f"{name} — ارسال رایگان"

    if order.logistics_type == "cod":
        return f"{name} — پس‌کرایه (پرداخت هزینه ارسال هنگام تحویل)"

    if order.logistics_type == "calculated":
        if order.shipping_cost:
            return f"{name} — هزینه ارسال {int(order.shipping_cost):,} تومان"
        return f"{name} — هزینه ارسال محاسبه‌شده"

    type_label = dict(Order.LOGISTICS_TYPE_CHOICES).get(order.logistics_type, "")

    return f"{name} — {type_label}" if type_label else name


def _serialize_order(order):
    customer = order.customer

    full_name = " ".join(
        part for part in (customer.name, customer.family) if part
    ).strip()

    shipping_address = ""
    postal_code = "-"

    if order.address_id:
        shipping_address = (
            f"{order.address.state.name}، "
            f"{order.address.city.name}، "
            f"{order.address.addressDetail}"
        )
        postal_code = order.address.postalCode or "-"

    detail_rows = list(order.details.all())
    product_names = [detail.product.title for detail in detail_rows]

    products_preview = "، ".join(product_names[:3])

    if len(product_names) > 3:
        products_preview += f" و {len(product_names) - 3} محصول دیگر"

    return {
        "id": str(order.orderCode),
        "order_code": str(order.orderCode),
        "order_code_short": str(order.orderCode)[:8],
        "customer_id": str(customer.pk),
        "customer_id_short": str(customer.pk)[:8],
        "customer_name": full_name or customer.mobileNumber,
        "customer_first_name": customer.name or "-",
        "customer_last_name": customer.family or "-",
        "customer_mobile": customer.mobileNumber,
        "customer_email": customer.email or "-",
        "customer_gender": dict(CustomUser.GENDER_CHOICES).get(
            customer.gender, "نامشخص"
        ),
        "customer_birth_date": (
            customer.birth_date.strftime("%Y/%m/%d")
            if customer.birth_date else "-"
        ),
        "customer_age": (
            customer.age if customer.age is not None else "-"
        ),
        "customer_created_at": _jalali_datetime(customer.createAt),
        "customer_is_active": bool(customer.is_active),
        "customer_is_staff": bool(customer.is_staff),
        "customer_orders_count": getattr(order, "customer_orders_count", 1),
        "customer_addresses": _customer_addresses(
            customer,
            exclude_id=order.address_id,
        ),
        "status": order.status,
        "status_display": order.get_status_display(),
        "amount": int(order.get_order_total_price() / 10),
        "amount_display": f"{int(order.get_order_total_price() / 10):,}",
        "jalali_date": order.get_jalali_register_datetime(),
        "updated_date": order.get_jalali_update_datetime(),
        "address": shipping_address or "آدرسی برای این سفارش ثبت نشده است",
        "postal_code": postal_code,
        "products_preview": products_preview or "بدون محصول",
        "products_count": len(detail_rows),
        "description": order.description or "-",
        "discount": order.discount,
        "is_finally": order.isFinally,
        "logistics_name": (
            (order.logistics.name or "").strip()
            if order.logistics_id and order.logistics
            else ""
        ),
        "logistics_type": order.logistics_type,
        "logistics_type_display": dict(Order.LOGISTICS_TYPE_CHOICES).get(
            order.logistics_type, ""
        ),
        "shipping_method": _order_shipping_method(order),
    }


def _get_dashboard_stats():
    counts = {
        "total_orders": Order.objects.count(),
        "pending_count": Order.objects.filter(status="pending").count(),
        "processing_count": Order.objects.filter(status="processing").count(),
        "paid_count": Order.objects.filter(status="paid").count(),
        "shipped_count": Order.objects.filter(status="shipped").count(),
        "completed_count": Order.objects.filter(status="delivered").count(),
        "canceled_count": Order.objects.filter(status="canceled").count(),
    }

    today = timezone.localdate()

    today_orders = (
        Order.objects
        .filter(registerDate__date=today)
        .prefetch_related("details")
    )

    today_revenue = sum(
        order.get_order_total_price()
        for order in today_orders
    ) / 10

    counts["today_revenue"] = int(today_revenue)
    counts["today_revenue_display"] = f"{int(today_revenue):,}"

    counts["status_stats"] = {
        "pending": counts["pending_count"],
        "processing": counts["processing_count"],
        "paid": counts["paid_count"],
        "shipped": counts["shipped_count"],
        "delivered": counts["completed_count"],
        "canceled": counts["canceled_count"],
    }

    return counts


# مسیرهای غیرواقعی/فنی که نباید به عنوان بازدید صفحه شمرده شوند
_JUNK_PATH_REGEX = (
    r"^/(?:admin|paneladmin|static|media|api|health|favicon|__debug__|order/orderpanel|order/cart/summary)(?:/|$)"
    r"|/api/"
    r"|\.(?:css|js|map|json|xml|txt|ico|png|jpe?g|gif|webp|svg|avif|woff2?|ttf|eot|otf|mp4|webm|mp3|pdf|zip|rar)$"
)
_NON_BROWSER_UA_REGEX = (
    r"^\s*$|opencode|python|curl/|wget/|postman|insomnia|okhttp|axios/|"
    r"go-http-client|java/|libwww|scrapy|headless|node-fetch|undici|guzzle|"
    r"uptimerobot|pingdom|statuscake"
)
_SOURCE_NAMES = (
    ("گوگل", ("google",)),
    ("اینستاگرام", ("instagram", "ig.me")),
    ("تلگرام", ("telegram", "t.me")),
    ("واتساپ", ("whatsapp", "wa.me")),
    ("روبیکا", ("rubika",)),
    ("ایتا", ("eitaa",)),
    ("سروش", ("soroush",)),
    ("بله", ("bale.ai",)),
    ("آپارات", ("aparat",)),
    ("یوتیوب", ("youtube", "youtu.be")),
    ("بینگ", ("bing",)),
    ("یاهو", ("yahoo",)),
    ("داک‌داک‌گو", ("duckduckgo",)),
    ("توییتر (X)", ("twitter", "x.com", "t.co")),
    ("فیسبوک", ("facebook", "fb.com", "fb.me")),
    ("لینکدین", ("linkedin", "lnkd.in")),
    ("پینترست", ("pinterest",)),
    ("دیجی‌کالا", ("digikala",)),
)


def _is_junk_path(path):
    return bool(not path or re.search(_JUNK_PATH_REGEX, path, flags=re.IGNORECASE))


_JUNK_PATH_PREFIXES = (
    "/admin",
    "/panelAdmin",
    "/static",
    "/media",
    "/api",
    "/health",
    "/favicon",
    "/__debug__",
    "/order/orderPanel",
    "/order/cart/summary",
)
_JUNK_PATH_EXTENSIONS = (
    ".css", ".js", ".map", ".json", ".xml", ".txt", ".ico",
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".avif",
    ".woff", ".woff2", ".ttf", ".eot", ".otf", ".mp4", ".webm",
    ".mp3", ".pdf", ".zip", ".rar",
)
_NON_BROWSER_UA_KEYWORDS = (
    "opencode", "python", "curl/", "wget/", "postman", "insomnia",
    "okhttp", "axios/", "go-http-client", "java/", "libwww", "scrapy",
    "headless", "node-fetch", "undici", "guzzle", "uptimerobot",
    "pingdom", "statuscake",
)


def _junk_path_q():
    """شرط Q برای مسیرهای غیرواقعی؛ سازگار با MySQL (بدون REGEXP)."""
    q = Q(path__isnull=True) | Q(path="")
    for prefix in _JUNK_PATH_PREFIXES:
        q |= Q(path__istartswith=prefix)
    q |= Q(path__icontains="/api/")
    for ext in _JUNK_PATH_EXTENSIONS:
        q |= Q(path__iendswith=ext)
    return q


def _non_browser_ua_q():
    q = Q(user_agent__isnull=True) | Q(user_agent="")
    for keyword in _NON_BROWSER_UA_KEYWORDS:
        q |= Q(user_agent__icontains=keyword)
    return q


def _friendly_page_path(path):
    path = unquote(path or "/")
    path_only = urlparse(path).path or "/"
    if path_only == "/":
        return "صفحه اصلی"
    return path_only


def _match_source_name(token):
    token = (token or "").strip().lower()
    if not token:
        return ""
    for name, keywords in _SOURCE_NAMES:
        for keyword in keywords:
            if keyword == "x.com":
                if token == "x.com" or token.endswith(".x.com"):
                    return name
            elif keyword in token:
                return name
    return ""


def _source_from_first_url(first_url):
    if not first_url:
        return "", ""
    try:
        parsed = urlparse(first_url)
        params = parse_qs(parsed.query or "")
    except Exception:
        return "", ""

    for key in ("utm_source", "utm_medium", "source", "ref", "from"):
        for value in params.get(key, []):
            name = _match_source_name(value)
            if name:
                return name, "external"

    if params.get("gclid"):
        return "گوگل", "external"
    if params.get("fbclid"):
        return "اینستاگرام", "external"

    return "", ""


def _classify_visit_source(visit, first_url, request_host):
    """منبع ورود را به زبان ساده برای مدیر برمی‌گرداند: «از گوگل آمده» و ..."""
    referer = (visit.referer or "").strip()
    if referer:
        try:
            host = (urlparse(referer).netloc or "").lower().split(":")[0]
        except Exception:
            host = ""
        if host.startswith("www."):
            host = host[4:]

        if host and (
            host == request_host
            or host.endswith("." + request_host)
            or host in {"localhost", "127.0.0.1", "0.0.0.0", "::1"}
        ):
            return "داخلی", "از صفحه‌های خود سایت", "internal"

        known = _match_source_name(host)
        if known:
            return known, f"از {known} آمده", "external"

        if host:
            return host, f"از {host} آمده", "external"

    # اگر مرورگر مرجع نفرستاده (مثلاً مرورگر داخلی اینستاگرام)، از روی UA/UTM حدس بزن
    known = _match_source_name(visit.user_agent or "")
    if known:
        return known, f"از {known} آمده", "external"

    hint_name, hint_kind = _source_from_first_url(first_url)
    if hint_name:
        return hint_name, f"از {hint_name} آمده", hint_kind

    return "مستقیم", "مستقیم وارد شده", "direct"


def _parse_filter_date(value):
    value = (value or "").strip()
    if not value:
        return None, ""
    try:
        return datetime.strptime(value, "%Y-%m-%d").date(), value
    except ValueError:
        return None, ""


def _cart_activity_tab_context(request):
    """داده‌های تب «سبد خرید کاربران» در پنل سفارشات.

    فقط مشاهده فعالیت ثبت‌شده توسط CartActivity؛ منطق ثبت دست‌نخورده است.
    """
    base_qs = CartActivity.objects.all()
    today = timezone.localdate()

    stats = base_qs.aggregate(
        total=Count("id"),
        today=Count("id", filter=Q(created_at__date=today)),
        mobile=Count("id", filter=Q(device_type="mobile")),
        desktop=Count("id", filter=Q(device_type="desktop")),
        tablet=Count("id", filter=Q(device_type="tablet")),
    )

    qs = base_qs.select_related("user", "product")

    search = (request.GET.get("cart_search") or "").strip()
    if search:
        qs = qs.filter(
            Q(product_title__icontains=search)
            | Q(user__mobileNumber__icontains=search)
            | Q(user__name__icontains=search)
            | Q(user__family__icontains=search)
            | Q(session_key__istartswith=search)
        )

    device = (request.GET.get("cart_device") or "").strip()
    valid_devices = {code for code, _ in CartActivity.DEVICE_CHOICES}
    if device in valid_devices:
        qs = qs.filter(device_type=device)
    else:
        device = ""

    date_from_obj, cart_date_from = _parse_filter_date(request.GET.get("cart_date_from"))
    if date_from_obj:
        qs = qs.filter(created_at__date__gte=date_from_obj)

    date_to_obj, cart_date_to = _parse_filter_date(request.GET.get("cart_date_to"))
    if date_to_obj:
        qs = qs.filter(created_at__date__lte=date_to_obj)

    paginator = Paginator(qs, 25)
    page_obj = paginator.get_page(request.GET.get("cart_page"))

    return {
        "cart_stats": stats,
        "cart_activities": page_obj.object_list,
        "cart_page_obj": page_obj,
        "cart_device_choices": CartActivity.DEVICE_CHOICES,
        "cart_search": search,
        "cart_selected_device": device,
        "cart_date_from": cart_date_from,
        "cart_date_to": cart_date_to,
    }


def _visitors_tab_context(request):
    """داده‌های تب «بازدیدکنندگان واقعی» (بدون ربات‌ها/درخواست‌های فنی).

    فقط بازدیدهای واقعی صفحات سایت نمایش داده می‌شوند و منبع ورود به زبان ساده
    («از گوگل آمده»، «از اینستاگرام آمده» و ...) مشخص می‌شود.
    """
    now = timezone.now()
    today = timezone.localdate()
    online_cutoff = now - timedelta(minutes=5)
    include_staff = request.GET.get("include_staff") == "1"

    def apply_staff_filter(qs, user_field="user"):
        if include_staff:
            return qs
        return qs.filter(
            Q(**{f"{user_field}__isnull": True})
            | (
                Q(**{f"{user_field}__is_staff": False})
                & Q(**{f"{user_field}__is_superuser": False})
            )
        )

    base_qs = apply_staff_filter(UniqueVisit.objects.filter(is_bot=False))
    # درخواست‌های غیرمرورگری (اسکریپت‌ها، health check، ابزارهای تست و ...) حذف می‌شوند
    base_qs = base_qs.exclude(_non_browser_ua_q())
    # فقط بازدیدکنندگانی که حداقل یک صفحه واقعی سایت را دیده‌اند
    real_page_visit = PageVisit.objects.filter(visit=OuterRef("pk")).exclude(
        _junk_path_q()
    )
    base_qs = base_qs.filter(Exists(real_page_visit))

    first_pv = PageVisit.objects.filter(visit=OuterRef("pk")).exclude(
        _junk_path_q()
    ).order_by("created_at", "id")
    last_pv = PageVisit.objects.filter(visit=OuterRef("pk")).exclude(
        _junk_path_q()
    ).order_by("-created_at", "-id")

    base_qs = base_qs.annotate(
        first_url=Subquery(first_pv.values("url")[:1]),
    )

    stats = {
        "total": base_qs.count(),
        "today": base_qs.filter(last_visit__date=today).count(),
        "online": base_qs.filter(last_visit__gte=online_cutoff).count(),
        "page_views_today": PageVisit.objects.filter(
            created_at__date=today,
            visit__in=base_qs.values("id"),
        ).exclude(_junk_path_q()).count(),
    }

    qs = base_qs.select_related("user")

    search = (request.GET.get("visitors_search") or "").strip()
    if search:
        qs = qs.filter(
            Q(user__mobileNumber__icontains=search)
            | Q(user__name__icontains=search)
            | Q(user__family__icontains=search)
            | Q(ip_address__icontains=search)
            | Q(user_agent__icontains=search)
            | Q(referer__icontains=search)
            | Q(session_key__istartswith=search)
        )

    device = (request.GET.get("visitors_device") or "").strip()
    valid_devices = {code for code, _ in UniqueVisit.DEVICE_CHOICES}
    if device in valid_devices:
        qs = qs.filter(device_type=device)
    else:
        device = ""

    date_from_obj, visitors_date_from = _parse_filter_date(request.GET.get("visitors_date_from"))
    if date_from_obj:
        qs = qs.filter(last_visit__date__gte=date_from_obj)

    date_to_obj, visitors_date_to = _parse_filter_date(request.GET.get("visitors_date_to"))
    if date_to_obj:
        qs = qs.filter(last_visit__date__lte=date_to_obj)

    qs = qs.annotate(
        first_path=Subquery(first_pv.values("path")[:1]),
        last_path=Subquery(last_pv.values("path")[:1]),
    ).order_by("-last_visit")

    paginator = Paginator(qs, 25)
    page_obj = paginator.get_page(request.GET.get("visitors_page"))

    request_host = request.get_host().split(":")[0].lower()
    if request_host.startswith("www."):
        request_host = request_host[4:]

    # منابع ورود پرتکرار به زبان ساده (گوگل، اینستاگرام، تلگرام، مستقیم و ...)
    source_counts = {}
    top_visit_rows = base_qs.order_by("-last_visit").only(
        "referer", "user_agent"
    )[:1000]
    for visit in top_visit_rows:
        _, source_label, _ = _classify_visit_source(
            visit, getattr(visit, "first_url", ""), request_host
        )
        source_counts[source_label] = source_counts.get(source_label, 0) + 1
    top_sources = sorted(source_counts.items(), key=lambda item: (-item[1], item[0]))[:8]

    visitors = []
    for visit in page_obj.object_list:
        source_name, source_label, source_kind = _classify_visit_source(
            visit, getattr(visit, "first_url", ""), request_host
        )

        user_label = ""
        if visit.user:
            full_name = " ".join(part for part in (visit.user.name, visit.user.family) if part).strip()
            user_label = full_name or visit.user.mobileNumber

        visitors.append({
            "visit": visit,
            "user_label": user_label,
            "device_type": visit.device_type or "other",
            "browser": visit.get_browser_label(),
            "source_name": source_name,
            "source_label": source_label,
            "source_kind": source_kind,
            "first_jalali": _jalali_datetime(visit.first_visit),
            "last_jalali": _jalali_datetime(visit.last_visit),
            "is_online": visit.last_visit >= online_cutoff,
            "last_path": _friendly_page_path(visit.last_path),
            "first_path": _friendly_page_path(visit.first_path),
        })

    return {
        "visitors_stats": stats,
        "visitors_rows": visitors,
        "visitors_page_obj": page_obj,
        "visitors_device_choices": UniqueVisit.DEVICE_CHOICES,
        "visitors_search": search,
        "visitors_selected_device": device,
        "visitors_date_from": visitors_date_from,
        "visitors_date_to": visitors_date_to,
        "visitors_include_staff": include_staff,
        "visitors_top_sources": top_sources,
    }


class OrderListView(LoginRequiredMixin, AdminRequiredMixin, View):

    template_name = "order_app/order_list2.html"

    def get_queryset(self, request):
        orders = (
            Order.objects
            .select_related(
                "customer",
                "address__state",
                "address__city",
                "logistics",
            )
            .prefetch_related(
                "details__product",
                "details__brand",
                "customer__addresses__state",
                "customer__addresses__city",
            )
            .annotate(
                customer_orders_count=Count(
                    "customer__orders",
                    distinct=True,
                )
            )
            .order_by("-registerDate")
        )

        search_query = request.GET.get("search", "").strip()
        status_filter = request.GET.get("status", "all")
        price_filter = request.GET.get("price", "all")

        if search_query:
            orders = (
                orders
                .annotate(
                    order_code_text=Cast("orderCode", CharField())
                )
                .filter(
                    Q(order_code_text__icontains=search_query)
                    | Q(customer__mobileNumber__icontains=search_query)
                    | Q(customer__name__icontains=search_query)
                    | Q(customer__family__icontains=search_query)
                    | Q(customer__email__icontains=search_query)
                    | Q(details__product__title__icontains=search_query)
                    | Q(details__product__brand__title__icontains=search_query)
                    | Q(address__addressDetail__icontains=search_query)
                    | Q(logistics__name__icontains=search_query)
                )
                .distinct()
            )

        valid_statuses = {
            value for value, _ in Order.STATUS_CHOICES
        }

        if status_filter in valid_statuses:
            orders = orders.filter(status=status_filter)

        order_data = []

        for order in orders:
            final_price = int(order.get_order_total_price() / 10)

            if price_filter == "above5" and final_price <= 5_000_000:
                continue

            if price_filter == "above10" and final_price <= 10_000_000:
                continue

            order_data.append(_serialize_order(order))

        return order_data

    def get(self, request):
        orders_data = self.get_queryset(request)
        stats = _get_dashboard_stats()

        response_data = {
            "orders": orders_data,
            "total_orders": stats["total_orders"],
            "pending_count": stats["pending_count"],
            "processing_count": stats["processing_count"],
            "completed_count": stats["completed_count"],
            "today_revenue": stats["today_revenue"],
            "status_stats": stats["status_stats"],
        }

        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return JsonResponse(response_data)

        tab = (request.GET.get("tab") or "orders").strip()
        if tab not in {"orders", "cart", "visitors"}:
            tab = "orders"

        context = {
            **stats,
            "orders": orders_data,
            "states": State.objects.order_by("name"),
            "search_query": request.GET.get("search", "").strip(),
            "status_filter": request.GET.get("status", "all"),
            "price_filter": request.GET.get("price", "all"),
            "status_choices": Order.STATUS_CHOICES,
            "customer_gender_choices": CustomUser.GENDER_CHOICES,
            "product_search_url": reverse("order:order_product_search"),
            "manual_order_url": reverse("order:manual_order_create"),
            "customer_lookup_url": reverse("order:customer_lookup"),
            "city_url_template": reverse(
                "order:get_cities_by_state",
                args=[0],
            ),
            "active_tab": tab,
        }
        context.update(_cart_activity_tab_context(request))
        context.update(_visitors_tab_context(request))

        return render(request, self.template_name, context)

    def post(self, request):
        try:
            data = json.loads(request.body or "{}")
        except json.JSONDecodeError:
            return _json_error("درخواست ارسال‌شده معتبر نیست.")

        if not isinstance(data, dict):
            return _json_error("ساختار درخواست معتبر نیست.")

        order_code = data.get("order_id")
        new_status = data.get("status")

        valid_statuses = dict(Order.STATUS_CHOICES)

        if new_status not in valid_statuses:
            return _json_error("وضعیت انتخاب‌شده معتبر نیست.")

        if not order_code:
            return _json_error("شناسه سفارش ارسال نشده است.")

        with transaction.atomic():
            order = get_object_or_404(
                Order.objects.select_for_update(),
                orderCode=order_code,
            )

            order.status = new_status
            order.save(update_fields=["status", "updateDate"])

        stats = _get_dashboard_stats()

        return JsonResponse({
            "success": True,
            "message": "وضعیت سفارش با موفقیت بروزرسانی شد.",
            "status": order.status,
            "status_display": order.get_status_display(),
            "status_stats": stats["status_stats"],
            "pending_count": stats["pending_count"],
            "completed_count": stats["completed_count"],
        })


class ProductSearchView(LoginRequiredMixin, AdminRequiredMixin, View):

    def get(self, request):
        query = request.GET.get("q", "").strip()

        if len(query) < 2:
            return JsonResponse({"results": []})

        products = (
            Product.objects
            .filter(isActive=True)
            .filter(
                Q(title__icontains=query)
                | Q(brand__title__icontains=query)
                | Q(slug__icontains=query)
            )
            .select_related("brand")
            .prefetch_related("saleTypes")
            .distinct()
            .order_by("title")[:20]
        )

        results = []

        for product in products:
            sale_types = []

            for sale_type in product.saleTypes.all():
                if not sale_type.isActive:
                    continue

                price = (
                    sale_type.finalPrice
                    if sale_type.finalPrice is not None
                    else sale_type.price
                )

                type_label = dict(
                    sale_type._meta.get_field("typeSale").choices
                ).get(sale_type.typeSale, "نوع فروش")

                sale_title = sale_type.title or type_label

                sale_types.append({
                    "id": sale_type.id,
                    "title": sale_title,
                    "type_label": type_label,
                    "price": int(price),
                    "price_display": f"{int(price):,}",
                })

            try:
                image_url = (
                    product.mainImage.url
                    if product.mainImage else ""
                )
            except (ValueError, AttributeError):
                image_url = ""

            results.append({
                "id": product.pk,
                "title": product.title,
                "brand": (
                    product.brand.title
                    if product.brand else "بدون برند"
                ),
                "image": image_url,
                "sale_types": sale_types,
            })

        return JsonResponse({"results": results})


class CustomerLookupView(LoginRequiredMixin, AdminRequiredMixin, View):

    def get(self, request):
        mobile = _normalize_digits(request.GET.get("mobile"))

        if not re.fullmatch(r"09\d{9}", mobile):
            return _json_error("شماره موبایل معتبر نیست.")

        customer = CustomUser.objects.filter(
            mobileNumber=mobile
        ).first()

        if customer is None:
            return JsonResponse({
                "success": True,
                "exists": False,
            })

        return JsonResponse({
            "success": True,
            "exists": True,
            "customer": {
                "id": str(customer.pk),
                "first_name": customer.name or "",
                "last_name": customer.family or "",
                "email": customer.email or "",
                "mobile": customer.mobileNumber,
                "is_active": customer.is_active,
                "orders_count": customer.orders.count(),
                "addresses_count": customer.addresses.count(),
            },
        })


class ManualOrderCreateView(LoginRequiredMixin, AdminRequiredMixin, View):

    def post(self, request):
        try:
            data = json.loads(request.body or "{}")
        except (json.JSONDecodeError, UnicodeDecodeError):
            return _json_error("اطلاعات فرم قابل خواندن نیست.")

        if not isinstance(data, dict):
            return _json_error("ساختار اطلاعات فرم معتبر نیست.")

        mobile = _normalize_digits(data.get("mobile"))
        first_name = str(data.get("first_name") or "").strip()
        last_name = str(data.get("last_name") or "").strip()
        email = str(data.get("email") or "").strip()
        address_detail = str(data.get("address_detail") or "").strip()
        description = str(data.get("description") or "").strip()
        postal_code = _normalize_digits(data.get("postal_code"))

        state_id = data.get("state_id")
        city_id = data.get("city_id")
        products = data.get("products") or []

        if not re.fullmatch(r"09\d{9}", mobile):
            return _json_error(
                "شماره موبایل باید با ۰۹ شروع شود و ۱۱ رقم باشد."
            )

        if len(first_name) > 60 or len(last_name) > 60:
            return _json_error(
                "نام و نام خانوادگی حداکثر باید ۶۰ کاراکتر باشند."
            )

        if not state_id or not city_id or not address_detail:
            return _json_error(
                "استان، شهر و آدرس کامل را وارد کنید."
            )

        if len(address_detail) > 5000:
            return _json_error("آدرس واردشده بیش از حد طولانی است.")

        if not re.fullmatch(r"\d{10}", postal_code):
            return _json_error("کد پستی باید دقیقاً ۱۰ رقم باشد.")

        if not isinstance(products, list) or not products:
            return _json_error(
                "حداقل یک محصول به سفارش اضافه کنید."
            )

        if len(products) > 50:
            return _json_error(
                "در هر سفارش حداکثر ۵۰ ردیف محصول می‌توانید ثبت کنید."
            )

        try:
            state = State.objects.get(pk=state_id)
            city = City.objects.get(
                pk=city_id,
                state_id=state.pk,
            )
        except (
            State.DoesNotExist,
            City.DoesNotExist,
            ValueError,
            TypeError,
        ):
            return _json_error(
                "استان یا شهر انتخاب‌شده معتبر نیست."
            )

        quantities = {}

        try:
            for item in products:
                if not isinstance(item, dict):
                    return _json_error(
                        "ساختار یکی از ردیف‌های محصول معتبر نیست."
                    )

                product_id = int(item.get("product_id"))
                sale_type_id = int(item.get("sale_type_id"))
                quantity = int(_normalize_digits(item.get("qty")))

                if product_id <= 0 or sale_type_id <= 0:
                    return _json_error(
                        "محصول انتخاب‌شده معتبر نیست."
                    )

                if quantity < 1 or quantity > 1_000_000:
                    return _json_error(
                        "تعداد هر محصول باید بین ۱ تا ۱,۰۰۰,۰۰۰ باشد."
                    )

                key = (product_id, sale_type_id)
                quantities[key] = quantities.get(key, 0) + quantity

        except (TypeError, ValueError, AttributeError):
            return _json_error(
                "اطلاعات محصولات یا تعداد آن‌ها معتبر نیست."
            )

        if any(
            quantity > 1_000_000
            for quantity in quantities.values()
        ):
            return _json_error(
                "تعداد یکی از محصولات بیش از حد مجاز است."
            )

        customer_created = False

        try:
            with transaction.atomic():

                customer = (
                    CustomUser.objects
                    .select_for_update()
                    .filter(mobileNumber=mobile)
                    .first()
                )

                if customer is None:
                    if not first_name or not last_name:
                        return _json_error(
                            "این شماره هنوز حساب کاربری ندارد؛ "
                            "برای ساخت حساب جدید، نام و نام خانوادگی را وارد کنید."
                        )

                    if len(email) > 100:
                        return _json_error(
                            "ایمیل نباید بیشتر از ۱۰۰ کاراکتر باشد."
                        )

                    if email:
                        try:
                            validate_email(email)
                        except ValidationError:
                            return _json_error(
                                "ایمیل واردشده معتبر نیست."
                            )

                    customer = CustomUser.objects.create_user(
                        mobileNumber=mobile,
                        password=None,
                        name=first_name,
                        family=last_name,
                        email=email or None,
                    )

                    customer_created = True

                else:
                    changed_fields = []

                    if not customer.name and first_name:
                        customer.name = first_name
                        changed_fields.append("name")

                    if not customer.family and last_name:
                        customer.family = last_name
                        changed_fields.append("family")

                    if not customer.email and email:
                        if len(email) > 100:
                            return _json_error(
                                "ایمیل نباید بیشتر از ۱۰۰ کاراکتر باشد."
                            )

                        try:
                            validate_email(email)
                        except ValidationError:
                            return _json_error(
                                "ایمیل واردشده معتبر نیست."
                            )

                        customer.email = email
                        changed_fields.append("email")

                    if changed_fields:
                        customer.save(
                            update_fields=changed_fields
                        )

                address = (
                    UserAddress.objects
                    .filter(
                        user=customer,
                        state=state,
                        city=city,
                        addressDetail=address_detail,
                        postalCode=postal_code,
                    )
                    .order_by("-createdAt")
                    .first()
                )

                if address is None:
                    address = UserAddress.objects.create(
                        user=customer,
                        state=state,
                        city=city,
                        addressDetail=address_detail,
                        postalCode=postal_code,
                    )

                selected_sale_types = []

                for (product_id, sale_type_id), quantity in quantities.items():
                    sale_type = (
                        ProductSaleType.objects
                        .select_related("product", "product__brand")
                        .filter(
                            pk=sale_type_id,
                            product_id=product_id,
                            product__isActive=True,
                            isActive=True,
                        )
                        .first()
                    )

                    if sale_type is None:
                        raise ValueError(
                            "یکی از محصولات یا قیمت‌های انتخاب‌شده دیگر فعال نیست. "
                            "دوباره جستجو کنید."
                        )

                    price = (
                        sale_type.finalPrice
                        if sale_type.finalPrice is not None
                        else sale_type.price
                    )

                    if price is None or int(price) < 0:
                        raise ValueError(
                            "قیمت یکی از محصولات معتبر نیست."
                        )

                    type_label = dict(
                        sale_type._meta.get_field("typeSale").choices
                    ).get(
                        sale_type.typeSale,
                        "نوع فروش",
                    )

                    selected_sale_types.append((
                        sale_type,
                        quantity,
                        int(price),
                        sale_type.title or type_label,
                    ))

                order = Order.objects.create(
                    customer=customer,
                    address=address,
                    description=description or None,
                    status="pending",
                    discount=0,
                    isFinally=False,
                )

                for sale_type, quantity, price, option_title in selected_sale_types:
                    OrderDetail.objects.create(
                        order=order,
                        product=sale_type.product,
                        brand=sale_type.product.brand,
                        qty=quantity,
                        price=price,
                        selectedOptions=option_title,
                    )

        except ValueError as exc:
            return _json_error(str(exc))

        except ValidationError as exc:
            message = (
                "; ".join(exc.messages)
                if hasattr(exc, "messages")
                else str(exc)
            )
            return _json_error(message)

        except IntegrityError:
            return _json_error(
                "این شماره موبایل هم‌زمان در درخواست دیگری ثبت شده است. "
                "دوباره ثبت سفارش را بزنید؛ سیستم حساب موجود را پیدا می‌کند.",
                409,
            )

        except Exception:
            logger.exception("Manual order creation failed")

            return _json_error(
                "خطای غیرمنتظره هنگام ثبت سفارش رخ داد. "
                "اطلاعات سرور را بررسی کنید.",
                500,
            )

        _send_manual_order_created_sms(order)

        amount = int(order.get_order_total_price() / 10)

        if customer_created:
            message = (
                "حساب کاربری جدید ساخته شد و سفارش با موفقیت ثبت شد."
            )
        else:
            message = (
                "حساب قبلی مشتری شناسایی شد و سفارش روی همان حساب ثبت شد."
            )

        return JsonResponse({
            "success": True,
            "message": message,
            "customer_created": customer_created,
            "customer_id": str(customer.pk),
            "customer_name": (
                " ".join(
                    part for part in (customer.name, customer.family)
                    if part
                ).strip() or customer.mobileNumber
            ),
            "order_code": str(order.orderCode),
            "amount": amount,
            "amount_display": f"{amount:,}",
            "redirect_url": reverse(
                "order:order_detail2",
                args=[order.orderCode],
            ),
        }, status=201)


class OrderDetailView(LoginRequiredMixin, AdminRequiredMixin, View):

    template_name = "order_app/order_detail2.html"

    def get(self, request, order_code):
        order = get_object_or_404(
            Order.objects
            .select_related(
                "customer",
                "address__state",
                "address__city",
            )
            .prefetch_related(
                "details__product",
                "details__brand",
            ),
            orderCode=order_code,
        )

        products_list = []

        for detail in order.details.all():
            try:
                product_image = (
                    detail.product.mainImage.url
                    if detail.product.mainImage else None
                )
            except (ValueError, AttributeError):
                product_image = None

            products_list.append({
                "product_id": detail.product_id,
                "product_name": detail.product.title,
                "brand_name": (
                    detail.brand.title if detail.brand else "-"
                ),
                "quantity": detail.qty,
                "unit_price": detail.price,
                "unit_price_display": f"{detail.price:,}",
                "total_price": detail.getTotalPrice(),
                "total_price_display": f"{detail.getTotalPrice():,}",
                "selected_options": detail.selectedOptions or "-",
                "product_image": product_image,
            })

        address_info = {}

        if order.address_id:
            address_info = {
                "state": order.address.state.name,
                "city": order.address.city.name,
                "detail": order.address.addressDetail,
                "postal_code": order.address.postalCode or "-",
                "lat": str(order.address.lat) if order.address.lat else "-",
                "lng": str(order.address.lng) if order.address.lng else "-",
            }

        customer = order.customer
        subtotal = order.getTotalPrice()

        discount_amount = (
            (subtotal * order.discount) // 100
            if order.discount else 0
        )

        final_price = order.get_order_total_price() / 10

        context = {
            "order": order,
            "order_code": str(order.orderCode),
            "order_code_display": str(order.orderCode),
            "status_display": order.get_status_display(),
            "register_date_jalali": order.get_jalali_register_datetime(),
            "register_time": order.get_jalali_register_time(),
            "update_date_jalali": order.get_jalali_update_datetime(),
            "customer_name": (
                " ".join(
                    part for part in (customer.name, customer.family)
                    if part
                ) or customer.mobileNumber
            ),
            "customer_first_name": customer.name or "-",
            "customer_last_name": customer.family or "-",
            "customer_mobile": customer.mobileNumber,
            "customer_mobile_display": customer.mobileNumber,
            "customer_email": customer.email or "-",
            "customer_gender": dict(CustomUser.GENDER_CHOICES).get(
                customer.gender,
                "نامشخص",
            ),
            "customer_birth_date": (
                customer.birth_date.strftime("%Y/%m/%d")
                if customer.birth_date else "-"
            ),
            "customer_created_at": _jalali_datetime(customer.createAt),
            "customer_is_active": customer.is_active,
            "products": products_list,
            "address": address_info,
            "customer_addresses": _customer_addresses(customer),
            "subtotal": subtotal,
            "subtotal_display": f"{subtotal:,}",
            "discount_percent": order.discount,
            "discount_amount": discount_amount,
            "discount_amount_display": f"{discount_amount:,}",
            "final_price": final_price,
            "final_price_display": f"{int(final_price):,}",
            "description": order.description or "-",
            "is_finally": order.isFinally,
            "STATUS_CHOICES": Order.STATUS_CHOICES,
        }

        return render(
            request,
            self.template_name,
            context,
        )

    def post(self, request, order_code):
        order = get_object_or_404(
            Order,
            orderCode=order_code,
        )

        new_status = request.POST.get("status")

        if new_status in dict(Order.STATUS_CHOICES):
            order.status = new_status
            order.save(
                update_fields=["status", "updateDate"]
            )

        return redirect(
            "order:order_detail2",
            order_code=order.orderCode,
        )

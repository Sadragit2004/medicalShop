"""ثبت فقط‌خواندنی فعالیت افزودن به سبد خرید برای مشاهده مدیر.

این داده‌ها صرفاً برای اطلاع مدیر از رفتار کاربران (دستگاه، زمان و محصول)
هستند و هیچ نقشی در سفارش‌ها، پرداخت، حسابداری یا موجودی ندارند.
سبد خرید همچنان فقط در سشن نگهداری می‌شود.
"""
import logging

from .models import CartActivity

logger = logging.getLogger(__name__)


def detect_device_type(user_agent):
    """تشخیص ساده نوع دستگاه از روی User-Agent: mobile / tablet / desktop / other"""
    ua = (user_agent or "").lower()
    if not ua:
        return "other"

    if (
        "ipad" in ua
        or "tablet" in ua
        or "playbook" in ua
        or "silk" in ua
        or "nexus 7" in ua
        or "nexus 9" in ua
        or "sm-t" in ua
        or ("android" in ua and "mobile" not in ua)
    ):
        return "tablet"

    mobile_keywords = (
        "mobile",
        "iphone",
        "ipod",
        "android",
        "windows phone",
        "blackberry",
        "opera mini",
        "opera mobi",
        "iemobile",
        "webos",
        "fennec",
    )
    if any(keyword in ua for keyword in mobile_keywords):
        return "mobile"

    desktop_keywords = (
        "windows nt",
        "macintosh",
        "mac os x",
        "x11",
        "linux",
        "cros",
    )
    if any(keyword in ua for keyword in desktop_keywords):
        return "desktop"

    return "other"


def get_client_ip(request):
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    ip = forwarded.split(",")[0].strip() if forwarded else (request.META.get("REMOTE_ADDR") or "").strip()
    return ip[:45]


def log_cart_activity(request, product, quantity=1, sale_type=1):
    """ثبت یک ردیف فعالیت سبد خرید. خطا در ثبت نباید مسیر خرید را خراب کند."""
    if product is None:
        return None

    try:
        user = request.user if getattr(request, "user", None) is not None and request.user.is_authenticated else None

        session_key = ""
        try:
            session = request.session
            if not session.session_key:
                session.save()
            session_key = session.session_key or ""
        except Exception:
            session_key = ""

        try:
            qty = max(1, int(quantity or 1))
        except (TypeError, ValueError):
            qty = 1

        try:
            sale_type_value = int(sale_type or 1)
        except (TypeError, ValueError):
            sale_type_value = 1

        user_agent = (request.META.get("HTTP_USER_AGENT") or "")[:400]

        return CartActivity.objects.create(
            user=user,
            session_key=session_key[:64],
            product=product,
            product_title=(product.title or "")[:255],
            quantity=qty,
            sale_type=sale_type_value,
            device_type=detect_device_type(user_agent),
            user_agent=user_agent,
            ip_address=get_client_ip(request),
        )
    except Exception:
        logger.exception("Failed to log cart activity")
        return None

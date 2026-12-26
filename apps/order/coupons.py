"""ابزارهای اعمال کوپن تخفیف روی سبد خرید و سفارش."""

from django.utils import timezone

from apps.discount.models import Copon


CART_COUPON_SESSION_KEY = "cart_coupon_id"

PERSIAN_DIGITS = "۰۱۲۳۴۵۶۷۸۹"
ARABIC_DIGITS = "٠١٢٣٤٥٦٧٨٩"


def normalize_coupon_code(value):
    """کد کوپن را برای مقایسه یکدست می‌کند (حروف بزرگ انگلیسی و ارقام لاتین)."""
    code = str(value or "").strip()

    for index, digit in enumerate(PERSIAN_DIGITS):
        code = code.replace(digit, str(index))

    for index, digit in enumerate(ARABIC_DIGITS):
        code = code.replace(digit, str(index))

    return code.upper()


def validate_coupon_for_user(coupon, user, now=None):
    """اعتبار کوپن را برای کاربر بررسی می‌کند و در صورت خطا ValueError می‌دهد."""
    now = now or timezone.now()

    if (
        not user
        or not getattr(user, "is_authenticated", False)
    ):
        raise ValueError("برای استفاده از کد تخفیف ابتدا وارد حساب کاربری شوید.")

    if coupon.user_id:
        if str(coupon.user_id) != str(user.id):
            raise ValueError("این کد تخفیف برای حساب کاربری شما تعریف نشده است.")

    if not coupon.isActive:
        raise ValueError("این کد تخفیف غیرفعال است.")

    if coupon.startDate and now < coupon.startDate:
        raise ValueError("زمان استفاده از این کد تخفیف هنوز فرا نرسیده است.")

    if coupon.endDate and now > coupon.endDate:
        raise ValueError("این کد تخفیف منقضی شده است.")

    try:
        discount = int(coupon.discount)
    except (TypeError, ValueError):
        discount = 0

    if discount <= 0 or discount > 100:
        raise ValueError("درصد تخفیف این کوپن معتبر نیست.")

    return coupon


def get_coupon_by_code(code):
    code = normalize_coupon_code(code)

    if not code:
        raise ValueError("لطفاً کد تخفیف را وارد کنید.")

    coupon = Copon.objects.filter(copon__iexact=code).first()

    if not coupon:
        raise ValueError("کد تخفیف معتبر نیست.")

    return coupon


def get_applied_coupon(request, pop_invalid=True):
    """کوپن ذخیره‌شده در نشست را برمی‌گرداند؛ اگر دیگر معتبر نباشد آن را پاک می‌کند."""
    coupon_id = request.session.get(CART_COUPON_SESSION_KEY)

    if not coupon_id:
        return None

    coupon = Copon.objects.filter(id=coupon_id).first()

    try:
        if not coupon:
            raise ValueError("کوپن انتخاب‌شده دیگر در دسترس نیست.")

        validate_coupon_for_user(coupon, request.user)
        return coupon

    except ValueError:
        if pop_invalid:
            request.session.pop(CART_COUPON_SESSION_KEY, None)
            request.session.modified = True

        return None


def get_coupon_for_order(request):
    """کوپن نشست را برای ثبت سفارش به‌صورت سخت‌گیرانه بررسی می‌کند."""
    coupon_id = request.session.get(CART_COUPON_SESSION_KEY)

    if not coupon_id:
        return None

    coupon = Copon.objects.filter(id=coupon_id).first()

    if not coupon:
        request.session.pop(CART_COUPON_SESSION_KEY, None)
        request.session.modified = True
        raise ValueError("کوپن انتخاب‌شده دیگر معتبر نیست. لطفاً دوباره آن را اعمال کنید.")

    try:
        validate_coupon_for_user(coupon, request.user)
    except ValueError as exc:
        request.session.pop(CART_COUPON_SESSION_KEY, None)
        request.session.modified = True
        raise ValueError(str(exc))

    return coupon


def clear_applied_coupon(request):
    request.session.pop(CART_COUPON_SESSION_KEY, None)
    request.session.modified = True

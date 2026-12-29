from decimal import Decimal, ROUND_HALF_UP
from math import asin, cos, radians, sin, sqrt
import uuid

import jdatetime
import utils
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone

from apps.product.models import Product, Brand
from apps.user.models.user import CustomUser


class State(models.Model):
    name = models.CharField(max_length=100, unique=True, verbose_name="نام استان")
    center = models.CharField(max_length=100, verbose_name="مرکز استان", blank=True, null=True)
    lat = models.DecimalField(max_digits=9, decimal_places=6, verbose_name="عرض جغرافیایی", blank=True, null=True)
    lng = models.DecimalField(max_digits=9, decimal_places=6, verbose_name="طول جغرافیایی", blank=True, null=True)
    externalId = models.UUIDField(
        unique=True,
        default=uuid.uuid4,
        verbose_name="آیدی API",
        help_text="شناسه استان در API خارجی",
    )

    class Meta:
        verbose_name = "استان"
        verbose_name_plural = "استان‌ها"
        ordering = ["name"]

    def __str__(self):
        return self.name


class City(models.Model):
    state = models.ForeignKey(State, on_delete=models.CASCADE, related_name="cities", verbose_name="استان")
    name = models.CharField(max_length=100, verbose_name="نام شهر")
    lat = models.DecimalField(max_digits=9, decimal_places=6, verbose_name="عرض جغرافیایی", blank=True, null=True)
    lng = models.DecimalField(max_digits=9, decimal_places=6, verbose_name="طول جغرافیایی", blank=True, null=True)
    externalId = models.UUIDField(
        unique=True,
        default=uuid.uuid4,
        verbose_name="آیدی API",
        help_text="شناسه شهر در API خارجی",
    )

    class Meta:
        verbose_name = "شهر"
        verbose_name_plural = "شهرها"
        ordering = ["name"]
        unique_together = ("state", "name")

    def __str__(self):
        return f"{self.name} ({self.state.name})"


class UserAddress(models.Model):
    user = models.ForeignKey(CustomUser, on_delete=models.CASCADE, related_name="addresses", verbose_name="کاربر")
    state = models.ForeignKey(State, on_delete=models.PROTECT, verbose_name="استان")
    city = models.ForeignKey(City, on_delete=models.PROTECT, verbose_name="شهر")
    addressDetail = models.TextField(verbose_name="آدرس دقیق")
    postalCode = models.CharField(max_length=20, verbose_name="کد پستی", blank=True, null=True)
    lat = models.DecimalField(max_digits=9, decimal_places=6, verbose_name="عرض جغرافیایی", blank=True, null=True)
    lng = models.DecimalField(max_digits=9, decimal_places=6, verbose_name="طول جغرافیایی", blank=True, null=True)
    createdAt = models.DateTimeField(auto_now_add=True, verbose_name="تاریخ ثبت")

    class Meta:
        verbose_name = "آدرس کاربر"
        verbose_name_plural = "آدرس‌های کاربران"
        ordering = ["-createdAt"]

    def __str__(self):
        return f"{self.user} - {self.city.name}"

    def fullAddress(self):
        return f"{self.state.name}، {self.city.name}، {self.addressDetail}"

    def coordinates(self):
        return self.lat or self.city.lat, self.lng or self.city.lng


class Logistics(models.Model):
    """A shipping company/carrier such as Chapar, Tipax or Post."""

    name = models.CharField(max_length=150, verbose_name="شرکت حمل‌ونقل")
    title = models.CharField(
        max_length=200,
        blank=True,
        verbose_name="عنوان نمایشی",
        help_text="اگر خالی باشد، برای لجستیک شهری یا استانی به‌صورت خودکار «حمل و نقل مخصوص ...» تنظیم می‌شود و مدیر می‌تواند آن را تغییر دهد.",
    )
    description = models.TextField(blank=True, null=True, verbose_name="توضیحات")

    # Optional service area: both empty means the carrier serves every destination.
    state = models.ForeignKey(
        State,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="logistics",
        verbose_name="استان (اختیاری)",
    )
    city = models.ForeignKey(
        City,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="logistics",
        verbose_name="شهر (اختیاری)",
    )

    # Weight range of the whole order in kilograms; empty bound means unlimited.
    min_weight_kg = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0"))],
        verbose_name="حداقل وزن سفارش (کیلوگرم)",
    )
    max_weight_kg = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0"))],
        verbose_name="حداکثر وزن سفارش (کیلوگرم)",
    )

    # Each carrier independently declares which customer-facing methods it supports.
    supports_free = models.BooleanField(default=False, verbose_name="پشتیبانی از ارسال رایگان")
    supports_cod = models.BooleanField(default=False, verbose_name="پشتیبانی از پس‌کرایه")
    supports_calculated = models.BooleanField(default=False, verbose_name="پشتیبانی از محاسبه هزینه ارسال")

    # These amounts are in Toman and are used only for the calculated method.
    base_price = models.PositiveBigIntegerField(default=0, verbose_name="قیمت پایه (تومان)")
    price_per_km = models.PositiveBigIntegerField(default=0, verbose_name="هزینه هر کیلومتر (تومان)")

    origin_lat = models.DecimalField(max_digits=9, decimal_places=6, verbose_name="عرض جغرافیایی مبدأ", null=True, blank=True)
    origin_lng = models.DecimalField(max_digits=9, decimal_places=6, verbose_name="طول جغرافیایی مبدأ", null=True, blank=True)

    is_active = models.BooleanField(default=True, verbose_name="فعال")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="تاریخ ایجاد")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="تاریخ بروزرسانی")

    class Meta:
        verbose_name = "شرکت حمل‌ونقل"
        verbose_name_plural = "شرکت‌های حمل‌ونقل"
        ordering = ["name"]

    def __str__(self):
        return self.name

    @staticmethod
    def _build_auto_title(state_id, city_id):
        if city_id:
            city_name = (
                City.objects.filter(pk=city_id)
                .values_list("name", flat=True)
                .first()
            )
            if city_name:
                return f"حمل و نقل مخصوص {city_name}"

        if state_id:
            state_name = (
                State.objects.filter(pk=state_id)
                .values_list("name", flat=True)
                .first()
            )
            if state_name:
                return f"حمل و نقل مخصوص {state_name}"

        return ""

    @property
    def display_title(self):
        return (self.title or "").strip() or self.name

    def clean(self):
        errors = {}

        city_state_id = None
        if self.city_id:
            city_state_id = (
                City.objects.filter(pk=self.city_id)
                .values_list("state_id", flat=True)
                .first()
            )
            if city_state_id and not self.state_id:
                self.state_id = city_state_id

        if (
            self.state_id
            and city_state_id
            and city_state_id != self.state_id
        ):
            errors["city"] = "شهر انتخاب‌شده متعلق به این استان نیست."

        if (
            self.min_weight_kg is not None
            and self.max_weight_kg is not None
            and self.min_weight_kg > self.max_weight_kg
        ):
            errors["max_weight_kg"] = (
                "حداکثر وزن نباید کمتر از حداقل وزن باشد."
            )

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if self.city_id:
            city_state_id = (
                City.objects.filter(pk=self.city_id)
                .values_list("state_id", flat=True)
                .first()
            )
            if city_state_id:
                self.state_id = city_state_id

        old = None
        if self.pk:
            old = (
                Logistics.objects.filter(pk=self.pk)
                .values("title", "state_id", "city_id")
                .first()
            )

        manual_title = (self.title or "").strip()
        new_auto_title = self._build_auto_title(
            self.state_id,
            self.city_id,
        )

        if old:
            old_auto_title = self._build_auto_title(
                old["state_id"],
                old["city_id"],
            )
            title_is_auto = bool(old_auto_title) and manual_title == old_auto_title

            if not manual_title or title_is_auto:
                self.title = new_auto_title
            else:
                self.title = manual_title
        else:
            self.title = manual_title or new_auto_title

        super().save(*args, **kwargs)

    def supports_mode(self, mode):
        return {
            "free": self.supports_free,
            "cod": self.supports_cod,
            "calculated": self.supports_calculated,
        }.get(mode, False)

    def calculate_distance(self, destination_lat, destination_lng):
        if self.origin_lat is None or self.origin_lng is None:
            raise ValueError("مختصات مبدأ این شرکت حمل‌ونقل ثبت نشده است.")
        if destination_lat is None or destination_lng is None:
            raise ValueError("مختصات شهر مقصد ثبت نشده است.")

        lat1 = radians(float(self.origin_lat))
        lng1 = radians(float(self.origin_lng))
        lat2 = radians(float(destination_lat))
        lng2 = radians(float(destination_lng))
        lat_diff = lat2 - lat1
        lng_diff = lng2 - lng1

        a = (
            sin(lat_diff / 2) ** 2
            + cos(lat1) * cos(lat2) * sin(lng_diff / 2) ** 2
        )
        a = max(0.0, min(1.0, a))
        distance = 6371 * 2 * asin(sqrt(a))

        return Decimal(str(distance)).quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP,
        )

    def calculate_cost(self, destination_lat, destination_lng):
        if not self.supports_calculated:
            raise ValueError("این شرکت امکان محاسبه آنلاین هزینه ارسال را ندارد.")

        distance = self.calculate_distance(destination_lat, destination_lng)
        cost = Decimal(self.base_price) + distance * Decimal(self.price_per_km)
        cost = cost.quantize(Decimal("1"), rounding=ROUND_HALF_UP)

        return {
            "distance": distance,
            "base_price": self.base_price,
            "price_per_km": self.price_per_km,
            "shipping_cost": int(cost),
        }


class Order(models.Model):
    STATUS_CHOICES = (
        ("pending", "در انتظار پرداخت"),
        ("processing", "در حال پردازش"),
        ("paid", "پرداخت شده"),
        ("shipped", "ارسال شده"),
        ("delivered", "تحویل داده شده"),
        ("canceled", "لغو شده"),
    )

    # This field is the selected payment/delivery mode offered by the carrier.
    LOGISTICS_TYPE_CHOICES = (
        ("free", "ارسال رایگان"),
        ("cod", "پس‌کرایه"),
        ("calculated", "پرداخت هزینه محاسبه‌شده هنگام سفارش"),
    )

    customer = models.ForeignKey(
        CustomUser,
        on_delete=models.CASCADE,
        related_name="orders",
        verbose_name="مشتری",
    )
    address = models.ForeignKey(
        UserAddress,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="orders",
        verbose_name="آدرس سفارش",
    )

    recipient_first_name = models.CharField(max_length=100, blank=True, verbose_name="نام گیرنده")
    recipient_last_name = models.CharField(max_length=100, blank=True, verbose_name="نام خانوادگی گیرنده")
    recipient_phone = models.CharField(max_length=30, blank=True, verbose_name="شماره تماس گیرنده")

    orderCode = models.UUIDField(unique=True, default=uuid.uuid4, editable=False, verbose_name="کد سفارش")
    registerDate = models.DateTimeField(default=timezone.now, verbose_name="تاریخ ثبت")
    updateDate = models.DateTimeField(auto_now=True, verbose_name="تاریخ ویرایش")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending", verbose_name="وضعیت سفارش")
    description = models.TextField(null=True, blank=True, verbose_name="توضیحات")
    discount = models.PositiveIntegerField(default=0, verbose_name="تخفیف (%)")
    coupon = models.ForeignKey(
        "discount.Copon",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="orders",
        verbose_name="کوپن تخفیف",
    )
    smscode = models.CharField(max_length=100, null=True, blank=True, verbose_name="کد پیامک")
    isFinally = models.BooleanField(default=False, verbose_name="پرداخت نهایی شده")

    logistics_type = models.CharField(
        max_length=20,
        choices=LOGISTICS_TYPE_CHOICES,
        default="free",
        verbose_name="روش پرداخت هزینه ارسال",
    )
    logistics = models.ForeignKey(
        Logistics,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="orders",
        verbose_name="شرکت حمل‌ونقل انتخاب‌شده",
    )

    shipping_cost = models.PositiveBigIntegerField(default=0, verbose_name="هزینه ارسال آنلاین (تومان)")
    logistics_base_price = models.PositiveBigIntegerField(default=0, verbose_name="قیمت پایه لجستیک (تومان)")
    logistics_distance_km = models.DecimalField(max_digits=10, decimal_places=2, default=0, verbose_name="مسافت ارسال (کیلومتر)")
    logistics_origin_lat = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True, verbose_name="عرض مبدأ سفارش")
    logistics_origin_lng = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True, verbose_name="طول مبدأ سفارش")
    logistics_destination_lat = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True, verbose_name="عرض مقصد سفارش")
    logistics_destination_lng = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True, verbose_name="طول مقصد سفارش")

    _original_status = None

    def __str__(self):
        return f"سفارش {self.orderCode}"

    def getTotalPrice(self):
        return sum(item.price * item.qty for item in self.details.all())

    def getFinalPrice(self):
        total = self.getTotalPrice()
        if self.discount:
            total -= (total * self.discount) // 100
        return total

    def get_order_total_price(self):
        """Return product amount in Rial, preserving the project's tax calculation."""
        total = self.getTotalPrice()
        final_price, tax = utils.price_by_delivery_tax(total, self.discount)
        return int(Decimal(str(final_price * 10)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))

    def get_payment_amount_rial(self):
        product_amount_rial = self.get_order_total_price()
        online_shipping_toman = self.shipping_cost if self.logistics_type == "calculated" else 0
        return int(product_amount_rial + (online_shipping_toman * 10))

    def calculateShippingCost(self, save=True):
        if not self.logistics:
            raise ValueError("ابتدا شرکت حمل‌ونقل را انتخاب کنید.")
        if not self.logistics.is_active:
            raise ValueError("شرکت حمل‌ونقل انتخاب‌شده غیرفعال است.")
        if not self.logistics.supports_mode(self.logistics_type):
            raise ValueError("این شرکت حمل‌ونقل روش انتخاب‌شده را ارائه نمی‌دهد.")

        if self.logistics_type in ("free", "cod"):
            # COD freight is collected by the carrier at delivery, not by the payment gateway.
            self.shipping_cost = 0
            self.logistics_base_price = 0
            self.logistics_distance_km = 0
            self.logistics_origin_lat = None
            self.logistics_origin_lng = None
            self.logistics_destination_lat = None
            self.logistics_destination_lng = None

        elif self.logistics_type == "calculated":
            if not self.address_id:
                raise ValueError("آدرس مقصد سفارش ثبت نشده است.")

            destination_lat, destination_lng = self.address.coordinates()
            result = self.logistics.calculate_cost(destination_lat, destination_lng)

            self.shipping_cost = result["shipping_cost"]
            self.logistics_base_price = result["base_price"]
            self.logistics_distance_km = result["distance"]
            self.logistics_origin_lat = self.logistics.origin_lat
            self.logistics_origin_lng = self.logistics.origin_lng
            self.logistics_destination_lat = destination_lat
            self.logistics_destination_lng = destination_lng

        else:
            raise ValueError("روش ارسال سفارش معتبر نیست.")

        if save and self.pk:
            self.save(update_fields=[
                "shipping_cost",
                "logistics_base_price",
                "logistics_distance_km",
                "logistics_origin_lat",
                "logistics_origin_lng",
                "logistics_destination_lat",
                "logistics_destination_lng",
                "updateDate",
            ])

        return self.shipping_cost

    def getPayablePrice(self):
        return self.getFinalPrice() + self.shipping_cost

    def getShippingPaymentType(self):
        if self.logistics_type == "free":
            return "ارسال رایگان"
        if self.logistics_type == "cod":
            return "هزینه ارسال هنگام تحویل از طریق شرکت حمل‌ونقل دریافت می‌شود"
        return "هزینه ارسال همراه مبلغ سفارش پرداخت می‌شود"

    def _to_naive_datetime(self, dt):
        if dt is None:
            return None
        if getattr(dt, "tzinfo", None) is not None:
            return dt.astimezone(timezone.get_current_timezone()).replace(tzinfo=None)
        return dt

    def get_jalali_register_date(self):
        if not self.registerDate:
            return "-"
        dt = self._to_naive_datetime(self.registerDate)
        return jdatetime.datetime.fromgregorian(datetime=dt).strftime("%Y/%m/%d")

    def get_jalali_register_time(self):
        if not self.registerDate:
            return "-"
        return self._to_naive_datetime(self.registerDate).strftime("%H:%M")

    def get_jalali_register_datetime(self):
        if not self.registerDate:
            return "-"
        dt = self._to_naive_datetime(self.registerDate)
        return jdatetime.datetime.fromgregorian(datetime=dt).strftime("%Y/%m/%d %H:%M")

    def get_jalali_register_with_month_name(self):
        if not self.registerDate:
            return "-"
        dt = self._to_naive_datetime(self.registerDate)
        jalali = jdatetime.datetime.fromgregorian(datetime=dt)
        month_names = [
            "فروردین", "اردیبهشت", "خرداد", "تیر",
            "مرداد", "شهریور", "مهر", "آبان",
            "آذر", "دی", "بهمن", "اسفند",
        ]
        return f"{jalali.strftime('%Y/%m/%d')} {month_names[jalali.month - 1]} {jalali.strftime('%H:%M')}"

    def get_jalali_update_date(self):
        if not self.updateDate:
            return "-"
        dt = self._to_naive_datetime(self.updateDate)
        return jdatetime.datetime.fromgregorian(datetime=dt).strftime("%Y/%m/%d")

    def get_jalali_update_datetime(self):
        if not self.updateDate:
            return "-"
        dt = self._to_naive_datetime(self.updateDate)
        return jdatetime.datetime.fromgregorian(datetime=dt).strftime("%Y/%m/%d %H:%M")

    class Meta:
        verbose_name = "سفارش"
        verbose_name_plural = "سفارش‌ها"
        ordering = ["-registerDate"]


class OrderDetail(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="details", verbose_name="سفارش")
    product = models.ForeignKey("product.Product", on_delete=models.CASCADE, related_name="orderItems", verbose_name="محصول")
    brand = models.ForeignKey("product.Brand", on_delete=models.SET_NULL, null=True, blank=True, verbose_name="برند")
    qty = models.PositiveIntegerField(default=1, verbose_name="تعداد")
    price = models.PositiveIntegerField(verbose_name="قیمت واحد")
    selectedOptions = models.CharField(max_length=255, null=True, blank=True, verbose_name="ویژگی‌های انتخابی")

    def __str__(self):
        return f"{self.order.orderCode} | {self.product} × {self.qty}"

    def getTotalPrice(self):
        return self.qty * self.price

    class Meta:
        verbose_name = "جزئیات سفارش"
        verbose_name_plural = "جزئیات سفارش‌ها"


class CartActivity(models.Model):
    """فقط برای مشاهده مدیر: ثبت رویداد افزودن محصول به سبد خرید (سشن)؛
    به سفارش، حسابداری، موجودی یا پرداخت هیچ ارتباطی ندارد.
    """

    DEVICE_CHOICES = (
        ("mobile", "موبایل"),
        ("tablet", "تبلت"),
        ("desktop", "کامپیوتر"),
        ("other", "سایر"),
    )

    user = models.ForeignKey(
        CustomUser,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="cart_activities",
        verbose_name="کاربر",
    )
    session_key = models.CharField(max_length=64, blank=True, default="", verbose_name="کلید نشست")
    product = models.ForeignKey(
        Product,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="cart_activities",
        verbose_name="محصول",
    )
    product_title = models.CharField(max_length=255, verbose_name="نام محصول")
    quantity = models.PositiveIntegerField(default=1, verbose_name="تعداد")
    sale_type = models.PositiveSmallIntegerField(default=1, verbose_name="نوع فروش")
    device_type = models.CharField(max_length=10, choices=DEVICE_CHOICES, default="other", verbose_name="دستگاه")
    user_agent = models.CharField(max_length=400, blank=True, default="", verbose_name="مرورگر / دستگاه")
    ip_address = models.CharField(max_length=45, blank=True, default="", verbose_name="آی‌پی")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True, verbose_name="زمان افزودن")

    class Meta:
        verbose_name = "فعالیت سبد خرید"
        verbose_name_plural = "فعالیت‌های سبد خرید"
        ordering = ["-created_at"]

    def __str__(self):
        who = self.user.mobileNumber if self.user else "مهمان"
        return f"{who} | {self.product_title} × {self.quantity} | {self.get_device_type_display()}"

    def get_sale_type_label(self):
        return {
            1: "تکی",
            2: "بسته / کارتن",
            3: "حداقل خرید",
        }.get(self.sale_type, "—")

    def get_jalali_datetime(self):
        if not self.created_at:
            return "-"
        dt = self.created_at
        if getattr(dt, "tzinfo", None) is not None:
            dt = dt.astimezone(timezone.get_current_timezone()).replace(tzinfo=None)
        return jdatetime.datetime.fromgregorian(datetime=dt).strftime("%Y/%m/%d %H:%M")

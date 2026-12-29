from django.contrib import admin, messages
from django import forms
from django.db.models import Q

from .models import (
    State,
    City,
    UserAddress,
    Logistics,
    Order,
    OrderDetail,
    CartActivity,
)


class OrderDetailInline(admin.TabularInline):
    model = OrderDetail
    extra = 0
    fields = (
        "product",
        "brand",
        "qty",
        "price",
        "selectedOptions",
    )
    autocomplete_fields = ("product", "brand")
    show_change_link = True


class LogisticsAdminForm(forms.ModelForm):
    class Meta:
        model = Logistics
        fields = "__all__"


@admin.register(Logistics)
class LogisticsAdmin(admin.ModelAdmin):
    form = LogisticsAdminForm

    list_display = (
        "name",
        "title",
        "state",
        "city",
        "weight_range",
        "shipping_methods",
        "base_price",
        "price_per_km",
        "is_active",
        "updated_at",
    )

    list_filter = (
        "is_active",
        "state",
        "city",
        "supports_free",
        "supports_cod",
        "supports_calculated",
    )

    search_fields = ("name", "title", "description", "state__name", "city__name")

    autocomplete_fields = ("state", "city")

    readonly_fields = (
        "created_at",
        "updated_at",
    )

    fieldsets = (
        ("اطلاعات شرکت حمل‌ونقل", {
            "fields": (
                "name",
                "title",
                "description",
                "is_active",
            )
        }),
        ("محدوده جغرافیایی سرویس (اختیاری)", {
            "description": "اگر استانی یا شهری انتخاب شود، این لجستیک فقط برای سفارش‌های همان منطقه پیشنهاد و قابل انتخاب می‌شود. خالی بودن هر دو یعنی در همه مناطق قابل استفاده است. در صورت انتخاب شهر، عنوان به‌صورت خودکار «حمل و نقل مخصوص ...» تنظیم می‌شود و قابل ویرایش است.",
            "fields": (
                "state",
                "city",
            )
        }),
        ("محدوده وزن سفارش (کیلوگرم، اختیاری)", {
            "description": "وزن کل سفارش (مجموع وزن محصولات ضربدر تعداد) باید بین حداقل و حداکثر وزن باشد. خالی گذاشتن هر کدام یعنی بدون محدودیت از آن سمت.",
            "fields": (
                "min_weight_kg",
                "max_weight_kg",
            )
        }),
        ("روش‌های ارسال قابل ارائه به مشتری", {
            "description": "روش‌هایی را فعال کنید که مشتری هنگام ثبت سفارش بتواند انتخاب کند.",
            "fields": (
                "supports_free",
                "supports_cod",
                "supports_calculated",
            )
        }),
        ("تنظیمات محاسبه هزینه ارسال", {
            "fields": (
                "base_price",
                "price_per_km",
                "origin_lat",
                "origin_lng",
            )
        }),
        ("اطلاعات سیستمی", {
            "fields": (
                "created_at",
                "updated_at",
            ),
            "classes": ("collapse",),
        }),
    )

    def shipping_methods(self, obj):
        methods = []

        if obj.supports_free:
            methods.append("رایگان")

        if obj.supports_cod:
            methods.append("پس‌کرایه")

        if obj.supports_calculated:
            methods.append("محاسبه هزینه")

        return "، ".join(methods) if methods else "بدون روش ارسال"

    shipping_methods.short_description = "روش‌های ارسال"

    def weight_range(self, obj):
        if obj.min_weight_kg is None and obj.max_weight_kg is None:
            return "بدون محدودیت"

        minimum = (
            f"{obj.min_weight_kg:g}"
            if obj.min_weight_kg is not None
            else "بدون حداقل"
        )
        maximum = (
            f"{obj.max_weight_kg:g}"
            if obj.max_weight_kg is not None
            else "بدون حداکثر"
        )
        return f"{minimum} تا {maximum} کیلوگرم"

    weight_range.short_description = "محدوده وزن"


class OrderAdminForm(forms.ModelForm):
    class Meta:
        model = Order
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        logistics_field = self.fields.get("logistics")
        if logistics_field:
            logistics_field.queryset = Logistics.objects.filter(is_active=True)

        selected_logistics = None

        if self.instance and self.instance.pk:
            selected_logistics = self.instance.logistics

        if not selected_logistics:
            logistics_id = self.data.get("logistics") or self.initial.get("logistics")

            if logistics_id:
                try:
                    selected_logistics = Logistics.objects.get(
                        pk=logistics_id,
                        is_active=True,
                    )
                except (Logistics.DoesNotExist, ValueError):
                    selected_logistics = None

        if selected_logistics:
            allowed_modes = [
                mode
                for mode in Order.LOGISTICS_TYPE_CHOICES
                if selected_logistics.supports_mode(mode[0])
            ]

            self.fields["logistics_type"].choices = allowed_modes

        else:
            self.fields["logistics_type"].choices = Order.LOGISTICS_TYPE_CHOICES

    def clean(self):
        cleaned_data = super().clean()

        logistics = cleaned_data.get("logistics")
        logistics_type = cleaned_data.get("logistics_type")

        if logistics and not logistics.is_active:
            self.add_error("logistics", "این شرکت حمل‌ونقل غیرفعال است.")

        if logistics and logistics_type:
            if not logistics.supports_mode(logistics_type):
                self.add_error(
                    "logistics_type",
                    "روش انتخاب‌شده توسط این شرکت حمل‌ونقل ارائه نمی‌شود.",
                )

        return cleaned_data


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    form = OrderAdminForm

    list_display = (
        "orderCode",
        "customer",
        "status",
        "logistics",
        "get_shipping_type",
        "shipping_cost",
        "coupon",
        "discount",
        "isFinally",
        "get_jalali_register_datetime",
    )

    list_filter = (
        "status",
        "isFinally",
        "logistics",
        "logistics_type",
        "registerDate",
    )

    search_fields = (
        "orderCode",
        "customer__username",
        "customer__first_name",
        "customer__last_name",
        "recipient_first_name",
        "recipient_last_name",
        "recipient_phone",
    )

    readonly_fields = (
        "orderCode",
        "registerDate",
        "updateDate",
        "shipping_cost",
        "logistics_base_price",
        "logistics_distance_km",
        "logistics_origin_lat",
        "logistics_origin_lng",
        "logistics_destination_lat",
        "logistics_destination_lng",
        "get_jalali_register_datetime",
    )

    autocomplete_fields = (
        "customer",
        "address",
        "logistics",
    )

    inlines = (OrderDetailInline,)

    fieldsets = (
        ("اطلاعات سفارش", {
            "fields": (
                "orderCode",
                "customer",
                "status",
                "isFinally",
                "registerDate",
                "updateDate",
                "coupon",
                "discount",
                "description",
            )
        }),
        ("اطلاعات گیرنده", {
            "fields": (
                "recipient_first_name",
                "recipient_last_name",
                "recipient_phone",
                "address",
            )
        }),
        ("تنظیمات ارسال سفارش", {
            "fields": (
                "logistics",
                "logistics_type",
                "shipping_cost",
                "logistics_base_price",
                "logistics_distance_km",
            )
        }),
        ("مختصات محاسبه ارسال", {
            "fields": (
                "logistics_origin_lat",
                "logistics_origin_lng",
                "logistics_destination_lat",
                "logistics_destination_lng",
            ),
            "classes": ("collapse",),
        }),
        ("اطلاعات پیامک", {
            "fields": ("smscode",),
            "classes": ("collapse",),
        }),
    )

    def get_shipping_type(self, obj):
        return obj.getShippingPaymentType()

    get_shipping_type.short_description = "روش ارسال"

    def save_model(self, request, obj, form, change):
        if obj.logistics:
            try:
                obj.calculateShippingCost(save=False)
            except ValueError as exc:
                messages.error(request, str(exc))
                return

        super().save_model(request, obj, form, change)


@admin.register(OrderDetail)
class OrderDetailAdmin(admin.ModelAdmin):
    list_display = (
        "order",
        "product",
        "brand",
        "qty",
        "price",
        "getTotalPrice",
    )

    search_fields = (
        "order__orderCode",
        "product__title",
    )

    autocomplete_fields = (
        "order",
        "product",
        "brand",
    )


class CityInline(admin.TabularInline):
    model = City
    extra = 1
    fields = ("name", "lat", "lng", "externalId")


@admin.register(State)
class StateAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "center",
        "lat",
        "lng",
        "externalId",
    )

    search_fields = (
        "name",
        "center",
    )

    inlines = (CityInline,)


@admin.register(City)
class CityAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "state",
        "lat",
        "lng",
        "externalId",
    )

    list_filter = ("state",)

    search_fields = (
        "name",
        "state__name",
    )

    autocomplete_fields = ("state",)


@admin.register(UserAddress)
class UserAddressAdmin(admin.ModelAdmin):
    list_display = (
        "user",
        "state",
        "city",
        "postalCode",
        "createdAt",
    )

    list_filter = (
        "state",
        "city",
    )

    search_fields = (
        "user__username",
        "user__first_name",
        "user__last_name",
        "postalCode",
        "addressDetail",
    )

    autocomplete_fields = (
        "user",
        "state",
        "city",
    )


@admin.register(CartActivity)
class CartActivityAdmin(admin.ModelAdmin):
    list_display = (
        "created_at",
        "user",
        "product_title",
        "quantity",
        "sale_type",
        "device_type",
        "ip_address",
    )
    list_filter = ("device_type", "sale_type", "created_at")
    search_fields = ("product_title", "user__mobileNumber", "user__name", "user__family", "session_key")
    readonly_fields = (
        "user",
        "session_key",
        "product",
        "product_title",
        "quantity",
        "sale_type",
        "device_type",
        "user_agent",
        "ip_address",
        "created_at",
    )
    list_per_page = 50

    def has_add_permission(self, request):
        return False


from django.db.models.signals import post_save, post_init
from django.dispatch import receiver
from django.apps import apps

from apps.order.models import Order, OrderDetail
from apps.product.models import Product
from apps.peyment.models import Peyment

import utils


@receiver(post_init, sender=Order)
def store_original_status(sender, instance, **kwargs):
    """
    ذخیره وضعیت اولیه هنگام لود شدن آبجکت
    """
    instance._original_status = instance.status


@receiver(post_save, sender=Order)
def create_order_notifications(sender, instance, created, **kwargs):
    """
    ایجاد نوتیفیکیشن سفارش
    """
    Notification = apps.get_model('dashboard', 'Notification')

    icon_map = {
        'pending': 'clock',
        'processing': 'settings',
        'shipped': 'truck',
        'delivered': 'check-circle',
        'canceled': 'x-circle',
    }

    try:
        if created:
            # نوتیف ثبت سفارش
            Notification.objects.create(
                user=instance.customer,
                order=instance,
                title="سفارش جدید",
                message=f"سفارش شما با کد #{instance.orderCode} با موفقیت ثبت شد.",
                notification_type="order",
                icon="shopping-cart"
            )

        else:
            # نوتیف تغییر وضعیت
            if instance._original_status != instance.status:
                Notification.objects.create(
                    user=instance.customer,
                    order=instance,
                    title="تغییر وضعیت سفارش",
                    message=(
                        f"وضعیت سفارش #{instance.orderCode} "
                        f"از «{instance._original_status}» "
                        f"به «{instance.get_status_display()}» تغییر کرد."
                    ),
                    notification_type="order",
                    icon=icon_map.get(instance.status, "bell")
                )

                # آپدیت وضعیت قبلی
                instance._original_status = instance.status

    except Exception as e:
        print(f"Notification error: {e}")


@receiver(post_save, sender=Peyment)
def decrease_stock_on_successful_payment(sender, instance, created, **kwargs):
    """
    بعد از پرداخت موفق، موجودی محصولات رو کم کن.
    فقط یک بار این کار انجام بشه.
    """

    # فقط اگه پرداخت موفق بوده و نهایی شده
    if instance.isFinaly:

        order = instance.order

        # اگه قبلاً موجودی این سفارش کم شده بود، دوباره کم نکن
        if hasattr(order, 'stock_decreased') and order.stock_decreased:
            return

        # کم کردن موجودی از هر آیتم سفارش
        for detail in order.details.all():

            product = detail.product

            if product.stock >= detail.qty:
                product.stock -= detail.qty
                product.save()

            else:
                print(
                    f"⚠️ موجودی کافی نیست برای محصول "
                    f"{product.title} - سفارش {order.orderCode}"
                )

        # علامت بزن که موجودی کم شده بود
        order.stock_decreased = True

        # ======================== اطلاعات مشتری ========================

        user = order.customer

        first_name = (user.name or "").strip()
        last_name = (user.family or "").strip()

        # نام و نام خانوادگی یا هرکدام که موجود باشد
        fullname = " ".join(
            part for part in [first_name, last_name] if part
        )

        # اگر هیچ‌کدام وارد نشده بود، شماره موبایل جایگزین شود
        if not fullname:
            fullname = user.mobileNumber

        mobilenumber = user.mobileNumber
        order_uuid = str(order.orderCode)

        # ======================== ارسال پیامک به مشتری ========================

        # فقط در وضعیت‌هایی غیر از در حال بررسی پیامک ارسال شود
        if order.status != "pending":

            # تولید کد ۶ رقمی در صورت نداشتن کد قبلی
            if not order.smscode:
                order.smscode = str(utils.create_random_code(6))
                order.save(update_fields=['smscode'])

            # دریافت وضعیت فارسی مستقیماً از مدل سفارش
            order_status = order.get_status_display()

            # ارسال پیامک به مشتری
            utils.send_order_status_sms(
                number=mobilenumber,
                namecustomer=fullname,
                code=order_uuid,
                status=order_status,
                idorder=order.smscode,
            )

        # ======================== ارسال پیامک قبلی مدیران ========================

        # شماره‌های هدف
        target_numbers = [
            '09309087909',
            '09149308005',
            '09140917401'
        ]

        # ارسال دو بار پیامک متفاوت به هر شماره
        for number in target_numbers:

            # بار اول
            utils.sendVerfiryOrder(
                number=number,
                fullname=fullname,
                orderid=order_uuid,
                mobilenumber=mobilenumber,
            )

            # بار دوم با تغییر
            utils.sendVerfiryOrder(
                number=number,
                fullname=f"{fullname}",
                orderid=f"0",
                mobilenumber=mobilenumber,
            )


@receiver(post_save, sender=Order)
def prevent_double_stock_decrease(sender, instance, created, **kwargs):
    """
    هر سفارشی که ساخته می‌شه، یه attr موقت می‌گیره تا در سیگنال پرداخت
    بدونیم قبلاً موجودی کم شده یا نه.
    """

    if created:
        instance.stock_decreased = False

import logging

from django.apps import apps
from django.db.models.signals import post_init, post_save
from django.dispatch import receiver

from .models import Copon


logger = logging.getLogger(__name__)


@receiver(post_init, sender=Copon)
def remember_original_coupon_user(sender, instance, **kwargs):
    """نگه‌داشتن کاربر قبلی کوپن برای تشخیص تغییر مسئولیت کوپن."""
    instance._original_coupon_user_id = instance.user_id


@receiver(post_save, sender=Copon)
def notify_coupon_assigned_to_user(sender, instance, created, **kwargs):
    """وقتی کوپن برای یک مشتری تعریف (یا به مشتری دیگری منتقل) می‌شود، برای او اعلان بساز."""
    user_id = instance.user_id
    original_user_id = getattr(instance, "_original_coupon_user_id", None)

    if not user_id:
        return

    if not created and original_user_id == user_id:
        return

    try:
        Notification = apps.get_model("dashboard", "Notification")
        Notification.objects.create(
            user_id=user_id,
            copon=instance,
            title="کوپن تخفیف جدید",
            message=(
                f"کد تخفیف «{instance.copon}» با {instance.discount}٪ تخفیف "
                "برای حساب کاربری شما تعریف شد."
            ),
            notification_type="promotion",
            icon="tag",
        )
    except Exception:
        logger.exception("Could not create coupon notification for coupon %s", instance.pk)
    finally:
        instance._original_coupon_user_id = user_id

from django.shortcuts import render
import web.settings as sett
from apps.blog.views import get_latest_blogs
# Create your views here.




def media_admin(request):

    context = {
        'media_url':sett.MEDIA_URL
    }

    return context


def main(request):
    # دریافت پست‌های اخیر بلاگ برای صفحه اصلی
    latest_blogs = get_latest_blogs()[:6]

    # دریافت اسلایدرهای هدر فعال و غیر منقضی
    from .models import SliderSite
    from django.utils import timezone

    # فقط اسلایدرهایی که هم active هستن و هم تاریخ پایانشون از الان بزرگتره
    head_sliders = SliderSite.objects.filter(
        isActive=True,
        endData__gte=timezone.now()  # تاریخ پایان >= الان
    ).order_by('-registerData')

    print(f"DEBUG: Active and non-expired sliders: {head_sliders.count()}")

    context = {
        'media_url': sett.MEDIA_URL,
        'latest_blogs': latest_blogs,
        'head_sliders': head_sliders,
    }

    return render(request, 'main_app/main.html', context)


def mainSlider(request):
    # دریافت اسلایدرهای اصلی فعال که تاریخ آنها معتبر است
    from .models import SliderMain
    from django.utils import timezone

    sliders = SliderMain.objects.filter(
        isActive=True,
        registerData__lte=timezone.now(),
        endData__gte=timezone.now()
    ).order_by('-registerData')

    context = {
        'sliders': sliders,
        'media_url': sett.MEDIA_URL,
    }

    return render(request,'main_app/mainslider.html', context)


# --- Static pages ---
def about(request):
    return render(request, "main_app/about.html")


def contact(request):
    return render(request, "main_app/contact.html")


def faq(request):
    return render(request, "main_app/faq.html")



def law(request):

    return render(request,'main_app/law.html')



from django.db.models import Count, Q
from django.shortcuts import render

from apps.product.models import Category, Product

from django.db.models import Count, Q
from django.shortcuts import render
from django.urls import NoReverseMatch, reverse

# from .models import Category

# نام url صفحه‌ی محصولات یک دسته را اینجا بگذارید
CATEGORY_URL_NAME = "product:category_detail"


def _category_url(category):
    try:
        return reverse(CATEGORY_URL_NAME, kwargs={"slug": category.slug})
    except NoReverseMatch:
        return f"/products/?category={category.slug}"


def shop(request):
    categories = list(
        Category.objects
        .filter(isActive=True)
        .annotate(
            product_count=Count(
                "products",
                filter=Q(products__isActive=True),
                distinct=True,
            )
        )
        .filter(product_count__gt=0)          # فقط دسته‌هایی که محصول دارند
        .order_by("-product_count", "title")  # پرمحتواترین اول
    )

    for category in categories:
        category.url = _category_url(category)

    return render(request, "main_app/shop.html", {"categories": categories})


from django.http import JsonResponse
from django.views.decorators.http import require_GET
from .models import SettingShop

@require_GET
def get_is_call_status(request):

    setting = SettingShop.objects.first()
    context = {
        'is_call':setting.is_call
    }
    return context



@require_GET
def api_shop_about(request):
    """
    API دریافت فقط فیلد توضیحات (about_shop) فروشگاه
    """
    setting = SettingShop.objects.first()

    if not setting:
        return JsonResponse({
            "success": False,
            "message": "تنظیمات فروشگاه یافت نشد.",
            "data": None,
        }, status=404)

    return JsonResponse({
        "success": True,
        "message": "توضیحات فروشگاه با موفقیت دریافت شد.",
        "data": {
            "about_shop": setting.description2 or "",
        },
    }, status=200)




from django.http import HttpResponseGone

def gone_page(request, *args, **kwargs):
    return HttpResponseGone()




def shop_about(request):

    setting = SettingShop.objects.first()
    about = {
        "about_shop":setting.description2
    }

    return render(request,'main_app/shop_about.html',context=about)
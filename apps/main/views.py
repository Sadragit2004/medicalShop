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

from collections import defaultdict

from django.shortcuts import render
from django.urls import NoReverseMatch, reverse

# مدل‌ها را از جای خودشان import کنید:
# from .models import Category, Product

# نام url صفحه‌ی لیست محصولات یک دسته را اینجا بگذارید.
# اگر وجود نداشت، به‌صورت پیش‌فرض به ?category=<slug> می‌رود.
CATEGORY_URL_NAME = "product:category_detail"


def _category_url(category):
    try:
        return reverse(CATEGORY_URL_NAME, kwargs={"slug": category.slug})
    except NoReverseMatch:
        return f"/products/?category={category.slug}"


def shop(request):
    # ۱) همه‌ی دسته‌های فعال (یک کوئری)
    categories = list(
        Category.objects.filter(isActive=True).only(
            "id", "title", "slug", "image", "parent_id"
        )
    )
    category_ids = {c.id for c in categories}

    # ۲) رابطه‌ی محصول ↔ دسته فقط برای محصولات فعال (یک کوئری)
    #    به‌جای annotate/Count که فقط محصولاتِ مستقیمِ هر دسته را می‌شمرد.
    through = Product.category.through
    direct_products = defaultdict(set)
    rows = through.objects.filter(
        product__isActive=True,
        category_id__in=category_ids,
    ).values_list("category_id", "product_id")
    for category_id, product_id in rows:
        direct_products[category_id].add(product_id)

    # ۳) درخت دسته‌ها. اگر والد فعال نباشد، فرزند به‌عنوان ریشه در نظر گرفته می‌شود.
    children_map = defaultdict(list)
    for c in categories:
        parent_key = c.parent_id if c.parent_id in category_ids else None
        children_map[parent_key].append(c)

    # ۴) مجموعه‌ی «محصولات یکتا»ی هر دسته شامل همه‌ی زیردسته‌ها (با محافظ در برابر حلقه)
    subtree_cache = {}
    visiting = set()

    def subtree_products(category_id):
        if category_id in subtree_cache:
            return subtree_cache[category_id]
        if category_id in visiting:  # حلقه در داده‌ها
            return set()
        visiting.add(category_id)
        products = set(direct_products.get(category_id, ()))
        for child in children_map.get(category_id, ()):
            products |= subtree_products(child.id)
        visiting.discard(category_id)
        subtree_cache[category_id] = products
        return products

    def sort_key(c):
        return (-c.product_count, c.title)

    for c in categories:
        c.product_count = len(subtree_products(c.id))
        c.url = _category_url(c)

    # ۵) فقط دسته‌هایی که (مستقیم یا از طریق زیردسته) محصول دارند
    visible = [c for c in categories if c.product_count > 0]
    visible_ids = {c.id for c in visible}

    for c in visible:
        c.visible_children = sorted(
            (ch for ch in children_map.get(c.id, ()) if ch.id in visible_ids),
            key=sort_key,
        )

    roots = sorted(
        (c for c in children_map.get(None, ()) if c.id in visible_ids),
        key=sort_key,
    )

    # برای نوار نسبی «پرمحتوایی» کارت‌ها
    max_count = max((c.product_count for c in roots), default=1)
    for r in roots:
        r.share = round(r.product_count / max_count * 100)

    # ۶) پرمحتواترین‌ها: اولویت با دسته‌های دارای تصویر
    ranked = sorted(visible, key=sort_key)
    featured = [c for c in ranked if c.image][:10] or ranked[:10]

    # ۷) تعداد کل محصولات یکتا
    all_products = set()
    for r in roots:
        all_products |= subtree_products(r.id)

    context = {
        "featured": featured,
        "roots": roots,
        "total_categories": len(visible),
        "total_products": len(all_products),
    }
    return render(request, "main_app/shop.html", context)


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
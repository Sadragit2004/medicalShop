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


def shop(request):
    """Shop page: show categories that have products."""
    from django.db.models import Count, Q
    from apps.product.models import Category

    categories_qs = (
        Category.objects.filter(isActive=True)
        .annotate(
            active_product_count=Count(
                'products',
                filter=Q(products__isActive=True),
                distinct=True,
            )
        )
        .filter(active_product_count__gt=0)
        .select_related('parent')
        .order_by('-active_product_count', 'title')
    )

    top_categories = list(categories_qs[:12])

    all_cats = list(categories_qs)
    by_id = {c.id: c for c in all_cats}
    children_map = {}
    for c in all_cats:
        children_map.setdefault(c.parent_id, []).append(c)

    def collect_descendants(parent_id, _seen=None):
        # flatten all descendants so deep trees remain discoverable
        if _seen is None:
            _seen = set()
        result = []
        for child in children_map.get(parent_id, []):
            if child.id in _seen:
                continue
            _seen.add(child.id)
            result.append(child)
            result.extend(collect_descendants(child.id, _seen))
        return result

    roots = list(children_map.get(None, []))

    # Orphan heads: categories whose parent is not in the active-with-products set
    orphan_buckets = {}
    for c in all_cats:
        if c.parent_id is not None and c.parent_id not in by_id:
            orphan_buckets.setdefault(c.parent_id, []).append(c)

    orphan_groups = []
    if orphan_buckets:
        from apps.product.models import Category as Cat
        parent_map = {p.id: p for p in Cat.objects.filter(id__in=set(orphan_buckets.keys()))}
        for pid, items in orphan_buckets.items():
            par = parent_map.get(pid)
            flat = []
            seen_local = set()
            for it in items:
                if it.id in seen_local:
                    continue
                seen_local.add(it.id)
                flat.append(it)
                for d in collect_descendants(it.id):
                    if d.id in seen_local:
                        continue
                    seen_local.add(d.id)
                    flat.append(d)
            orphan_groups.append({
                'title': par.title if par else '???? ????‌????‌??',
                'slug': par.slug if par else '',
                'image': par.image if par else None,
                'children': sorted(flat, key=lambda x: (-x.active_product_count, x.title)),
                'total': sum(i.active_product_count for i in flat),
            })
        orphan_groups.sort(key=lambda x: (-x['total'], x['title']))

    for r in roots:
        desc = collect_descendants(r.id)
        # unique
        seen_local = set()
        uniq = []
        for it in desc:
            if it.id in seen_local:
                continue
            seen_local.add(it.id)
            uniq.append(it)
        r.shop_children = sorted(uniq, key=lambda x: (-x.active_product_count, x.title))

    roots.sort(key=lambda x: (-x.active_product_count, x.title))

    total_categories = len(all_cats)
    # unique active products across these categories
    from apps.product.models import Product
    total_products = Product.objects.filter(isActive=True, category__in=all_cats).distinct().count()

    context = {
        'top_categories': top_categories,
        'roots': roots,
        'orphan_groups': orphan_groups,
        'total_categories': total_categories,
        'total_products': total_products,
        'media_url': sett.MEDIA_URL,
    }
    return render(request, 'main_app/shop.html', context)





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
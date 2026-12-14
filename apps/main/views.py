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


def shop(request):
    categories_qs = (
        Category.objects
        .filter(isActive=True)
        .annotate(
            active_product_count=Count(
                "products",
                filter=Q(products__isActive=True),
                distinct=True,
            )
        )
        .filter(active_product_count__gt=0)
        .select_related("parent")
        .order_by("-active_product_count", "title")
    )

    all_categories = list(categories_qs)

    category_map = {category.id: category for category in all_categories}
    children_map = {}

    for category in all_categories:
        children_map.setdefault(category.parent_id, []).append(category)

    def collect_descendants(parent_id):
        result = []
        seen = set()
        stack = list(reversed(children_map.get(parent_id, [])))

        while stack:
            category = stack.pop()

            if category.id in seen:
                continue

            seen.add(category.id)
            result.append(category)

            children = children_map.get(category.id, [])
            stack.extend(reversed(children))

        return result

    roots = list(children_map.get(None, []))

    orphan_buckets = {}

    for category in all_categories:
        if (
            category.parent_id is not None
            and category.parent_id not in category_map
        ):
            orphan_buckets.setdefault(
                category.parent_id, []
            ).append(category)

    orphan_groups = []

    if orphan_buckets:
        parent_ids = set(orphan_buckets.keys())

        parents = Category.objects.filter(id__in=parent_ids).only(
            "id",
            "title",
            "slug",
            "image",
        )

        parent_map = {parent.id: parent for parent in parents}

        for parent_id, items in orphan_buckets.items():
            parent = parent_map.get(parent_id)

            flattened = []
            seen = set()

            for item in items:
                if item.id not in seen:
                    seen.add(item.id)
                    flattened.append(item)

                for descendant in collect_descendants(item.id):
                    if descendant.id in seen:
                        continue

                    seen.add(descendant.id)
                    flattened.append(descendant)

            flattened.sort(
                key=lambda item: (
                    -item.active_product_count,
                    item.title,
                )
            )

            orphan_groups.append({
                "title": parent.title if parent else "سایر دسته‌بندی‌ها",
                "slug": parent.slug if parent else "",
                "image": parent.image if parent else None,
                "children": flattened,
                "total": sum(
                    item.active_product_count
                    for item in flattened
                ),
            })

    for root in roots:
        descendants = collect_descendants(root.id)

        root.shop_children = sorted(
            descendants,
            key=lambda item: (
                -item.active_product_count,
                item.title,
            ),
        )

    roots.sort(
        key=lambda item: (
            -item.active_product_count,
            item.title,
        )
    )

    orphan_groups.sort(
        key=lambda item: (
            -item["total"],
            item["title"],
        )
    )

    top_categories = all_categories[:12]

    category_ids = [category.id for category in all_categories]

    total_products = (
        Product.objects.filter(
            isActive=True,
            category__in=category_ids,
        )
        .distinct()
        .count()
        if category_ids
        else 0
    )

    context = {
        "top_categories": top_categories,
        "roots": roots,
        "orphan_groups": orphan_groups,
        "total_categories": len(all_categories),
        "total_products": total_products,
    }

    return render(
        request,
        "main_app/shop.html",
        context,
    )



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
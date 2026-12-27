from django.shortcuts import render
from django.db.models import Min, Max, OuterRef, Subquery, F, Value, PositiveIntegerField, ExpressionWrapper
from django.db.models.functions import Coalesce, Floor
from datetime import timedelta
from django.utils import timezone
from django.shortcuts import get_object_or_404
from django.http import JsonResponse
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.views.decorators.csrf import csrf_exempt
from django.core.paginator import Paginator
from .models import Product,ProductFeature,ProductSaleType,ProductGallery,Comment,Rating,SaleType,Brand,Feature,FeatureValue
from .filters import ProductFilter
from apps.main.models import SettingShop

from apps.discount.models import DiscountBasket, DiscountDetail


# 1. محبوب‌ترین برندها

from django.core.cache import cache
from django.db.models import  Avg



POPULAR_BRANDS_CACHE_KEY = "product_app:popular_brands:v1"
POPULAR_BRANDS_CACHE_TIMEOUT = 60 * 60

RICH_CATEGORIES_CACHE_KEY = "product_app:rich_categories:v1"
RICH_CATEGORIES_CACHE_TIMEOUT = 60 * 60

LATEST_PRODUCTS_CACHE_KEY = "product_app:latest_products:v1"
LATEST_PRODUCTS_CACHE_TIMEOUT = 60 * 60


def popular_brands(request):
    brands = cache.get(POPULAR_BRANDS_CACHE_KEY)

    if brands is not None:
        print("comeeeeeeee")
    else:
        print("cache miss")

        brands = list(
            Brand.objects.filter(
                isActive=True
            ).annotate(
                product_count=Count(
                    "products",
                    filter=Q(products__isActive=True),
                    distinct=True,
                )
            ).filter(
                product_count__gt=0
            ).order_by(
                "-product_count"
            )[:10]
        )

        cache.set(
            POPULAR_BRANDS_CACHE_KEY,
            brands,
            POPULAR_BRANDS_CACHE_TIMEOUT,
        )

    return render(
        request,
        "product_app/brand/popular_brands.html",
        {"brands": brands},
    )


def rich_categories(request):
    categories = cache.get(RICH_CATEGORIES_CACHE_KEY)

    if categories is not None:
        print("comeeeeeeee")
    else:
        print("cache miss")

        categories = list(
            Category.objects.filter(
                isActive=True,
                is_mainpage=True,
            ).annotate(
                total_products=Count(
                    "products",
                    filter=Q(products__isActive=True),
                    distinct=True,
                )
            ).order_by(
                "-total_products"
            )[:10]
        )

        cache.set(
            RICH_CATEGORIES_CACHE_KEY,
            categories,
            RICH_CATEGORIES_CACHE_TIMEOUT,
        )

    return render(
        request,
        "product_app/category/popular_categories.html",
        {"categories": categories},
    )

def latest_products(request):
    product_list = cache.get(LATEST_PRODUCTS_CACHE_KEY)

    if product_list is not None:
        print("comeeeeeeee")
    else:
        print("cache miss")

        now = timezone.now()

        discount_subquery = DiscountBasket.objects.filter(
            isActive=True,
            startDate__lte=now,
            endDate__gte=now,
            discountOfBasket__product=OuterRef("pk"),
        ).order_by(
            "-discount"
        ).values(
            "discount"
        )[:1]

        products = (
            Product.objects.filter(
                isActive=True
            ).select_related(
                "brand",
                "typetitle",
            ).prefetch_related(
                "category",
                "saleTypes",
                "galleries",
            ).annotate(
                price=Subquery(
                    ProductSaleType.objects.filter(
                        product=OuterRef("pk"),
                        isActive=True,
                    ).order_by(
                        "price"
                    ).values(
                        "price"
                    )[:1],
                    output_field=PositiveIntegerField(),
                ),
                discount_percent=Subquery(
                    discount_subquery,
                    output_field=PositiveIntegerField(),
                ),
            ).annotate(
                final_price=ExpressionWrapper(
                    Floor(
                        F("price")
                        * (
                            Value(100)
                            - Coalesce(
                                F("discount_percent"),
                                Value(0),
                            )
                        )
                        / Value(100)
                    ),
                    output_field=PositiveIntegerField(),
                )
            ).order_by(
                "-createdAt"
            )[:12]
        )

        product_list = []

        for product in products:
            base_price = product.price or 0
            discount_percent = product.discount_percent or 0

            final_price = (
                product.final_price
                if product.price is not None
                else 0
            )

            main_image = (
                product.mainImage.url
                if product.mainImage
                else ""
            )

            gallery_image = next(
                (
                    gallery
                    for gallery in product.galleries.all()
                    if gallery.isActive and gallery.image
                ),
                None,
            )

            hover_image = (
                gallery_image.image.url
                if gallery_image
                else main_image
            )

            average_rating = Rating.objects.filter(
                product=product
            ).aggregate(
                avg=Avg("rating")
            )["avg"]

            comments_count = Comment.objects.filter(
                product=product,
                isActive=True,
            ).count()

            product_list.append({
                "id": product.id,
                "slug": product.slug,
                "title": product.title,
                "short_title": (
                    product.title[:40] + "..."
                    if len(product.title) > 40
                    else product.title
                ),
                "main_image": main_image,
                "hover_image": hover_image,
                "final_price": int(
                    final_price
                    if final_price is not None
                    else base_price
                ),
                "base_price": int(base_price),
                "discount_percentage": int(discount_percent),
                "rating": round(float(average_rating or 0), 1),
                "comments_count": comments_count,
                "shipping_today": True,
                "brand": (
                    product.brand.title
                    if product.brand
                    else None
                ),
            })

        cache.set(
            LATEST_PRODUCTS_CACHE_KEY,
            product_list,
            LATEST_PRODUCTS_CACHE_TIMEOUT,
        )

    return render(
        request,
        "product_app/product/latest_products.html",
        {
            "latest_products": product_list,
            "title": "جدیدترین محصولات",
        },
    )

# views.py
# views.py
from django.shortcuts import render, get_object_or_404, redirect
from django.http import JsonResponse
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.core.paginator import Paginator
from django.db.models import Count, Q, OuterRef, Subquery, ExpressionWrapper, F, Value, PositiveIntegerField
from django.db.models.functions import Floor, Coalesce
from django.utils import timezone
import re

# ایمپورت مدل‌ها (Product, ProductGallery, ProductFeature, Comment, ProductSaleType,
# SaleType, DiscountBasket, SettingShop) را مثل فایل اصلی خودتان نگه دارید.


def _smart_related_products(product, product_features, current_price, now, limit=8):
    """انتخاب هوشمند محصولات مرتبط بر اساس دسته‌بندی، برند، ویژگی‌ها، قیمت، موجودی و امتیاز."""
    discount_subquery = (
        DiscountBasket.objects.filter(
            isActive=True,
            startDate__lte=now,
            endDate__gte=now,
            discountOfBasket__product=OuterRef("pk"),
        )
        .order_by("-discount")
        .values("discount")[:1]
    )

    base_qs = (
        Product.objects.filter(isActive=True)
        .exclude(id=product.id)
        .annotate(
            price=Subquery(
                ProductSaleType.objects.filter(
                    product=OuterRef("pk"),
                    isActive=True,
                )
                .order_by("price")
                .values("price")[:1]
            ),
            discount_percent=Subquery(discount_subquery),
        )
        .annotate(
            final_price=ExpressionWrapper(
                Floor(
                    F("price")
                    * (
                        Value(100)
                        - Coalesce(F("discount_percent"), Value(0))
                    )
                    / Value(100)
                ),
                output_field=PositiveIntegerField(),
            )
        )
        .filter(price__isnull=False)
    )

    # ساخت درخت دسته‌بندی برای پیدا کردن هم‌خانواده‌ها (والد، فرزند، خواهر/برادر)
    category_parents = dict(Category.objects.values_list("id", "parent_id"))
    category_children = {}
    for cid, pid in category_parents.items():
        if pid is not None:
            category_children.setdefault(pid, []).append(cid)

    def ancestors(cid):
        result = []
        seen = set()
        cur = category_parents.get(cid)
        while cur and cur not in seen:
            seen.add(cur)
            result.append(cur)
            cur = category_parents.get(cur)
        return result

    def depth(cid):
        return len(ancestors(cid))

    current_category_ids = list(product.category.values_list("id", flat=True))
    current_ancestor_cache = {
        cid: set(ancestors(cid)) for cid in current_category_ids
    }

    related_category_ids = set(current_category_ids)
    queue = list(current_category_ids)
    while queue:
        cid = queue.pop()
        for child in category_children.get(cid, []):
            if child not in related_category_ids:
                related_category_ids.add(child)
                queue.append(child)
        pid = category_parents.get(cid)
        if pid and pid not in related_category_ids:
            related_category_ids.add(pid)
            queue.append(pid)

    def feature_signature(features):
        signature = set()
        for pf in features:
            if pf.filterValue_id:
                signature.add(("fv", pf.filterValue_id))
            value = (pf.value or "").strip().lower()
            if pf.feature_id and value:
                signature.add(("txt", pf.feature_id, value))
        return signature

    current_feature_list = list(product_features)
    current_features = feature_signature(current_feature_list)
    current_feature_ids = {
        pf.feature_id for pf in current_feature_list if pf.feature_id
    }

    candidate_filter = Q(category__in=related_category_ids)
    if product.brand_id:
        candidate_filter |= Q(brand_id=product.brand_id)
    if current_feature_ids:
        candidate_filter |= Q(featuresValue__feature_id__in=current_feature_ids)

    candidates = list(
        base_qs.filter(candidate_filter)
        .distinct()
        .prefetch_related("category", "featuresValue")
    )

    candidate_ids = [p.id for p in candidates]
    rating_map = dict(
        Rating.objects.filter(product_id__in=candidate_ids)
        .values("product_id")
        .annotate(avg=Avg("rating"))
        .values_list("product_id", "avg")
    )

    def similarity_score(candidate):
        cand_categories = {c.id for c in candidate.category.all()}
        category_score = 0
        for cid in current_category_ids:
            if cid in cand_categories:
                category_score = max(category_score, 70 + depth(cid) * 15)
            for shared in current_ancestor_cache[cid] & cand_categories:
                category_score = max(category_score, 20 + depth(shared) * 12)

        brand_score = (
            45
            if product.brand_id and candidate.brand_id == product.brand_id
            else 0
        )

        feature_score = min(
            len(current_features & feature_signature(candidate.featuresValue.all())) * 14,
            42,
        )

        price_score = 0
        price = candidate.final_price or candidate.price or 0
        if current_price > 0 and price > 0:
            ratio = abs(price - current_price) / max(price, current_price)
            price_score = max(0, round(20 * (1 - ratio)))

        stock_score = 18 if (candidate.stock or 0) > 0 else 0
        rating_score = round(float(rating_map.get(candidate.id) or 0) * 3, 2)

        return (
            category_score
            + brand_score
            + feature_score
            + price_score
            + stock_score
            + rating_score
        )

    candidates.sort(
        key=lambda p: (
            similarity_score(p),
            p.stock or 0,
            p.createdAt,
        ),
        reverse=True,
    )
    selected = candidates[:limit]

    if len(selected) < limit:
        chosen_ids = {p.id for p in selected}
        selected.extend(
            list(
                base_qs.exclude(id__in=chosen_ids).order_by(
                    "-stock", "-createdAt"
                )[: limit - len(selected)]
            )
        )

    return selected


def product_detail(request, slug):
    """
    صفحه جزئیات محصول
    آدرس: /products/<slug>/

    قواعد قیمت‌گذاری (مطابق ShopCart):
      - price در ProductSaleType همیشه «قیمت هر عدد» است.
      - نوع ۱ (تک): شمارنده بر حسب عدد.
      - نوع ۲ (بسته/کارتن): شمارنده بر حسب بسته؛ limitedSale = حداقل «بسته»؛
        به سبد «عدد» (بسته × memberCarton) فرستاده می‌شود.
      - نوع ۳ (تک با حداقل خرید): شمارنده بر حسب عدد؛ limitedSale = حداقل «عدد».
    """

    product = get_object_or_404(
        Product.objects.select_related("typetitle", "brand"),
        slug=slug,
        isActive=True,
    )

    # موجودی واقعی محصول (بر حسب عدد)
    product_stock = int(product.stock or 0)
    is_available = product_stock > 0

    # لینک ویدیو آپارات
    video_link = (product.vidiolink or "").strip()
    video_embed_url = ""
    video_hash = ""

    if video_link:
        match = re.search(r"aparat\.com/v/([a-zA-Z0-9]+)", video_link)
        if match:
            video_hash = match.group(1)
            video_embed_url = (
                f"https://www.aparat.com/video/video/embed/videohash/"
                f"{video_hash}/vt/frame?config=%7B%22skin%22%3A%22modern%22%7D"
            )

    # گالری محصول
    galleries = ProductGallery.objects.filter(
        product=product,
        isActive=True,
    ).order_by("createdAt")

    # ویژگی‌های محصول
    product_features = ProductFeature.objects.filter(
        product=product
    ).select_related("feature", "filterValue")

    # کامنت‌ها
    comments = Comment.objects.filter(
        product=product,
        isActive=True,
    ).select_related("user").order_by("-createdAt")

    page = request.GET.get("page", 1)
    paginator = Paginator(comments, 10)
    page_comments = paginator.get_page(page)

    # آمار امتیاز و کامنت
    comment_stats = product.comment_stats

    # تخفیف محصول
    now = timezone.now()

    discount_percent = (
        DiscountBasket.objects.filter(
            isActive=True,
            startDate__lte=now,
            endDate__gte=now,
            discountOfBasket__product=product,
        )
        .order_by("-discount")
        .values_list("discount", flat=True)
        .first()
        or 0
    )

    # ==================== نوع بسته‌بندی محصول ====================
    product_type_title = product.typetitle

    product_type_name = (
        getattr(product_type_title, "title", "")
        if product_type_title
        else ""
    )

    pack_label = (product_type_name or "").strip() or "بسته"

    product_unit_name = (
        getattr(product_type_title, "unit_title", "")
        if product_type_title
        else ""
    )
    unit_title = (product_unit_name or "").strip() or "عدد"

    # ==================== انواع فروش ====================
    sale_types = list(
        ProductSaleType.objects.filter(
            product=product,
            isActive=True,
        ).order_by("typeSale")
    )

    default_sale_type = next(
        (sale for sale in sale_types if sale.typeSale == SaleType.SINGLE),
        None,
    )

    if default_sale_type is None and sale_types:
        default_sale_type = sale_types[0]

    # قیمت نهایی (بعد از تخفیف) هر نوع فروش؛ price همیشه قیمت هر عدد است
    for sale in sale_types:
        sale.final_price = (
            int(sale.price * (100 - discount_percent) / 100)
            if discount_percent
            else sale.price
        )

    if default_sale_type:
        default_base_price = default_sale_type.price
        default_final_price = default_sale_type.final_price
    else:
        default_base_price = 0
        default_final_price = 0

    # ==================== تعداد عدد در هر بسته / کارتن / جعبه ====================
    member_carton_value = 0

    if (
        default_sale_type
        and default_sale_type.memberCarton
        and default_sale_type.memberCarton > 0
    ):
        member_carton_value = default_sale_type.memberCarton
    else:
        for sale in sale_types:
            if sale.memberCarton and sale.memberCarton > 0:
                member_carton_value = sale.memberCarton
                break

    # ==================== قیمت هر عدد و قیمت هر بسته ====================
    # قیمت ثبت‌شده در ادمین همان قیمت هر عدد است؛ تقسیم نمی‌کنیم.
    unit_price = default_final_price
    base_unit_price = default_base_price

    pack_price = (
        default_final_price * member_carton_value
        if member_carton_value > 1
        else 0
    )
    base_pack_price = (
        default_base_price * member_carton_value
        if member_carton_value > 1
        else 0
    )

    # ==================== گزینه‌های فروش برای تمپلیت ====================
    # هر نوع فروش یک مدل یکسان دارد؛ تمپلیت و جاوااسکریپت فقط از همین استفاده می‌کنند.
    #   مجموع = unit_price × (تعداد انتخاب‌شده × mult)
    sale_options = []

    for sale in sale_types:
        pack_size = sale.memberCarton or 0
        limited = sale.limitedSale or 0

        if sale.typeSale == SaleType.CARTON and pack_size > 0:
            mult = pack_size
            min_count = max(limited, 1)            # حداقل بسته
            max_count = product_stock // pack_size
            count_label = pack_label
        elif sale.typeSale == SaleType.LIMITED:
            mult = 1
            min_count = max(limited, 1)            # حداقل عدد
            max_count = product_stock
            count_label = unit_title
        else:
            mult = 1
            min_count = 1
            max_count = product_stock
            count_label = unit_title

        sale_options.append({
            "type": sale.typeSale,
            "unit_price": sale.final_price,
            "base_price": sale.price,
            "pack_size": pack_size,
            "pack_price": sale.final_price * pack_size if pack_size > 1 else 0,
            "mult": mult,
            "min": min_count,
            "max": max_count,
            "count_label": count_label,
        })

    # ==================== موجودی و محدودیت‌ها (سازگاری با تمپلیت‌های قدیمی) ====================
    max_cartons = 0
    total_units = 0
    max_limited = 0
    step_limited = 0

    if default_sale_type and default_sale_type.typeSale == SaleType.CARTON:
        if member_carton_value > 0:
            max_cartons = product_stock // member_carton_value
            total_units = member_carton_value

    if default_sale_type and default_sale_type.typeSale == SaleType.LIMITED:
        max_limited = product_stock
        step_limited = default_sale_type.limitedSale or 1

    # وضعیت کامنت کاربر
    user_has_commented = False

    if request.user.is_authenticated:
        user_has_commented = Comment.objects.filter(
            user=request.user,
            product=product,
        ).exists()

    # وضعیت علاقه‌مندی
    is_favorite = False

    if request.user.is_authenticated:
        is_favorite = request.user.favorites.filter(
            id=product.id
        ).exists()

    # محصولات مرتبط هوشمند (دسته‌بندی دقیق، برند، ویژگی، قیمت، موجودی و امتیاز)
    related_products = _smart_related_products(
        product,
        product_features,
        default_final_price or default_base_price or 0,
        now,
    )

    # متاتگ‌های محصول
    image_url = (
        request.build_absolute_uri(product.mainImage.url)
        if product.mainImage
        else ""
    )

    meta_data = {
        "title": product.title,
        "description": (product.shortDescription or "")[:160],
        "robots": "index, follow",
        "og_type": "product",
        "og_site_name": "فروشگاه شما",
        "og_title": product.title,
        "og_description": (product.shortDescription or "")[:100],
        "og_image": image_url,
        "og_url": request.build_absolute_uri(product.get_absolute_url()),
        "twitter_card": "summary_large_image",
        "twitter_title": product.title,
        "twitter_description": (product.shortDescription or "")[:100],
        "twitter_image": image_url,
    }

    # مشخصات کلی محصول
    specifications = {}

    for pf in product_features:
        if pf.feature.title in ["مدل", "نمایشگر", "چیپست", "دوربین", "باتری"]:
            specifications[pf.feature.title] = pf.value

    # تنظیمات فروشگاه
    shop_setting = SettingShop.objects.select_related(
        "emergency_phone"
    ).first()

    is_call = shop_setting.is_call if shop_setting else False

    emergency_phone = (
        shop_setting.emergency_phone
        if shop_setting
        else None
    )

    # برچسب واحد کنار شمارنده (سازگاری با تمپلیت‌های قدیمی)
    if default_sale_type and default_sale_type.typeSale == SaleType.CARTON:
        unit_label = pack_label
    else:
        unit_label = unit_title

    # اطلاعات ارسالی به تمپلیت
    context = {
        "product": product,
        "product_stock": product_stock,
        "is_available": is_available,

        # ویدیو
        "video_link": video_link,
        "video_embed_url": video_embed_url,
        "video_hash": video_hash,
        "has_video": bool(video_embed_url),

        # تنظیمات فروشگاه
        "is_call": is_call,
        "emergency_phone": emergency_phone,

        # گالری
        "galleries": galleries,

        # ویژگی‌ها
        "product_features": product_features,

        # کامنت‌ها
        "comments": page_comments,
        "total_comments": paginator.count,

        # آمار
        "comment_stats": comment_stats,
        "average_rating": product.average_rating,
        "recommendation_stats": product.recommendation_stats,
        "rating_distribution": product.rating_distribution,

        # قیمت‌ها و انواع فروش
        "sale_types": sale_types,
        "sale_options": sale_options,
        "default_sale_type": default_sale_type,
        "default_final_price": default_final_price,
        "default_base_price": default_base_price,
        "discount_percent": discount_percent,
        "has_multiple_prices": len(sale_types) > 1,

        # قیمت هر عدد و قیمت هر بسته/کارتن
        "unit_price": unit_price,
        "base_unit_price": base_unit_price,
        "pack_price": pack_price,
        "base_pack_price": base_pack_price,
        "member_carton_value": member_carton_value,

        # محصولات مرتبط
        "related_products": related_products,

        # متاتگ‌ها
        "meta": meta_data,

        # مشخصات
        "specifications": specifications,

        # کامنت کاربر
        "user_has_commented": user_has_commented,

        # علاقه‌مندی
        "is_favorite": is_favorite,

        # موجودی و محدودیت‌ها
        "max_cartons": max_cartons,
        "total_units": total_units,
        "max_limited": max_limited,
        "step_limited": step_limited,

        "member_carton": member_carton_value if (
            default_sale_type
            and default_sale_type.typeSale == SaleType.CARTON
        ) else 0,

        "limited_sale": (
            default_sale_type.limitedSale
            if default_sale_type
            and default_sale_type.typeSale == SaleType.LIMITED
            else 0
        ),

        "product_type_title": product_type_title,
        "product_type_name": product_type_name,

        # برچسب‌ها
        "pack_label": pack_label,
        "unit_title": unit_title,
        "unit_label": unit_label,
    }

    return render(
        request,
        "product_app/product/product_detail.html",
        context,
    )


# ========================
# درج کامنت (برای AJAX)
# ========================
@login_required
@require_POST
def add_comment(request, product_slug):
    """
    افزودن کامنت جدید به صورت AJAX
    آدرس: /products/<slug>/comment/add/
    """
    try:
        product = get_object_or_404(Product, slug=product_slug, isActive=True)

        # بررسی آیا کاربر قبلاً کامنت داده است؟
        if Comment.objects.filter(user=request.user, product=product).exists():
            return JsonResponse({
                'success': False,
                'error': 'شما قبلاً برای این محصول کامنت داده‌اید'
            })

        # دریافت داده‌ها
        text = request.POST.get('text', '').strip()
        comment_type = request.POST.get('type', 'recommend')

        # اعتبارسنجی
        if not text:
            return JsonResponse({
                'success': False,
                'error': 'متن کامنت الزامی است'
            })

        if len(text) < 10:
            return JsonResponse({
                'success': False,
                'error': 'متن باید حداقل ۱۰ کاراکتر باشد'
            })

        if comment_type not in ['recommend', 'not_recommend']:
            comment_type = 'recommend'

        # ایجاد کامنت
        comment = Comment.objects.create(
            user=request.user,
            product=product,
            text=text,
            typeComment=comment_type
        )

        # آماده کردن داده برای پاسخ
        comment_data = {
            'id': comment.id,
            'user_name': request.user.family or request.user.username,
            'text': comment.text,
            'type': comment.get_typeComment_display(),
            'type_class': 'text-green-500' if comment_type == 'recommend' else 'text-red-500',
            'created_at': comment.createdAt.strftime('%Y/%m/%d %H:%M'),
            'is_buyer': True,  # می‌توانید بعداً بر اساس خرید کاربر تنظیم کنید
        }

        # آمار جدید
        stats = {
            'total_comments': product.total_comments,
            'average_rating': product.average_rating,
            'recommendation_stats': product.recommendation_stats,
        }

        return JsonResponse({
            'success': True,
            'message': 'کامنت با موفقیت ثبت شد',
            'comment': comment_data,
            'stats': stats,
        })

    except Exception as e:
        return JsonResponse({
            'success': False,
            'error': str(e)
        })


# ========================
# دریافت کامنت‌ها (برای AJAX - infinite scroll)
# ========================
def load_more_comments(request, product_slug):
    """
    دریافت کامنت‌های بیشتر به صورت AJAX
    آدرس: /products/<slug>/comments/load-more/
    """
    try:
        product = get_object_or_404(Product, slug=product_slug, isActive=True)

        page = int(request.GET.get('page', 2))  # صفحه ۲ به بعد
        per_page = 10

        comments = Comment.objects.filter(
            product=product,
            isActive=True
        ).select_related('user').order_by('-createdAt')

        paginator = Paginator(comments, per_page)

        if page > paginator.num_pages:
            return JsonResponse({
                'success': True,
                'has_more': False,
                'comments': []
            })

        page_obj = paginator.get_page(page)

        comments_list = []
        for comment in page_obj:
            comments_list.append({
                'id': comment.id,
                'user_name': comment.user.family or comment.user.username,
                'text': comment.text,
                'type': comment.get_typeComment_display(),
                'type_class': 'text-green-500' if comment.typeComment == 'recommend' else 'text-red-500',
                'created_at': comment.createdAt.strftime('%Y/%m/%d %H:%M'),
                'is_buyer': True,
            })

        return JsonResponse({
            'success': True,
            'has_more': page_obj.has_next(),
            'comments': comments_list,
            'next_page': page + 1 if page_obj.has_next() else None
        })

    except Exception as e:
        return JsonResponse({
            'success': False,
            'error': str(e)
        })

def show_by_filter(request, slug):
    category = get_object_or_404(Category, slug=slug)

    products = (
        Product.objects.filter(
            isActive=True,
            category__slug=slug,
        )
        .select_related("brand")
        .prefetch_related("saleTypes", "featuresValue")
        .distinct()
    )

    # Base price
    price_subquery = (
        ProductSaleType.objects.filter(
            product=OuterRef("pk"),
            isActive=True,
        )
        .order_by("price", "pk")
        .values("price")[:1]
    )

    products = (
        products.annotate(price=Subquery(price_subquery))
        .filter(price__isnull=False)
    )

    # Active discount
    now = timezone.now()

    discount_subquery = (
        DiscountBasket.objects.filter(
            isActive=True,
            startDate__lte=now,
            endDate__gte=now,
            discountOfBasket__product=OuterRef("pk"),
        )
        .order_by("-discount")
        .values("discount")[:1]
    )

    products = products.annotate(
        discount_percent=Subquery(discount_subquery),
    ).annotate(
        final_price=ExpressionWrapper(
            Floor(
                F("price")
                * (
                    Value(100)
                    - Coalesce(F("discount_percent"), Value(0))
                )
                / Value(100)
            ),
            output_field=PositiveIntegerField(),
        ),
    )

    # Price range
    price_stats = ProductSaleType.objects.filter(
        product__in=products,
        isActive=True,
    ).aggregate(
        min_price=Min("price"),
        max_price=Max("price"),
    )

    price_min = price_stats["min_price"] or 0
    price_max = price_stats["max_price"] or 0

    # Existing filters
    filter_obj = ProductFilter(request.GET, queryset=products)
    filtered_products = filter_obj.qs

    feature_values = request.GET.getlist("feature")

    if feature_values:
        filtered_products = filtered_products.filter(
            featuresValue__filterValue_id__in=feature_values,
        )

    req_min = request.GET.get("price_min")
    req_max = request.GET.get("price_max")

    if req_min:
        filtered_products = filtered_products.filter(
            price__gte=req_min,
        )

    if req_max:
        filtered_products = filtered_products.filter(
            price__lte=req_max,
        )

    # Availability filter
    available = request.GET.get("available", "").strip().lower()

    if available in ("true", "1", "on", "yes"):
        filtered_products = filtered_products.filter(
            stock__gt=0,
        )

    # Sorting
    sort = request.GET.get("sort", "1")

    if sort in ("3", "cheap"):
        filtered_products = filtered_products.order_by("price", "pk")
    elif sort in ("2", "expensive"):
        filtered_products = filtered_products.order_by("-price", "pk")
    else:
        filtered_products = filtered_products.order_by("-createdAt", "-pk")

    filtered_products = filtered_products.distinct()

    # Pagination
    paginator = Paginator(filtered_products, 12)
    page_obj = paginator.get_page(request.GET.get("page", 1))

    # Brands
    brands = Brand.objects.filter(
        products__in=filtered_products,
    ).distinct()

    # JSON-LD: ItemList
    item_list = {
        "@context": "https://schema.org",
        "@type": "ItemList",
        "name": category.title,
        "description": category.description or "",
        "url": request.build_absolute_uri(),
        "numberOfItems": paginator.count,
        "itemListOrder": "https://schema.org/ItemListUnordered",
        "itemListElement": [],
    }

    if category.image:
        item_list["image"] = request.build_absolute_uri(
            category.image.url
        )

    for position, product in enumerate(page_obj.object_list, start=1):
        product_url = request.build_absolute_uri(
            product.get_absolute_url()
        )

        item_list["itemListElement"].append({
            "@type": "ListItem",
            "position": position,
            "name": product.title,
            "url": product_url,
        })

    item_list_json = json.dumps(
        item_list,
        ensure_ascii=False,
        separators=(",", ":"),
    )

    context = {
        "products": page_obj,
        "group": category,
        "filter": filter_obj,
        "brands": brands,
        "price_min": price_min,
        "price_max": price_max,
        "selected_min": req_min or price_min,
        "selected_max": req_max or price_max,
        "sort_option": sort,
        "total_products": paginator.count,
        "slug": slug,
        "available": available in ("true", "1", "on", "yes"),
        "item_list_json": item_list_json,
    }

    return render(
        request,
        "product_app/shop/shop.html",
        context,
    )





def show_brand_products(request, slug):
    """
    نمایش محصولات یک برند خاص
    مشابه صفحه shop اما فیلتر شده بر اساس برند
    """
    brand = get_object_or_404(Brand, slug=slug)

    # ========================
    # محصولات فعال این برند
    # ========================
    products = Product.objects.filter(
        isActive=True,
        brand=brand
    ).select_related('brand').prefetch_related(
        'saleTypes',
        'featuresValue'
    ).distinct()

    # ========================
    # زیرکوئری قیمت (price فقط)
    # ========================
    price_subquery = ProductSaleType.objects.filter(
        product=OuterRef('pk'),
        isActive=True
    ).order_by('price').values('price')[:1]

    # 🔥 این خط کلیدی است
    products = products.annotate(
        price=Subquery(price_subquery)
    ).filter(price__isnull=False)

    # ========================
    # تخفیف فعال برای هر محصول
    # ========================
    now = timezone.now()
    discount_subquery = DiscountBasket.objects.filter(
        isActive=True,
        startDate__lte=now,
        endDate__gte=now,
        discountOfBasket__product=OuterRef('pk')
    ).order_by('-discount').values('discount')[:1]

    products = products.annotate(
        discount_percent=Subquery(discount_subquery),
        final_price=ExpressionWrapper(
            Floor(F('price') * (100 - Coalesce(Subquery(discount_subquery), Value(0))) / Value(100)),
            output_field=PositiveIntegerField()
        )
    )

    # ========================
    # min / max قیمت واقعی
    # ========================
    price_stats = ProductSaleType.objects.filter(
        product__in=products,
        isActive=True
    ).aggregate(
        min_price=Min('price'),
        max_price=Max('price')
    )

    price_min = price_stats['min_price'] or 0
    price_max = price_stats['max_price'] or 0

    # ========================
    # فیلترهای django-filter (دسته‌بندی و ...)
    # ========================
    filter_obj = ProductFilter(request.GET, queryset=products)
    filtered_products = filter_obj.qs

    # ========================
    # فیلتر ویژگی‌ها (feature checkboxes)
    # ========================
    feature_values = request.GET.getlist('feature')
    if feature_values:
        # هر مقدار در URL یک FeatureValue.id است
        filtered_products = filtered_products.filter(
            featuresValue__filterValue_id__in=feature_values
        ).distinct()

    # ========================
    # فیلتر قیمت
    # ========================
    req_min = request.GET.get('price_min')
    req_max = request.GET.get('price_max')

    if req_min:
        filtered_products = filtered_products.filter(price__gte=req_min)

    if req_max:
        filtered_products = filtered_products.filter(price__lte=req_max)

    # ========================
    # مرتب‌سازی
    # ========================
    sort = request.GET.get('sort', '1')

    # پشتیبانی از هر دو حالت: مقادیر عددی (1,2,3) و متنی (cheap, expensive, new)
    if sort in ['3', 'cheap']:
        filtered_products = filtered_products.order_by('price')
    elif sort in ['2', 'expensive']:
        filtered_products = filtered_products.order_by('-price')
    else:  # '1' یا 'new' و هر مقدار نامعتبر دیگر
        filtered_products = filtered_products.order_by('-createdAt')

    # ========================
    # صفحه‌بندی
    # ========================
    paginator = Paginator(filtered_products, 12)
    page_obj = paginator.get_page(request.GET.get('page'))

    # ========================
    # دسته‌بندی‌ها (برای فیلتر)
    # ========================
    categories = Category.objects.filter(
        products__in=filtered_products
    ).distinct()

    context = {
        'products': page_obj,
        'group': brand,  # استفاده از برند به جای دسته‌بندی
        'filter': filter_obj,
        'categories': categories,  # دسته‌بندی‌ها برای فیلتر
        'price_min': price_min,
        'price_max': price_max,
        'selected_min': req_min or price_min,
        'selected_max': req_max or price_max,
        'sort_option': sort,
        'total_products': paginator.count,
        'slug': slug,
        'is_brand_page': True,  # نشان‌دهنده صفحه برند
    }

    return render(request, 'product_app/shop/shop.html', context)




# View جدید برای فیلتر ویژگی‌های برند
def get_brand_feature_filter(request, slug):
    brand = get_object_or_404(Brand, slug=slug)

    # دریافت محصولات فیلتر شده برند
    products = Product.objects.filter(
        isActive=True,
        brand=brand
    )

    # ساخت feature_dict برای نمایش در فیلترها
    # برای برندها، تمام ویژگی‌های محصولات برند را نمایش می‌دهیم
    feature_dict = {}

    # دریافت تمام ویژگی‌های منحصر به فرد از محصولات این برند
    all_features = Feature.objects.filter(
        featureValues__productfeature__product__in=products
    ).distinct()

    for feature in all_features:
        values = FeatureValue.objects.filter(
            feature=feature,
            productfeature__product__in=products
        ).annotate(
            product_count=Count('productfeature__product')
        ).filter(product_count__gt=0).distinct()

        if values.exists():
            feature_dict[feature] = values

    # شناسه ویژگی‌های انتخاب‌شده برای علامت زدن چک‌باکس‌ها
    selected_features = request.GET.getlist('feature')

    return render(request, 'product_app/product/partials/feature_list_filer.html', {
        'feature_dict': feature_dict,
        'slug': slug,
        'selected_features': selected_features,
    })


# View جدید برای فیلتر ویژگی‌ها
def get_feature_filter(request, slug):
    category = get_object_or_404(Category, slug=slug)

    # دریافت محصولات فیلتر شده
    products = Product.objects.filter(
        isActive=True,
        category=category
    )

    # ساخت feature_dict برای نمایش در فیلترها
    feature_dict = {}
    features_in_category = Feature.objects.filter(categories=category)

    for feature in features_in_category:
        values = FeatureValue.objects.filter(
            feature=feature,
            productfeature__product__in=products
        ).annotate(
            product_count=Count('productfeature__product')
        ).filter(product_count__gt=0).distinct()

        if values.exists():
            feature_dict[feature] = values

    # شناسه ویژگی‌های انتخاب‌شده برای علامت زدن چک‌باکس‌ها
    selected_features = request.GET.getlist('feature')

    return render(request, 'product_app/product/partials/feature_list_filer.html', {
        'feature_dict': feature_dict,
        'slug': slug,
        'selected_features': selected_features,
    })

from django.db.models import Sum

def top_selling_products(request):
    """
    نمایش 10 محصول پرفروش با تخفیف
    """
    # دریافت محصولات پرفروش
    products = Product.objects.filter(
        orderItems__order__isFinally=True,
        orderItems__order__status__in=['delivered', 'shipped'],
        isActive=True
    ).annotate(
        total_sold=Sum('orderItems__qty')
    ).order_by('-total_sold')[:10]

    # تاریخ فعلی برای بررسی تخفیف
    now = timezone.now()

    products_list = []
    for product in products:
        # قیمت اصلی محصول
        sale_type = product.saleTypes.filter(isActive=True).first()
        original_price = sale_type.price if sale_type else 0

        # بررسی تخفیف محصول
        discount_detail = DiscountDetail.objects.filter(
            product=product,
            discountBasket__isActive=True,
            discountBasket__startDate__lte=now,
            discountBasket__endDate__gte=now
        ).select_related('discountBasket').first()

        # محاسبه قیمت نهایی
        if discount_detail:
            discount_percent = discount_detail.discountBasket.discount
            final_price = original_price - (original_price * discount_percent // 100)
            is_amazing = discount_detail.discountBasket.isamzing
            discount_title = discount_detail.discountBasket.discountTitle
        else:
            discount_percent = 0
            final_price = original_price
            is_amazing = False
            discount_title = ""

        products_list.append({
            'product': product,
            'total_sold': product.total_sold or 0,
            'original_price': original_price,
            'final_price': final_price,
            'discount_percent': discount_percent,
            'is_discounted': discount_percent > 0,
            'is_amazing': is_amazing,
            'discount_title': discount_title
        })

    context = {
        'products_list': products_list,
    }

    return render(request, 'product_app/product/top_selling.html', context)


def get_category_tree(request):
    """نمایش درختی دسته‌بندی‌ها - مرتب‌سازی قدیمی‌ترین‌ها اول"""

    # دیباگ: تعداد دسته‌بندی‌های موجود
    total_categories = Category.objects.count()
    active_categories = Category.objects.filter(isActive=True).count()
    main_categories_count = Category.objects.filter(parent=None, isActive=True).count()

    print(f"Total Categories: {total_categories}")
    print(f"Active Categories: {active_categories}")
    print(f"Main Categories (parent=None): {main_categories_count}")

    # دریافت دسته‌بندی‌های اصلی
    # تغییر: order_by('createdAt') یعنی از قدیمی به جدید
    main_categories = Category.objects.filter(
        parent=None,
        isActive=True
    ).order_by('createdAt')[:20]

    # دیباگ: نام دسته‌بندی‌های اصلی
    for cat in main_categories:
        print(f"Main Category: {cat.title} (ID: {cat.id})")
        children_count = cat.children.filter(isActive=True).count()
        print(f"  Children: {children_count}")

    # ساختار درختی
    tree_data = []

    for main_cat in main_categories:
        # فرزندان سطح دوم (قدیمی‌ترین‌ها اول)
        children_l2 = main_cat.children.filter(isActive=True).order_by('createdAt')

        children_data = []
        for child_l2 in children_l2:
            # فرزندان سطح سوم (قدیمی‌ترین‌ها اول)
            children_l3 = child_l2.children.filter(isActive=True).order_by('createdAt')

            children_data.append({
                'child': child_l2,
                'grandchildren': children_l3
            })

        tree_data.append({
            'main': main_cat,
            'children': children_data
        })

    # دیباگ: ساختار نهایی
    print(f"Tree Data Length: {len(tree_data)}")

    context = {
        'tree_data': tree_data,
        'debug': {
            'total_categories': total_categories,
            'active_categories': active_categories,
            'main_categories': list(main_categories.values_list('title', flat=True))
        }
    }

    return render(request, 'product_app/category/category_tree_pc.html', context)



from django.shortcuts import render
from .models import Category
import json

def get_category_tree_mobile(request):
    """نمایش درختی دسته‌بندی‌ها با لاگ برای دیباگ"""

    # دیباگ: تعداد دسته‌بندی‌های موجود
    total_categories = Category.objects.count()
    active_categories = Category.objects.filter(isActive=True).count()
    main_categories_count = Category.objects.filter(parent=None, isActive=True).count()

    print(f"Total Categories: {total_categories}")
    print(f"Active Categories: {active_categories}")
    print(f"Main Categories (parent=None): {main_categories_count}")

    # دریافت دسته‌بندی‌های اصلی
    main_categories = Category.objects.filter(
        parent=None,
        isActive=True
    ).order_by('createdAt')[:6]

    # دیباگ: نام دسته‌بندی‌های اصلی
    for cat in main_categories:
        print(f"Main Category: {cat.title} (ID: {cat.id})")
        children_count = cat.children.filter(isActive=True).count()
        print(f"  Children: {children_count}")

        for child in cat.children.filter(isActive=True)[:50]:
            grandchildren_count = child.children.filter(isActive=True).count()
            print(f"    Child: {child.title} - Grandchildren: {grandchildren_count}")

    # ساختار درختی
    tree_data = []

    for main_cat in main_categories:
        # فرزندان سطح دوم
        children_l2 = main_cat.children.filter(isActive=True).order_by('createdAt')

        children_data = []
        for child_l2 in children_l2:
            # فرزندان سطح سوم
            children_l3 = child_l2.children.filter(isActive=True).order_by('createdAt')
            children_data.append({
                'child': child_l2,
                'grandchildren': children_l3
            })

        tree_data.append({
            'main': main_cat,
            'children': children_data
        })

    # دیباگ: ساختار نهایی
    print(f"Tree Data Length: {len(tree_data)}")

    context = {
        'tree_data': tree_data,
        'debug': {
            'total_categories': total_categories,
            'active_categories': active_categories,
            'main_categories': list(main_categories.values_list('title', flat=True))
        }
    }

    return render(request, 'product_app/category/category_tree_mobile.html', context)



# views.py
def check_cart_stock(request):
    product_id = request.GET.get('product_id')
    try:
        product = Product.objects.get(id=product_id)
        return JsonResponse({
            'success': True,
            'stock': product.stock
        })
    except Product.DoesNotExist:
        return JsonResponse({
            'success': False,
            'error': 'محصول یافت نشد'
        })
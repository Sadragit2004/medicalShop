import hashlib
import json
import uuid

from django.shortcuts import render
from django.http import JsonResponse
from django.template.loader import render_to_string
from django.urls import reverse

from django.core.cache import cache
from django.views.decorators.http import require_GET

from django.db.models import (
    Q,
    F,
    Count,
    Exists,
    OuterRef,
    Subquery,
    Window,
    IntegerField,
    DecimalField,
    CharField,
    BooleanField,
    Value,
    ExpressionWrapper,
)

from django.db.models.functions import (
    Cast,
    Coalesce,
    Round,
)

from decimal import Decimal

from django.db.models.functions.window import RowNumber

from django.utils import timezone

from apps.product.models import (
    Product,
    Category,
    ProductSaleType,
)

# مسیر واقعی اپلیکیشن تخفیف
from apps.discount.models import DiscountBasket


# =========================================================
# SHOP SETTINGS
# =========================================================

SHOP_INITIAL_SIZE = 8
SHOP_LOAD_MORE_SIZE = 8

SHOP_CATEGORY_CACHE_KEY = "shop:categories:v4"
SHOP_CACHE_VERSION_KEY = "shop:cache:version:v4"

SHOP_CATEGORY_CACHE_TIMEOUT = 300
SHOP_SECTIONS_CACHE_TIMEOUT = 30
SHOP_LOAD_MORE_CACHE_TIMEOUT = 30

SHOP_SEARCH_MAX_LENGTH = 100
SHOP_MAX_OFFSET = 100000


# =========================================================
# CACHE
# =========================================================

def get_shop_cache_version():

    return cache.get(
        SHOP_CACHE_VERSION_KEY,
        "1",
    )


def invalidate_shop_cache():
    """
    با تغییر محصولات، دسته‌بندی‌ها، قیمت‌ها و تخفیف‌ها
    کش فروشگاه باطل می‌شود.
    """

    cache.set(
        SHOP_CACHE_VERSION_KEY,
        uuid.uuid4().hex,
        timeout=None,
    )

    cache.delete(
        SHOP_CATEGORY_CACHE_KEY
    )


# =========================================================
# TEXT NORMALIZATION
# =========================================================

def normalize_shop_text(value):

    if not value:
        return ""

    value = str(value).strip()

    replacements = {
        "ي": "ی",
        "ى": "ی",
        "ك": "ک",
        "ۀ": "ه",
        "ة": "ه",
    }

    for old, new in replacements.items():
        value = value.replace(old, new)

    value = value.replace("\u200c", " ")

    return " ".join(value.split())


def get_shop_search_variants(query):

    if not query:
        return []

    variants = {
        query,
        query.replace("ی", "ي"),
        query.replace("ک", "ك"),
        query.replace("ی", "ي").replace("ک", "ك"),
        query.replace(" ", "\u200c"),
    }

    return list(filter(None, variants))


def build_shop_search_query(query):

    search_query = Q()

    for variant in get_shop_search_variants(query):

        search_query |= (
            Q(title__icontains=variant)
            | Q(slug__icontains=variant)
            | Q(shortDescription__icontains=variant)
            | Q(description__icontains=variant)
            | Q(brand__title__icontains=variant)
        )

    return search_query


# =========================================================
# LEVEL 3 CATEGORIES
# =========================================================

def _build_shop_categories():
    """
    فقط دسته‌بندی‌های دقیقاً سطح سوم.

    سطح اول:
        تجهیزات پزشکی

    سطح دوم:
        دستکش

    سطح سوم:
        دستکش لاتکس

    دسته‌بندی‌های سطح اول و دوم نمایش داده نمی‌شوند.
    """

    categories = (
        Category.objects

        .filter(
            isActive=True,

            # دسته‌بندی باید والد داشته باشد.
            parent__isnull=False,

            # والد باید خودش والد داشته باشد.
            parent__parent__isnull=False,

            # والدِ والد باید دسته‌بندی ریشه باشد.
            # یعنی سطح چهارم یا بالاتر نباشد.
            parent__parent__parent__isnull=True,

            # والدها نیز فعال باشند.
            parent__isActive=True,
            parent__parent__isActive=True,
        )

        .annotate(
            product_count=Count(
                "products",
                filter=Q(
                    products__isActive=True
                ),
                distinct=True,
            )
        )

        .filter(
            product_count__gt=0
        )

        .order_by(
            "-product_count",
            "title",
        )
    )

    return list(categories)


def get_shop_categories():
    """
    کش دسته‌بندی‌های سطح سوم.
    """

    return cache.get_or_set(
        SHOP_CATEGORY_CACHE_KEY,
        _build_shop_categories,
        timeout=SHOP_CATEGORY_CACHE_TIMEOUT,
    )


def select_shop_categories(
    categories,
    category_value,
):
    """
    انتخاب دسته‌بندی از میان دسته‌بندی‌های سطح سوم.
    """

    if not category_value:
        return categories, ""

    try:
        category_id = int(category_value)

    except (TypeError, ValueError):

        return [], category_value

    selected_category = next(
        (
            category
            for category in categories
            if category.pk == category_id
        ),
        None,
    )

    if selected_category is None:
        return [], category_value

    return (
        [selected_category],
        str(selected_category.pk),
    )


# =========================================================
# SHOP FILTERS
# =========================================================

def get_shop_filters(request):

    query = normalize_shop_text(
        request.GET.get("q", "")
    )[:SHOP_SEARCH_MAX_LENGTH]

    category_value = request.GET.get(
        "category",
        "",
    ).strip()[:20]

    discounted_only = (
        request.GET.get("discounted", "").lower()
        in ("1", "true", "yes", "on")
    )

    sort = request.GET.get(
        "sort",
        "newest",
    )

    allowed_sorts = {
        "newest",
        "price_asc",
        "price_desc",
    }

    if sort not in allowed_sorts:
        sort = "newest"

    return {
        "query": query,
        "category_value": category_value,
        "discounted_only": discounted_only,
        "sort": sort,
    }


# =========================================================
# ACTIVE PRODUCT DISCOUNTS
# =========================================================

def get_active_product_discounts():
    """
    تخفیف‌های معتبر محصول.

    در صورت وجود چند تخفیف معتبر،
    بیشترین درصد انتخاب می‌شود.
    """

    now = timezone.now()

    return (
        DiscountBasket.objects

        .filter(
            discountOfBasket__product_id=OuterRef("pk"),
            isActive=True,
            startDate__lte=now,
            endDate__gte=now,
            discount__gt=0,
            discount__lte=100,
        )

        .order_by(
            "-discount",
            "-startDate",
            "pk",
        )
    )


# =========================================================
# PRODUCT ORDERING
# =========================================================

def get_shop_ordering(sort):
    """
    مرتب‌سازی براساس قیمت نهایی قابل پرداخت.
    """

    if sort == "price_asc":

        return [
            F("shop_price").asc(nulls_last=True),
            F("createdAt").desc(),
            F("pk").desc(),
        ]

    if sort == "price_desc":

        return [
            F("shop_price").desc(nulls_last=True),
            F("createdAt").desc(),
            F("pk").desc(),
        ]

    return [
        F("createdAt").desc(),
        F("pk").desc(),
    ]


# =========================================================
# PRODUCT QUERYSET
# =========================================================

def get_shop_product_queryset(
    category_ids,
    query="",
    discounted_only=False,
):
    """
    دریافت محصولات فروشگاه.

    هیچ اطلاعاتی از عنوان یا نوع فروش به تمپلیت
    ارسال نمی‌شود.

    فقط قیمت از ProductSaleType استخراج می‌شود.
    """

    if not category_ids:
        return Product.objects.none()

    # -----------------------------------------------------
    # PRICE SOURCE
    # -----------------------------------------------------

    sale_queryset = (
        ProductSaleType.objects

        .filter(
            product_id=OuterRef("pk"),
            isActive=True,
        )

        .order_by(
            "price",
            "pk",
        )
    )

    base_price_subquery = Subquery(
        sale_queryset.values("price")[:1],
        output_field=IntegerField(),
    )

    # -----------------------------------------------------
    # ACTIVE DISCOUNTS
    # -----------------------------------------------------

    active_discounts = get_active_product_discounts()

    discount_percent_subquery = Subquery(
        active_discounts.values("discount")[:1],
        output_field=IntegerField(),
    )

    discount_title_subquery = Subquery(
        active_discounts.values("discountTitle")[:1],
        output_field=CharField(),
    )

    discount_amazing_subquery = Subquery(
        active_discounts.values("isamzing")[:1],
        output_field=BooleanField(),
    )

    # -----------------------------------------------------
    # PRODUCTS
    # -----------------------------------------------------

    products = (
        Product.objects

        .filter(
            isActive=True,
            category__isActive=True,
            category__id__in=category_ids,
        )

        .select_related("brand")

        .annotate(
            shop_base_price=base_price_subquery,

            shop_discount_percent=Coalesce(
                discount_percent_subquery,
                Value(0),
                output_field=IntegerField(),
            ),

            shop_discount_title=discount_title_subquery,

            shop_is_amazing=Coalesce(
                discount_amazing_subquery,
                Value(False),
                output_field=BooleanField(),
            ),

            shop_has_discount=Exists(
                active_discounts
            ),
        )

        .order_by()
    )

    # -----------------------------------------------------
    # SEARCH
    # -----------------------------------------------------

    if query:

        products = products.filter(
            build_shop_search_query(query)
        )

    # -----------------------------------------------------
    # DISCOUNT FILTER
    # -----------------------------------------------------

    if discounted_only:

        products = products.filter(
            shop_has_discount=True,
            shop_base_price__isnull=False,
        )

    # -----------------------------------------------------
    # FINAL PRICE
    # -----------------------------------------------------

    decimal_field = DecimalField(
        max_digits=24,
        decimal_places=2,
    )

    base_price = Cast(
        F("shop_base_price"),
        output_field=decimal_field,
    )

    discount_percent = Cast(
        F("shop_discount_percent"),
        output_field=decimal_field,
    )

    hundred = Value(
        Decimal("100"),
        output_field=decimal_field,
    )

    discounted_expression = ExpressionWrapper(
        (
            base_price * (hundred - discount_percent)
        ) / hundred,

        output_field=decimal_field,
    )

    products = products.annotate(
        shop_price=Round(
            discounted_expression,
            precision=0,
        )
    )

    return products


# =========================================================
# PREPARE PRODUCTS
# =========================================================

def prepare_shop_products(products):
    """
    آماده‌سازی اطلاعات نمایشی کارت.

    نوع فروش و شیء ProductSaleType به تمپلیت ارسال نمی‌شود.
    """

    for product in products:

        product.shop_original_price = (
            product.shop_base_price
        )

        product.shop_effective_price = (
            product.shop_price
        )

        if product.shop_base_price is not None:

            product.discount_percent = int(
                product.shop_discount_percent or 0
            )

        else:

            product.discount_percent = 0

            product.shop_effective_price = None

        product.shop_discount_title = (
            getattr(
                product,
                "shop_discount_title",
                "",
            ) or ""
        )

        product.shop_is_amazing = bool(
            product.shop_is_amazing
        )

    return products


# =========================================================
# BUILD SHOP SECTIONS
# =========================================================

def build_shop_sections(
    categories,
    query="",
    discounted_only=False,
    sort="newest",
):
    """
    ساخت بخش محصولات برای دسته‌بندی‌های سطح سوم.

    بارگذاری اولیه:
        8 محصول + 1 محصول برای تشخیص Load More

    هر محصول در تمام دسته‌بندی‌های سطح سوم مرتبط
    نمایش داده می‌شود.
    """

    if not categories:
        return [], 0

    category_ids = [
        category.pk
        for category in categories
    ]

    products_queryset = get_shop_product_queryset(
        category_ids=category_ids,
        query=query,
        discounted_only=discounted_only,
    )

    # تعداد محصولات یکتا
    result_count = (
        products_queryset
        .order_by()
        .values("pk")
        .distinct()
        .count()
    )

    # -----------------------------------------------------
    # GROUP PRODUCTS BY CATEGORY
    # -----------------------------------------------------

    products = (
        products_queryset

        .annotate(
            shop_category_id=F("category__id")
        )

        .annotate(
            shop_row=Window(
                expression=RowNumber(),

                partition_by=[
                    F("category__id")
                ],

                order_by=get_shop_ordering(sort),
            )
        )

        .filter(
            shop_row__lte=SHOP_INITIAL_SIZE + 1
        )

        .order_by(
            "shop_category_id",
            "shop_row",
        )
    )

    grouped_products = {
        category.pk: []
        for category in categories
    }

    for product in products:

        grouped_products[
            product.shop_category_id
        ].append(product)

    # -----------------------------------------------------
    # BUILD SECTIONS
    # -----------------------------------------------------

    sections = []

    for category in categories:

        category_products = grouped_products.get(
            category.pk,
            [],
        )

        if not category_products:
            continue

        has_more = (
            len(category_products) > SHOP_INITIAL_SIZE
        )

        visible_products = category_products[
            :SHOP_INITIAL_SIZE
        ]

        visible_products = prepare_shop_products(
            visible_products
        )

        sections.append({
            "category": category,
            "products": visible_products,
            "has_more": has_more,
            "next_offset": len(visible_products),
        })

    return sections, result_count


# =========================================================
# SECTION CACHE
# =========================================================

def get_shop_sections_payload(
    categories,
    query,
    discounted_only,
    sort,
):
    """
    کش HTML بخش‌های فروشگاه.
    """

    category_ids = [
        category.pk
        for category in categories
    ]

    cache_data = {
        "version": get_shop_cache_version(),
        "categories": category_ids,
        "query": query,
        "discounted": discounted_only,
        "sort": sort,
        "initial_size": SHOP_INITIAL_SIZE,
    }

    cache_hash = hashlib.md5(
        json.dumps(
            cache_data,
            ensure_ascii=False,
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()

    cache_key = f"shop:sections:v4:{cache_hash}"

    cached_payload = cache.get(cache_key)

    if cached_payload is not None:
        return cached_payload

    sections, result_count = build_shop_sections(
        categories=categories,
        query=query,
        discounted_only=discounted_only,
        sort=sort,
    )

    sections_html = render_to_string(
        "main_app/partials/shop_sections.html",
        {
            "sections": sections,
            "search_query": query,
        },
    )

    payload = {
        "sections_html": sections_html,
        "result_count": result_count,
    }

    cache.set(
        cache_key,
        payload,
        timeout=SHOP_SECTIONS_CACHE_TIMEOUT,
    )

    return payload


# =========================================================
# VIEW 1: SHOP
# =========================================================

@require_GET
def shop(request):
    """
    صفحه اصلی فروشگاه.
    """

    categories = get_shop_categories()

    filters = get_shop_filters(request)

    selected_categories, selected_category_id = (
        select_shop_categories(
            categories,
            filters["category_value"],
        )
    )

    payload = get_shop_sections_payload(
        categories=selected_categories,
        query=filters["query"],
        discounted_only=filters["discounted_only"],
        sort=filters["sort"],
    )

    context = {

        "categories": categories,

        "result_count": payload["result_count"],

        "search_query": filters["query"],

        "selected_category_id": selected_category_id,

        "discounted_only": filters["discounted_only"],

        "selected_sort": filters["sort"],

        "sections_html": payload["sections_html"],

        "shop_search_url": reverse(
            "main:shop_search"
        ),

        "shop_load_more_url": reverse(
            "main:shop_load_more"
        ),
    }

    return render(
        request,
        "main_app/shop.html",
        context,
    )


# =========================================================
# VIEW 2: AJAX SEARCH
# =========================================================

@require_GET
def shop_search(request):
    """
    جستجو و فیلترینگ بک‌اند.
    """

    categories = get_shop_categories()

    filters = get_shop_filters(request)

    selected_categories, selected_category_id = (
        select_shop_categories(
            categories,
            filters["category_value"],
        )
    )

    payload = get_shop_sections_payload(
        categories=selected_categories,
        query=filters["query"],
        discounted_only=filters["discounted_only"],
        sort=filters["sort"],
    )

    return JsonResponse({

        "success": True,

        "sections_html": payload["sections_html"],

        "result_count": payload["result_count"],

        "selected_category_id": selected_category_id,

    })


# =========================================================
# LOAD MORE CACHE KEY
# =========================================================

def get_shop_load_more_cache_key(
    category_id,
    offset,
    filters,
):

    cache_data = {

        "version": get_shop_cache_version(),

        "category": category_id,

        "offset": offset,

        "query": filters["query"],

        "discounted": filters["discounted_only"],

        "sort": filters["sort"],

        "size": SHOP_LOAD_MORE_SIZE,
    }

    digest = hashlib.md5(
        json.dumps(
            cache_data,
            ensure_ascii=False,
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()

    return f"shop:load-more:v4:{digest}"


# =========================================================
# VIEW 3: LOAD MORE
# =========================================================

@require_GET
def shop_load_more(request):
    """
    بارگذاری مستقل محصولات هر دسته‌بندی سطح سوم.
    """

    categories = get_shop_categories()

    filters = get_shop_filters(request)

    # -----------------------------------------------------
    # CATEGORY
    # -----------------------------------------------------

    try:

        category_id = int(
            request.GET.get(
                "section_category",
                "",
            )
        )

    except (TypeError, ValueError):

        return JsonResponse(
            {
                "success": False,
                "message": "شناسه دسته‌بندی معتبر نیست.",
            },
            status=400,
        )

    category = next(
        (
            item
            for item in categories
            if item.pk == category_id
        ),
        None,
    )

    if category is None:

        return JsonResponse(
            {
                "success": False,
                "message": "دسته‌بندی موردنظر پیدا نشد.",
            },
            status=404,
        )

    # -----------------------------------------------------
    # FILTER VALIDATION
    # -----------------------------------------------------

    if (
        filters["category_value"]
        and filters["category_value"] != str(category_id)
    ):

        return JsonResponse(
            {
                "success": False,
                "message": "درخواست دسته‌بندی نامعتبر است.",
            },
            status=400,
        )

    # -----------------------------------------------------
    # OFFSET
    # -----------------------------------------------------

    try:

        offset = int(
            request.GET.get(
                "offset",
                SHOP_INITIAL_SIZE,
            )
        )

    except (TypeError, ValueError):

        offset = SHOP_INITIAL_SIZE

    offset = max(
        0,
        min(offset, SHOP_MAX_OFFSET),
    )

    if offset % SHOP_LOAD_MORE_SIZE != 0:

        return JsonResponse(
            {
                "success": False,
                "message": "موقعیت بارگذاری معتبر نیست.",
            },
            status=400,
        )

    # -----------------------------------------------------
    # CACHE
    # -----------------------------------------------------

    cache_key = get_shop_load_more_cache_key(
        category_id=category_id,
        offset=offset,
        filters=filters,
    )

    cached_payload = cache.get(cache_key)

    if cached_payload is not None:

        return JsonResponse({
            "success": True,
            **cached_payload,
        })

    # -----------------------------------------------------
    # PRODUCTS
    # -----------------------------------------------------

    products_queryset = get_shop_product_queryset(
        category_ids=[category_id],
        query=filters["query"],
        discounted_only=filters["discounted_only"],
    )

    products = list(
        products_queryset

        .order_by(
            *get_shop_ordering(filters["sort"])
        )

        [offset:offset + SHOP_LOAD_MORE_SIZE + 1]
    )

    has_more = (
        len(products) > SHOP_LOAD_MORE_SIZE
    )

    visible_products = products[
        :SHOP_LOAD_MORE_SIZE
    ]

    visible_products = prepare_shop_products(
        visible_products
    )

    # -----------------------------------------------------
    # RENDER
    # -----------------------------------------------------

    products_html = render_to_string(
        "main_app/partials/shop_product_cards.html",
        {
            "products": visible_products,
        },
    )

    payload = {

        "html": products_html,

        "has_more": has_more,

        "next_offset": offset + len(visible_products),

    }

    cache.set(
        cache_key,
        payload,
        timeout=SHOP_LOAD_MORE_CACHE_TIMEOUT,
    )

    return JsonResponse({
        "success": True,
        **payload,
    })
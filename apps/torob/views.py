import json
import math

from django.db.models import Prefetch
from django.http import JsonResponse
from django.utils import timezone
from django.utils.html import strip_tags
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from apps.product.models import Product
from apps.discount.models import DiscountDetail


API_VERSION = "torob_api_v3"
PAGE_SIZE = 100
VALID_SORTS = {"date_added_desc", "date_updated_desc"}
CURSOR_SORT = "product_id_desc"


def _iso(dt):
    if dt is None:
        return None
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt, timezone.get_current_timezone())
    return timezone.localtime(dt).isoformat()


def _abs(request, url):
    if not url:
        return None
    if url.startswith("http://") or url.startswith("https://"):
        return url
    return request.build_absolute_uri(url)


def _page_url(request, p):
    try:
        return request.build_absolute_uri(p.get_absolute_url())
    except Exception:
        return request.build_absolute_uri(f"/product/{p.slug}/")


def _active_discount_pct(product):
    best = 0
    for dd in getattr(product, "active_discounts", []):
        pct = dd.discountBasket.discount or 0
        if pct > best:
            best = pct
    return min(best, 100)


def _serialize(request, p):
    prices = [
        int(s.finalPrice or s.price)
        for s in p.saleTypes.all()
        if s.isActive and (s.finalPrice or s.price)
    ]
    base_price = min(prices) if prices else 0

    discount_pct = _active_discount_pct(p)
    if base_price > 0 and discount_pct > 0:
        current_price = int(base_price * (100 - discount_pct) / 100)
        old_price = int(base_price)
    else:
        current_price = int(base_price)
        old_price = None

    availability = bool(
        p.isActive and p.stock and p.stock > 0 and current_price > 0
    )

    images = []
    if p.mainImage:
        images.append(_abs(request, p.mainImage.url))
    for g in p.galleries.all():
        if g.isActive and g.image:
            images.append(_abs(request, g.image.url))

    spec = {}
    for pf in p.featuresValue.all():
        if pf.feature_id and pf.value:
            spec[str(pf.feature.title)] = str(pf.value)

    cats = list(p.category.all())
    category_name = cats[0].title if cats else None

    short = strip_tags(p.shortDescription or "").strip() or None
    subtitle = p.brand.title if p.brand_id else None

    return {
        "page_unique": str(p.slug),
        "page_url": _page_url(request, p),
        "product_group_id": None,
        "title": (p.title or "")[:500],
        "subtitle": (subtitle[:500] if subtitle else None),
        "current_price": int(current_price),
        "old_price": old_price,
        "availability": availability,
        "category_name": (category_name[:200] if category_name else None),
        "image_links": images,
        "spec": spec,
        "guarantee": None,
        "short_desc": (short[:500] if short else None),
        "date_added": _iso(p.createdAt),
        "date_updated": _iso(p.updatedAt) or _iso(p.createdAt),
    }


def _envelope(products, *, current_page=None, total=None, max_pages=None, next_cursor=None):
    return {
        "api_version": API_VERSION,
        "current_page": current_page,
        "total": total,
        "max_pages": max_pages,
        "next_cursor": next_cursor,
        "products": products,
    }


def _error(message):
    return JsonResponse({"error": message}, status=400)


@csrf_exempt
@require_POST
def torob_products_view(request):
    try:
        data = json.loads(request.body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return _error("invalid JSON body")

    if not isinstance(data, dict) or not data:
        return _error("request body is empty or invalid")

    keys = set(data.keys())
    now = timezone.now()

    base_qs = (
        Product.objects
        .filter(isActive=True)
        .select_related("brand")
        .prefetch_related(
            "category",
            "galleries",
            "featuresValue__feature",
            "saleTypes",
            Prefetch(
                "productOfDiscount",
                queryset=DiscountDetail.objects.filter(
                    discountBasket__isActive=True,
                    discountBasket__startDate__lte=now,
                    discountBasket__endDate__gte=now,
                ).select_related("discountBasket"),
                to_attr="active_discounts",
            ),
        )
    )

    if keys == {"page_urls"}:
        urls = data["page_urls"]
        if not isinstance(urls, list) or not urls:
            return _error("page_urls must be a non-empty list of strings")
        if not all(isinstance(u, str) and u.strip() for u in urls):
            return _error("page_urls must contain only non-empty strings")
        slugs = [u.rstrip("/").rsplit("/", 1)[-1] for u in urls]
        slugs = [s for s in slugs if s]
        found = {p.slug: p for p in base_qs.filter(slug__in=slugs)}
        products = [found[s] for s in slugs if s in found]
        return JsonResponse(
            _envelope([_serialize(request, p) for p in products],
                      current_page=1, total=len(products), max_pages=1),
            status=200,
        )

    if keys == {"page_uniques"}:
        uniques = data["page_uniques"]
        if not isinstance(uniques, list) or not uniques:
            return _error("page_uniques must be a non-empty list of strings")
        if not all(isinstance(u, str) and u.strip() for u in uniques):
            return _error("page_uniques must contain only non-empty strings")
        found = {p.slug: p for p in base_qs.filter(slug__in=uniques)}
        products = [found[u] for u in uniques if u in found]
        return JsonResponse(
            _envelope([_serialize(request, p) for p in products],
                      current_page=1, total=len(products), max_pages=1),
            status=200,
        )

    if keys == {"page", "sort"}:
        sort = data["sort"]
        if not isinstance(sort, str) or sort not in VALID_SORTS:
            return _error(f"invalid sort value: {sort!r}")
        page = data["page"]
        if isinstance(page, bool) or not isinstance(page, int):
            return _error("page must be an integer")
        if page < 1:
            return _error("page must start from 1")
        ordering = "-createdAt" if sort == "date_added_desc" else "-updatedAt"
        qs = base_qs.order_by(ordering, "-id")
        total = qs.count()
        max_pages = math.ceil(total / PAGE_SIZE) if total else 0
        start = (page - 1) * PAGE_SIZE
        items = list(qs[start:start + PAGE_SIZE])
        return JsonResponse(
            _envelope([_serialize(request, p) for p in items],
                      current_page=page, total=total, max_pages=max_pages),
            status=200,
        )

    if keys == {"sort"} or keys == {"sort", "cursor"}:
        sort = data["sort"]
        if sort != CURSOR_SORT:
            return _error("sort must be product_id_desc in cursor mode")
        cursor = data.get("cursor")
        qs = base_qs.order_by("-id")
        if cursor is not None:
            if not isinstance(cursor, str) or not cursor:
                return _error("cursor must be a non-empty string")
            try:
                cid = int(cursor)
            except ValueError:
                return _error("invalid cursor value")
            qs = qs.filter(id__lt=cid)
        items = list(qs[:PAGE_SIZE])
        next_cursor = str(items[-1].id) if len(items) == PAGE_SIZE else None
        return JsonResponse(
            _envelope([_serialize(request, p) for p in items],
                      current_page=None, total=None, max_pages=None,
                      next_cursor=next_cursor),
            status=200,
        )

    if "page" in keys and "sort" not in keys:
        return _error("sort parameter is not provided")
    if "sort" in keys and "page" not in keys and "cursor" not in keys:
        return _error("page parameter is not provided")
    return _error(f"invalid or ambiguous parameters: {sorted(keys)}")

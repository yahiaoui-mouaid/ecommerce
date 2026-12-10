from datetime import timedelta

from django.conf import settings
from django.db.models import Sum
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.utils.cache import patch_vary_headers
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET

from apps.trends import services as trend_services
from apps.trends.models import SocialMediaComment, SocialMediaPost, WinningProduct

from ..access import dashboard_view


def _platform_choices():
    return [
        ("", _("Toutes")),
        (SocialMediaPost.Platform.FACEBOOK, "Facebook"),
        (SocialMediaPost.Platform.INSTAGRAM, "Instagram"),
        (SocialMediaPost.Platform.TIKTOK, "TikTok"),
    ]


@dashboard_view("catalog.view_product")
@require_GET
def winning_products(request):
    data = trend_services.winning_products_overview(
        period=request.GET.get("periode"),
        platform=request.GET.get("plateforme"),
        category=request.GET.get("categorie"),
    )
    context = {
        **data,
        "period_choices": trend_services.PERIOD_CHOICES,
        "platform_choices": _platform_choices(),
        "is_debug": settings.DEBUG,
    }
    is_htmx = request.headers.get("HX-Request") == "true"
    template = "dashboard/trends/_content.html" if is_htmx else "dashboard/trends/list.html"
    response = render(request, template, context)
    patch_vary_headers(response, ["HX-Request"])
    return response


@dashboard_view("catalog.view_product")
@require_GET
def winning_product_detail(request, slug):
    product = get_object_or_404(WinningProduct, slug=slug)
    data = trend_services.winning_product_analytics(
        product=product,
        period=request.GET.get("periode"),
        platform=request.GET.get("plateforme"),
        sort=request.GET.get("tri"),
    )
    context = {
        **data,
        "period_choices": trend_services.PERIOD_CHOICES,
        "platform_choices": _platform_choices(),
        "sort_choices": trend_services.SORT_CHOICES,
    }
    is_htmx = request.headers.get("HX-Request") == "true"
    template = (
        "dashboard/trends/_detail_content.html" if is_htmx else "dashboard/trends/detail.html"
    )
    response = render(request, template, context)
    patch_vary_headers(response, ["HX-Request"])
    return response


@dashboard_view("catalog.view_product")
@require_GET
def winning_post_comments(request, slug, post_pk):
    product = get_object_or_404(WinningProduct, slug=slug)
    post = get_object_or_404(SocialMediaPost, pk=post_pk, product=product, is_cleaned=True)
    period = trend_services.normalize_period(request.GET.get("periode"))
    platform = trend_services.normalize_platform(request.GET.get("plateforme"))

    feed = trend_services.comments_feed(
        base_qs=post.comments.select_related("post"),
        intent=request.GET.get("intention"),
        sort=request.GET.get("tri"),
        query=request.GET.get("q"),
        page_number=request.GET.get("page"),
    )
    context = {
        **feed,
        "scope": "post",
        "product": product,
        "post": post,
        "post_platform": trend_services.PLATFORM_META[post.platform],
        "post_period_bucket": trend_services.post_period_bucket(post.published_at),
        "reported_total_comments": post.comments_count,
        "analyzed_posts_count": 1,
        "period": period,
        "period_days": trend_services.PERIOD_DAYS[period],
        "platform": platform,
        "sort_choices": trend_services.COMMENT_SORT_CHOICES,
        "base_url": reverse("dashboard:trend_post_comments", args=[product.slug, post.pk]),
    }
    is_htmx = request.headers.get("HX-Request") == "true"
    template = (
        "dashboard/trends/_comments_list.html" if is_htmx else "dashboard/trends/comments.html"
    )
    response = render(request, template, context)
    patch_vary_headers(response, ["HX-Request"])
    return response


@dashboard_view("catalog.view_product")
@require_GET
def winning_product_comments(request, slug):
    product = get_object_or_404(WinningProduct, slug=slug)
    period = trend_services.normalize_period(request.GET.get("periode"))
    platform = trend_services.normalize_platform(request.GET.get("plateforme"))
    cutoff = timezone.now() - timedelta(days=trend_services.PERIOD_DAYS[period])

    posts_qs = product.posts.filter(is_cleaned=True, published_at__gte=cutoff)
    if platform:
        posts_qs = posts_qs.filter(platform=platform)
    reported_total_comments = posts_qs.aggregate(total=Sum("comments_count"))["total"] or 0
    analyzed_posts_count = posts_qs.count()

    base_qs = SocialMediaComment.objects.select_related("post").filter(
        post__in=posts_qs, is_cleaned=True
    )
    feed = trend_services.comments_feed(
        base_qs=base_qs,
        intent=request.GET.get("intention"),
        sort=request.GET.get("tri"),
        query=request.GET.get("q"),
        page_number=request.GET.get("page"),
    )
    context = {
        **feed,
        "scope": "product",
        "product": product,
        "post": None,
        "reported_total_comments": reported_total_comments,
        "analyzed_posts_count": analyzed_posts_count,
        "period": period,
        "period_days": trend_services.PERIOD_DAYS[period],
        "platform": platform,
        "period_choices": trend_services.PERIOD_CHOICES,
        "sort_choices": trend_services.COMMENT_SORT_CHOICES,
        "base_url": reverse("dashboard:trend_product_comments", args=[product.slug]),
    }
    is_htmx = request.headers.get("HX-Request") == "true"
    template = (
        "dashboard/trends/_comments_list.html" if is_htmx else "dashboard/trends/comments.html"
    )
    response = render(request, template, context)
    patch_vary_headers(response, ["HX-Request"])
    return response


@dashboard_view("catalog.view_product")
@require_GET
def wholesale_prices(request):
    products = list(WinningProduct.objects.order_by("name"))
    products_by_slug = {p.slug: p for p in products}
    requested_slug = (request.GET.get("produit") or "").strip()
    selected = products_by_slug.get(requested_slug) or trend_services.default_winning_product()

    comparison = trend_services.wholesale_comparison(
        product=selected,
        source_dz=request.GET.get("source_dz"),
        source_cn=request.GET.get("source_cn"),
        sort=request.GET.get("tri"),
    )
    context = {
        **comparison,
        "products": products,
        "sort_choices": trend_services.WHOLESALE_SORT_CHOICES,
        "is_debug": settings.DEBUG,
    }
    is_htmx = request.headers.get("HX-Request") == "true"
    template = (
        "dashboard/trends/_wholesale_content.html" if is_htmx else "dashboard/trends/wholesale.html"
    )
    response = render(request, template, context)
    patch_vary_headers(response, ["HX-Request"])
    return response

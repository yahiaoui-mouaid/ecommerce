"""Transparent engagement-vs-subscribers analytics and ranking for Algerian winning products."""

from collections import defaultdict
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.core.paginator import Paginator
from django.db.models import Count
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .models import SocialMediaComment, SocialMediaPost, WholesaleOffer, WinningProduct

PERIOD_DAYS = {
    "7j": 7,
    "30j": 30,
    "90j": 90,
}
DEFAULT_PERIOD = "30j"

PERIOD_CHOICES = [
    ("7j", _("7 jours")),
    ("30j", _("30 jours")),
    ("90j", _("90 jours")),
]

SORT_CHOICES = [
    ("ratio", _("Meilleur % (Likes + Comm.) / Abonnés")),
    ("likes", _("Plus de j'aime")),
    ("comments", _("Plus de commentaires")),
    ("recent", _("Plus récents")),
]

PLATFORM_META = {
    SocialMediaPost.Platform.FACEBOOK: {
        "code": SocialMediaPost.Platform.FACEBOOK,
        "label": "Facebook",
        "badge_class": "bg-info-soft text-info",
        "bar_class": "bg-info",
        "progress_class": "[&::-moz-progress-bar]:bg-info [&::-webkit-progress-value]:bg-info",
    },
    SocialMediaPost.Platform.INSTAGRAM: {
        "code": SocialMediaPost.Platform.INSTAGRAM,
        "label": "Instagram",
        "badge_class": "bg-sale-soft text-sale",
        "bar_class": "bg-sale",
        "progress_class": "[&::-moz-progress-bar]:bg-sale [&::-webkit-progress-value]:bg-sale",
    },
    SocialMediaPost.Platform.TIKTOK: {
        "code": SocialMediaPost.Platform.TIKTOK,
        "label": "TikTok",
        "badge_class": "bg-[#eceef0] text-ink",
        "bar_class": "bg-ink",
        "progress_class": "[&::-moz-progress-bar]:bg-ink [&::-webkit-progress-value]:bg-ink",
    },
}

COMMENTS_PAGE_SIZE = 25

COMMENT_SORT_CHOICES = [
    ("recent", _("Plus récents")),
    ("likes", _("Plus aimés")),
]

COMMENT_INTENT_META = {
    SocialMediaComment.Intent.BUYING_INTENT: {
        "code": SocialMediaComment.Intent.BUYING_INTENT,
        "label": _("Intention d'achat"),
        "filter_label": _("Intention d'achat"),
        "badge_class": "bg-brand-soft text-brand",
    },
    SocialMediaComment.Intent.QUESTION: {
        "code": SocialMediaComment.Intent.QUESTION,
        "label": _("Question"),
        "filter_label": _("Questions"),
        "badge_class": "bg-info-soft text-info",
    },
    SocialMediaComment.Intent.PRAISE: {
        "code": SocialMediaComment.Intent.PRAISE,
        "label": _("Avis positif"),
        "filter_label": _("Avis positifs"),
        "badge_class": "bg-[#e7f6ee] text-[#0c6b4e]",
    },
    SocialMediaComment.Intent.OBJECTION: {
        "code": SocialMediaComment.Intent.OBJECTION,
        "label": _("Objection / doute"),
        "filter_label": _("Objections"),
        "badge_class": "bg-warn-soft text-warn",
    },
    SocialMediaComment.Intent.OTHER: {
        "code": SocialMediaComment.Intent.OTHER,
        "label": _("Autre"),
        "filter_label": _("Autres"),
        "badge_class": "bg-panel text-muted",
    },
}

COMMENT_FILTER_INTENTS = [
    SocialMediaComment.Intent.BUYING_INTENT,
    SocialMediaComment.Intent.QUESTION,
    SocialMediaComment.Intent.PRAISE,
    SocialMediaComment.Intent.OBJECTION,
]

WHOLESALE_DZ_PLATFORMS = (
    WholesaleOffer.Platform.TELEGRAM,
    WholesaleOffer.Platform.INSTAGRAM,
)

WHOLESALE_CN_PLATFORMS = (
    WholesaleOffer.Platform.CN_1688,
    WholesaleOffer.Platform.ALIBABA,
    WholesaleOffer.Platform.DHGATE,
    WholesaleOffer.Platform.MADE_IN_CHINA,
    WholesaleOffer.Platform.YIWUGO,
)

WHOLESALE_SORT_CHOICES = [
    ("prix", _("Meilleur prix")),
    ("moq", _("MOQ min")),
    ("recent", _("Récents")),
]

WHOLESALE_PLATFORM_META = {
    WholesaleOffer.Platform.TELEGRAM: {
        "code": WholesaleOffer.Platform.TELEGRAM,
        "label": "Telegram",
        "badge_class": "bg-info-soft text-info",
    },
    WholesaleOffer.Platform.INSTAGRAM: {
        "code": WholesaleOffer.Platform.INSTAGRAM,
        "label": "Instagram",
        "badge_class": "bg-sale-soft text-sale",
    },
    WholesaleOffer.Platform.CN_1688: {
        "code": WholesaleOffer.Platform.CN_1688,
        "label": "1688.com",
        "badge_class": "bg-warn-soft text-warn",
    },
    WholesaleOffer.Platform.ALIBABA: {
        "code": WholesaleOffer.Platform.ALIBABA,
        "label": "Alibaba",
        "badge_class": "bg-[#fff3e0] text-[#b45309]",
    },
    WholesaleOffer.Platform.DHGATE: {
        "code": WholesaleOffer.Platform.DHGATE,
        "label": "DHgate",
        "badge_class": "bg-[#efe9f8] text-[#5b3a99]",
    },
    WholesaleOffer.Platform.MADE_IN_CHINA: {
        "code": WholesaleOffer.Platform.MADE_IN_CHINA,
        "label": "Made-in-China",
        "badge_class": "bg-sale-soft text-sale",
    },
    WholesaleOffer.Platform.YIWUGO: {
        "code": WholesaleOffer.Platform.YIWUGO,
        "label": "Yiwugo",
        "badge_class": "bg-brand-soft text-brand",
    },
}


def normalize_period(period: str | None) -> str:
    return period if period in PERIOD_DAYS else DEFAULT_PERIOD


def normalize_platform(platform: str | None) -> str:
    return platform if platform in PLATFORM_META else ""


def normalize_sort(sort: str | None) -> str:
    valid = {code for code, _label in SORT_CHOICES}
    return sort if sort in valid else "ratio"


def compute_engagement_pct(likes: int, comments: int, subscribers: int) -> float:
    """Exact transparent formula: ((likes + comments) / max(subscribers, 1)) * 100."""
    return round(((likes + comments) / max(subscribers, 1)) * 100, 2)


def post_period_bucket(published_at, *, now=None) -> dict:
    """Classify a post into its 7j / 30j / 90j window bucket for clear UI badges."""
    now = now or timezone.now()
    age_days = max(0, (now - published_at).days)
    if age_days <= 7:
        return {
            "code": "7j",
            "label": _("7 jours"),
            "badge_class": "bg-brand-soft text-brand",
            "age_days": age_days,
        }
    if age_days <= 30:
        return {
            "code": "30j",
            "label": _("30 jours"),
            "badge_class": "bg-info-soft text-info",
            "age_days": age_days,
        }
    return {
        "code": "90j",
        "label": _("90 jours"),
        "badge_class": "bg-panel text-muted",
        "age_days": age_days,
    }


def _aggregate_product_rows(posts_by_product: dict[int, list[SocialMediaPost]], products_by_id):
    """Aggregate cleaned posts into per-product transparent engagement ratios and scores."""
    rows = []
    for product_id, posts in posts_by_product.items():
        if not posts:
            continue
        product = products_by_id[product_id]
        post_count = len(posts)
        total_likes = sum(p.likes_count for p in posts)
        total_comments = sum(p.comments_count for p in posts)
        total_interactions = total_likes + total_comments
        total_subs = sum(p.page_subscribers for p in posts)
        total_buying_intent = sum(p.buying_intent_comments for p in posts)
        avg_subscribers = round(total_subs / post_count)

        product_engagement_pct = compute_engagement_pct(total_likes, total_comments, total_subs)
        likes_pct = round((total_likes / max(total_subs, 1)) * 100, 2)
        comments_pct = round((total_comments / max(total_subs, 1)) * 100, 2)
        intent_share = total_buying_intent / max(total_comments, 1)

        platform_counts = defaultdict(int)
        for p in posts:
            platform_counts[p.platform] += 1
        top_platform_code = max(
            platform_counts.items(),
            key=lambda item: (item[1], item[0]),
        )[0]

        rows.append(
            {
                "product": product,
                "post_count": post_count,
                "total_likes": total_likes,
                "total_comments": total_comments,
                "total_interactions": total_interactions,
                "total_subs": total_subs,
                "total_buying_intent": total_buying_intent,
                "avg_subscribers": avg_subscribers,
                "likes_vs_subs_pct": likes_pct,
                "comments_vs_subs_pct": comments_pct,
                "product_engagement_pct": product_engagement_pct,
                # Alias kept for clear backwards compatibility in tests/callers.
                "avg_engagement_vs_subs_pct": product_engagement_pct,
                "intent_share_pct": round(intent_share * 100, 1),
                "top_platform": PLATFORM_META[top_platform_code],
                "platforms_present": [
                    PLATFORM_META[code]
                    for code in SocialMediaPost.Platform.values
                    if platform_counts.get(code)
                ],
                "_intent_share": intent_share,
            }
        )

    if not rows:
        return []

    max_ratio = max(r["product_engagement_pct"] for r in rows) or 1.0
    max_intent = max(r["_intent_share"] for r in rows) or 0.0
    max_posts = max(r["post_count"] for r in rows) or 1

    # Engagement vs. total subscribers drives 85% of the score so high-engagement niches always
    # outrank large pages with weak relative engagement.
    for row in rows:
        ratio_part = (row["product_engagement_pct"] / max_ratio) * 85.0
        intent_part = (row["_intent_share"] / max_intent) * 10.0 if max_intent > 0 else 0.0
        volume_part = (row["post_count"] / max_posts) * 5.0
        row["winning_score"] = min(100, round(ratio_part + intent_part + volume_part))
        row["ratio_bar_pct"] = min(
            100, max(4, round((row["product_engagement_pct"] / max_ratio) * 100))
        )
        row.pop("_intent_share", None)

    rows.sort(
        key=lambda r: (
            -r["product_engagement_pct"],
            -r["winning_score"],
            -r["total_interactions"],
            r["product"].slug,
        )
    )
    for idx, row in enumerate(rows, start=1):
        row["rank"] = idx
    return rows


def winning_products_overview(
    *,
    period: str | None = DEFAULT_PERIOD,
    platform: str | None = "",
    category: str | None = "",
    now=None,
) -> dict:
    """Compute ranked winning products and data-cleaning KPIs for the selected window."""
    period = normalize_period(period)
    platform = normalize_platform(platform)
    category = (category or "").strip()
    now = now or timezone.now()
    cutoff = now - timedelta(days=PERIOD_DAYS[period])

    all_categories = list(
        WinningProduct.objects.order_by("category_name")
        .values_list("category_name", flat=True)
        .distinct()
    )
    if category and category not in all_categories:
        category = ""

    products_qs = WinningProduct.objects.all()
    if category:
        products_qs = products_qs.filter(category_name=category)
    products_by_id = {p.pk: p for p in products_qs}

    posts_qs = SocialMediaPost.objects.filter(
        is_cleaned=True,
        published_at__gte=cutoff,
        product_id__in=products_by_id.keys(),
    )
    if platform:
        posts_qs = posts_qs.filter(platform=platform)

    posts_by_product: dict[int, list[SocialMediaPost]] = defaultdict(list)
    cleaned_posts = list(posts_qs)
    for post in cleaned_posts:
        posts_by_product[post.product_id].append(post)

    ranked = _aggregate_product_rows(posts_by_product, products_by_id)

    matched_products = [r["product"] for r in ranked] or list(products_by_id.values())
    total_cleaned_posts = len(cleaned_posts)
    total_removed_noise = sum(p.spam_or_duplicate_removed for p in matched_products)
    raw_from_models = sum(p.raw_posts_scraped for p in matched_products)
    total_raw_posts = max(raw_from_models, total_cleaned_posts + total_removed_noise)
    noise_removed_pct = (
        round((total_removed_noise / total_raw_posts) * 100, 1) if total_raw_posts > 0 else 0.0
    )

    period_likes = sum(p.likes_count for p in cleaned_posts)
    period_comments = sum(p.comments_count for p in cleaned_posts)
    period_subs = sum(p.page_subscribers for p in cleaned_posts)
    overall_engagement_pct = (
        compute_engagement_pct(period_likes, period_comments, period_subs)
        if total_cleaned_posts > 0
        else 0.0
    )

    return {
        "period": period,
        "period_days": PERIOD_DAYS[period],
        "platform": platform,
        "category": category,
        "categories": all_categories,
        "ranked": ranked,
        "top_three": ranked[:3],
        "other_products": ranked[3:],
        "summary": {
            "total_raw_posts": total_raw_posts,
            "total_removed_noise": total_removed_noise,
            "noise_removed_pct": noise_removed_pct,
            "total_cleaned_posts": total_cleaned_posts,
            "avg_engagement_vs_subs": overall_engagement_pct,
        },
        "has_any_products": WinningProduct.objects.exists(),
    }


def winning_product_analytics(
    *,
    product: WinningProduct,
    period: str | None = DEFAULT_PERIOD,
    platform: str | None = "",
    sort: str | None = "ratio",
    now=None,
) -> dict:
    """Detailed social post evidence, transparent formula math, and breakdowns for one product."""
    period = normalize_period(period)
    platform = normalize_platform(platform)
    sort = normalize_sort(sort)
    now = now or timezone.now()
    cutoff = now - timedelta(days=PERIOD_DAYS[period])

    # Compute the product's rank and winning score across all products in the same period.
    overview = winning_products_overview(period=period, now=now)
    rank_entry = next((r for r in overview["ranked"] if r["product"].pk == product.pk), None)

    period_posts = list(
        product.posts.filter(is_cleaned=True, published_at__gte=cutoff).order_by(
            "-published_at", "-pk"
        )
    )
    total_period_posts = len(period_posts)

    # Platform breakdown covers the selected period across all platforms.
    platform_groups: dict[str, list[SocialMediaPost]] = {
        code: [] for code in SocialMediaPost.Platform.values
    }
    for post in period_posts:
        platform_groups[post.platform].append(post)

    platform_breakdown = []
    for code in SocialMediaPost.Platform.values:
        plist = platform_groups[code]
        count = len(plist)
        pf_likes = sum(p.likes_count for p in plist)
        pf_comments = sum(p.comments_count for p in plist)
        pf_subs = sum(p.page_subscribers for p in plist)
        pf_ratio = compute_engagement_pct(pf_likes, pf_comments, pf_subs) if count else 0.0
        share_pct = round((count / total_period_posts) * 100) if total_period_posts else 0
        platform_breakdown.append(
            {
                **PLATFORM_META[code],
                "count": count,
                "share_pct": share_pct,
                "avg_ratio": pf_ratio,
                "likes": pf_likes,
                "comments": pf_comments,
                "subs": pf_subs,
            }
        )

    best_platform = None
    active_platforms = [b for b in platform_breakdown if b["count"] > 0]
    if active_platforms:
        best_platform = max(active_platforms, key=lambda b: (b["avg_ratio"], b["count"]))

    filtered_posts = [p for p in period_posts if not platform or p.platform == platform]
    max_post_ratio = max((p.engagement_vs_subs_pct for p in filtered_posts), default=0.0) or 1.0

    post_rows = [
        {
            "post": p,
            "platform": PLATFORM_META[p.platform],
            "period_bucket": post_period_bucket(p.published_at, now=now),
            "total_interactions": p.total_interactions,
            "likes_vs_subs_pct": p.likes_vs_subs_pct,
            "comments_vs_subs_pct": p.comments_vs_subs_pct,
            "engagement_vs_subs_pct": p.engagement_vs_subs_pct,
            "ratio_bar_pct": min(
                100, max(4, round((p.engagement_vs_subs_pct / max_post_ratio) * 100))
            ),
        }
        for p in filtered_posts
    ]

    if sort == "likes":
        post_rows.sort(
            key=lambda r: (-r["post"].likes_count, -r["engagement_vs_subs_pct"], -r["post"].pk)
        )
    elif sort == "comments":
        post_rows.sort(
            key=lambda r: (-r["post"].comments_count, -r["engagement_vs_subs_pct"], -r["post"].pk)
        )
    elif sort == "recent":
        post_rows.sort(key=lambda r: (-r["post"].published_at.timestamp(), -r["post"].pk))
    else:
        post_rows.sort(
            key=lambda r: (
                -r["engagement_vs_subs_pct"],
                -r["total_interactions"],
                -r["post"].published_at.timestamp(),
            )
        )

    filtered_count = len(filtered_posts)
    total_likes = sum(p.likes_count for p in filtered_posts)
    total_comments = sum(p.comments_count for p in filtered_posts)
    total_interactions = total_likes + total_comments
    total_subs = sum(p.page_subscribers for p in filtered_posts)
    total_buying_intent = sum(p.buying_intent_comments for p in filtered_posts)
    unique_pages = len({(p.platform, p.page_name) for p in filtered_posts})

    product_engagement_pct = (
        compute_engagement_pct(total_likes, total_comments, total_subs) if filtered_count else 0.0
    )
    likes_pct = round((total_likes / max(total_subs, 1)) * 100, 2) if filtered_count else 0.0
    comments_pct = round((total_comments / max(total_subs, 1)) * 100, 2) if filtered_count else 0.0
    engagement_bar_pct = min(100, max(0, round(product_engagement_pct))) if filtered_count else 0

    # Data cleaning funnel stats across the product's dataset.
    all_cleaned_count = product.posts.filter(is_cleaned=True).count()
    all_uncleaned_count = product.posts.filter(is_cleaned=False).count()
    removed_count = max(product.spam_or_duplicate_removed, all_uncleaned_count)
    raw_count = max(product.raw_posts_scraped, all_cleaned_count + removed_count)
    if raw_count > 0:
        kept_pct = round((all_cleaned_count / raw_count) * 100)
        kept_pct = max(0, min(100, kept_pct))
        removed_pct = 100 - kept_pct
    else:
        kept_pct = 0
        removed_pct = 0

    return {
        "product": product,
        "period": period,
        "period_days": PERIOD_DAYS[period],
        "platform": platform,
        "sort": sort,
        "rank": rank_entry["rank"] if rank_entry else None,
        "winning_score": rank_entry["winning_score"] if rank_entry else 0,
        "kpis": {
            "cleaned_posts": filtered_count,
            "unique_pages": unique_pages,
            "total_likes": total_likes,
            "total_comments": total_comments,
            "total_interactions": total_interactions,
            "total_subs": total_subs,
            "total_buying_intent": total_buying_intent,
            "product_engagement_pct": product_engagement_pct,
            "avg_engagement_ratio": product_engagement_pct,
            "engagement_bar_pct": engagement_bar_pct,
            "likes_vs_subs_pct": likes_pct,
            "comments_vs_subs_pct": comments_pct,
            "best_platform": best_platform,
        },
        "cleaning": {
            "raw_count": raw_count,
            "removed_count": removed_count,
            "kept_count": all_cleaned_count,
            "kept_pct": kept_pct,
            "removed_pct": removed_pct,
        },
        "platform_breakdown": platform_breakdown,
        "post_rows": post_rows,
    }


def normalize_comment_intent(intent: str | None) -> str:
    return intent if intent in COMMENT_INTENT_META else ""


def normalize_comment_sort(sort: str | None) -> str:
    valid = {code for code, _label in COMMENT_SORT_CHOICES}
    return sort if sort in valid else "recent"


def comments_feed(
    *,
    base_qs,
    intent: str | None = "",
    sort: str | None = "recent",
    query: str | None = "",
    page_number=None,
) -> dict:
    """Filter, count intents, sort, and paginate cleaned social media comments."""
    intent = normalize_comment_intent(intent)
    sort = normalize_comment_sort(sort)
    query = (query or "").strip()[:100]

    cleaned_qs = base_qs.filter(is_cleaned=True)

    counts_map = {
        row["intent"]: row["c"] for row in cleaned_qs.values("intent").annotate(c=Count("pk"))
    }
    total_cleaned = sum(counts_map.values())
    buying_count = counts_map.get(SocialMediaComment.Intent.BUYING_INTENT, 0)
    question_count = counts_map.get(SocialMediaComment.Intent.QUESTION, 0)
    praise_count = counts_map.get(SocialMediaComment.Intent.PRAISE, 0)
    objection_count = counts_map.get(SocialMediaComment.Intent.OBJECTION, 0)
    buying_pct = round((buying_count / total_cleaned) * 100, 1) if total_cleaned else 0.0

    intent_filters = [
        {"code": "", "label": _("Tous"), "count": total_cleaned},
        *[
            {
                "code": code,
                "label": COMMENT_INTENT_META[code]["filter_label"],
                "count": counts_map.get(code, 0),
            }
            for code in COMMENT_FILTER_INTENTS
        ],
    ]

    filtered_qs = cleaned_qs
    if intent:
        filtered_qs = filtered_qs.filter(intent=intent)
    if query:
        filtered_qs = filtered_qs.filter(body__icontains=query)

    if sort == "likes":
        filtered_qs = filtered_qs.order_by("-likes_count", "-posted_at", "-pk")
    else:
        filtered_qs = filtered_qs.order_by("-posted_at", "-pk")

    page_obj = Paginator(filtered_qs, COMMENTS_PAGE_SIZE).get_page(page_number)
    entries = [
        {
            "comment": c,
            "intent_meta": COMMENT_INTENT_META.get(
                c.intent, COMMENT_INTENT_META[SocialMediaComment.Intent.OTHER]
            ),
            "platform_meta": PLATFORM_META[c.post.platform],
        }
        for c in page_obj.object_list
    ]

    return {
        "intent": intent,
        "sort": sort,
        "query": query,
        "page_obj": page_obj,
        "entries": entries,
        "filtered_count": page_obj.paginator.count,
        "intent_filters": intent_filters,
        "breakdown": {
            "total_cleaned": total_cleaned,
            "buying_count": buying_count,
            "buying_pct": buying_pct,
            "question_count": question_count,
            "praise_count": praise_count,
            "objection_count": objection_count,
        },
    }


def normalize_wholesale_dz(source: str | None) -> str:
    return source if source in WHOLESALE_DZ_PLATFORMS else ""


def normalize_wholesale_cn(source: str | None) -> str:
    return source if source in WHOLESALE_CN_PLATFORMS else ""


def normalize_wholesale_sort(sort: str | None) -> str:
    valid = {code for code, _label in WHOLESALE_SORT_CHOICES}
    return sort if sort in valid else "prix"


def default_winning_product() -> WinningProduct | None:
    """Return the #1 ranked winning product (30j), falling back to alphabetical first."""
    overview = winning_products_overview(period=DEFAULT_PERIOD)
    if overview["ranked"]:
        return overview["ranked"][0]["product"]
    return WinningProduct.objects.order_by("name").first()


def _margin_metrics(product: WinningProduct, offer: WholesaleOffer | None) -> dict | None:
    if offer is None:
        return None
    landed = offer.landed_unit_cost_dzd
    retail_min = product.estimated_price_min or Decimal("0")
    retail_max = product.estimated_price_max or retail_min
    if retail_min <= 0 and retail_max <= 0:
        return None
    retail_mid = ((retail_min + retail_max) / Decimal("2")).quantize(
        Decimal("1"), rounding=ROUND_HALF_UP
    )
    profit_min = retail_min - landed
    profit_max = retail_max - landed
    profit_mid = retail_mid - landed
    pct_mid = round(float(profit_mid / retail_mid) * 100, 1) if retail_mid > 0 else 0.0
    return {
        "landed_dzd": landed,
        "retail_mid_dzd": retail_mid,
        "profit_min_dzd": profit_min,
        "profit_max_dzd": profit_max,
        "profit_mid_dzd": profit_mid,
        "margin_pct": pct_mid,
    }


def _sort_offers(offers: list[WholesaleOffer], sort: str) -> list[WholesaleOffer]:
    if sort == "moq":
        return sorted(offers, key=lambda o: (o.min_order_qty, o.landed_unit_cost_dzd, o.pk))
    if sort == "recent":
        return sorted(
            offers, key=lambda o: (-o.observed_at.timestamp(), o.landed_unit_cost_dzd, o.pk)
        )
    return sorted(
        offers,
        key=lambda o: (o.landed_unit_cost_dzd, o.min_order_qty, -o.observed_at.timestamp(), o.pk),
    )


def wholesale_comparison(
    *,
    product: WinningProduct | None,
    source_dz: str | None = "",
    source_cn: str | None = "",
    sort: str | None = "prix",
) -> dict:
    """Compare Algerian Telegram/Instagram wholesale offers vs. Chinese platforms."""
    source_dz = normalize_wholesale_dz(source_dz)
    source_cn = normalize_wholesale_cn(source_cn)
    sort = normalize_wholesale_sort(sort)

    if product is None:
        return {
            "selected_product": None,
            "source_dz": source_dz,
            "source_cn": source_cn,
            "sort": sort,
            "best_algeria_offer": None,
            "best_china_offer": None,
            "estimated_margin_algeria": None,
            "estimated_margin_china": None,
            "dz_offers": [],
            "cn_offers": [],
            "dz_filters": [],
            "cn_filters": [],
            "total_dz_count": 0,
            "total_cn_count": 0,
            "china_savings_dzd": None,
        }

    all_offers = list(product.wholesale_offers.all())
    all_dz = [o for o in all_offers if o.origin == WholesaleOffer.Origin.ALGERIA]
    all_cn = [o for o in all_offers if o.origin == WholesaleOffer.Origin.CHINA]

    best_dz = _sort_offers(all_dz, "prix")[0] if all_dz else None
    best_cn = _sort_offers(all_cn, "prix")[0] if all_cn else None

    dz_counts = defaultdict(int)
    for o in all_dz:
        dz_counts[o.platform] += 1
    cn_counts = defaultdict(int)
    for o in all_cn:
        cn_counts[o.platform] += 1

    dz_filters = [
        {"code": "", "label": _("Tous"), "count": len(all_dz)},
        *[
            {
                "code": code,
                "label": WHOLESALE_PLATFORM_META[code]["label"],
                "count": dz_counts.get(code, 0),
            }
            for code in WHOLESALE_DZ_PLATFORMS
        ],
    ]
    cn_filters = [
        {"code": "", "label": _("Toutes"), "count": len(all_cn)},
        *[
            {
                "code": code,
                "label": WHOLESALE_PLATFORM_META[code]["label"],
                "count": cn_counts.get(code, 0),
            }
            for code in WHOLESALE_CN_PLATFORMS
        ],
    ]

    filtered_dz = _sort_offers(
        [o for o in all_dz if not source_dz or o.platform == source_dz],
        sort,
    )
    filtered_cn = _sort_offers(
        [o for o in all_cn if not source_cn or o.platform == source_cn],
        sort,
    )

    dz_entries = [
        {
            "offer": o,
            "platform_meta": WHOLESALE_PLATFORM_META[o.platform],
            "is_best": best_dz is not None and o.pk == best_dz.pk,
            "landed_dzd": o.landed_unit_cost_dzd,
        }
        for o in filtered_dz
    ]
    cn_entries = [
        {
            "offer": o,
            "platform_meta": WHOLESALE_PLATFORM_META[o.platform],
            "is_best": best_cn is not None and o.pk == best_cn.pk,
            "landed_dzd": o.landed_unit_cost_dzd,
        }
        for o in filtered_cn
    ]

    margin_dz = _margin_metrics(product, best_dz)
    margin_cn = _margin_metrics(product, best_cn)
    china_savings_dzd = None
    if best_dz is not None and best_cn is not None:
        diff = best_dz.landed_unit_cost_dzd - best_cn.landed_unit_cost_dzd
        if diff > 0:
            china_savings_dzd = diff

    return {
        "selected_product": product,
        "source_dz": source_dz,
        "source_cn": source_cn,
        "sort": sort,
        "best_algeria_offer": best_dz,
        "best_algeria_meta": WHOLESALE_PLATFORM_META[best_dz.platform] if best_dz else None,
        "best_china_offer": best_cn,
        "best_china_meta": WHOLESALE_PLATFORM_META[best_cn.platform] if best_cn else None,
        "estimated_margin_algeria": margin_dz,
        "estimated_margin_china": margin_cn,
        "china_savings_dzd": china_savings_dzd,
        "dz_offers": dz_entries,
        "cn_offers": cn_entries,
        "dz_filters": dz_filters,
        "cn_filters": cn_filters,
        "total_dz_count": len(all_dz),
        "total_cn_count": len(all_cn),
    }

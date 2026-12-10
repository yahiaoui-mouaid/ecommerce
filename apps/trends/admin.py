from django.contrib import admin

from .models import SocialMediaComment, SocialMediaPost, WholesaleOffer, WinningProduct


class SocialMediaPostInline(admin.TabularInline):
    model = SocialMediaPost
    extra = 0
    fields = [
        "platform",
        "page_name",
        "page_subscribers",
        "likes_count",
        "comments_count",
        "buying_intent_comments",
        "is_cleaned",
        "published_at",
    ]
    readonly_fields = fields


@admin.register(WinningProduct)
class WinningProductAdmin(admin.ModelAdmin):
    list_display = [
        "name",
        "category_name",
        "raw_posts_scraped",
        "spam_or_duplicate_removed",
        "last_analyzed_at",
    ]
    list_filter = ["category_name"]
    search_fields = ["name", "slug", "category_name"]
    prepopulated_fields = {"slug": ("name",)}
    inlines = [SocialMediaPostInline]


@admin.register(SocialMediaPost)
class SocialMediaPostAdmin(admin.ModelAdmin):
    list_display = [
        "product",
        "platform",
        "page_name",
        "page_subscribers",
        "likes_count",
        "comments_count",
        "is_cleaned",
        "published_at",
    ]
    list_filter = ["platform", "is_cleaned", "published_at"]
    search_fields = ["page_name", "page_handle", "caption_excerpt", "product__name"]
    list_select_related = ["product"]


@admin.register(SocialMediaComment)
class SocialMediaCommentAdmin(admin.ModelAdmin):
    list_display = ["author_handle", "post", "intent", "likes_count", "is_cleaned", "posted_at"]
    list_filter = ["intent", "is_cleaned", "posted_at"]
    search_fields = ["author_handle", "body", "post__page_name", "post__product__name"]
    list_select_related = ["post", "post__product"]


@admin.register(WholesaleOffer)
class WholesaleOfferAdmin(admin.ModelAdmin):
    list_display = [
        "supplier_name",
        "product",
        "origin",
        "platform",
        "location",
        "unit_price_dzd",
        "estimated_shipping_dzd",
        "min_order_qty",
        "is_verified",
        "observed_at",
    ]
    list_filter = ["origin", "platform", "is_verified", "observed_at"]
    search_fields = ["supplier_name", "supplier_handle", "location", "offer_note", "product__name"]
    list_select_related = ["product"]

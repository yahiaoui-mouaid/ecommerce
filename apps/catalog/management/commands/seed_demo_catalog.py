import io
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify
from PIL import Image, ImageDraw

from apps.accounts.roles import OWNER
from apps.catalog import images
from apps.catalog.models import (
    Brand,
    Category,
    Product,
    ProductImage,
    ProductSpecification,
    ProductVariant,
)
from apps.inventory.services import adjust

# (category, parent, brand, name, [(label, price, sale, stock)], featured, colour)
DEMO = [
    (
        "Audio",
        None,
        "Marque A",
        "Casque Bluetooth à réduction de bruit",
        [("Noir", 11500, 8900, 14), ("Blanc", 11500, 8900, 6), ("Bleu nuit", 11500, 8900, 2)],
        True,
        "#2b3a55",
    ),
    ("Audio", None, "Marque C", "Écouteurs sans fil", [("", 4300, None, 0)], False, "#e2e2e2"),
    (
        "Cuisine",
        "Électroménager",
        "Marque B",
        "Bouilloire électrique 1,7 L",
        [("", 3200, None, 2)],
        True,
        "#c0c7c2",
    ),
    (
        "Cuisine",
        "Électroménager",
        "Marque B",
        "Mixeur plongeant 800 W",
        [("", 6200, 5400, 11)],
        False,
        "#8a9a92",
    ),
    (
        "Cuisine",
        "Électroménager",
        "Marque A",
        "Robot pâtissier 1 000 W",
        [("Rouge", 24500, None, 1), ("Gris", 24500, None, 5)],
        True,
        "#b3261e",
    ),
    (
        "Maison",
        "Électroménager",
        "Marque D",
        "Fer à repasser vapeur",
        [("", 4900, None, 9)],
        False,
        "#5b3a99",
    ),
    (
        "Téléphonie",
        None,
        "Marque C",
        "Batterie externe 20 000 mAh",
        [("", 4200, 3600, 20)],
        False,
        "#17201b",
    ),
    (
        "Beauté et soin",
        None,
        "Marque D",
        "Sèche-cheveux 2 200 W",
        [("", 3900, None, 3)],
        False,
        "#d97757",
    ),
]


def demo_photo(colour: str) -> SimpleUploadedFile:
    img = Image.new("RGB", (1200, 1200), "#eef1ee")
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((300, 300, 900, 900), radius=80, fill=colour)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return SimpleUploadedFile("demo.jpg", buf.getvalue(), content_type="image/jpeg")


class Command(BaseCommand):
    help = "Create a small demo catalog for local development (refuses to run with DEBUG off)."

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("Réservé au développement local (DEBUG=True).")

        with transaction.atomic():
            User = get_user_model()
            owner_group, _ = Group.objects.get_or_create(name=OWNER)
            owners = []
            for idx in (1, 2):
                demo_owner, created_owner = User.objects.get_or_create(
                    username=f"vendeur_demo_{idx}",
                    defaults={
                        "email": f"vendeur{idx}@example.com",
                        "is_active": True,
                    },
                )
                if created_owner:
                    demo_owner.set_unusable_password()
                    demo_owner.save(update_fields=["password"])
                demo_owner.groups.add(owner_group)
                owners.append(demo_owner)

            created_count = 0
            for i, (
                cat_name,
                parent_name,
                brand_name,
                name,
                variants,
                featured,
                colour,
            ) in enumerate(DEMO):
                owner = owners[i % len(owners)]
                parent = None
                if parent_name:
                    parent, _ = Category.objects.get_or_create(
                        slug=slugify(parent_name), defaults={"name": parent_name}
                    )
                category, _ = Category.objects.get_or_create(
                    slug=slugify(cat_name), defaults={"name": cat_name, "parent": parent}
                )
                brand, _ = Brand.objects.get_or_create(
                    slug=slugify(brand_name), defaults={"name": brand_name}
                )
                product, created = Product.objects.get_or_create(
                    slug=slugify(name),
                    defaults={
                        "owner": owner,
                        "name": name,
                        "category": category,
                        "brand": brand,
                        "short_description": "Produit de démonstration.",
                        "description": "Description de démonstration.\n\nRemplacez ce texte.",
                        "is_featured": featured,
                        "status": Product.Status.PUBLISHED,
                    },
                )
                if not created:
                    continue
                created_count += 1
                Product.objects.filter(pk=product.pk).update(
                    published_at=timezone.now() - timedelta(days=i)
                )
                for pos, (label, price, sale, stock) in enumerate(variants):
                    variant = ProductVariant.objects.create(
                        product=product,
                        owner=owner,
                        sku=f"DEMO-{product.pk:03d}-{pos}",
                        label=label,
                        price=Decimal(price),
                        sale_price=Decimal(sale) if sale else None,
                        cost_price=Decimal(price) * Decimal("0.6"),
                        position=pos,
                    )
                    if stock:
                        adjust(
                            variant.pk, stock, "receipt", user=None, note="Stock de démonstration"
                        )
                key, width, height = images.ingest(demo_photo(colour))
                ProductImage.objects.create(product=product, key=key, width=width, height=height)
                ProductSpecification.objects.create(
                    product=product, label="Garantie", value="[DURÉE]"
                )

            # Demonstrate two distinct owners listing the exact same product and SKU.
            phone_cat, _ = Category.objects.get_or_create(
                slug="telephonie", defaults={"name": "Téléphonie"}
            )
            apple_brand, _ = Brand.objects.get_or_create(slug="apple", defaults={"name": "Apple"})
            shared_specs = [
                (owners[0], "iphone-17-white", 219000, 8, "#f5f5f7"),
                (owners[1], "iphone-17-white-2", 214500, 5, "#e8ece9"),
            ]
            for idx, (owner, slug, price, stock, colour) in enumerate(shared_specs):
                product, created = Product.objects.get_or_create(
                    slug=slug,
                    defaults={
                        "owner": owner,
                        "name": "iPhone 17 White",
                        "category": phone_cat,
                        "brand": apple_brand,
                        "short_description": "256 Go · Blanc · Neuf sous scellé.",
                        "description": "Smartphone neuf avec garantie vendeur.",
                        "is_featured": idx == 0,
                        "status": Product.Status.PUBLISHED,
                    },
                )
                if not created:
                    continue
                created_count += 1
                variant = ProductVariant.objects.create(
                    product=product,
                    owner=owner,
                    sku="IPH17-WHT-256",
                    label="256 Go / Blanc",
                    price=Decimal(price),
                    cost_price=Decimal(price) * Decimal("0.8"),
                    position=0,
                )
                adjust(variant.pk, stock, "receipt", user=None, note="Stock de démonstration")
                key, width, height = images.ingest(demo_photo(colour))
                ProductImage.objects.create(product=product, key=key, width=width, height=height)

        self.stdout.write(
            self.style.SUCCESS(
                f"Catalogue de démonstration prêt ({created_count} nouveau(x) produit(s))."
            )
        )

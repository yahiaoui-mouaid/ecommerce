"""Localhost-only dummy data seeder for development and manual QA.

Refuses to run whenever settings.DEBUG is False. Uses only domain services
(images.ingest, inventory.services.adjust, orders.services.place_order/change_status,
ratings.services.submit_rating) so every ledger, stock lock, and rating invariant holds.
"""

import io
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from django.apps import apps as django_apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from PIL import Image, ImageDraw

from apps.accounts.roles import MANAGER, ORDER_AGENT, OWNER, sync_role_groups
from apps.catalog import images
from apps.catalog.models import (
    Brand,
    Category,
    Product,
    ProductImage,
    ProductSpecification,
    ProductVariant,
)
from apps.inventory.models import StockMovement
from apps.inventory.services import adjust
from apps.locations.models import Commune, Wilaya
from apps.orders import services as order_services
from apps.orders.models import Order, OrderItem, OrderStatusHistory

DEMO_MARKER = "seed_local_demo"
DEMO_PASSWORD = "DemoPass123!"  # noqa: S105
DEMO_PHOTOS_DIR = Path(settings.BASE_DIR) / "demo_photos"
PHOTO_EXTENSIONS = (
    (".jpg", "image/jpeg"),
    (".jpeg", "image/jpeg"),
    (".png", "image/png"),
    (".webp", "image/webp"),
)

# (wilaya_code, home_fee, stopdesk_fee, estimated_days)
DEMO_WILAYAS = [
    (16, 400, 250, 1),  # Alger
    (9, 450, 300, 1),  # Blida
    (15, 500, 350, 2),  # Tizi Ouzou
    (6, 550, 350, 2),  # Béjaïa
    (19, 550, 350, 2),  # Sétif
    (25, 600, 400, 2),  # Constantine
    (23, 650, 400, 2),  # Annaba
    (31, 600, 400, 2),  # Oran
    (13, 700, 450, 3),  # Tlemcen
    (30, 900, 600, 4),  # Ouargla
]

DEMO_OWNERS = [
    ("owner1", "owner1@demo.local", "Karim", "Bensalah"),
    ("owner2", "owner2@demo.local", "Nadia", "Khelifi"),
    ("owner3", "owner3@demo.local", "Yacine", "Boudjemaa"),
    ("owner4", "owner4@demo.local", "Meriem", "Touati"),
]

DEMO_TEAM = [
    ("manager1", MANAGER, "manager1@demo.local", "Sofiane", "Mansouri", "owner1"),
    ("agent1", ORDER_AGENT, "agent1@demo.local", "Lina", "Chabane", "owner1"),
]

DEMO_MANAGERS = [u[0] for u in DEMO_OWNERS] + [u[0] for u in DEMO_TEAM]

# (slug, name, parent_slug, sort_order)
DEMO_CATEGORIES = [
    ("telephonie", "Téléphonie", None, 1),
    ("audio", "Audio", None, 2),
    ("informatique", "Informatique", None, 3),
    ("electromenager", "Électroménager", None, 4),
    ("accessoires", "Accessoires", None, 5),
    ("smartphones", "Smartphones", "telephonie", 1),
    ("casques-ecouteurs", "Casques & Écouteurs", "audio", 1),
    ("pc-portables", "PC Portables", "informatique", 1),
    ("cuisine", "Cuisine", "electromenager", 1),
    ("maison", "Maison", "electromenager", 2),
]

DEMO_BRANDS = [
    ("apple", "Apple"),
    ("samsung", "Samsung"),
    ("sony", "Sony"),
    ("lenovo", "Lenovo"),
    ("bosch", "Bosch"),
    ("anker", "Anker"),
]

# Each dict describes one product with variants: (sku, label, price, sale_price, cost, stock)
DEMO_PRODUCTS = [
    {
        "slug": "iphone-17-white",
        "owner": "owner1",
        "category": "smartphones",
        "brand": "apple",
        "name": "iPhone 17 White",
        "short": "Écran OLED 120 Hz, puce A19, double capteur 48 Mpx — neuf sous scellé.",
        "desc": "Smartphone neuf sous scellé avec facture et garantie vendeur 12 mois.\n\n"
        "Livraison rapide avec paiement à la réception.",
        "featured": True,
        "status": Product.Status.PUBLISHED,
        "colour": "#243447",
        "accent": "#0e5a47",
        "specs": [
            ("Stockage", "256 Go / 512 Go"),
            ("Écran", '6,3" OLED 120 Hz'),
            ("Garantie", "12 mois"),
        ],
        "variants": [
            ("IPH17-WHT-256", "256 Go / Blanc", 219000, 209000, 175000, 12),
            ("IPH17-WHT-512", "512 Go / Blanc", 259000, None, 210000, 2),
        ],
    },
    {
        "slug": "iphone-17-white-vendeur-2",
        "owner": "owner2",
        "category": "smartphones",
        "brand": "apple",
        "name": "iPhone 17 White",
        "short": "256 Go · Blanc · Version internationale neuve, expédition le jour même.",
        "desc": "Modèle neuf scellé d'origine, testé avant expédition.\n\n"
        "Paiement en espèces au livreur à domicile ou en point relais.",
        "featured": False,
        "status": Product.Status.PUBLISHED,
        "colour": "#3b4d3f",
        "accent": "#d97757",
        "specs": [("Stockage", "256 Go"), ("Couleur", "Blanc"), ("Garantie", "12 mois")],
        "variants": [
            ("IPH17-WHT-256", "256 Go / Blanc", 214500, None, 172000, 9),
        ],
    },
    {
        "slug": "iphone-17-white-vendeur-3",
        "owner": "owner3",
        "category": "smartphones",
        "brand": "apple",
        "name": "iPhone 17 White",
        "short": "256 Go · Blanc · Livré avec verre trempé et coque transparente offerts.",
        "desc": "Coffret complet neuf avec accessoires de protection inclus.\n\n"
        "Confirmation par téléphone avant expédition.",
        "featured": False,
        "status": Product.Status.PUBLISHED,
        "colour": "#49525e",
        "accent": "#1d4e89",
        "specs": [
            ("Stockage", "256 Go"),
            ("Inclus", "Coque + verre trempé"),
            ("Garantie", "6 mois"),
        ],
        "variants": [
            ("IPH17-WHT-256", "256 Go / Blanc", 224000, 212000, 178000, 3),
        ],
    },
    {
        "slug": "galaxy-s26-ultra",
        "owner": "owner2",
        "category": "smartphones",
        "brand": "samsung",
        "name": "Samsung Galaxy S26 Ultra",
        "short": "Châssis titane, S Pen intégré et zoom optique avancé.",
        "desc": "Smartphone haut de gamme conçu pour la photo et la productivité.\n\n"
        "Batterie 5 000 mAh compatible charge rapide 45 W.",
        "featured": True,
        "status": Product.Status.PUBLISHED,
        "colour": "#1f2421",
        "accent": "#8a4b00",
        "specs": [
            ("Écran", '6,8" Dynamic AMOLED'),
            ("Stylet", "S Pen intégré"),
            ("Garantie", "12 mois"),
        ],
        "variants": [
            ("GAL-S26U-BLK", "256 Go / Titane Noir", 195000, 184000, 152000, 8),
            ("GAL-S26U-GRY", "512 Go / Titane Gris", 225000, None, 176000, 0),
        ],
    },
    {
        "slug": "sony-wh-1000xm6",
        "owner": "owner1",
        "category": "casques-ecouteurs",
        "brand": "sony",
        "name": "Casque Sony WH-1000XM6 ANC",
        "short": "Réduction de bruit active de référence, autonomie 35 heures.",
        "desc": "Casque circum-auriculaire Bluetooth multipoint avec étui de transport rigide.\n\n"
        "Charge rapide : 3 heures d'écoute en 3 minutes.",
        "featured": True,
        "status": Product.Status.PUBLISHED,
        "colour": "#2b3a55",
        "accent": "#0e5a47",
        "specs": [("Autonomie", "35 h avec ANC"), ("Connexion", "Bluetooth 5.4 / Jack 3,5 mm")],
        "variants": [
            ("SNY-XM6-BLK", "Noir Mat", 54000, 48500, 38000, 15),
            ("SNY-XM6-SLV", "Argent", 54000, None, 38000, 2),
        ],
    },
    {
        "slug": "airpods-pro-3",
        "owner": "owner2",
        "category": "casques-ecouteurs",
        "brand": "apple",
        "name": "Écouteurs AirPods Pro 3",
        "short": "Audio spatial adaptatif, boîtier MagSafe USB-C.",
        "desc": (
            "Écouteurs intra-auriculaires avec embouts silicone (4 tailles) et mode Transparence."
        ),
        "featured": False,
        "status": Product.Status.PUBLISHED,
        "colour": "#3d5a52",
        "accent": "#0e5a47",
        "specs": [("Boîtier", "MagSafe USB-C"), ("Résistance", "IP54 eau et poussière")],
        "variants": [
            ("APP3-USBC", "Blanc / USB-C", 42000, 38900, 31000, 14),
        ],
    },
    {
        "slug": "anker-soundcore-liberty-4",
        "owner": "owner3",
        "category": "casques-ecouteurs",
        "brand": "anker",
        "name": "Écouteurs Anker Soundcore Liberty 4",
        "short": "Double transducteur coaxial Hi-Res, réduction de bruit adaptative.",
        "desc": "Excellent rapport qualité-prix pour la musique et les appels quotidiens.",
        "featured": False,
        "status": Product.Status.PUBLISHED,
        "colour": "#1e3a5f",
        "accent": "#d97757",
        "specs": [("Autonomie", "9 h / 28 h avec boîtier"), ("Audio", "LDAC Hi-Res")],
        "variants": [
            ("ANK-LIB4-BLK", "Noir", 16500, None, 11500, 18),
            ("ANK-LIB4-BLU", "Bleu Nuit", 16500, 14900, 11500, 0),
        ],
    },
    {
        "slug": "lenovo-thinkpad-x1-carbon",
        "owner": "owner1",
        "category": "pc-portables",
        "brand": "lenovo",
        "name": "Lenovo ThinkPad X1 Carbon Gen 13",
        "short": 'Ultrabook professionnel 14" en fibre de carbone, poids 1,09 kg.',
        "desc": "Clavier AZERTY rétroéclairé, double Thunderbolt 4 et châssis certifié MIL-STD.",
        "featured": True,
        "status": Product.Status.PUBLISHED,
        "colour": "#17201b",
        "accent": "#b3261e",
        "specs": [
            ("Écran", '14" IPS 2.8K'),
            ("Clavier", "AZERTY rétroéclairé"),
            ("Poids", "1,09 kg"),
        ],
        "variants": [
            ("LEN-X1-16", "16 Go / 512 Go SSD", 289000, None, 235000, 6),
            ("LEN-X1-32", "32 Go / 1 To SSD", 339000, 319000, 275000, 2),
        ],
    },
    {
        "slug": "macbook-air-m4",
        "owner": "owner4",
        "category": "pc-portables",
        "brand": "apple",
        "name": 'MacBook Air 13" M4',
        "short": "Silencieux sans ventilateur, jusqu'à 18 h d'autonomie.",
        "desc": (
            "Ordinateur portable fin et léger idéal pour les études, le design et le développement."
        ),
        "featured": True,
        "status": Product.Status.PUBLISHED,
        "colour": "#2e364a",
        "accent": "#1d4e89",
        "specs": [("Puce", "Apple M4"), ("Mémoire", "16 Go unifiée"), ("Autonomie", "18 heures")],
        "variants": [
            ("MBA-M4-256", "16 Go / 256 Go · Minuit", 215000, None, 175000, 7),
        ],
    },
    {
        "slug": "bosch-robot-patissier-mum5",
        "owner": "owner2",
        "category": "cuisine",
        "brand": "bosch",
        "name": "Robot pâtissier Bosch MUM5 1000 W",
        "short": "Bol inox 3,9 L, mouvement planétaire 3D et kit pâtisserie complet.",
        "desc": (
            "Moteur puissant 1 000 W avec 7 vitesses et fonction Pulse pour pâtes lourdes et"
            " crèmes."
        ),
        "featured": False,
        "status": Product.Status.PUBLISHED,
        "colour": "#8b2635",
        "accent": "#e3f0ea",
        "specs": [("Puissance", "1 000 W"), ("Capacité bol", "3,9 L inox")],
        "variants": [
            ("BSH-MUM5-WHT", "Blanc / Inox", 38500, 34900, 27000, 10),
            ("BSH-MUM5-RED", "Rouge", 39500, None, 27500, 1),
        ],
    },
    {
        "slug": "bosch-bouilloire-inox",
        "owner": "owner3",
        "category": "cuisine",
        "brand": "bosch",
        "name": "Bouilloire électrique Bosch 1,7 L",
        "short": "Corps inox brossé, filtre anticalcaire amovible et arrêt automatique.",
        "desc": "Ébullition rapide 2 400 W avec base pivotante 360° et indicateur de niveau d'eau.",
        "featured": False,
        "status": Product.Status.PUBLISHED,
        "colour": "#5f6f65",
        "accent": "#0e5a47",
        "specs": [("Capacité", "1,7 L"), ("Puissance", "2 400 W")],
        "variants": [
            ("BSH-KT17", "Inox brossé", 8900, 7500, 5600, 20),
        ],
    },
    {
        "slug": "bosch-aspirateur-unlimited",
        "owner": "owner4",
        "category": "maison",
        "brand": "bosch",
        "name": "Aspirateur balai sans fil Bosch Unlimited",
        "short": "Batterie interchangeable 18 V et brosse motorisée tous sols.",
        "desc": "Nettoyage puissant du sol au plafond avec vidage hygiénique sans sac.",
        "featured": False,
        "status": Product.Status.PUBLISHED,
        "colour": "#4a4e69",
        "accent": "#8a4b00",
        "specs": [("Autonomie", "40 min"), ("Filtration", "Filtre cartouche lavable")],
        "variants": [
            ("BSH-ASP-GRY", "Gris Anthracite", 46000, None, 34000, 0),
        ],
    },
    {
        "slug": "anker-powerbank-20k-65w",
        "owner": "owner1",
        "category": "accessoires",
        "brand": "anker",
        "name": "Batterie externe Anker 20 000 mAh 65 W",
        "short": "Charge rapide PC portable et smartphone via double port USB-C.",
        "desc": "Écran numérique indiquant la puissance de sortie et le temps restant en direct.",
        "featured": False,
        "status": Product.Status.PUBLISHED,
        "colour": "#22333b",
        "accent": "#0e5a47",
        "specs": [("Capacité", "20 000 mAh"), ("Puissance max", "65 W Power Delivery")],
        "variants": [
            ("ANK-PB20K", "Noir", 9800, 8400, 6200, 25),
        ],
    },
    {
        "slug": "samsung-chargeur-45w-brouillon",
        "owner": "owner1",
        "category": "accessoires",
        "brand": "samsung",
        "name": "Chargeur rapide Samsung 45 W (Brouillon)",
        "short": "Fiche produit en cours de préparation — invisible sur la boutique.",
        "desc": "Brouillon de démonstration pour vérifier l'aperçu gérant vs 404 client.",
        "featured": False,
        "status": Product.Status.DRAFT,
        "colour": "#6c757d",
        "accent": "#1d4e89",
        "specs": [("Puissance", "45 W Super Fast Charging")],
        "variants": [
            ("SAM-CHG45-DRF", "Noir USB-C", 4900, None, 3000, 10),
        ],
    },
    {
        "slug": "sony-enceinte-xb23-archivee",
        "owner": "owner3",
        "category": "audio",
        "brand": "sony",
        "name": "Enceinte Sony SRS-XB23 (Archivée)",
        "short": "Ancien modèle archivé — invisible sur la boutique.",
        "desc": "Produit archivé de démonstration.",
        "featured": False,
        "status": Product.Status.ARCHIVED,
        "colour": "#495057",
        "accent": "#b3261e",
        "specs": [("Étanchéité", "IP67")],
        "variants": [
            ("SNY-XB23-ARC", "Noir", 18500, None, 13000, 5),
        ],
    },
]

# 16 demo orders spanning every status, both delivery modes, flags, failed calls, and ratings.
DEMO_ORDERS = [
    # --- Owner 1: 5 delivered + rated (4.80 avg, 5 reviews -> Rank #1 on leaderboard) ---
    {
        "key": "demo-01",
        "product": "iphone-17-white",
        "variant_index": 0,
        "qty": 1,
        "customer_name": "Amine Benali",
        "phone": "0551000101",
        "wilaya": 16,
        "delivery_type": Order.DeliveryType.HOME,
        "address": "Rue Didouche Mourad, bât. 12",
        "flow": "delivered",
        "tracking": "YAL-DEMO-001",
        "rating": (5, "Service rapide et iPhone authentique sous scellé."),
        "sample_link": True,
    },
    {
        "key": "demo-02",
        "product": "sony-wh-1000xm6",
        "variant_index": 0,
        "qty": 1,
        "customer_name": "Sara Meziane",
        "phone": "0661000102",
        "wilaya": 31,
        "delivery_type": Order.DeliveryType.STOPDESK,
        "address": "Point relais Es-Sénia",
        "flow": "delivered",
        "tracking": "YAL-DEMO-002",
        "rating": (5, "خدمة ممتازة وتوصيل سريع جدًا."),
    },
    {
        "key": "demo-03",
        "product": "anker-powerbank-20k-65w",
        "variant_index": 0,
        "qty": 2,
        "customer_name": "Walid Cherif",
        "phone": "0771000103",
        "wilaya": 25,
        "delivery_type": Order.DeliveryType.HOME,
        "address": "Cité Boussouf, bloc C",
        "flow": "delivered",
        "tracking": "YAL-DEMO-003",
        "rating": (5, "Emballage très soigné, conforme à la description."),
    },
    {
        "key": "demo-04",
        "product": "lenovo-thinkpad-x1-carbon",
        "variant_index": 0,
        "qty": 1,
        "customer_name": "Ines Haddad",
        "phone": "0551000104",
        "wilaya": 19,
        "delivery_type": Order.DeliveryType.STOPDESK,
        "address": "Agence centre-ville Sétif",
        "flow": "delivered",
        "tracking": "YAL-DEMO-004",
        "rating": (5, "Vendeur sérieux, recommandé sans hésiter."),
    },
    {
        "key": "demo-05",
        "product": "anker-powerbank-20k-65w",
        "variant_index": 0,
        "qty": 1,
        "customer_name": "Riad Brahimi",
        "phone": "0661000105",
        "wilaya": 6,
        "delivery_type": Order.DeliveryType.HOME,
        "address": "Quartier Sidi Ahmed, imm. 4",
        "flow": "delivered",
        "tracking": "YAL-DEMO-005",
        "rating": (4, "Bon produit, livraison en 48h."),
    },
    # --- Owner 2: single 5-star rating (5.00 avg, 1 review -> Rank #2 behind Owner 1) ---
    {
        "key": "demo-06",
        "product": "galaxy-s26-ultra",
        "variant_index": 0,
        "qty": 1,
        "customer_name": "Kamel Ziane",
        "phone": "0771000106",
        "wilaya": 9,
        "delivery_type": Order.DeliveryType.HOME,
        "address": "Cité Ouled Yaïch, villa 19",
        "flow": "delivered",
        "tracking": "YAL-DEMO-006",
        "rating": (5, "Parfait, téléphone neuf et livraison rapide."),
    },
    # --- Owner 3: 3 mixed ratings (4, 3, 2 -> 3.00 avg, Rank #3) ---
    {
        "key": "demo-07",
        "product": "anker-soundcore-liberty-4",
        "variant_index": 0,
        "qty": 1,
        "customer_name": "Melissa Ait Ali",
        "phone": "0551000107",
        "wilaya": 15,
        "delivery_type": Order.DeliveryType.STOPDESK,
        "address": "Nouvelle-Ville Tizi Ouzou",
        "flow": "delivered",
        "tracking": "YAL-DEMO-007",
        "rating": (4, "Bon son, délai correct."),
    },
    {
        "key": "demo-08",
        "product": "bosch-bouilloire-inox",
        "variant_index": 0,
        "qty": 1,
        "customer_name": "Hichem Ferhat",
        "phone": "0661000108",
        "wilaya": 23,
        "delivery_type": Order.DeliveryType.HOME,
        "address": "Boulevard de la Révolution, apt 7",
        "flow": "delivered",
        "tracking": "YAL-DEMO-008",
        "rating": (3, "Produit correct mais livraison un peu lente."),
    },
    {
        "key": "demo-09",
        "product": "bosch-bouilloire-inox",
        "variant_index": 0,
        "qty": 2,
        "customer_name": "Nour El Houda",
        "phone": "0771000109",
        "wilaya": 13,
        "delivery_type": Order.DeliveryType.HOME,
        "address": "Imama, résidence Les Oliviers",
        "flow": "delivered",
        "tracking": "YAL-DEMO-009",
        "rating": (2, "التغليف كان متوسطًا وتأخر التوصيل."),
    },
    # --- Active / non-delivered workflow statuses ---
    {
        "key": "demo-10",
        "product": "iphone-17-white",
        "variant_index": 0,
        "qty": 1,
        "customer_name": "Mehdi Boudiaf",
        "phone": "0551000200",
        "wilaya": 16,
        "delivery_type": Order.DeliveryType.HOME,
        "address": "Hydra, rue des Pins n°8",
        "flow": "new_failed_call",
        "note": "Appeler après 17h",
    },
    {
        "key": "demo-11",
        "product": "airpods-pro-3",
        "variant_index": 0,
        "qty": 1,
        "customer_name": "Mehdi Boudiaf",
        "phone": "0551000200",  # Same open phone as demo-10 -> triggers is_flagged=True
        "wilaya": 16,
        "delivery_type": Order.DeliveryType.STOPDESK,
        "address": "Point relais Kouba",
        "flow": "new",
    },
    {
        "key": "demo-12",
        "product": "macbook-air-m4",
        "variant_index": 0,
        "qty": 1,
        "customer_name": "Amina Saidi",
        "phone": "0661000201",
        "wilaya": 30,
        "delivery_type": Order.DeliveryType.HOME,
        "address": "Cité Mekhadma, lot 24",
        "flow": "confirmed",
    },
    {
        "key": "demo-13",
        "product": "iphone-17-white-vendeur-2",
        "variant_index": 0,
        "qty": 1,
        "customer_name": "Bilal Kaci",
        "phone": "0771000202",
        "wilaya": 31,
        "delivery_type": Order.DeliveryType.STOPDESK,
        "address": "Point relais Canastel",
        "flow": "shipped",
        "tracking": "YAL-DEMO-013",
        "sample_link": True,  # Locked rating UI (SHIPPED, not yet delivered)
    },
    {
        "key": "demo-14",
        "product": "sony-wh-1000xm6",
        "variant_index": 0,
        "qty": 1,
        "customer_name": "Farid Ouali",
        "phone": "0551000203",
        "wilaya": 25,
        "delivery_type": Order.DeliveryType.HOME,
        "address": "Ali Mendjeli, UV 6",
        "flow": "returned_restock",
        "tracking": "YAL-DEMO-014",
    },
    {
        "key": "demo-15",
        "product": "bosch-robot-patissier-mum5",
        "variant_index": 0,
        "qty": 1,
        "customer_name": "Samira Amrani",
        "phone": "0661000204",
        "wilaya": 19,
        "delivery_type": Order.DeliveryType.HOME,
        "address": "Cité El Hidhab, bât. 9",
        "flow": "returned_damaged",
        "tracking": "YAL-DEMO-015",
    },
    {
        "key": "demo-16",
        "product": "anker-soundcore-liberty-4",
        "variant_index": 0,
        "qty": 1,
        "customer_name": "Tarek Rahmani",
        "phone": "0771000205",
        "wilaya": 9,
        "delivery_type": Order.DeliveryType.STOPDESK,
        "address": "Point relais Blida Centre",
        "flow": "cancelled",
    },
    {
        "key": "demo-17",
        "product": "macbook-air-m4",
        "variant_index": 0,
        "qty": 1,
        "customer_name": "Yasmine Mansour",
        "phone": "0771000206",
        "wilaya": 16,
        "delivery_type": Order.DeliveryType.HOME,
        "address": "Bab Ezzouar, cité 8 Mai 1945",
        "flow": "delivered",
        "escrow_flow": "released",
        "tracking": "YAL-DEMO-017",
        "sample_link": True,  # Unlocked rating UI (DELIVERED + RELEASED, unrated)
    },
    {
        "key": "demo-18",
        "product": "galaxy-s26-ultra",
        "variant_index": 0,
        "qty": 1,
        "customer_name": "Reda Benkhelifa",
        "phone": "0551000207",
        "wilaya": 16,
        "delivery_type": Order.DeliveryType.HOME,
        "address": "El Biar, rue Ali Khodja",
        "flow": "shipped",
        "escrow_flow": "disputed",
        "tracking": "YAL-DEMO-018",
    },
]


def _has_field(model, field_name: str) -> bool:
    return any(f.name == field_name for f in model._meta.get_fields())


def _demo_photo(colour: str, accent: str) -> SimpleUploadedFile:
    img = Image.new("RGB", (1200, 1200), "#eef1ee")
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((180, 180, 1020, 1020), radius=96, fill=colour)
    draw.rounded_rectangle((280, 760, 920, 900), radius=36, fill=accent)
    draw.ellipse((460, 320, 740, 600), fill="#f7f8f6")
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=88)
    return SimpleUploadedFile("demo.jpg", buf.getvalue(), content_type="image/jpeg")


def _ingest_product_photo(
    slug: str, colour: str, accent: str, photos_dir: Path | None = None
) -> tuple[object, int, int, bool]:
    """Ingest demo_photos/<slug>.<ext> when available and valid; fall back to placeholder."""
    directory = photos_dir if photos_dir is not None else DEMO_PHOTOS_DIR
    if directory.is_dir():
        for ext, content_type in PHOTO_EXTENSIONS:
            candidate = directory / f"{slug}{ext}"
            if not candidate.is_file():
                continue
            upload = SimpleUploadedFile(
                candidate.name, candidate.read_bytes(), content_type=content_type
            )
            try:
                key, width, height = images.ingest(upload)
                return key, width, height, True
            except ValidationError:
                continue
    key, width, height = images.ingest(_demo_photo(colour, accent))
    return key, width, height, False


def _demo_receipt_pdf(public_ref: str) -> SimpleUploadedFile:
    """Minimal valid single-page PDF receipt for local demo seeding."""
    payload = (
        b"%PDF-1.4\n"
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 300 144] >> endobj\n"
        b"trailer << /Root 1 0 R >>\n"
        b"%%EOF\n"
    )
    return SimpleUploadedFile(f"recu-{public_ref}.pdf", payload, content_type="application/pdf")


class Command(BaseCommand):
    help = "Populate realistic dummy data for local development only (requires DEBUG=True)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--reset",
            action="store_true",
            help="Remove previously seeded local demo data before re-seeding.",
        )

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("Réservé au développement local (DEBUG=True).")

        User = get_user_model()
        caps = {
            "product_owner": _has_field(Product, "owner"),
            "variant_owner": _has_field(ProductVariant, "owner"),
            "order_owner": _has_field(Order, "owner"),
            "seller_code": _has_field(User, "seller_code"),
            "parent_owner": _has_field(User, "parent_owner"),
            "ratings": django_apps.is_installed("apps.ratings"),
            "escrow": django_apps.is_installed("apps.escrow"),
            "trends": django_apps.is_installed("apps.trends"),
        }

        if options["reset"]:
            self._reset_demo_data(User, caps)

        sample_links = []
        with transaction.atomic():
            sync_role_groups()
            enabled_wilayas = self._enable_wilayas()
            users = self._seed_users(User, caps)
            categories, brands = self._seed_taxonomy()
            products, photo_stats = self._seed_products(users, categories, brands, caps)
            orders, sample_links = self._seed_orders(users, products, caps)
            ratings_created = self._seed_ratings(orders, caps)

        if caps["trends"]:
            call_command("seed_demo_trends", reset=options["reset"], stdout=self.stdout)

        self._print_summary(
            User=User,
            caps=caps,
            enabled_wilayas=enabled_wilayas,
            users=users,
            products=products,
            photo_stats=photo_stats,
            orders=orders,
            ratings_created=ratings_created,
            sample_links=sample_links,
        )

    def _reset_demo_data(self, User, caps):
        slugs = [p["slug"] for p in DEMO_PRODUCTS]
        with transaction.atomic():
            product_q = Q(slug__in=slugs)
            if caps["product_owner"]:
                product_q |= Q(owner__username__in=DEMO_MANAGERS)
            demo_product_ids = list(Product.objects.filter(product_q).values_list("pk", flat=True))
            demo_variant_ids = list(
                ProductVariant.objects.filter(product_id__in=demo_product_ids).values_list(
                    "pk", flat=True
                )
            )

            order_q = Q(utm_source=DEMO_MARKER) | Q(items__variant_id__in=demo_variant_ids)
            if caps["order_owner"]:
                order_q |= Q(owner__username__in=DEMO_MANAGERS)
            demo_order_ids = list(
                Order.objects.filter(order_q).distinct().values_list("pk", flat=True)
            )

            if caps["ratings"]:
                from apps.ratings.models import SellerRating

                rating_q = Q(order_id__in=demo_order_ids)
                if _has_field(SellerRating, "owner"):
                    rating_q |= Q(owner__username__in=DEMO_MANAGERS)
                SellerRating.objects.filter(rating_q).delete()

            if caps["escrow"]:
                from apps.escrow.models import (
                    EscrowLedgerEntry,
                    EscrowTransaction,
                    WhatsAppNotification,
                )

                escrow_q = Q(order_id__in=demo_order_ids) | Q(owner__username__in=DEMO_MANAGERS)
                escrows = list(EscrowTransaction.objects.filter(escrow_q))
                escrow_ids = [e.pk for e in escrows]
                receipt_files = [
                    (e.payment_receipt.storage, e.payment_receipt.name)
                    for e in escrows
                    if e.payment_receipt
                ]
                WhatsAppNotification.objects.filter(order_id__in=demo_order_ids).delete()
                EscrowLedgerEntry.objects.filter(escrow_id__in=escrow_ids).delete()
                EscrowTransaction.objects.filter(pk__in=escrow_ids).delete()
                for storage, name in receipt_files:
                    transaction.on_commit(lambda s=storage, n=name: s.delete(n))

            # QuerySet.delete() bypasses instance-level StockMovement.delete() protection.
            StockMovement.objects.filter(
                Q(order_id__in=demo_order_ids)
                | Q(variant_id__in=demo_variant_ids)
                | Q(created_by__username__in=DEMO_MANAGERS)
            ).delete()
            OrderStatusHistory.objects.filter(
                Q(order_id__in=demo_order_ids) | Q(changed_by__username__in=DEMO_MANAGERS)
            ).delete()
            OrderItem.objects.filter(
                Q(order_id__in=demo_order_ids) | Q(variant_id__in=demo_variant_ids)
            ).delete()
            Order.objects.filter(pk__in=demo_order_ids).delete()

            ProductImage.objects.filter(product_id__in=demo_product_ids).delete()
            ProductSpecification.objects.filter(product_id__in=demo_product_ids).delete()
            ProductVariant.objects.filter(pk__in=demo_variant_ids).delete()
            Product.objects.filter(pk__in=demo_product_ids).delete()

            # Remove demo categories/brands only when unused by any non-demo products.
            child_slugs = [slug for slug, _, parent, _ in DEMO_CATEGORIES if parent is not None]
            parent_slugs = [slug for slug, _, parent, _ in DEMO_CATEGORIES if parent is None]
            Category.objects.filter(slug__in=child_slugs, products__isnull=True).delete()
            Category.objects.filter(
                slug__in=parent_slugs, products__isnull=True, children__isnull=True
            ).delete()
            Brand.objects.filter(
                slug__in=[slug for slug, _ in DEMO_BRANDS], products__isnull=True
            ).delete()

            User.objects.filter(username__in=DEMO_MANAGERS).delete()

        self.stdout.write(self.style.WARNING("Anciennes données de démonstration supprimées."))

    def _enable_wilayas(self) -> int:
        count = 0
        for code, home_fee, stopdesk_fee, days in DEMO_WILAYAS:
            updated = Wilaya.objects.filter(code=code).update(
                is_deliverable=True,
                home_fee=Decimal(home_fee),
                stopdesk_fee=Decimal(stopdesk_fee),
                estimated_days=days,
            )
            count += updated
        return count

    def _seed_users(self, User, caps) -> dict:
        users = {}
        admin, created = User.objects.get_or_create(
            username="admin",
            defaults={
                "email": "admin@demo.local",
                "first_name": "Super",
                "last_name": "Admin",
                "is_staff": True,
                "is_superuser": True,
                "is_active": True,
            },
        )
        if created:
            admin.set_password(DEMO_PASSWORD)
            admin.save(update_fields=["password"])
        users["admin"] = admin

        owner_group = Group.objects.get(name=OWNER)
        for username, email, first_name, last_name in DEMO_OWNERS:
            user, created = User.objects.get_or_create(
                username=username,
                defaults={
                    "email": email,
                    "first_name": first_name,
                    "last_name": last_name,
                    "is_active": True,
                },
            )
            if created:
                user.set_password(DEMO_PASSWORD)
                user.save(update_fields=["password"])
            user.groups.add(owner_group)
            users[username] = user

        for username, role_name, email, first_name, last_name, parent_key in DEMO_TEAM:
            defaults = {
                "email": email,
                "first_name": first_name,
                "last_name": last_name,
                "is_active": True,
            }
            if caps["parent_owner"]:
                defaults["parent_owner"] = users[parent_key]
            user, created = User.objects.get_or_create(username=username, defaults=defaults)
            if created:
                user.set_password(DEMO_PASSWORD)
                user.save(update_fields=["password"])
            elif caps["parent_owner"] and user.parent_owner_id is None:
                user.parent_owner = users[parent_key]
                user.save(update_fields=["parent_owner"])
            user.groups.add(Group.objects.get(name=role_name))
            users[username] = user

        return users

    def _seed_taxonomy(self):
        categories = {}
        for slug, name, parent_slug, order in DEMO_CATEGORIES:
            parent = categories[parent_slug] if parent_slug else None
            cat, _ = Category.objects.get_or_create(
                slug=slug,
                defaults={
                    "name": name,
                    "parent": parent,
                    "sort_order": order,
                    "is_active": True,
                },
            )
            categories[slug] = cat

        brands = {}
        for slug, name in DEMO_BRANDS:
            brand, _ = Brand.objects.get_or_create(
                slug=slug, defaults={"name": name, "is_active": True}
            )
            brands[slug] = brand

        return categories, brands

    def _seed_products(self, users, categories, brands, caps) -> tuple[dict, dict]:
        now = timezone.now()
        products = {}
        photo_stats = {"real": 0, "placeholder": 0}
        for idx, spec in enumerate(DEMO_PRODUCTS):
            owner = users[spec["owner"]]
            defaults = {
                "name": spec["name"],
                "category": categories[spec["category"]],
                "brand": brands[spec["brand"]],
                "short_description": spec["short"],
                "description": spec["desc"],
                "is_featured": spec["featured"],
                "status": spec["status"],
            }
            if caps["product_owner"]:
                defaults["owner"] = owner

            product, created = Product.objects.get_or_create(slug=spec["slug"], defaults=defaults)
            products[spec["slug"]] = product
            if not created:
                continue

            if spec["status"] == Product.Status.PUBLISHED:
                Product.objects.filter(pk=product.pk).update(published_at=now - timedelta(days=idx))

            for pos, (sku, label, price, sale, cost, qty) in enumerate(spec["variants"]):
                actual_sku = sku
                if not caps["variant_owner"] and ProductVariant.objects.filter(sku=sku).exists():
                    actual_sku = f"{sku}-{spec['owner'].upper()}"

                v_kwargs = {
                    "product": product,
                    "sku": actual_sku,
                    "label": label,
                    "price": Decimal(price),
                    "sale_price": Decimal(sale) if sale is not None else None,
                    "sale_starts_at": now - timedelta(days=2) if sale is not None else None,
                    "sale_ends_at": now + timedelta(days=14) if sale is not None else None,
                    "cost_price": Decimal(cost),
                    "low_stock_threshold": 3,
                    "is_active": True,
                    "position": pos,
                }
                if caps["variant_owner"]:
                    v_kwargs["owner"] = owner

                variant = ProductVariant.objects.create(**v_kwargs)
                if qty > 0:
                    adjust(
                        variant.pk,
                        qty,
                        "receipt",
                        user=owner,
                        note="Stock de démonstration",
                    )

            key, width, height, used_real = _ingest_product_photo(
                spec["slug"], spec["colour"], spec["accent"]
            )
            photo_stats["real" if used_real else "placeholder"] += 1
            ProductImage.objects.create(
                product=product,
                key=key,
                width=width,
                height=height,
                alt_text=spec["name"],
                position=0,
            )
            for pos, (s_label, s_value) in enumerate(spec["specs"]):
                ProductSpecification.objects.create(
                    product=product, label=s_label, value=s_value, position=pos
                )

        return products, photo_stats

    def _seed_orders(self, users, products, caps):
        orders_by_key = {}
        sample_links = []
        escrow_services = None
        if caps["escrow"]:
            from apps.escrow import services as escrow_services

        for idx, spec in enumerate(DEMO_ORDERS, start=1):
            existing = Order.objects.filter(
                utm_source=DEMO_MARKER, utm_campaign=spec["key"]
            ).first()
            if existing is not None:
                orders_by_key[spec["key"]] = existing
                continue

            product = products[spec["product"]]
            variant = list(product.variants.order_by("position", "pk"))[spec["variant_index"]]
            wilaya = Wilaya.objects.get(code=spec["wilaya"])
            commune = Commune.objects.filter(wilaya=wilaya, is_active=True).order_by("pk").first()

            flow = spec["flow"]
            if "escrow_flow" in spec:
                escrow_flow = spec["escrow_flow"]
            elif flow == "delivered":
                escrow_flow = "paid_out" if idx <= 4 else "released"
            elif flow in ("confirmed", "shipped"):
                escrow_flow = "funds_held"
            elif flow in ("new", "new_failed_call", "cancelled"):
                escrow_flow = "awaiting_deposit"
            else:
                escrow_flow = "cod"

            payment_method = (
                Order.PaymentMethod.COD
                if escrow_flow == "cod" or not caps["escrow"]
                else Order.PaymentMethod.ESCROW
            )
            customer = {
                "customer_name": spec["customer_name"],
                "phone": spec["phone"],
                "wilaya": wilaya,
                "commune": commune,
                "commune_name": commune.name_fr if commune else wilaya.name_fr,
                "address": spec["address"],
                "delivery_type": spec["delivery_type"],
                "payment_method": payment_method,
                "phone_verified_at": (
                    timezone.now() if payment_method == Order.PaymentMethod.ESCROW else None
                ),
                "customer_note": spec.get("note", ""),
            }
            order, token = order_services.place_order(
                lines=[(variant.pk, spec["qty"])],
                customer=customer,
                attribution={"utm_source": DEMO_MARKER, "utm_campaign": spec["key"]},
                ip_hash="",
            )

            actor = getattr(product, "owner", None) or users["owner1"]
            admin_user = users["admin"]

            if caps["escrow"] and payment_method == Order.PaymentMethod.ESCROW:
                if escrow_flow == "awaiting_deposit" and flow == "new_failed_call":
                    escrow_services.record_buyer_payment_receipt(
                        order, receipt_file=_demo_receipt_pdf(order.public_ref)
                    )
                elif escrow_flow in ("funds_held", "released", "paid_out", "disputed"):
                    escrow_services.confirm_deposit_received(
                        order.escrow,
                        admin_user=admin_user,
                        payment_reference=f"BMOB-DEMO-{idx:03d}",
                        note="Dépôt confirmé (démo)",
                    )
                    order.refresh_from_db()

            if flow == "new_failed_call":
                order = order_services.record_failed_call(
                    order, user=users["agent1"], note="Sonnerie sans réponse"
                )
            elif flow == "confirmed":
                if order.status == Order.Status.NEW:
                    order = order_services.change_status(
                        order, Order.Status.CONFIRMED, user=actor, note="Confirmée par téléphone"
                    )
            elif flow == "shipped":
                if order.status == Order.Status.NEW:
                    order = order_services.change_status(
                        order, Order.Status.CONFIRMED, user=actor, note="Confirmée par téléphone"
                    )
                order = order_services.change_status(
                    order,
                    Order.Status.SHIPPED,
                    user=actor,
                    tracking_number=spec.get("tracking", ""),
                )
            elif flow == "delivered":
                if order.status == Order.Status.NEW:
                    order = order_services.change_status(
                        order, Order.Status.CONFIRMED, user=actor, note="Confirmée par téléphone"
                    )
                order = order_services.change_status(
                    order,
                    Order.Status.SHIPPED,
                    user=actor,
                    tracking_number=spec.get("tracking", ""),
                )
                order = order_services.change_status(order, Order.Status.DELIVERED, user=actor)
            elif flow == "returned_restock":
                order = order_services.change_status(
                    order, Order.Status.CONFIRMED, user=actor, note="Confirmée par téléphone"
                )
                order = order_services.change_status(
                    order,
                    Order.Status.SHIPPED,
                    user=actor,
                    tracking_number=spec.get("tracking", ""),
                )
                order = order_services.change_status(
                    order,
                    Order.Status.RETURNED,
                    user=actor,
                    restock=True,
                    note="Retour remis en stock",
                )
            elif flow == "returned_damaged":
                order = order_services.change_status(
                    order, Order.Status.CONFIRMED, user=actor, note="Confirmée par téléphone"
                )
                order = order_services.change_status(
                    order,
                    Order.Status.SHIPPED,
                    user=actor,
                    tracking_number=spec.get("tracking", ""),
                )
                order = order_services.change_status(
                    order,
                    Order.Status.RETURNED,
                    user=actor,
                    restock=False,
                    note="Retour endommagé",
                )
            elif flow == "cancelled":
                order = order_services.change_status(
                    order,
                    Order.Status.CANCELLED,
                    user=actor,
                    note="Client injoignable après 3 appels",
                )

            if caps["escrow"] and payment_method == Order.PaymentMethod.ESCROW:
                if escrow_flow in ("released", "paid_out"):
                    escrow = escrow_services.buyer_confirm_and_release(
                        order, note="Client satisfait (démo)"
                    )
                    if escrow_flow == "paid_out":
                        escrow_services.admin_mark_paid_out(
                            escrow,
                            admin_user=admin_user,
                            payout_reference=f"PAYOUT-DEMO-{idx:03d}",
                        )
                elif escrow_flow == "disputed":
                    escrow_services.buyer_open_dispute(
                        order,
                        reason="Accessoire manquant dans le colis reçu (litige de démonstration).",
                    )

            orders_by_key[spec["key"]] = order
            if spec.get("sample_link"):
                sample_links.append((order, token))

        return orders_by_key, sample_links

    def _seed_ratings(self, orders_by_key, caps) -> int:
        if not caps["ratings"]:
            return 0
        from apps.ratings import services as rating_services
        from apps.ratings.models import SellerRating

        created = 0
        for spec in DEMO_ORDERS:
            rating_spec = spec.get("rating")
            if not rating_spec:
                continue
            order = orders_by_key[spec["key"]]
            if SellerRating.objects.filter(order=order).exists():
                continue
            score, comment = rating_spec
            rating_services.submit_rating(order=order, score=score, comment=comment)
            created += 1
        return created

    def _print_summary(
        self,
        *,
        User,
        caps,
        enabled_wilayas,
        users,
        products,
        photo_stats,
        orders,
        ratings_created,
        sample_links,
    ):
        total_variants = ProductVariant.objects.filter(
            product__slug__in=[p["slug"] for p in DEMO_PRODUCTS]
        ).count()
        total_orders = Order.objects.filter(utm_source=DEMO_MARKER).count()
        total_ratings = 0
        if caps["ratings"]:
            from apps.ratings.models import SellerRating

            total_ratings = SellerRating.objects.filter(order__utm_source=DEMO_MARKER).count()

        self.stdout.write(self.style.SUCCESS("\nDonnées de démonstration locales prêtes :"))
        self.stdout.write(f"  • Wilayas livrables activées : {enabled_wilayas}")
        self.stdout.write(f"  • Utilisateurs de démo       : {len(users)}")
        self.stdout.write(f"  • Produits / variantes       : {len(products)} / {total_variants}")
        if photo_stats["real"] or photo_stats["placeholder"]:
            self.stdout.write(
                f"  • Photos importées           : {photo_stats['real']} depuis demo_photos/"
                f" · {photo_stats['placeholder']} générée(s)"
            )
        self.stdout.write(f"  • Commandes de démo          : {total_orders}")
        if caps["escrow"]:
            from apps.escrow.models import EscrowTransaction

            total_escrow = EscrowTransaction.objects.filter(order__utm_source=DEMO_MARKER).count()
            self.stdout.write(f"  • Transactions séquestre     : {total_escrow}")
        if caps["ratings"]:
            self.stdout.write(
                f"  • Évaluations vendeurs       : {total_ratings} ({ratings_created} nouvelle(s))"
            )

        self.stdout.write("\nConnexion tableau de bord : http://127.0.0.1:8000/gestion/")
        self.stdout.write(f"Mot de passe local (comptes créés) : {DEMO_PASSWORD}")
        for key in ["admin", *DEMO_MANAGERS]:
            user = User.objects.get(pk=users[key].pk)
            code_part = f" | ID vendeur: {user.seller_code}" if caps["seller_code"] else ""
            stats_part = (
                f" | {user.rating_avg}/5 ({user.rating_count} avis)"
                if caps["ratings"] and key.startswith("owner")
                else ""
            )
            self.stdout.write(f"  - {user.username:<10} ({user.role}){code_part}{stats_part}")

        if sample_links:
            self.stdout.write("\nLiens de confirmation et d'évaluation (exemples) :")
            for order, token in sample_links:
                has_rating = False
                if caps["ratings"]:
                    from apps.ratings.models import SellerRating

                    has_rating = SellerRating.objects.filter(order=order).exists()
                if has_rating:
                    note = "déjà évaluée"
                elif order.status == Order.Status.DELIVERED:
                    note = "prête à évaluer"
                else:
                    note = (
                        "fonds sécurisés — confirmation client prête · "
                        "évaluation verrouillée avant livraison"
                    )
                self.stdout.write(
                    f"  - {order.public_ref} [{order.get_status_display()} · {note}] : "
                    f"http://127.0.0.1:8000/commande/{token}/"
                )
                if caps["ratings"]:
                    self.stdout.write(
                        f"    Évaluer : http://127.0.0.1:8000/commande/{token}/evaluer/"
                    )

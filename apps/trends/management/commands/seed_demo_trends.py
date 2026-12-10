"""Localhost-only dummy data seeder for the Winning Products social analytics UI.

Populates `WinningProduct` and `SocialMediaPost` with realistic Algerian social media engagement
metrics (Facebook, Instagram, TikTok) so sellers can explore time-period rankings and post-level
analytics locally without any external scraping.
"""

from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.trends.models import (
    SocialMediaComment,
    SocialMediaPost,
    WholesaleOffer,
    WinningProduct,
)

FB = SocialMediaPost.Platform.FACEBOOK
IG = SocialMediaPost.Platform.INSTAGRAM
TT = SocialMediaPost.Platform.TIKTOK

BUY = SocialMediaComment.Intent.BUYING_INTENT
ASK = SocialMediaComment.Intent.QUESTION
POS = SocialMediaComment.Intent.PRAISE
OBJ = SocialMediaComment.Intent.OBJECTION
OTH = SocialMediaComment.Intent.OTHER

DEMO_HANDLES = [
    "@amine_dz16",
    "@sara.oran",
    "@karim_constantine",
    "@meriem.setif",
    "@youcef_blida",
    "@lina_bejaia",
    "@nabil.annaba",
    "@yasmine_tizi",
    "@walid_tlemcen",
    "@ines_alger",
    "@sofiane_dz31",
    "@rania.batna",
    "@bilal_chlef",
    "@nadia_mosta",
    "@mehdi_skikda",
    "@chaima_biskra",
    "@adel_ouargla",
    "@imene_tipaza",
    "@farid_jijel",
    "@houda_boumerdes",
    "@tarek_msila",
    "@manel_guelma",
    "@samir_tiaret",
    "@kamel_medea",
]

# Shared Algerian COD comment templates mixed with product-specific comments below.
SHARED_COMMENTS = [
    (BUY, "Chhal prix khouya ? Livraison l'Constantine ?"),
    (BUY, "بشحال خويا؟ كاين توصيل لـ 16 الجزائر؟"),
    (BUY, "Prix SVP en privé, je suis intéressé."),
    (BUY, "Je veux commander 2 pièces, comment faire ?"),
    (BUY, "شحال السعر مع التوصيل لوهران (ستوب ديسك)؟"),
    (BUY, "Livraison dispo pour Sétif ? Paiement à la réception ?"),
    (BUY, "توصيل لـ تيزي وزو شحال يدير؟ ندي وحدة."),
    (BUY, "Envoyez-moi le lien de commande SVP, je prends."),
    (BUY, "Khouya rani hab ncommandi, kayen livraison l'Annaba ?"),
    (POS, "Commandé la semaine passée, franchement top qualité !"),
    (POS, "وصلتني البارح، ما شاء الله تستاهل السعر."),
    (POS, "Livraison rapide en 24h sur Alger et produit conforme."),
    (OBJ, "Un peu cher par rapport aux autres pages."),
    (OBJ, "Est-ce que c'est l'original ou une copie ?"),
    (OTH, "Je tague mon frère @redouane_dz regarde ça !"),
    (OTH, "الله يبارك، بالتوفيق في البيع."),
]

PRODUCT_SPECIFIC_COMMENTS = {
    "mini-imprimante-thermique-bluetooth": [
        (ASK, "Les rouleaux de papier thermique se trouvent facilement en Algérie ?"),
        (ASK, "واش تطبع PDF والصور من الهاتف مباشرة عبر البلوتوث؟"),
        (ASK, "Est-ce qu'il y a des rouleaux autocollants inclus dans la boîte ?"),
        (POS, "Super pratique pour mes fiches de révision BAC, zéro encre !"),
        (BUY, "Je veux l'offre imprimante + 5 rouleaux, livraison Blida."),
        (OBJ, "L'impression reste lisible longtemps ou ça s'efface vite ?"),
    ],
    "brosse-soufflante-5-en-1": [
        (ASK, "كاين ضمان؟ واش فيها ألوان أخرى غير الوردي؟"),
        (ASK, "Est-ce qu'elle convient aux cheveux bouclés et épais ?"),
        (ASK, "La puissance est de combien de watts SVP ?"),
        (POS, "جربتها اليوم، النتيجة هايلة وما تحرقش الشعر."),
        (BUY, "Je veux le coffret complet 5-en-1 pour Béjaïa SVP."),
        (OBJ, "J'hésite, est-ce que les embouts tiennent bien en place ?"),
    ],
    "projecteur-galaxie-astronaute": [
        (ASK, "Il fonctionne sur batterie rechargeable ou uniquement branché USB ?"),
        (ASK, "واش فيها تيليكوموند ومؤقت إطفاء تلقائي؟"),
        (ASK, "La tête magnétique tourne vraiment dans tous les sens ?"),
        (POS, "Pris comme cadeau d'anniversaire, le rendu la nuit est incroyable !"),
        (BUY, "بشحال خويا؟ نحتاج زوج حبات لـ قسنطينة."),
        (OBJ, "Est-ce que la lumière laser ne dérange pas pour les enfants ?"),
    ],
    "ecouteurs-traduction-ia": [
        (ASK, "La traduction arabe / français marche bien même avec l'accent algérien ?"),
        (ASK, "Est-ce que la batterie tient vraiment toute la journée ?"),
        (ASK, "واش التطبيق تاع الترجمة مجاني ولا فيه اشتراك شهري؟"),
        (POS, "Testés en déplacement pro, la traduction instantanée bluffe tout le monde."),
        (BUY, "Je commande la version noire, stopdesk Alger Centre."),
        (OBJ, "Prix un peu élevé si c'est sans garantie écrite."),
    ],
    "aspirateur-sans-fil-voiture": [
        (ASK, "Le filtre HEPA est lavable à l'eau ou il faut le remplacer ?"),
        (ASK, "واش قوتو تكفي لسحب الرمل من طابي السيارة؟"),
        (ASK, "Combien de minutes d'autonomie sur une charge USB-C ?"),
        (POS, "Très pratique dans la boîte à gants, la fonction souffleur dépanne bien."),
        (BUY, "Chhal prix ? Livraison l'Tlemcen SVP."),
        (OBJ, "J'ai peur que l'aspiration soit trop faible comparé à un modèle 220V."),
    ],
    "lampadaire-led-angle-rgb": [
        (ASK, "Quelle est la hauteur exacte ? Montage facile sans outils ?"),
        (ASK, "تخدم بالتطبيق على الأندرويد والآيفون ولا غير تيليكوموند؟"),
        (ASK, "Est-ce que l'emballage protège bien la barre LED pendant la livraison ?"),
        (POS, "Installé dans mon setup gaming, la synchro musique rend super bien !"),
        (BUY, "Intéressé par l'offre duo salon (-15%), livraison Oran."),
        (OBJ, "Est-ce que la base est bien stable sur du carrelage ?"),
    ],
    "hachoir-electrique-mini-usb": [
        (ASK, "Le bol est en verre ou en plastique épais ?"),
        (ASK, "واش يرحي اللحم ولا غير الثوم والبصل والمعدنوس؟"),
        (ASK, "Combien de lames inox à l'intérieur ?"),
        (POS, "يفرم الثوم والبصل في ثواني، وفرلي بزاف وقت فالكوزينة."),
        (BUY, "Je prends 2 pièces pour ma mère et moi, livraison Tipaza."),
        (OBJ, "Le bol 250 ml a l'air un peu petit pour une grande famille."),
    ],
    "support-telephone-magnetique-voiture": [
        (ASK, "Est-ce que l'anneau métallique est inclus pour les téléphones Android ?"),
        (ASK, "يلصق مليح فطابلو دبور ولا غير فالزجاج؟"),
        (ASK, "L'aimant ne gêne pas le réseau ou le GPS du téléphone ?"),
        (POS, "Testé sur route dégradée et dos-d'âne, le téléphone ne bouge pas d'un mm."),
        (BUY, "بشحال زوج حبات مع التوصيل لـ سطيف؟"),
        (OBJ, "Avec la chaleur en été la ventouse ne finit pas par se décoller ?"),
    ],
    "montre-connectee-amoled": [
        (ASK, "Est-ce que la batterie tient vraiment 7 jours avec les appels BT ?"),
        (ASK, "واش تقرا الإشعارات بالعربية بشكل صحيح؟"),
        (ASK, "Les 2 bracelets offerts sont en silicone et métal ?"),
        (POS, "Écran AMOLED très lumineux même en plein soleil, bonne surprise."),
        (BUY, "Prix SVP ? Livraison Ouargla en stopdesk ?"),
        (OBJ, "Trop de modèles identiques sur Facebook, difficile de savoir la vraie qualité."),
    ],
}

SPAM_COMMENTS = [
    (OTH, "Gagnez 50 000 DA en cliquant sur mon profil >>> bit.ly/spam-demo"),
    (OTH, "Abonnez-vous à ma page pour un iPhone gratuit #concours #bot"),
]

DZ_WHOLESALERS = [
    (
        WholesaleOffer.Platform.TELEGRAM,
        "El Eulma Direct Gros",
        "t.me/el_eulma_gros_dz",
        "El Eulma (Sétif)",
        0.54,
        50,
        20,
        "1–2 jours",
        True,
        "Gros disponible El Eulma (Rue Dubaï) · carton de 20 pcs · envoi 58 wilayas.",
    ),
    (
        WholesaleOffer.Platform.TELEGRAM,
        "Hamiz Import Wholesale",
        "t.me/hamiz_import_gros",
        "El Hamiz (Alger)",
        0.58,
        0,
        10,
        "1 jour",
        True,
        "متوفر بالجملة الحميز · ابتداءً من 10 قطع · التسليم الفوري في المحل أو التوصيل.",
    ),
    (
        WholesaleOffer.Platform.INSTAGRAM,
        "Belfort Tech Grossiste",
        "@belfort_grossiste_dz",
        "Belfort (Alger)",
        0.61,
        50,
        12,
        "1–2 jours",
        True,
        "Arrivage neuf en gros Belfort · facture disponible · remise dès 3 cartons.",
    ),
    (
        WholesaleOffer.Platform.INSTAGRAM,
        "Oran COD Supply",
        "@oran_cod_gros",
        "Oran",
        0.64,
        80,
        6,
        "2–3 jours",
        False,
        "Petit lot test pour e-commerçants Ouest & Centre · paiement à la livraison gros.",
    ),
    (
        WholesaleOffer.Platform.TELEGRAM,
        "Constantine Stock Pro",
        "t.me/constantine_gros_pro",
        "Constantine",
        0.62,
        60,
        15,
        "2–3 jours",
        False,
        "عرض الجملة قسنطينة والشرق الجزائري · متوفر في المخزون بدون انتظار.",
    ),
]

# China platforms: (platform, supplier, handle, city, dzd_ratio, ship_ratio, currency,
#                   fx_per_dzd, moq, lead_time, verified, note)
# Reflects real structure: 1688 lowest factory price in CNY, Yiwugo competitive CNY,
# Alibaba & Made-in-China in USD bulk, DHgate higher unit price with small test MOQ.
CN_WHOLESALERS = [
    (
        WholesaleOffer.Platform.CN_1688,
        "Shenzhen Huazhi Factory Direct",
        "1688 · Shenzhen Factory",
        "Shenzhen",
        0.26,
        0.10,
        WholesaleOffer.Currency.CNY,
        Decimal("31.0"),
        50,
        "20–30 jours",
        True,
        "Prix usine direct 1688 (CNY) · achat via agent/transitaire Algérie recommandé.",
    ),
    (
        WholesaleOffer.Platform.YIWUGO,
        "Yiwu Futian Market Booth B4",
        "yiwugo · District 2",
        "Yiwu",
        0.29,
        0.11,
        WholesaleOffer.Currency.CNY,
        Decimal("31.0"),
        30,
        "22–35 jours",
        True,
        "Stand officiel marché de Yiwu · regroupement maritime/aérien vers Alger.",
    ),
    (
        WholesaleOffer.Platform.ALIBABA,
        "Guangzhou SmartSource Co., Ltd.",
        "Alibaba Verified · 6 yrs",
        "Guangzhou",
        0.34,
        0.11,
        WholesaleOffer.Currency.USD,
        Decimal("225.0"),
        50,
        "18–28 jours",
        True,
        "Fournisseur vérifié Alibaba Trade Assurance · personnalisation logo dès 100 pcs.",
    ),
    (
        WholesaleOffer.Platform.MADE_IN_CHINA,
        "Ningbo Eastern Export Mfg.",
        "Made-in-China Audited",
        "Ningbo",
        0.32,
        0.10,
        WholesaleOffer.Currency.USD,
        Decimal("225.0"),
        100,
        "25–40 jours",
        True,
        "Usine auditée OEM · tarif conteneur/LCL très compétitif pour gros volumes.",
    ),
    (
        WholesaleOffer.Platform.DHGATE,
        "SZ FastBatch Trading",
        "DHgate Top Merchant",
        "Shenzhen",
        0.41,
        0.12,
        WholesaleOffer.Currency.USD,
        Decimal("225.0"),
        5,
        "14–22 jours",
        False,
        "Petit lot test dès 5 pièces pour valider la qualité avant commande usine.",
    ),
]


def _round_dzd(amount: float, step: int = 50) -> Decimal:
    rounded = max(step, int(round(amount / step) * step))
    return Decimal(rounded)


def _build_demo_wholesale_offers(product: WinningProduct, prod_idx: int, now):
    """Build 5 Algerian (Telegram/Instagram) + 5 Chinese wholesale offers per WinningProduct."""
    retail_min = float(product.estimated_price_min or Decimal("3000"))
    offers = []

    for idx, spec in enumerate(DZ_WHOLESALERS):
        (
            platform,
            supplier,
            handle,
            city,
            ratio,
            ship_dzd,
            moq,
            lead_time,
            verified,
            note,
        ) = spec
        # Vary slightly per product so the cheapest Algerian hub shifts realistically across items.
        jitter = ((prod_idx + idx) % 3) * 0.015
        unit_dzd = _round_dzd(retail_min * (ratio + jitter), step=50)
        offers.append(
            WholesaleOffer(
                product=product,
                origin=WholesaleOffer.Origin.ALGERIA,
                platform=platform,
                supplier_name=supplier,
                supplier_handle=handle,
                location=city,
                unit_price_dzd=unit_dzd,
                estimated_shipping_dzd=Decimal(ship_dzd),
                original_price=unit_dzd,
                original_currency=WholesaleOffer.Currency.DZD,
                min_order_qty=moq,
                lead_time_days=lead_time,
                is_verified=verified,
                offer_note=note,
                source_url=f"https://example.invalid/demo/wholesale/dz/{product.slug}/{idx + 1}",
                observed_at=now - timedelta(hours=4 + idx * 9 + prod_idx * 2),
            )
        )

    for idx, spec in enumerate(CN_WHOLESALERS):
        (
            platform,
            supplier,
            handle,
            city,
            dzd_ratio,
            ship_ratio,
            currency,
            fx_rate,
            moq,
            lead_time,
            verified,
            note,
        ) = spec
        jitter = ((prod_idx * 2 + idx) % 3) * 0.01
        unit_dzd = _round_dzd(retail_min * (dzd_ratio + jitter), step=50)
        ship_dzd = _round_dzd(retail_min * ship_ratio, step=50)
        orig_price = (unit_dzd / fx_rate).quantize(Decimal("0.01"))
        offers.append(
            WholesaleOffer(
                product=product,
                origin=WholesaleOffer.Origin.CHINA,
                platform=platform,
                supplier_name=supplier,
                supplier_handle=handle,
                location=city,
                unit_price_dzd=unit_dzd,
                estimated_shipping_dzd=ship_dzd,
                original_price=orig_price,
                original_currency=currency,
                min_order_qty=moq,
                lead_time_days=lead_time,
                is_verified=verified,
                offer_note=note,
                source_url=f"https://example.invalid/demo/wholesale/cn/{product.slug}/{idx + 1}",
                observed_at=now - timedelta(hours=6 + idx * 14 + prod_idx * 3),
            )
        )

    return offers


def _build_demo_comments(post, slug: str, post_index: int, now):
    """Build 16–20 realistic cleaned comments + 2 hidden spam comments for one post."""
    specific = PRODUCT_SPECIFIC_COMMENTS.get(slug, [])
    pool = specific + SHARED_COMMENTS
    # Pick 16 to 20 cleaned comments deterministically per post.
    cleaned_count = min(len(pool), 16 + (post_index % 5))
    offset = (post_index * 3) % len(pool)
    ordered = pool[offset:] + pool[:offset]

    comments = []
    for i, (intent, body) in enumerate(ordered[:cleaned_count]):
        handle = DEMO_HANDLES[(post_index * 5 + i) % len(DEMO_HANDLES)]
        # Likes skew higher on buying-intent and praise comments.
        base_likes = (i * 7 + post_index * 3) % 24
        if intent in (BUY, POS):
            base_likes += 4
        # Spread comment timestamps from 15 min to ~36h after the parent post, never in the future.
        delta = timedelta(minutes=15 + i * 95 + (post_index * 17) % 45)
        posted_at = min(now - timedelta(minutes=5 + i), post.published_at + delta)
        comments.append(
            SocialMediaComment(
                post=post,
                author_handle=handle,
                body=body,
                intent=intent,
                likes_count=base_likes,
                is_cleaned=True,
                posted_at=posted_at,
            )
        )

    for j, (intent, body) in enumerate(SPAM_COMMENTS):
        posted_at = min(now - timedelta(minutes=10 + j), post.published_at + timedelta(hours=1 + j))
        comments.append(
            SocialMediaComment(
                post=post,
                author_handle=f"@spam_bot_{post_index}_{j}",
                body=body,
                intent=intent,
                likes_count=0,
                is_cleaned=False,
                posted_at=posted_at,
            )
        )
    return comments


# Each post tuple: (days_ago, platform, page_name, page_handle,
# subs, likes, comments, intent_comments, is_cleaned, caption)
DEMO_TRENDS = [
    {
        "slug": "mini-imprimante-thermique-bluetooth",
        "name": "Mini imprimante thermique Bluetooth",
        "category_name": "Gadgets & Études",
        "summary": (
            "Très forte traction chez les étudiants et petits commerces sans encre "
            "(papier thermique)."
        ),
        "price_min": "3800",
        "price_max": "5500",
        "raw_posts_scraped": 34,
        "spam_or_duplicate_removed": 24,
        "posts": [
            (
                1,
                TT,
                "Gadgets Alger",
                "@gadgets.alger",
                3200,
                1950,
                420,
                285,
                True,
                "Imprimez vos résumés de cours et étiquettes sans encre ! "
                "Livraison 58 wilayas, paiement à la livraison.",
            ),
            (
                3,
                IG,
                "DZ Unboxing",
                "@dz.unboxing",
                4800,
                2450,
                510,
                340,
                True,
                "Test complet de la mini imprimante poche Bluetooth — zéro cartouche. "
                "Commentez « PRIX » pour l'offre.",
            ),
            (
                5,
                FB,
                "Sétif Smart Shop",
                "@setif.smartshop",
                6400,
                2100,
                690,
                480,
                True,
                "متوفرة الآن! طابعة حرارية صغيرة بدون حبر للطلبة والتلخيص. "
                "السعر في التعليقات، التوصيل لـ 58 ولاية.",
            ),
            (
                14,
                TT,
                "Béjaïa Tech",
                "@bejaia.tech",
                9500,
                2600,
                460,
                290,
                True,
                "Chhal pratique pour les fiches BAC et université ! "
                "3 rouleaux offerts cette semaine.",
            ),
            (
                22,
                IG,
                "Oran Deals",
                "@oran.deals",
                14500,
                2900,
                520,
                310,
                True,
                "Offre rentrée : mini imprimante thermique + 5 rouleaux autocollants. "
                "Stopdesk dispo partout.",
            ),
            (
                44,
                FB,
                "Constantine Shop",
                "@constantine.shop",
                18000,
                2100,
                410,
                240,
                True,
                "Arrivage limité à Constantine et livraison express vers toutes les wilayas.",
            ),
            (
                66,
                TT,
                "Tech DZ Store",
                "@techdz.store",
                26000,
                3400,
                530,
                310,
                True,
                "Démonstration en 15 secondes depuis un téléphone Android et iPhone.",
            ),
            (
                2,
                FB,
                "Concours Spam DZ",
                "@spam.giveaway",
                12000,
                400,
                900,
                5,
                False,
                "Tag 5 amis pour gagner gratuitement (concours filtré automatiquement).",
            ),
        ],
    },
    {
        "slug": "brosse-soufflante-5-en-1",
        "name": "Brosse soufflante 5-en-1",
        "category_name": "Beauté & Soin",
        "summary": (
            "Forte demande féminine en avant/après sur Reels et TikTok "
            "avec taux élevé de questions prix."
        ),
        "price_min": "5900",
        "price_max": "8500",
        "raw_posts_scraped": 41,
        "spam_or_duplicate_removed": 31,
        "posts": [
            (
                2,
                IG,
                "Beauté Dzair",
                "@beaute.dzair",
                11000,
                2500,
                740,
                510,
                True,
                "Avant / après en 8 minutes à la maison ! "
                "5 embouts interchangeables. Livraison rapide 58 wilayas.",
            ),
            (
                5,
                TT,
                "Annaba Tendances",
                "@annaba.tendances",
                8500,
                2150,
                520,
                365,
                True,
                "Brushing salon à domicile sans abîmer les cheveux. "
                "Demandez le tarif en commentaire.",
            ),
            (
                10,
                TT,
                "Alger Beauty Box",
                "@alger.beautybox",
                3600,
                2450,
                680,
                495,
                True,
                "واش رأيكم فالنتيجة؟ مشط حراري 5 في 1 متوفر بكمية محدودة، الدفع عند الاستلام.",
            ),
            (
                15,
                IG,
                "Oran Glam DZ",
                "@oran.glamdz",
                4200,
                2750,
                720,
                530,
                True,
                "Plus besoin du coiffeur chaque semaine : "
                "volume + boucles + lissage dans un seul coffret.",
            ),
            (
                21,
                FB,
                "Maison & Beauté Blida",
                "@maison.blida",
                5100,
                2400,
                890,
                640,
                True,
                "Promo du mois : coffret brosse 5 en 1 garanti 3 mois. "
                "Écrivez votre wilaya pour commander.",
            ),
            (
                27,
                TT,
                "Tizi Home",
                "@tizi.home",
                6200,
                2600,
                610,
                410,
                True,
                "Unboxing réel du coffret 5-en-1 reçu aujourd'hui — chauffe super vite !",
            ),
            (
                48,
                IG,
                "Constantine Chic",
                "@constantine.chic",
                16000,
                3800,
                820,
                540,
                True,
                "Nouvel arrivage couleur rose gold et champagne. Stopdesk 400 DA.",
            ),
            (
                72,
                FB,
                "Beauté Dzair",
                "@beaute.dzair",
                15000,
                3100,
                760,
                490,
                True,
                "Retours de nos clientes à Alger, Oran et Sétif sur la brosse 5-en-1.",
            ),
            (
                12,
                IG,
                "Bot Promo Beauté",
                "@bot.promo.dz",
                9000,
                120,
                340,
                0,
                False,
                "Publication dupliquée et commentaires automatisés écartés par le nettoyage.",
            ),
        ],
    },
    {
        "slug": "projecteur-galaxie-astronaute",
        "name": "Projecteur galaxie astronaute",
        "category_name": "Maison & Déco",
        "summary": (
            "Pic viral massif sur 90 jours pour chambres et cadeaux avec démonstrations nocturnes."
        ),
        "price_min": "3200",
        "price_max": "4800",
        "raw_posts_scraped": 39,
        "spam_or_duplicate_removed": 29,
        "posts": [
            (
                4,
                IG,
                "Maison Moderne DZ",
                "@maison.moderne.dz",
                19000,
                2400,
                540,
                310,
                True,
                "Ambiance galaxie télécommandée avec minuterie pour chambre ou bureau. "
                "Paiement à la réception.",
            ),
            (
                17,
                FB,
                "Tizi Home",
                "@tizi.home",
                11500,
                2300,
                620,
                415,
                True,
                "فكرة هدية رائعة! جهاز عرض المجرة بالتحكم عن بعد، متوفر للتوصيل لكل الولايات.",
            ),
            (
                25,
                TT,
                "Gadgets Alger",
                "@gadgets.alger",
                8800,
                2650,
                590,
                390,
                True,
                "Regardez le rendu plafond éteint ! 8 modes nébuleuse + laser étoiles.",
            ),
            (
                38,
                TT,
                "Déco Chambre DZ",
                "@deco.chambre.dz",
                2900,
                2600,
                690,
                510,
                True,
                "La lampe astronaute qui cartonne partout en Algérie : "
                "tête magnétique orientable à 360°.",
            ),
            (
                47,
                IG,
                "Oran Déco Lights",
                "@oran.decolights",
                3400,
                2850,
                740,
                540,
                True,
                "Chhal chabba f lil ! Stock réapprovisionné, livraison 24-48h.",
            ),
            (
                58,
                TT,
                "Annaba Tendances",
                "@annaba.tendances",
                3800,
                2900,
                660,
                470,
                True,
                "Idée cadeau anniversaire / chambre ado : projecteur astronaute HD.",
            ),
            (
                71,
                FB,
                "Sétif Smart Shop",
                "@setif.smartshop",
                4600,
                2700,
                840,
                610,
                True,
                "عرض خاص على جهاز عرض الفضاء — اطلب الآن وادفع عند الاستلام.",
            ),
            (
                82,
                IG,
                "Constantine Shop",
                "@constantine.shop",
                5200,
                2800,
                790,
                560,
                True,
                "Dernières pièces de l'arrivage galaxie astronaute avant rupture.",
            ),
        ],
    },
    {
        "slug": "ecouteurs-traduction-ia",
        "name": "Écouteurs traduction IA temps réel",
        "category_name": "Tech & Audio",
        "summary": (
            "Nouveau produit en forte accélération cette semaine "
            "sur les pages tech et voyage en Algérie."
        ),
        "price_min": "6500",
        "price_max": "9800",
        "raw_posts_scraped": 27,
        "spam_or_duplicate_removed": 19,
        "posts": [
            (
                1,
                TT,
                "DZ Unboxing",
                "@dz.unboxing",
                4100,
                2150,
                460,
                325,
                True,
                "Test réel arabe ↔ français ↔ anglais en direct ! "
                "Ces écouteurs IA traduisent instantanément.",
            ),
            (
                3,
                IG,
                "Tech DZ Store",
                "@techdz.store",
                5600,
                2450,
                520,
                360,
                True,
                "Idéal pour voyage, études et appels pro : "
                "traduction 140 langues + réduction de bruit.",
            ),
            (
                6,
                FB,
                "Béjaïa Tech",
                "@bejaia.tech",
                7200,
                2100,
                630,
                445,
                True,
                "سماعات ذكية بالترجمة الفورية لأكثر من 140 لغة — "
                "كمية محدودة جداً، اكتب ولايتك للسعر.",
            ),
            (
                16,
                TT,
                "Gadgets Alger",
                "@gadgets.alger",
                12500,
                2650,
                480,
                305,
                True,
                "Déballage des écouteurs traducteurs IA : autonomie 24h avec boîtier USB-C.",
            ),
            (
                26,
                IG,
                "Oran Deals",
                "@oran.deals",
                18500,
                2500,
                420,
                250,
                True,
                "Disponible en noir et blanc nacré — test avant paiement possible.",
            ),
            (
                52,
                FB,
                "Constantine Shop",
                "@constantine.shop",
                22000,
                2100,
                390,
                220,
                True,
                "Premier arrivage d'écouteurs traduction temps réel en Algérie.",
            ),
        ],
    },
    {
        "slug": "aspirateur-sans-fil-voiture",
        "name": "Aspirateur sans fil voiture 3-en-1",
        "category_name": "Auto & Pratique",
        "summary": (
            "Best-seller constant sur Facebook et TikTok grâce aux "
            "démonstrations d'aspiration + souffleur."
        ),
        "price_min": "3500",
        "price_max": "5200",
        "raw_posts_scraped": 36,
        "spam_or_duplicate_removed": 26,
        "posts": [
            (
                2,
                FB,
                "Auto Accessoires Blida",
                "@auto.blida",
                6100,
                1950,
                610,
                435,
                True,
                "Aspire sable, miettes et poussière dans les recoins de votre voiture "
                "+ fonction souffleur USB-C !",
            ),
            (
                5,
                TT,
                "Oran Auto Clean",
                "@oran.autoclean",
                5400,
                1850,
                420,
                290,
                True,
                "Regardez ce qu'il sort sous les sièges en 20 secondes — "
                "rechargeable dans la boîte à gants.",
            ),
            (
                12,
                FB,
                "Sétif Smart Shop",
                "@setif.smartshop",
                7800,
                2350,
                740,
                530,
                True,
                "مكنسة سيارة لاسلكية قوية 3 في 1 مع شحن USB-C. التوصيل متوفر إلى 58 ولاية.",
            ),
            (
                19,
                IG,
                "Gadgets Alger",
                "@gadgets.alger",
                8900,
                2200,
                510,
                340,
                True,
                "Format compact + filtre HEPA lavable : pratique pour voiture, clavier et canapé.",
            ),
            (
                28,
                TT,
                "Béjaïa Tech",
                "@bejaia.tech",
                9600,
                2450,
                490,
                320,
                True,
                "Test de puissance d'aspiration réel sans montage. Prix promo cette semaine.",
            ),
            (
                45,
                FB,
                "Auto Accessoires Blida",
                "@auto.blida",
                11200,
                2150,
                620,
                410,
                True,
                "Nouveau lot filtre lavable + 4 embouts inclus. Paiement à la livraison.",
            ),
            (
                69,
                IG,
                "Constantine Shop",
                "@constantine.shop",
                14800,
                2300,
                480,
                295,
                True,
                "L'accessoire indispensable dans le coffre : aspirateur + souffleur compact.",
            ),
        ],
    },
    {
        "slug": "lampadaire-led-angle-rgb",
        "name": "Lampadaire LED d'angle RGB",
        "category_name": "Maison & Déco",
        "summary": "Très visuelle sur Instagram et TikTok pour setups gaming et salons modernes.",
        "price_min": "4900",
        "price_max": "7400",
        "raw_posts_scraped": 29,
        "spam_or_duplicate_removed": 21,
        "posts": [
            (
                3,
                IG,
                "Maison Moderne DZ",
                "@maison.moderne.dz",
                11800,
                2350,
                470,
                295,
                True,
                "Transformez un coin vide du salon en ambiance cinéma : "
                "contrôle appli Bluetooth + synchro musique.",
            ),
            (
                11,
                TT,
                "Setup Gaming DZ",
                "@setup.gaming.dz",
                6800,
                2100,
                390,
                255,
                True,
                "16 millions de couleurs, hauteur 1m40, montage en 2 minutes. Livraison protégée.",
            ),
            (
                20,
                IG,
                "Tizi Home",
                "@tizi.home",
                9400,
                2250,
                460,
                305,
                True,
                "مصباح زاوية LED RGB بتحكم عبر الهاتف مع تزامن الموسيقى — متوفر باللون الأسود.",
            ),
            (
                29,
                FB,
                "Oran Deals",
                "@oran.deals",
                15500,
                2400,
                580,
                370,
                True,
                "Offre duo salon : -15% sur le 2e lampadaire LED d'angle commandé.",
            ),
            (
                50,
                TT,
                "Annaba Tendances",
                "@annaba.tendances",
                13200,
                2550,
                490,
                310,
                True,
                "Le détail déco qui change toute une pièce la nuit.",
            ),
            (
                76,
                IG,
                "Maison Moderne DZ",
                "@maison.moderne.dz",
                17400,
                2900,
                530,
                325,
                True,
                "Stock renouvelé après rupture — télécommande incluse.",
            ),
        ],
    },
    {
        "slug": "hachoir-electrique-mini-usb",
        "name": "Hachoir électrique mini USB cuisine",
        "category_name": "Maison & Cuisine",
        "summary": "Produit petit panier à très fort volume de commentaires d'achat sur Facebook.",
        "price_min": "1800",
        "price_max": "2800",
        "raw_posts_scraped": 31,
        "spam_or_duplicate_removed": 23,
        "posts": [
            (
                4,
                FB,
                "Cuisine Pratique DZ",
                "@cuisine.pratique.dz",
                9800,
                1650,
                590,
                430,
                True,
                "Hache ail, oignons, persil et fruits secs en 5 secondes sans fil ! "
                "Bol 250 ml lavable.",
            ),
            (
                13,
                FB,
                "Maison & Beauté Blida",
                "@maison.blida",
                12400,
                1950,
                670,
                490,
                True,
                "مفرمة ثوم وبصل كهربائية صغيرة قابلة للشحن — "
                "السعر أقل من 2500 دج، الدفع عند الاستلام.",
            ),
            (
                23,
                TT,
                "Tizi Home",
                "@tizi.home",
                10600,
                1850,
                430,
                290,
                True,
                "Test en direct sur ail + coriandre : lames inox ultra rapides.",
            ),
            (
                41,
                FB,
                "Constantine Shop",
                "@constantine.shop",
                16200,
                2100,
                690,
                480,
                True,
                "Très pratique au quotidien — rechargeable sur chargeur téléphone.",
            ),
            (
                64,
                IG,
                "Oran Deals",
                "@oran.deals",
                19500,
                1800,
                420,
                265,
                True,
                "Format compact 3 lames inox : l'essentiel cuisine à petit prix.",
            ),
            (
                83,
                FB,
                "Cuisine Pratique DZ",
                "@cuisine.pratique.dz",
                14000,
                1900,
                580,
                410,
                True,
                "Livraison rapide dans les 58 wilayas, possibilité de commander 2 pièces.",
            ),
        ],
    },
    {
        "slug": "support-telephone-magnetique-voiture",
        "name": "Support téléphone magnétique voiture",
        "category_name": "Auto & Pratique",
        "summary": "Demande régulière sur Facebook et TikTok avec forte conversion sur pages auto.",
        "price_min": "1900",
        "price_max": "2900",
        "raw_posts_scraped": 24,
        "spam_or_duplicate_removed": 17,
        "posts": [
            (
                3,
                FB,
                "Auto Accessoires Blida",
                "@auto.blida",
                18500,
                1850,
                490,
                325,
                True,
                "Ventouse sous vide + aimant N52 ultra fort : "
                "ne bouge même pas sur les dos-d'âne !",
            ),
            (
                14,
                TT,
                "Oran Auto Clean",
                "@oran.autoclean",
                16200,
                1950,
                380,
                240,
                True,
                "Rotation 360° pliable, compatible iPhone MagSafe et tous Android (anneau inclus).",
            ),
            (
                24,
                FB,
                "Sétif Smart Shop",
                "@setif.smartshop",
                22000,
                2100,
                520,
                345,
                True,
                "حامل هاتف مغناطيسي قوي للسيارة — قابل للطي، لا يسقط مع المطبات.",
            ),
            (
                46,
                IG,
                "Tech DZ Store",
                "@techdz.store",
                27500,
                2200,
                390,
                225,
                True,
                "Finition alliage aluminium noir mat, fixation tableau de bord ou pare-brise.",
            ),
            (
                74,
                FB,
                "Constantine Shop",
                "@constantine.shop",
                31000,
                2300,
                470,
                290,
                True,
                "Offre 2 supports pour couple ou famille avec livraison réduite.",
            ),
        ],
    },
    {
        "slug": "montre-connectee-amoled",
        "name": "Montre connectée AMOLED appels BT",
        "category_name": "Tech & Audio",
        "summary": (
            "Beaucoup de vues sur grandes pages généralistes, mais engagement relatif "
            "plus faible face aux niches."
        ),
        "price_min": "5500",
        "price_max": "8200",
        "raw_posts_scraped": 32,
        "spam_or_duplicate_removed": 24,
        "posts": [
            (
                2,
                FB,
                "Mega Store Algérie",
                "@megastore.algerie",
                185000,
                2800,
                340,
                185,
                True,
                'Écran AMOLED 1.43", appels Bluetooth et 2 bracelets offerts. '
                "Livraison 58 wilayas.",
            ),
            (
                6,
                IG,
                "DZ Promo Officiel",
                "@dz.promo.officiel",
                142000,
                2350,
                260,
                130,
                True,
                "Nouvelle montre connectée sport & ville, autonomie 7 jours, étanche IP68.",
            ),
            (
                15,
                TT,
                "Algérie Shopping TV",
                "@algerie.shopping.tv",
                210000,
                3400,
                390,
                205,
                True,
                "Déballage rapide de la montre AMOLED avec appels directs depuis le poignet.",
            ),
            (
                27,
                FB,
                "Mega Store Algérie",
                "@megastore.algerie",
                190000,
                2450,
                310,
                165,
                True,
                "ساعة ذكية بشاشة AMOLED مع مكالمات بلوتوث — متوفرة باللون الأسود والفضي.",
            ),
            (
                49,
                IG,
                "DZ Promo Officiel",
                "@dz.promo.officiel",
                155000,
                2200,
                240,
                115,
                True,
                "Promotion de fin de semaine sur notre montre connectée best-seller.",
            ),
            (
                78,
                FB,
                "Algérie Shopping TV",
                "@algerie.shopping.tv",
                205000,
                2950,
                350,
                175,
                True,
                "Paiement à la livraison et vérification avant encaissement.",
            ),
            (
                5,
                FB,
                "Bot Ads Watch",
                "@bot.ads.watch",
                95000,
                90,
                15,
                0,
                False,
                "Copie publicitaire dupliquée supprimée lors du nettoyage.",
            ),
        ],
    },
]


class Command(BaseCommand):
    help = "Populate localhost-only dummy social media analytics for Winning Products (DEBUG=True)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--reset",
            action="store_true",
            help="Remove previously seeded demo winning products before re-seeding.",
        )

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("Réservé au développement local (DEBUG=True).")

        now = timezone.now()
        demo_slugs = [item["slug"] for item in DEMO_TRENDS]

        with transaction.atomic():
            if options["reset"]:
                WholesaleOffer.objects.filter(product__slug__in=demo_slugs).delete()
                SocialMediaComment.objects.filter(post__product__slug__in=demo_slugs).delete()
                SocialMediaPost.objects.filter(product__slug__in=demo_slugs).delete()
                WinningProduct.objects.filter(slug__in=demo_slugs).delete()

            created_products = 0
            created_posts = 0
            created_comments = 0
            created_offers = 0

            for prod_idx, item in enumerate(DEMO_TRENDS):
                product, was_created = WinningProduct.objects.get_or_create(
                    slug=item["slug"],
                    defaults={
                        "name": item["name"],
                        "category_name": item["category_name"],
                        "summary": item["summary"],
                        "estimated_price_min": Decimal(item["price_min"]),
                        "estimated_price_max": Decimal(item["price_max"]),
                        "raw_posts_scraped": item["raw_posts_scraped"],
                        "spam_or_duplicate_removed": item["spam_or_duplicate_removed"],
                        "last_analyzed_at": now - timedelta(hours=2),
                    },
                )
                if was_created:
                    created_products += 1

                if not product.posts.exists():
                    posts_to_create = []
                    for idx, entry in enumerate(item["posts"], start=1):
                        (
                            days_ago,
                            platform,
                            page_name,
                            page_handle,
                            subs,
                            likes,
                            comments,
                            intent_comments,
                            is_cleaned,
                            caption,
                        ) = entry
                        posts_to_create.append(
                            SocialMediaPost(
                                product=product,
                                platform=platform,
                                page_name=page_name,
                                page_handle=page_handle,
                                page_subscribers=subs,
                                caption_excerpt=caption,
                                likes_count=likes,
                                comments_count=comments,
                                buying_intent_comments=intent_comments,
                                is_cleaned=is_cleaned,
                                published_at=now - timedelta(days=days_ago, hours=idx),
                                post_url=f"https://example.invalid/demo/{item['slug']}/{idx}",
                            )
                        )
                    SocialMediaPost.objects.bulk_create(posts_to_create)
                    created_posts += len(posts_to_create)

                # Populate demo comments for any post that does not yet have comments (idempotent).
                comments_to_create = []
                for p_idx, post in enumerate(product.posts.order_by("pk"), start=1):
                    if post.comments.exists():
                        continue
                    comments_to_create.extend(_build_demo_comments(post, item["slug"], p_idx, now))
                if comments_to_create:
                    SocialMediaComment.objects.bulk_create(comments_to_create)
                    created_comments += len(comments_to_create)

                if not product.wholesale_offers.exists():
                    offers = _build_demo_wholesale_offers(product, prod_idx, now)
                    WholesaleOffer.objects.bulk_create(offers)
                    created_offers += len(offers)

        total_products = WinningProduct.objects.filter(slug__in=demo_slugs).count()
        total_cleaned = SocialMediaPost.objects.filter(
            product__slug__in=demo_slugs, is_cleaned=True
        ).count()
        total_comments = SocialMediaComment.objects.filter(
            post__product__slug__in=demo_slugs, is_cleaned=True
        ).count()
        total_offers = WholesaleOffer.objects.filter(product__slug__in=demo_slugs).count()
        self.stdout.write(
            self.style.SUCCESS(
                f"Tendances de démonstration prêtes : {total_products} produits "
                f"({created_products} nouveau(x)), {total_cleaned} publications nettoyées "
                f"({created_posts} créée(s)), {total_comments} commentaires nettoyés "
                f"({created_comments} créé(s)), {total_offers} offres de gros "
                f"({created_offers} créée(s))."
            )
        )

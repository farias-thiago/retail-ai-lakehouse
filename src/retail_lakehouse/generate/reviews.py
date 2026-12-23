"""Customer reviews in English, Spanish, French and German about orders placed during the replay window.

A review is written by a known customer account (``customer_key``) but does not carry the order or the product as
structured fields, as on most review forms. The text may cite the order number, may name the product in full, by
brand and model, or not at all, and talks about one to three aspects (quality, delivery, price, packaging,
support) with a sentiment each. The LLM step has to extract those fields; matching then has to find the order line
the review is about.

Ground truth per review: the order and product it is about, how they are mentioned, the aspects with sentiment, the
star rating and the language.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import pandas as pd

REVIEWS_PER_DAY = 25
ASPECTS = ["quality", "delivery", "price", "packaging", "support"]

LANGUAGE_BY_COUNTRY = {"DE": "de", "FR": "fr"}
SPANISH_SHARE_US = 0.25

PHRASES = {
    "en": {
        "open": ["I bought {product}.", "Review of {product}.", "Got {product} last week.", "About {product}:"],
        "open_none": ["Just got my package.", "My recent purchase.", "Quick review."],
        "order": ["Order {order}.", "(order #{order})", "Order number {order}."],
        "quality": {
            "pos": ["Build quality is excellent.", "It works perfectly."],
            "neg": ["It stopped working after two days.", "Feels cheap and flimsy."],
        },
        "delivery": {
            "pos": ["Delivery was fast, {days} days.", "Arrived earlier than expected."],
            "neg": ["Delivery took {days} days, way too long.", "The courier lost it for a week."],
        },
        "price": {
            "pos": ["Great value for the money.", "Cheaper than other stores."],
            "neg": ["Overpriced for what you get.", "The price went up right after I bought it."],
        },
        "packaging": {
            "pos": ["Nicely packed.", "The box was well protected."],
            "neg": ["The box arrived crushed.", "Packaging was damaged and a part was missing."],
        },
        "support": {
            "pos": ["Customer service was very helpful.", "Support answered within an hour."],
            "neg": ["Support never replied to my emails.", "Customer service was rude."],
        },
    },
    "es": {
        "open": ["Compré {product}.", "Opinión sobre {product}.", "Recibí {product} la semana pasada."],
        "open_none": ["Acabo de recibir mi pedido.", "Mi compra reciente."],
        "order": ["Pedido {order}.", "(pedido n.º {order})", "Número de pedido {order}."],
        "quality": {
            "pos": ["La calidad es excelente.", "Funciona perfectamente."],
            "neg": ["Dejó de funcionar a los dos días.", "Se siente barato y frágil."],
        },
        "delivery": {
            "pos": ["El envío fue rápido, {days} días.", "Llegó antes de lo previsto."],
            "neg": ["El envío tardó {days} días, demasiado.", "La mensajería lo perdió una semana."],
        },
        "price": {
            "pos": ["Muy buena relación calidad-precio.", "Más barato que en otras tiendas."],
            "neg": ["Demasiado caro para lo que es.", "Subieron el precio justo después de comprarlo."],
        },
        "packaging": {
            "pos": ["Muy bien embalado.", "La caja venía bien protegida."],
            "neg": ["La caja llegó aplastada.", "El embalaje venía roto y faltaba una pieza."],
        },
        "support": {
            "pos": ["El servicio al cliente fue muy amable.", "Soporte respondió en una hora."],
            "neg": ["Soporte nunca respondió mis correos.", "La atención al cliente fue grosera."],
        },
    },
    "fr": {
        "open": ["J'ai acheté {product}.", "Avis sur {product}.", "Reçu {product} la semaine dernière."],
        "open_none": ["Je viens de recevoir mon colis.", "Mon dernier achat."],
        "order": ["Commande {order}.", "(commande n° {order})", "Numéro de commande {order}."],
        "quality": {
            "pos": ["La qualité est excellente.", "Fonctionne parfaitement."],
            "neg": ["Il a cessé de fonctionner après deux jours.", "Ça fait bon marché et fragile."],
        },
        "delivery": {
            "pos": ["Livraison rapide, {days} jours.", "Arrivé plus tôt que prévu."],
            "neg": ["La livraison a pris {days} jours, beaucoup trop.", "Le transporteur l'a perdu une semaine."],
        },
        "price": {
            "pos": ["Excellent rapport qualité-prix.", "Moins cher qu'ailleurs."],
            "neg": ["Trop cher pour ce que c'est.", "Le prix a augmenté juste après mon achat."],
        },
        "packaging": {
            "pos": ["Très bien emballé.", "Le carton était bien protégé."],
            "neg": ["Le carton est arrivé écrasé.", "Emballage abîmé et une pièce manquante."],
        },
        "support": {
            "pos": ["Le service client a été très utile.", "Le support a répondu en une heure."],
            "neg": ["Le support n'a jamais répondu.", "Le service client a été désagréable."],
        },
    },
    "de": {
        "open": ["Ich habe {product} gekauft.", "Bewertung zu {product}.", "Letzte Woche {product} bekommen."],
        "open_none": ["Mein Paket ist gerade angekommen.", "Mein letzter Einkauf."],
        "order": ["Bestellung {order}.", "(Bestellnr. {order})", "Bestellnummer {order}."],
        "quality": {
            "pos": ["Die Verarbeitung ist ausgezeichnet.", "Funktioniert einwandfrei."],
            "neg": ["Nach zwei Tagen ging es kaputt.", "Wirkt billig und wackelig."],
        },
        "delivery": {
            "pos": ["Lieferung war schnell, {days} Tage.", "Früher als erwartet angekommen."],
            "neg": ["Die Lieferung dauerte {days} Tage, viel zu lang.", "Der Paketdienst hat es eine Woche verloren."],
        },
        "price": {
            "pos": ["Sehr gutes Preis-Leistungs-Verhältnis.", "Günstiger als anderswo."],
            "neg": ["Zu teuer für das, was man bekommt.", "Direkt nach dem Kauf wurde der Preis erhöht."],
        },
        "packaging": {
            "pos": ["Sehr gut verpackt.", "Der Karton war gut geschützt."],
            "neg": ["Der Karton kam zerdrückt an.", "Verpackung beschädigt, ein Teil fehlte."],
        },
        "support": {
            "pos": ["Der Kundenservice war sehr hilfsbereit.", "Der Support hat in einer Stunde geantwortet."],
            "neg": ["Der Support hat nie geantwortet.", "Der Kundenservice war unfreundlich."],
        },
    },
}

MODEL_CODE = re.compile(r"\b[A-Z]{1,2}\d{2,4}\b")


@dataclass
class Review:
    review_id: str
    review_ts: datetime
    customer_key: int
    text: str
    language: str
    rating: int
    true_order_key: int
    true_product_key: int
    product_mention: str  # full_name | brand_model | none
    product_text: str | None
    order_mentioned: bool
    aspects: dict[str, str]


def product_reference(rng: random.Random, product: dict) -> tuple[str, str | None]:
    kind = rng.choices(["full_name", "brand_model", "none"], weights=[45, 35, 20])[0]
    if kind == "full_name":
        return kind, product["product_name"]
    code = MODEL_CODE.search(product["product_name"])
    if kind == "brand_model" and code:
        return kind, f"{product['brand']} {code.group(0)}"
    return "none", None


def compose(
    rng: random.Random,
    lang: str,
    product_text: str | None,
    order_key: int | None,
    aspects: dict[str, str],
) -> str:
    bank = PHRASES[lang]
    parts = [rng.choice(bank["open"]).format(product=product_text) if product_text else rng.choice(bank["open_none"])]
    for aspect, sentiment in aspects.items():
        # Contoso delivers in a day or two, which cannot carry a complaint, so the number of days quoted follows the
        # sentiment: 2-4 days when praising the delivery, 7-15 when complaining (always plural in every language).
        days = rng.randint(2, 4) if sentiment == "pos" else rng.randint(7, 15)
        parts.append(rng.choice(bank[aspect][sentiment]).format(days=days))
    if order_key is not None:
        parts.insert(rng.randint(1, len(parts)), rng.choice(bank["order"]).format(order=order_key))
    text = " ".join(parts)
    if rng.random() < 0.15:
        text = text.lower()
    return text


def generate(
    orders: pd.DataFrame,
    order_rows: pd.DataFrame,
    products: pd.DataFrame,
    customers: pd.DataFrame,
    days: list[date],
    seed: int = 31,
) -> list[Review]:
    rng = random.Random(seed)
    product_by_key = {r["product_key"]: r for r in products.to_dict("records")}
    country = dict(zip(customers["customer_key"], customers["country"], strict=True))
    lines = order_rows.groupby("order_key")["product_key"].apply(list).to_dict()
    delivered = orders.assign(delivery=pd.to_datetime(orders["delivery_date"]).dt.date)
    out: list[Review] = []

    for day in days:
        eligible = delivered[(delivered["delivery"] <= day) & (delivered["delivery"] >= day - timedelta(days=21))]
        if eligible.empty:
            continue
        for _ in range(min(len(eligible), rng.randint(REVIEWS_PER_DAY - 6, REVIEWS_PER_DAY + 6))):
            order = eligible.iloc[rng.randrange(len(eligible))]
            product_key = rng.choice(lines[order["order_key"]])
            product = product_by_key[product_key]
            c = country[order["customer_key"]]
            lang = LANGUAGE_BY_COUNTRY.get(c, "es" if c == "US" and rng.random() < SPANISH_SHARE_US else "en")
            aspects = {
                a: rng.choices(["pos", "neg"], weights=[65, 35])[0]
                for a in rng.sample(ASPECTS, rng.choices([1, 2, 3], weights=[30, 45, 25])[0])
            }
            score = sum(1 if s == "pos" else -1 for s in aspects.values()) / len(aspects)
            rating = max(1, min(5, round(3 + 2 * score + rng.choice([-1, 0, 0, 0, 1]) * 0.6)))
            mention, product_text = product_reference(rng, product)
            order_mentioned = rng.random() < 0.4
            text = compose(rng, lang, product_text, order["order_key"] if order_mentioned else None, aspects)
            ts = datetime.combine(day, datetime.min.time()) + timedelta(seconds=rng.randrange(0, 86400))
            out.append(
                Review(
                    f"R{len(out) + 1:06d}",
                    ts,
                    int(order["customer_key"]),
                    text,
                    lang,
                    rating,
                    int(order["order_key"]),
                    int(product_key),
                    mention,
                    product_text,
                    order_mentioned,
                    aspects,
                )
            )
    return out


def to_frames(reviews: list[Review]) -> tuple[pd.DataFrame, pd.DataFrame]:
    source = pd.DataFrame.from_records(
        [
            {
                "review_id": r.review_id,
                "review_ts": r.review_ts,
                "customer_key": r.customer_key,
                "rating": r.rating,
                "review_text": r.text,
            }
            for r in reviews
        ]
    )
    truth = pd.DataFrame.from_records(
        [
            {
                "review_id": r.review_id,
                "language": r.language,
                "true_order_key": r.true_order_key,
                "true_product_key": r.true_product_key,
                "product_mention": r.product_mention,
                "product_text": r.product_text,
                "order_mentioned": r.order_mentioned,
                **{f"aspect_{a}": r.aspects.get(a) for a in ASPECTS},
            }
            for r in reviews
        ]
    )
    return source, truth

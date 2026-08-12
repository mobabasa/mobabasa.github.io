"""Make/model recovery for listings that carry no VIN.

Marketplace is VIN-less most of the time, and without a VIN nothing sets
make or model, so those cars stall at the `screened` stage and never reach a
valuer. That defeats the whole tool: the majority of real deals are exactly
the private-party, no-VIN listings.

vPIC gives make/model/trim only when you already have a VIN. This fills the
gap one rung lower: recover make and model from the words in the title, which
is enough to run the KBB year/make/model flow. Trim still is not known, so the
pipeline haircuts the offer (see the step-4 logic in the trim escalation).
This is not a substitute for a VIN, it is what keeps a no-VIN car in the race
instead of dropping it silently.

This table is data, not logic, and it is expected to grow. Add a model the
day you notice the owner searching for it. Keys are lowercase substrings
matched against the title; multi-word entries are checked first so
"grand cherokee" wins over "cherokee".
"""
import re

# (title substring, make, model). Model strings feed the KBB URL slug, so
# keep them in the shape KBB uses (f150, not f-150). Ordered longest-token
# first inside each make so the specific match wins.
_MODELS = [
    # Dodge / Chrysler / Jeep / Ram
    ("grand caravan", "Dodge", "Grand Caravan"),
    ("challenger", "Dodge", "Challenger"),
    ("charger", "Dodge", "Charger"),
    ("durango", "Dodge", "Durango"),
    ("journey", "Dodge", "Journey"),
    ("grand cherokee", "Jeep", "Grand Cherokee"),
    ("wrangler", "Jeep", "Wrangler"),
    ("cherokee", "Jeep", "Cherokee"),
    ("compass", "Jeep", "Compass"),
    ("gladiator", "Jeep", "Gladiator"),
    ("ram 1500", "Ram", "1500"),
    ("ram1500", "Ram", "1500"),
    ("300c", "Chrysler", "300"),
    ("chrysler 300", "Chrysler", "300"),
    ("pacifica", "Chrysler", "Pacifica"),

    # Ford / Lincoln
    ("f-150", "Ford", "F150"),
    ("f150", "Ford", "F150"),
    ("f-250", "Ford", "F250"),
    ("f250", "Ford", "F250"),
    ("mustang", "Ford", "Mustang"),
    ("explorer", "Ford", "Explorer"),
    ("escape", "Ford", "Escape"),
    ("fusion", "Ford", "Fusion"),
    ("focus", "Ford", "Focus"),
    ("edge", "Ford", "Edge"),
    ("ranger", "Ford", "Ranger"),
    ("expedition", "Ford", "Expedition"),

    # GM
    ("silverado", "Chevrolet", "Silverado 1500"),
    ("camaro", "Chevrolet", "Camaro"),
    ("malibu", "Chevrolet", "Malibu"),
    ("impala", "Chevrolet", "Impala"),
    ("equinox", "Chevrolet", "Equinox"),
    ("traverse", "Chevrolet", "Traverse"),
    ("tahoe", "Chevrolet", "Tahoe"),
    ("suburban", "Chevrolet", "Suburban"),
    ("corvette", "Chevrolet", "Corvette"),
    ("cruze", "Chevrolet", "Cruze"),
    ("sierra", "GMC", "Sierra 1500"),
    ("acadia", "GMC", "Acadia"),
    ("terrain", "GMC", "Terrain"),

    # Toyota / Lexus
    ("4runner", "Toyota", "4Runner"),
    ("tacoma", "Toyota", "Tacoma"),
    ("tundra", "Toyota", "Tundra"),
    ("corolla", "Toyota", "Corolla"),
    ("camry", "Toyota", "Camry"),
    ("rav4", "Toyota", "RAV4"),
    ("rav-4", "Toyota", "RAV4"),
    ("highlander", "Toyota", "Highlander"),
    ("prius", "Toyota", "Prius"),
    ("sienna", "Toyota", "Sienna"),

    # Honda / Acura
    ("accord", "Honda", "Accord"),
    ("civic", "Honda", "Civic"),
    ("cr-v", "Honda", "CR-V"),
    ("crv", "Honda", "CR-V"),
    ("pilot", "Honda", "Pilot"),
    ("odyssey", "Honda", "Odyssey"),
    ("ridgeline", "Honda", "Ridgeline"),

    # Nissan
    ("altima", "Nissan", "Altima"),
    ("maxima", "Nissan", "Maxima"),
    ("sentra", "Nissan", "Sentra"),
    ("rogue", "Nissan", "Rogue"),
    ("pathfinder", "Nissan", "Pathfinder"),
    ("frontier", "Nissan", "Frontier"),
    ("titan", "Nissan", "Titan"),

    # German
    ("a4", "Audi", "A4"),
    ("a6", "Audi", "A6"),
    ("q5", "Audi", "Q5"),
    ("3 series", "BMW", "3 Series"),
    ("5 series", "BMW", "5 Series"),
    ("x5", "BMW", "X5"),
    ("jetta", "Volkswagen", "Jetta"),
    ("passat", "Volkswagen", "Passat"),
    ("gti", "Volkswagen", "GTI"),

    # Korean
    ("elantra", "Hyundai", "Elantra"),
    ("sonata", "Hyundai", "Sonata"),
    ("santa fe", "Hyundai", "Santa Fe"),
    ("tucson", "Hyundai", "Tucson"),
    ("optima", "Kia", "Optima"),
    ("sorento", "Kia", "Sorento"),
    ("sportage", "Kia", "Sportage"),
    ("soul", "Kia", "Soul"),

    # Subaru
    ("outback", "Subaru", "Outback"),
    ("forester", "Subaru", "Forester"),
    ("impreza", "Subaru", "Impreza"),
    ("wrx", "Subaru", "WRX"),
]

# Longest key first so "grand cherokee" beats "cherokee" and "ram 1500"
# beats a bare "1500".
_MODELS.sort(key=lambda t: len(t[0]), reverse=True)


def extract_make_model(text: str) -> tuple[str | None, str | None]:
    """Best-effort make/model from listing text. Returns (make, model), or
    (None, None) when nothing recognizable is in the title. A false positive
    here is cheap: the KBB number gets haircut for unknown trim anyway, and a
    wrong model simply returns no usable value and drops out."""
    if not text:
        return None, None
    blob = text.lower()
    for key, make, model in _MODELS:
        # Word-boundary match so "a4" doesn't fire on "a4wd" and "edge"
        # doesn't fire inside "wedge".
        if re.search(r"\b" + re.escape(key) + r"\b", blob):
            return make, model
    return None, None

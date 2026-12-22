from difflib import get_close_matches

ALLERGENS = {"dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish"}

# Everyday words people use for the dataset's seven allergens.
ALIASES = {
    "milk": ["dairy"], "lactose": ["dairy"], "wheat": ["gluten"], "soya": ["soy"],
    "groundnut": ["peanut"], "prawn": ["shellfish"], "shrimp": ["shellfish"],
    "crab": ["shellfish"], "nut": ["peanut", "tree_nut"],  # ambiguous: block both
}


def match_allergen(value: str) -> list[str]:
    name = value.strip().lower().replace(" ", "_").replace("-", "_")
    for word in (name, name.removesuffix("s")):
        if word in ALLERGENS:
            return [word]
        if word in ALIASES:
            return ALIASES[word]
    close = get_close_matches(name, [*ALLERGENS, *ALIASES], n=1, cutoff=0.75)
    return sorted({a for word in close for a in ALIASES.get(word, [word])})

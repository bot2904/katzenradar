"""Recognize explicit shelter health disclosures, not medical diagnoses."""

import re

# Stable codes for snapshots; labels and display order belong to the catalog.
BADGES = {
    "fip": ("FIP-positiv", "condition"),
    "fic": ("FIC (Blasenentzündung)", "condition"),
    "renal-diet": ("Nierendiät", "care"),
    "corona-positive": ("Corona/FIP-Test: positiv", "test"),
    "corona-borderline": ("Corona/FIP-Test: grenzwertig", "test"),
    "fiv-positive": ("FIV-Test: positiv", "test"),
    "felv-positive": ("FeLV-Test: positiv", "test"),
}

FIC = (r"(?:fic|idiopathische[nr]? (?:blasenentzündung|zystitis)|"
       r"feline idiopathic cystitis)")
RENAL_DIET = r"(?:nierendiät(?:futter)?|nierenschonkost)"
FIP = r"fip(?:\s*\(feline infektiöse peritonitis\))?"
POSITIVE = r"(?:\s*[-–]\s*|\s+)positiv\b"

DISCLOSURES = {
    "fip": re.compile(
        rf"\b(?:ist|sind) {FIP}{POSITIVE}|"
        rf"\bwurde {FIP} positiv festgestellt\b|"
        r"\baufgrund (?:seiner|ihrer) fip[-–]positiven diagnose\b|"
        r"\bfip[-– ]status\s*:\s*positiv\b"),
    "fic": re.compile(
        rf"\b(?:leidet (?:immer wieder )?unter|hat) (?:einer? )?{FIC}\b"),
    "renal-diet": re.compile(
        rf"\b(?:bekomme|bekommt|erhält|braucht|benötigt|sondern) "
        rf"(?:(?:aktuell|derzeit|nur|ein) )*{RENAL_DIET}\b"),
    **{f"{virus}-positive": re.compile(rf"\b(?:ist|sind) {virus}{POSITIVE}")
       for virus in ("fiv", "felv")},
}


def normalized(value: str) -> str:
    return " ".join(value.casefold().split())


def description_signals(description: str) -> list[str]:
    # A Corona/FIP field is not a FIP diagnosis even when quoted in prose.
    value = re.sub(r"\bcorona\s*/\s*fip\b", "corona-test",
                   normalized(description))
    return [code for code, pattern in DISCLOSURES.items() if pattern.search(value)]


def fact_signals(facts: dict[str, str]) -> set[str]:
    signals = set()
    for key, value in facts.items():
        field = normalized(key).rstrip(":")
        result = normalized(value).rstrip(".")
        if re.fullmatch(r"corona\s*/\s*fip", field):
            if result in ("positiv", "grenzwertig"):
                signals.add("corona-positive" if result == "positiv"
                            else "corona-borderline")
        elif field in ("fiv", "felv", "fiv-test", "felv-test"):
            if result == "positiv":
                signals.add(f"{field.removesuffix('-test')}-positive")
        elif field == "tests":
            for item in re.split(r"[,;]", result):
                match = re.fullmatch(r"(fiv|felv)(?:\s*[:-]\s*|\s+)positiv",
                                     item.strip())
                if match:
                    signals.add(f"{match[1]}-positive")
        elif field in ("fip-status", "fip status") and result == "positiv":
            signals.add("fip")
        elif field in ("krankheiten", "erkrankungen", "diagnose"):
            if re.fullmatch(FIC, result):
                signals.add("fic")
            elif re.fullmatch(r"fip(?:[-– ]positiv)?|feline infektiöse peritonitis", result):
                signals.add("fip")
        elif field in ("futter", "ernährung") and re.fullmatch(RENAL_DIET, result):
            signals.add("renal-diet")
    return signals

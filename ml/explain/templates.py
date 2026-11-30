"""One English and one French sentence per finding kind.

A sentence says what the model or rule saw, never a physical cause: SHAP explains the
model, not the vehicle. Every value in a sentence comes from `facts(finding, lang)`, which
reads only the finding. Class names are quoted as class names, with "cause not confirmed".

    render(finding, lang="en") -> str
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ..models.base import Finding

FEATURE_NAMES = {
    "en": {"capture_rate": "capture rate", "rate_pack": "pack-summary rate", "rate_extremes": "cell-extremes rate",
           "rate_temps": "temperature rate", "rate_cells": "cell-frame rate", "repeat_ratio": "repeat ratio",
           "longest_silence_s": "longest silence", "types_present": "message types present", "phase": "phase",
           "dev_mv": "deviation from median", "robust_z": "robust z-score", "change_mv": "change since last snapshot",
           "drift_slope_mv_s": "drift slope", "cell_count": "cell count", "cell_spread_mv": "cell spread",
           "temp_spread_c": "temperature spread", "pack_minus_cells_v": "pack voltage minus sum of cells",
           "fault_level": "fault level", "error_code": "error code"},
    "fr": {"capture_rate": "taux de capture", "rate_pack": "taux du résumé pack", "rate_extremes": "taux des extrêmes",
           "rate_temps": "taux des températures", "rate_cells": "taux des trames cellules",
           "repeat_ratio": "taux de répétition", "longest_silence_s": "plus long silence",
           "types_present": "types de messages présents", "phase": "phase", "dev_mv": "écart à la médiane",
           "robust_z": "score z robuste", "change_mv": "variation depuis le dernier relevé",
           "drift_slope_mv_s": "pente de dérive", "cell_count": "nombre de cellules",
           "cell_spread_mv": "écart des cellules",
           "temp_spread_c": "écart de température", "pack_minus_cells_v": "tension pack moins somme des cellules",
           "fault_level": "niveau de défaut", "error_code": "code d'erreur"},
}

TEMPLATES: dict[str, dict[str, str]] = {
    "ml_can_link_offline": {
        "en": "No CAN frame for {silence} s from {start}. Rule: gateway offline.",
        "fr": "Aucune trame CAN pendant {silence} s à partir de {start}. Règle : passerelle hors ligne.",
    },
    "ml_can_link_no_ack": {
        "en": "One frame repeated: repeat ratio {repeat} %, cell frames at {cells} % of expected, from {start}. "
              "Rule: no acknowledgement on the bus.",
        "fr": "Une trame répétée : taux de répétition {repeat} %, trames cellules à {cells} % de l'attendu, à partir "
              "de {start}. Règle : pas d'acquittement sur le bus.",
    },
    "ml_can_link_termination": {
        "en": "Steady frame loss from {start}: capture {capture} %, longest silence {silence} s. {decision} the "
              "'termination' class pattern (cause not confirmed).{shap}",
        "fr": "Perte de trames régulière à partir de {start} : capture {capture} %, plus long silence {silence} s. "
              "{decision} le profil de la classe « termination » (cause non confirmée).{shap}",
    },
    "ml_can_link_intermittent": {
        "en": "Frame loss in bursts from {start}: capture {capture} %, longest silence {silence} s. {decision} the "
              "'intermittent' class pattern (cause not confirmed).{shap}",
        "fr": "Perte de trames par rafales à partir de {start} : capture {capture} %, plus long silence {silence} s. "
              "{decision} le profil de la classe « intermittent » (cause non confirmée).{shap}",
    },
    "ml_can_link_novelty": {
        "en": "Link behaviour unlike the healthy windows seen in training, from {start}: capture {capture} %.{shap}",
        "fr": "Comportement du lien différent des fenêtres saines vues à l'entraînement, à partir de {start} : "
              "capture {capture} %.{shap}",
    },
    "ml_can_change_point": {
        "en": "The {signal} changed from {before} % to {after} % at {start}{operation}. This is co-occurrence, "
              "not cause.",
        "fr": "Le {signal} est passé de {before} % à {after} % à {start}{operation}. Il s'agit d'une coïncidence, "
              "pas d'une cause.",
    },
    "ml_battery_cell_outlier": {
        "en": "Flagged because cell {cell} is {dev} mV {direction} the pack median, {z} robust deviations, at {start}."
              "{shap}",
        "fr": "Signalé car la cellule {cell} est {dev} mV {direction} la médiane du pack, {z} écarts robustes, à "
              "{start}.{shap}",
    },
    "ml_battery_inconsistent": {
        "en": "{inside} of {of} battery values inside their band. Outside: {outside}. Bands: {origin}.",
        "fr": "{inside} valeurs batterie sur {of} dans leur bande. Hors bande : {outside}. Bandes : {origin}.",
    },
    "ml_battery_consistent": {
        "en": "All {of} battery values inside their band. Bands: {origin}.",
        "fr": "Les {of} valeurs batterie sont dans leur bande. Bandes : {origin}.",
    },
    "ml_remaining_time": {
        "en": "About {minutes} min of target time left over {ops} remaining operations ({method}).",
        "fr": "Environ {minutes} min de temps cible restant sur {ops} opérations restantes ({method}).",
    },
    "ml_rework_risk": {
        "en": "Rework risk for {operation}: {probability} % ({source}).{shap}",
        "fr": "Risque de reprise pour {operation} : {probability} % ({source}).{shap}",
    },
    "ml_fix_suggestion": {
        "en": "Usual fixes for this kind of fault: {fixes}. Source: {source}.",
        "fr": "Corrections habituelles pour ce type de défaut : {fixes}. Source : {source}.",
    },
}
KINDS = tuple(TEMPLATES)

WORDS = {
    "en": {"model": "The model gives {p} % to", "rule": "The rule matches", "below": "below", "above": "above",
           "during": ", while {op} was in progress", "shap": " Main factors: {items}.", "and": ", ",
           "bako": "BAKO-validated", "provisional": "provisional", "signal": {"capture_rate": "capture rate",
                                                                               "repeat_ratio": "repeat ratio"},
           "seed": "BAKO technicians", "cases": "{n} of 5 similar cases", "none": "none"},
    "fr": {"model": "Le modèle attribue {p} % à", "rule": "La règle correspond à", "below": "sous",
           "above": "au-dessus de", "during": ", pendant {op}", "shap": " Facteurs principaux : {items}.",
           "and": ", ", "bako": "validées par BAKO", "provisional": "provisoires",
           "signal": {"capture_rate": "taux de capture", "repeat_ratio": "taux de répétition"},
           "seed": "techniciens BAKO", "cases": "{n} cas similaires sur 5", "none": "aucun"},
}


def num(x: float, digits: int, lang: str) -> str:
    s = f"{x:.{digits}f}"
    return s.replace(".", ",") if lang == "fr" else s


def short(x: float, lang: str) -> str:
    """Up to 3 decimals, trailing zeros dropped (6.000 -> 6, -0.194 -> -0.194)."""
    return num(x, 3, lang).rstrip("0").rstrip(",.")


def clock_time(iso: str, offset_h: float = 1.0) -> str:
    """Plant local time (Africa/Tunis is UTC+1 all year) as HH:MM:SS."""
    try:
        dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return str(iso)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return (dt.astimezone(timezone.utc) + timedelta(hours=offset_h)).strftime("%H:%M:%S")


def _shap_text(f: Finding, lang: str) -> str:
    if not f.shap_top:
        return ""
    names = FEATURE_NAMES[lang]
    items = WORDS[lang]["and"].join(f"{names.get(n, n)} {num(v, 3, lang)}" for n, v, _ in f.shap_top[:3])
    return WORDS[lang]["shap"].format(items=items)


def facts(f: Finding, lang: str = "en", offset_h: float = 1.0) -> dict[str, str]:
    """Every value a sentence may show, formatted, read only from the finding."""
    w, e = WORDS[lang], f.extra
    d: dict[str, str] = {"start": clock_time(f.window_start, offset_h), "shap": _shap_text(f, lang)}
    if "capture_rate" in e:
        d["capture"] = num(100 * e["capture_rate"], 1, lang)
    if "longest_silence_s" in e:
        d["silence"] = num(e["longest_silence_s"], 0, lang)
    if "repeat_ratio" in e:
        d["repeat"] = num(100 * e["repeat_ratio"], 0, lang)
    if "rate_cells" in e:
        d["cells"] = num(100 * e["rate_cells"], 0, lang)
    if f.kind in ("ml_can_link_termination", "ml_can_link_intermittent"):
        d["decision"] = w["model"].format(p=num(100 * f.score, 0, lang)) if f.decided_by == "model" else w["rule"]
    if f.kind == "ml_can_change_point":
        d["signal"] = w["signal"].get(e.get("signal", f.label), f.label)
        d["before"] = num(100 * (e.get("before") or 0.0), 1, lang)
        d["after"] = num(100 * e["after"], 1, lang)
        d["start"] = clock_time(e.get("change_time", f.window_start), offset_h)
        d["operation"] = w["during"].format(op=e["operation"]) if e.get("operation") else ""
    if f.kind == "ml_battery_cell_outlier":
        dev = e["dev_mv"]
        d.update(cell=str(f.label), dev=num(abs(dev), 0, lang), direction=w["below"] if dev < 0 else w["above"],
                 z=num(abs(e["robust_z"]), 1, lang))
    if f.kind in ("ml_battery_inconsistent", "ml_battery_consistent"):
        names = FEATURE_NAMES[lang]
        outs = [f"{names.get(o['feature'], o['feature'])} "
                f"{'?' if o.get('value') is None else short(o['value'], lang)} "
                f"[{short(o['min'], lang)}, {short(o['max'], lang)}]"
                for o in e.get("out_of_band", [])]
        d.update(inside=str(e["in_band"]), of=str(e["of"]), outside=w["and"].join(outs) or w["none"],
                 origin=w["and"].join(w[o] for o in e.get("origins", ["provisional"])))
    if f.kind == "ml_remaining_time":
        d.update(minutes=num(f.score, 0, lang), ops=str(len(e.get("remaining_ops", []))),
                 method=e.get("method", ""))
    if f.kind == "ml_rework_risk":
        d.update(operation=str(f.label), probability=num(100 * f.score, 0, lang), source=e.get("source", ""))
    if f.kind == "ml_fix_suggestion":
        d["fixes"] = w["and"].join(e.get("fixes", [])) or w["none"]
        label = e.get("source_label")
        d["source"] = label[lang] if isinstance(label, dict) else (
            w["cases"].format(n=e["n_cases"]) if e.get("n_cases") else w["seed"])
    return d


def render(f: Finding, lang: str = "en", offset_h: float = 1.0) -> str:
    if f.kind not in TEMPLATES:
        raise KeyError(f"no template for finding kind {f.kind!r}")
    return TEMPLATES[f.kind][lang].format(**facts(f, lang, offset_h))

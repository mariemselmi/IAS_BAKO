"""Optional rewording of a template sentence by a local LLM (Ollama), never needed.

1. Provider "none" (default): the template is used.
2. Provider "ollama": a local model on the plant laptop. The prompt holds only the template
   sentence, the prediction, the top SHAP features with their values, and a glossary. No raw data.
3. Provider "external": refused unless `llm.external_permission` is true in the config
   (BAKO's written permission, Q17). This module has no external client: it is refused here.
4. The LLM never changes a score, a class or a decision: only the wording.
5. Faithfulness check: every number in the reworded sentence must appear in the input; no
   feature name that is not in the input; no cause or component word outside the glossary
   allowed for that finding. Otherwise, or if the LLM is unreachable, the template is used.

    reword(finding, sentence, lang, cfg) -> (text, written_by, faithful)
"""

from __future__ import annotations

import re

import httpx

from ..models.base import Finding
from .templates import FEATURE_NAMES

NUM = re.compile(r"-?\d+(?:[.,]\d+)?")
# Words that name a physical cause or component. A reworded sentence may use one only if the
# template sentence already did (for example a fix suggestion naming a fix).
CAUSE_WORDS = ("terminator", "connector", "loose", "cable", "wire", "wiring", "broken", "faulty", "damaged",
               "corrosion", "short circuit", "resistor", "plug", "connecteur", "câble", "fil ", "desserré",
               "court-circuit", "défectueux", "endommagé", "bouchon", "prise")


def build_prompt(f: Finding, sentence: str, lang: str) -> str:
    names = FEATURE_NAMES[lang]
    shap = "; ".join(f"{names.get(n, n)} = {v}" for n, v, _ in f.shap_top[:5]) or "none"
    language = "English" if lang == "en" else "French"
    return (f"Rewrite this sentence for a production operator, in {language}, in one or two short plain sentences.\n"
            f"Keep every number exactly as written. Do not add any number, cause, part or component.\n"
            f"Do not say why it happened: describe only what was measured.\n"
            f"Sentence: {sentence}\nPrediction: {f.kind} ({f.severity})\nMain features: {shap}\n"
            f"Glossary: {', '.join(names.values())}\nAnswer with the sentence only.")


def _numbers(text: str) -> set[str]:
    return {n.replace(",", ".").rstrip("0").rstrip(".") if "." in n.replace(",", ".") else n
            for n in NUM.findall(text)}


def faithful(f: Finding, template: str, text: str, lang: str) -> tuple[bool, str]:
    if not text.strip():
        return False, "empty"
    allowed_numbers = _numbers(template) | _numbers(" ".join(f"{v}" for _, v, _ in f.shap_top))
    extra = _numbers(text) - allowed_numbers
    if extra:
        return False, f"numbers not in the input: {sorted(extra)}"
    low, tlow = text.lower(), template.lower()
    names = {n.lower() for n in FEATURE_NAMES[lang].values()}
    shap_names = {FEATURE_NAMES[lang].get(n, n).lower() for n, _, _ in f.shap_top}
    for n in names:
        if n in low and n not in tlow and n not in shap_names:
            return False, f"feature not in the input: {n}"
    for w in CAUSE_WORDS:
        if w in low and w not in tlow:
            return False, f"names a cause or component: {w.strip()}"
    return True, "ok"


def reword(f: Finding, sentence: str, lang: str, cfg, transport: httpx.BaseTransport | None = None
           ) -> tuple[str, str, bool | None]:
    """(text, written_by, faithful). written_by is 'template' or 'llm'."""
    llm = cfg.get("llm", {}) if hasattr(cfg, "get") else {}
    provider = llm.get("provider", "none")
    if provider == "none":
        return sentence, "template", None
    if provider == "external":
        # Needs BAKO's written permission (Q17); even then this module only talks to a local model.
        return sentence, "template", None
    if provider != "ollama":
        return sentence, "template", None
    url = llm.get("url", "http://127.0.0.1:11434")
    try:
        with httpx.Client(base_url=url, timeout=llm.get("timeout_s", 20), transport=transport) as c:
            r = c.post("/api/generate", json={"model": llm.get("model") or "llama3.2:3b",
                                              "prompt": build_prompt(f, sentence, lang), "stream": False,
                                              "options": {"temperature": 0}})
            r.raise_for_status()
            text = (r.json().get("response") or "").strip()
    except (httpx.HTTPError, OSError, ValueError):
        return sentence, "template", None
    ok, _ = faithful(f, sentence, text, lang)
    return (text, "llm", True) if ok else (sentence, "template", False)

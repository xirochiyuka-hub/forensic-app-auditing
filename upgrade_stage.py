#!/usr/bin/env python3
"""Self-contained Stage 1 upgrade for an existing FastAPI/Playwright audit.

Run beside main.py:
    python upgrade_stage1.py

Or pass an explicit path:
    python upgrade_stage1.py /path/to/main.py

The patch embeds and installs its own four evidence helpers. It does not rely on
collect_stage1_channel_evidence or any pre-existing Stage 1 helper. It creates a
backup and replaces main.py only after AST parsing and bytecode compilation pass.
"""
from __future__ import annotations

import ast
import os
import py_compile
import re
import shutil
import sys
import tempfile
from pathlib import Path

PATCH_MARKER = "# SELF_CONTAINED_STAGE1_HELPERS_CHECKS_21_26"

TRANSLATIONS = {
    "en": ["Search and AI discovery indexing", "AI shopping product details", "Social posting consistency", "Email domain protection", "Partner and affiliate channel", "Mobile and QR landing readiness"],
    "nb": ["Synlighet i søk og AI", "Produktinformasjon for AI-shopping", "Jevnlig aktivitet i sosiale medier", "Beskyttelse av e-postdomenet", "Partner- og affiliatekanal", "Mobil- og QR-landingsside"],
    "zh": ["搜索与人工智能发现", "人工智能购物产品信息", "社交媒体持续更新", "电子邮件域名保护", "合作伙伴与推广渠道", "手机与二维码落地体验"],
    "es": ["Visibilidad en búsquedas e IA", "Datos de producto para compras con IA", "Actividad constante en redes sociales", "Protección del dominio de correo", "Canal de socios y afiliados", "Experiencia móvil y de códigos QR"],
    "fr": ["Visibilité dans les recherches et l’IA", "Informations produit pour les achats par IA", "Régularité des publications sociales", "Protection du domaine email", "Canal partenaires et affiliés", "Accueil mobile et codes QR"],
    "de": ["Sichtbarkeit in Suche und KI", "Produktdaten für KI-Einkäufe", "Regelmäßige Social-Media-Beiträge", "Schutz der E-Mail-Domain", "Partner- und Affiliate-Kanal", "Mobile und QR-Landingpage"],
    "pt": ["Visibilidade em buscas e IA", "Dados de produtos para compras com IA", "Atividade constante nas redes sociais", "Proteção do domínio de email", "Canal de parceiros e afiliados", "Experiência móvel e QR code"],
    "ar": ["الظهور في البحث والذكاء الاصطناعي", "بيانات المنتجات للتسوق بالذكاء الاصطناعي", "انتظام النشر على التواصل الاجتماعي", "حماية نطاق البريد الإلكتروني", "قناة الشركاء والمسوقين", "تجربة الهاتف ورموز QR"],
    "ja": ["検索とAIでの発見", "AIショッピング向け商品情報", "SNS投稿の継続性", "メールドメインの保護", "パートナー・アフィリエイト経路", "モバイルとQRコードの表示"],
    "ko": ["검색 및 AI 검색 노출", "AI 쇼핑용 상품 정보", "소셜 게시 활동의 지속성", "이메일 도메인 보호", "파트너 및 제휴 경로", "모바일 및 QR 방문 경험"],
    "sv": ["Synlighet i sök och AI", "Produktinformation för AI-shopping", "Regelbunden aktivitet i sociala medier", "Skydd för e-postdomänen", "Partner- och affiliatkanal", "Mobil- och QR-landningssida"],
    "da": ["Synlighed i søgning og AI", "Produktinformation til AI-shopping", "Regelmæssig aktivitet på sociale medier", "Beskyttelse af e-maildomænet", "Partner- og affiliatekanal", "Mobil- og QR-landingsside"],
    "nl": ["Vindbaarheid in zoeken en AI", "Productinformatie voor AI-winkelen", "Regelmatige sociale berichten", "Bescherming van het e-maildomein", "Partner- en affiliatekanaal", "Mobiele en QR-landingspagina"],
    "it": ["Visibilità nella ricerca e nell’IA", "Dati prodotto per gli acquisti con IA", "Attività costante sui social", "Protezione del dominio email", "Canale partner e affiliati", "Esperienza mobile e QR"],
    "pl": ["Widoczność w wyszukiwarkach i AI", "Dane produktów dla zakupów przez AI", "Regularna aktywność w mediach społecznościowych", "Ochrona domeny poczty", "Kanał partnerów i afiliantów", "Strona mobilna i kody QR"],
}

NARRATION_OPENERS = {
    21: "For people trying to find the store online, the search results show: ",
    22: "When shopping assistants read the product page, the important detail is: ",
    23: "A quick look at the linked social pages shows this about recent activity: ",
    24: "For messages sent from the store's own address, the review found: ",
    25: "For creators and business partners looking to work with the store, the path is: ",
    26: "For someone opening a phone link or scanning a package code, the result is: ",
}

HELPERS_SOURCE = r'''

def _stage1_as_dict(value):
    return value if isinstance(value, dict) else {}


def _stage1_as_list(value):
    return value if isinstance(value, list) else []


def _stage1_domain(t):
    from urllib.parse import urlparse
    raw = str(t.get("host") or t.get("domain") or "")
    if not raw:
        raw = urlparse(str(t.get("origin") or t.get("store_url") or "")).hostname or ""
    return raw.strip().lower().removeprefix("www.").strip(".")


async def collect_dns_authentication(t: dict) -> None:
    """Check the store domain's public email safeguards without blocking the audit."""
    import httpx
    domain = _stage1_domain(t)
    existing = _stage1_as_dict(t.get("dns_authentication"))
    if existing.get("lookup_complete") is True and "both_present" in existing:
        return
    result = {"spf_present": False, "dmarc_present": False, "both_present": False,
              "lookup_complete": False, "spf_record_count": 0, "dmarc_record_count": 0}
    if not domain:
        result["error"] = "domain_unavailable"
        t["dns_authentication"] = result
        return
    errors = {}
    try:
        async with httpx.AsyncClient(timeout=8.0, follow_redirects=True,
                                     headers={"Accept": "application/dns-json"}) as client:
            for label, query_name in (("spf", domain), ("dmarc", "_dmarc." + domain)):
                try:
                    response = await client.get("https://dns.google/resolve",
                                                params={"name": query_name, "type": "TXT"})
                    response.raise_for_status()
                    payload = response.json() if response.content else {}
                    answers = [str(_stage1_as_dict(row).get("data", "")).strip('"')
                               for row in _stage1_as_list(_stage1_as_dict(payload).get("Answer"))]
                    if label == "spf":
                        matches = [row for row in answers if "v=spf1" in row.lower()]
                        result["spf_present"] = bool(matches)
                        result["spf_record_count"] = len(matches)
                    else:
                        matches = [row for row in answers if "v=dmarc1" in row.lower()]
                        result["dmarc_present"] = bool(matches)
                        result["dmarc_record_count"] = len(matches)
                except Exception as exc:
                    errors[label] = type(exc).__name__
    except Exception as exc:
        errors["client"] = type(exc).__name__
    result["lookup_complete"] = not bool(errors)
    result["both_present"] = bool(result["spf_present"] and result["dmarc_present"])
    if errors:
        result["lookup_errors"] = errors
    t["dns_authentication"] = result


def parse_jsonld_product_schema(t: dict) -> dict:
    """Read product information from the product page's captured public page data.

    Accepts either the full telemetry dictionary or a single page-data dictionary
    so older collection code that passed pages['product'] remains compatible.
    """
    import json
    telemetry = isinstance(t, dict) and isinstance(t.get("pages"), dict)
    page_data = _stage1_as_dict(_stage1_as_dict(t.get("pages")).get("product")) if telemetry else _stage1_as_dict(t)
    raw_blocks = _stage1_as_list(page_data.get("json_ld") or page_data.get("jsonld") or page_data.get("structured_data_raw"))
    roots, parse_errors = [], 0
    for raw in raw_blocks:
        try:
            roots.append(json.loads(raw) if isinstance(raw, str) else raw)
        except Exception:
            parse_errors += 1
    nodes = []

    def walk(node):
        if isinstance(node, list):
            for child in node:
                walk(child)
        elif isinstance(node, dict):
            nodes.append(node)
            for value in node.values():
                if isinstance(value, (dict, list)):
                    walk(value)

    for root in roots:
        walk(root)

    products = []
    for node in nodes:
        raw_type = node.get("@type", [])
        types = raw_type if isinstance(raw_type, list) else [raw_type]
        normalized = {str(item).lower().rstrip("/").split("/")[-1] for item in types}
        if "product" in normalized:
            products.append(node)

    offers, price_present = [], False
    for product in products:
        raw_offers = product.get("offers")
        offer_rows = raw_offers if isinstance(raw_offers, list) else [raw_offers]
        for offer in offer_rows:
            if isinstance(offer, dict):
                offers.append(offer)
                if offer.get("price") not in (None, "") or offer.get("lowPrice") not in (None, ""):
                    price_present = True
        if product.get("price") not in (None, ""):
            price_present = True

    summary = {"product_found": bool(products), "offer_found": bool(offers),
               "price_present": price_present, "parse_errors": parse_errors,
               "script_count": len(raw_blocks),
               "complete_for_shopping": bool(products and offers and price_present)}
    if telemetry:
        t["structured_data"] = summary
    return summary


def summarize_social_activity(t: dict) -> dict:
    """Find linked public profiles whose latest visible post is at least 90 days old."""
    from datetime import datetime, timedelta, timezone
    now = datetime.now(timezone.utc)
    dated, undated, dormant = [], [], []
    profiles = _stage1_as_list(t.get("social_profiles"))
    unit_days = {"second": 1/86400, "seconds": 1/86400, "minute": 1/1440,
                 "minutes": 1/1440, "hour": 1/24, "hours": 1/24,
                 "day": 1, "days": 1, "week": 7, "weeks": 7,
                 "month": 30, "months": 30, "year": 365, "years": 365}
    for profile in profiles:
        if not isinstance(profile, dict):
            continue
        excerpt = " ".join(str(profile.get(key) or "") for key in
                           ("text_excerpt", "text", "visible_text", "caption_excerpt"))
        date_values = []
        for raw_item in _stage1_as_list(profile.get("post_dates")):
            if isinstance(raw_item, dict):
                raw = " ".join(str(raw_item.get(key) or "") for key in
                               ("datetime", "title", "text"))
            else:
                raw = str(raw_item)
            date_values.append(raw)
        date_values.append(excerpt)
        dates = []
        for raw in date_values:
            for match in re.finditer(
                    r"\b(\d+)\s*(seconds?|minutes?|hours?|days?|weeks?|months?|years?)\s*ago\b",
                    raw, re.I):
                amount, unit = int(match.group(1)), match.group(2).lower()
                dates.append(now - timedelta(days=amount * unit_days.get(unit, 0)))
            for match in re.finditer(r"\b(2023|2024|2025)\b", raw):
                dates.append(datetime(int(match.group(1)), 1, 1, tzinfo=timezone.utc))
            for match in re.finditer(r"\b(20\d{2})-(\d{1,2})-(\d{1,2})\b", raw):
                try:
                    dates.append(datetime(int(match.group(1)), int(match.group(2)),
                                          int(match.group(3)), tzinfo=timezone.utc))
                except ValueError:
                    pass

        url = str(profile.get("url") or profile.get("profile_url") or profile.get("final_url") or "")
        if dates:
            latest = max(dates)
            age = max(0, (now - latest).days)
            row = {"profile": url, "url": url, "latest_visible_post": latest.isoformat(),
                   "days_since_post": age, "dormant_over_90_days": age >= 90}
            dated.append(row)
            profile["dormant_account"] = age >= 90
            if age >= 90:
                dormant.append(row)
        else:
            profile["dormant_account"] = False
            undated.append({"profile": url, "url": url, "activity_verifiable": False})

    summary = {"dated_profiles": dated, "undated_profiles": undated,
               "dormant_profiles": dormant, "activity_verifiable": bool(dated)}
    t["social_activity"] = summary
    return summary


async def collect_partner_and_qr_readiness(t: dict) -> dict:
    """Find public partner routes and verify the store's secure phone landing."""
    import httpx
    from urllib.parse import urljoin, urlparse
    domain = _stage1_domain(t)
    existing_partner = _stage1_as_dict(t.get("partner_program"))
    existing_mobile = _stage1_as_dict(t.get("mobile_qr_readiness"))
    if existing_partner and existing_mobile and "redirect_tests" in existing_mobile:
        return {"partner_program": existing_partner, "mobile_qr_readiness": existing_mobile}

    origin = str(t.get("origin") or ("https://" + domain if domain else ""))
    needles = ("/affiliate", "/affiliates", "/partners", "/ambassador", "/wholesale")
    found = []
    pages = _stage1_as_dict(t.get("pages"))
    for page_name in ("homepage", "collection", "product"):
        page_data = _stage1_as_dict(pages.get(page_name))
        base = str(page_data.get("url") or origin)
        links = (_stage1_as_list(page_data.get("links")) +
                 _stage1_as_list(page_data.get("internal_links")))
        for link in links:
            href = str(link.get("url") or link.get("href") or "") if isinstance(link, dict) else str(link)
            if not href:
                continue
            absolute = urljoin(base, href)
            parsed = urlparse(absolute)
            link_domain = (parsed.hostname or "").lower().removeprefix("www.")
            if link_domain == domain and any(term in parsed.path.lower() for term in needles):
                found.append(absolute)

    for link in _stage1_as_list(t.get("internal_links")):
        href = str(link.get("url") or link.get("href") or "") if isinstance(link, dict) else str(link)
        if href:
            absolute = urljoin(origin, href)
            parsed = urlparse(absolute)
            if ((parsed.hostname or "").lower().removeprefix("www.") == domain and
                    any(term in parsed.path.lower() for term in needles)):
                found.append(absolute)

    found = list(dict.fromkeys(found))
    partner = {"program_visible": bool(found), "missing": not bool(found),
               "links_found": found, "matching_links": found,
               "proof_url": found[0] if found else (origin or str(t.get("store_url") or "")}
    t["partner_program"] = partner

    mobile = _stage1_as_dict(t.get("mobile"))
    overflow = mobile.get("overflow") is True
    requested = "http://" + domain if domain else ""
    redirect = {"requested_url": requested, "final_url": "", "status": None,
                "clean_https_store_destination": False, "error": None}
    if requested:
        try:
            async with httpx.AsyncClient(timeout=10.0, follow_redirects=True,
                                         headers={"User-Agent": "Mozilla/5.0"}) as client:
                response = await client.get(requested)
                final_url = str(response.url)
                final = urlparse(final_url)
                final_domain = (final.hostname or "").lower().removeprefix("www.")
                redirect.update({"final_url": final_url, "status": response.status_code,
                                 "redirect_count": len(response.history),
                                 "clean_https_store_destination": (
                                     response.status_code == 200 and final.scheme == "https"
                                     and final_domain == domain)})
        except Exception as exc:
            redirect["error"] = type(exc).__name__

    qr = {"redirect_tests": [redirect] if requested else [],
          "redirects_clean": bool(requested and redirect["clean_https_store_destination"]),
          "mobile_tested": mobile.get("tested") is True or mobile.get("overflow") is not None,
          "mobile_overflow": overflow, "mobile_viewport": mobile.get("viewport", "375x812"),
          "ready": bool(redirect["clean_https_store_destination"]
                        and mobile.get("overflow") is not None and not overflow),
          "proof_url": str(t.get("store_url") or origin or "")}
    t["mobile_qr_readiness"] = qr
    return {"partner_program": partner, "mobile_qr_readiness": qr}
'''


def _line_offsets(source: str) -> list[int]:
    offsets, total = [], 0
    for line in source.splitlines(keepends=True):
        offsets.append(total)
        total += len(line)
    return offsets


def _node_offset(source: str, node: ast.AST, end: bool = False) -> int:
    lines = source.splitlines(keepends=True)
    offsets = _line_offsets(source)
    line = getattr(node, "end_lineno" if end else "lineno")
    col = getattr(node, "end_col_offset" if end else "col_offset")
    char_col = len(lines[line - 1].encode("utf-8")[:col].decode("utf-8", errors="ignore"))
    return offsets[line - 1] + char_col


def _top_function(tree: ast.Module, name: str):
    return next((node for node in tree.body
                 if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name), None)


def _top_assignment(tree: ast.Module, name: str):
    return next((node for node in tree.body if isinstance(node, ast.Assign)
                 and any(isinstance(target, ast.Name) and target.id == name for target in node.targets)), None)


def _upsert_function(source: str, name: str, function_source: str) -> str:
    tree = ast.parse(source)
    existing = _top_function(tree, name)
    rendered = function_source.strip("\n") + "\n\n"
    if existing is None:
        anchor = _top_function(tree, "collect_secondary")
        if anchor is None:
            raise RuntimeError("Could not locate collect_secondary for helper insertion")
        position = _node_offset(source, anchor)
        return source[:position] + rendered + source[position:]
    start, end = _node_offset(source, existing), _node_offset(source, existing, end=True)
    if end < len(source) and source[end:end + 1] == "\n":
        end += 1
    return source[:start] + rendered + source[end:]


def _upsert_helpers(source: str) -> str:
    helper_tree = ast.parse(HELPERS_SOURCE)
    for node in helper_tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            start = _node_offset(HELPERS_SOURCE, node)
            end = _node_offset(HELPERS_SOURCE, node, end=True)
            source = _upsert_function(source, node.name, HELPERS_SOURCE[start:end])
    return source


def _add_dict_entries(source: str, name: str, entries: dict) -> str:
    tree = ast.parse(source)
    assignment = _top_assignment(tree, name)
    if assignment is None or not isinstance(assignment.value, ast.Dict):
        raise RuntimeError(f"Could not locate dictionary {name}")
    present = set()
    for key in assignment.value.keys:
        try:
            present.add(ast.literal_eval(key))
        except Exception:
            pass
    missing = {key: value for key, value in entries.items() if key not in present}
    if not missing:
        return source
    close = _node_offset(source, assignment.value, end=True) - 1
    addition = "\n" + "\n".join(f"    {key!r}: {value!r}," for key, value in missing.items()) + "\n"
    return source[:close] + addition + source[close:]


def _add_local_translations(source: str) -> str:
    tree = ast.parse(source)
    assignment = _top_assignment(tree, "CHECK_LOCAL")
    if assignment is None or not isinstance(assignment.value, ast.Dict):
        raise RuntimeError("Could not locate CHECK_LOCAL")
    edits, found = [], set()
    for key_node, value_node in zip(assignment.value.keys, assignment.value.values):
        language = ast.literal_eval(key_node)
        found.add(language)
        if language not in TRANSLATIONS or not isinstance(value_node, ast.List):
            continue
        current = ast.literal_eval(value_node)
        if len(current) >= 26:
            continue
        if len(current) < 20:
            raise RuntimeError(f"CHECK_LOCAL[{language!r}] has fewer than 20 entries")
        additions = TRANSLATIONS[language][max(0, len(current) - 20):]
        close = _node_offset(source, value_node, end=True) - 1
        edits.append((close, ", " + ", ".join(repr(item) for item in additions)))
    missing_languages = set(TRANSLATIONS) - found
    if missing_languages:
        raise RuntimeError("CHECK_LOCAL is missing language entries: " + ", ".join(sorted(missing_languages)))
    for position, addition in sorted(edits, reverse=True):
        source = source[:position] + addition + source[position:]
    return source


def _ensure_narration_openers(source: str) -> str:
    tree = ast.parse(source)
    assignment = _top_assignment(tree, "CHECK_NARRATION_OPENERS")
    if assignment is None:
        anchor = _top_assignment(tree, "CHECK_LOCAL")
        if anchor is None:
            raise RuntimeError("Could not locate CHECK_LOCAL for narration opener insertion")
        position = _node_offset(source, anchor, end=True)
        return source[:position] + "\n\nCHECK_NARRATION_OPENERS = " + repr(NARRATION_OPENERS) + "\n" + source[position:]
    return _add_dict_entries(source, "CHECK_NARRATION_OPENERS", NARRATION_OPENERS)


def _patch_inspect_js(source: str) -> str:
    match = re.search(r'INSPECT_JS\s*=\s*r?"""(.*?)"""', source, re.S)
    if not match:
        raise RuntimeError("Could not locate INSPECT_JS")
    js = match.group(1)
    if "json_ld:" in js:
        return source
    if "const jsonLd=" not in js:
        return_match = re.search(r"\breturn\s*\{", js)
        if not return_match:
            raise RuntimeError("Could not find the INSPECT_JS return object")
        js = (js[:return_match.start()] +
              "const jsonLd=[...document.querySelectorAll('script[type=\\\"application/ld+json\\\"]')].map(s=>(s.textContent||'').trim()).filter(Boolean).slice(0,40);\n " +
              js[return_match.start():])
    return_match = re.search(r"\breturn\s*\{", js)
    if return_match and "json_ld:" not in js:
        js = js[:return_match.end()] + "json_ld:jsonLd," + js[return_match.end():]
    return source[:match.start(1)] + js + source[match.end(1):]


def _append_function_code(source: str, function_name: str, code: str) -> str:
    tree = ast.parse(source)
    node = _top_function(tree, function_name)
    if node is None:
        raise RuntimeError(f"Could not locate function {function_name}")
    block_start, block_end = _node_offset(source, node), _node_offset(source, node, end=True)
    block = source[block_start:block_end]
    marker = f"{PATCH_MARKER}_{function_name}"
    if marker in block:
        return source
    injected = ("\n    " + marker + "\n" +
                "\n".join("    " + line if line else "" for line in code.strip("\n").splitlines()) + "\n")
    return source[:block_end] + injected + source[block_end:]


def _insert_before_empty_output(source: str, code: str) -> str:
    tree = ast.parse(source)
    node = _top_function(tree, "build_stops")
    if node is None:
        raise RuntimeError("Could not locate build_stops")
    for child in ast.walk(node):
        if isinstance(child, ast.Assign) and isinstance(child.value, ast.List) and not child.value.elts:
            if any(isinstance(target, ast.Name) and target.id == "output" for target in child.targets):
                position = _line_offsets(source)[child.lineno - 1]
                block_start = _node_offset(source, node)
                block_end = _node_offset(source, node, end=True)
                if PATCH_MARKER + "_build_stops" in source[block_start:block_end]:
                    return source
                injected = "\n".join("    " + line if line else "" for line in code.strip("\n").splitlines()) + "\n"
                return source[:position] + injected + source[position:]
    raise RuntimeError("Could not locate output = [] inside build_stops")


def _insert_action_handler(source: str) -> str:
    tree = ast.parse(source)
    node = _top_function(tree, "execute_recorded_action")
    if node is None:
        raise RuntimeError("Could not locate execute_recorded_action")
    start, end = _node_offset(source, node), _node_offset(source, node, end=True)
    block = source[start:end]
    if "stage1_check21_indexing" in block:
        return source
    match = re.search(r'^([ \t]*)if action == ["\']final_summary["\']:', block, re.M)
    if not match:
        raise RuntimeError("Could not locate final_summary action in execute_recorded_action")
    indent = match.group(1)
    handler = '''if action in ("stage1_check21_indexing", "stage1_check22_product_schema", "stage1_check23_social_activity",
                  "stage1_check24_email_auth", "stage1_check25_partner_path", "stage1_check26_mobile_qr"):
    evidence = {
        "stage1_check21_indexing": _stage1_as_dict(t.get("site_indexing_search")),
        "stage1_check22_product_schema": _stage1_as_dict(t.get("structured_data")),
        "stage1_check23_social_activity": _stage1_as_dict(t.get("social_activity")),
        "stage1_check24_email_auth": _stage1_as_dict(t.get("dns_authentication")),
        "stage1_check25_partner_path": _stage1_as_dict(t.get("partner_program")),
        "stage1_check26_mobile_qr": _stage1_as_dict(t.get("mobile_qr_readiness")),
    }
    if action == "stage1_check26_mobile_qr":
        try:
            await page.set_viewport_size({"width": 375, "height": 812})
        except Exception:
            pass
    check_data = _stage1_as_dict(stop.get("check_data"))
    return {"stage1_evidence": evidence.get(action, {}),
            "plain_finding": check_data.get("plain_finding", ""),
            "why_it_matters": check_data.get("why_it_matters", "")}

'''
    rendered = "\n".join(indent + line if line else "" for line in handler.rstrip("\n").split("\n")) + "\n"
    insert_at = start + match.start()
    return source[:insert_at] + rendered + source[insert_at:]


def _patch_report_count(source: str) -> str:
    updated, _ = re.subn(r'("mandatory_check_count"\s*:\s*)20\b', r'\g<1>26', source, count=1)
    updated = updated.replace("6-Pillar, 20-Point Live Forensic Digital Footprint Audit",
                              "6-Pillar, 26-Point Live Forensic Digital Footprint Audit", 1)
    updated = updated.replace("{cnum}/20 [", "{cnum}/26 [")
    updated = updated.replace("6-pillar / 20-check live forensic storefront audit",
                              "6-pillar / 26-check live forensic storefront audit", 1)
    return updated


def upgrade(source: str) -> str:
    if PATCH_MARKER in source:
        ast.parse(source)
        return source

    if 'GEMINI_KEY = "' not in source:
        raise RuntimeError("The expected hardcoded GEMINI_KEY setting was not found; source was not changed")

    for required in ("async def collect_secondary", "async def collect_ad_and_search_evidence",
                     "def finalize_checks", "def build_stops", "async def execute_recorded_action",
                     "def write_report", "CHECKS", "CHECK_LOCAL", "INSPECT_JS"):
        if required not in source:
            raise RuntimeError(f"Required existing main.py component is missing: {required}")

    # Keep Railway's dynamic port behavior when upgrading older copies.
    if not re.search(r"^import os(?:\s|$)", source, re.M):
        future_line = re.search(r"^from __future__ import [^\n]+\n", source, re.M)
        if future_line:
            source = source[:future_line.end()] + "import os\n" + source[future_line.end():]
        else:
            source = "import os\n" + source

    if re.search(r"^PORT\s*=", source, re.M):
        source = re.sub(r"^PORT\s*=.*$", 'PORT = int(os.getenv("PORT", 8000))',
                        source, count=1, flags=re.M)
    else:
        host_line = re.search(r"^HOST\s*=.*$", source, re.M)
        if host_line:
            source = source[:host_line.end()] + '\nPORT = int(os.getenv("PORT", 8000))' + source[host_line.end():]

    source = _add_dict_entries(source, "CHECKS", {
        21: (3, "Search & AI Discovery Indexing", "Long-Term Growth"),
        22: (3, "AI Shopping & Product Schema", "Long-Term Growth"),
        23: (6, "Social Posting Consistency", "High-Impact Fixes"),
        24: (4, "Email Domain Authentication", "Immediate Cash Stops"),
        25: (1, "Partner & Affiliate Channel", "Long-Term Growth"),
        26: (2, "Mobile & QR Landing Readiness", "High-Impact Fixes"),
    })
    source = _add_local_translations(source)
    source = _ensure_narration_openers(source)
    source = _patch_inspect_js(source)
    source = _upsert_helpers(source)

    search_code = '''
# Stage 1: sample pages indexed under the store's own public address.
_domain = _stage1_domain(t)
if _domain and not t.get("site_indexing_search"):
    try:
        t["site_indexing_search"] = await discover_search(t, f"site:{_domain}")
        _rows = _stage1_as_list(_stage1_as_dict(t.get("site_indexing_search")).get("results"))
        _own = [row for row in _rows if _stage1_domain({"host": urlparse(str(_stage1_as_dict(row).get("url", "")).hostname or "")}) == _domain]
        t["site_indexing_search"]["indexed_page_count"] = len(_own)
    except Exception as exc:
        t["site_indexing_search"] = {"url": "", "results": [], "indexed_page_count": 0, "error": type(exc).__name__}
'''
    source = _append_function_code(source, "collect_ad_and_search_evidence", search_code)

    collection_code = '''
if not t.get("store_password_locked"):
    await collect_dns_authentication(t)
    parse_jsonld_product_schema(t)
    summarize_social_activity(t)
    await collect_partner_and_qr_readiness(t)
'''
    source = _append_function_code(source, "collect_secondary", collection_code)

    finalize_code = r'''
# Add checks 21–26 using the evidence collected above.
_domain = _stage1_domain(t)
_site = _stage1_as_dict(t.get("site_indexing_search"))
_site_rows = _stage1_as_list(_site.get("results"))
_site_count = _site.get("indexed_page_count")
if _site_count is None:
    _site_count = sum(1 for row in _site_rows if _domain and _domain in str(_stage1_as_dict(row).get("url", "")).lower())
try:
    _site_count = int(_site_count or 0)
except (TypeError, ValueError):
    _site_count = 0
_schema = _stage1_as_dict(t.get("structured_data"))
_schema_ok = bool(_schema.get("product_found") and _schema.get("offer_found") and _schema.get("price_present"))
_social = _stage1_as_dict(t.get("social_activity"))
_dormant = _stage1_as_list(_social.get("dormant_profiles"))
_dns = _stage1_as_dict(t.get("dns_authentication"))
_partner = _stage1_as_dict(t.get("partner_program"))
_mobile_qr = _stage1_as_dict(t.get("mobile_qr_readiness"))
_redirects = _stage1_as_list(_mobile_qr.get("redirect_tests"))
_overflow = _stage1_as_dict(t.get("mobile")).get("overflow") is True or _mobile_qr.get("mobile_overflow") is True
_redirect_failed = bool(_redirects) and not all(bool(_stage1_as_dict(row).get("clean_https_store_destination")) for row in _redirects)
_dns_status = "FAIL" if _dns.get("lookup_complete") and not _dns.get("both_present") else "RISK" if not _dns.get("lookup_complete") else "PASS"
_mobile_status = "FAIL" if _overflow or _redirect_failed else "RISK" if not _redirects or _mobile_qr.get("mobile_tested") is not True else "PASS"
_pages = _stage1_as_dict(t.get("pages"))
_product_url = str(t.get("product_url") or _stage1_as_dict(_pages.get("product")).get("url") or t.get("store_url") or "")
_home_url = str(t.get("store_url") or t.get("origin") or "")
_contact_url = str(t.get("contact_url") or _home_url)
_search_url = str(_site.get("url") or "https://html.duckduckgo.com/html/?q=" + __import__("urllib.parse", fromlist=["quote_plus"]).quote_plus("site:" + _domain))
_social_url = str((_dormant[0].get("profile") or _dormant[0].get("url") or "") if _dormant else _home_url)
_partner_url = str(_partner.get("proof_url") or _home_url)
_stage1_checks = [
    {"check_id": 21, "pillar": 3, "name": "Search & AI Discovery Indexing", "bucket": "Long-Term Growth",
     "status": "FAIL" if _site_count < 2 else "PASS",
     "evidence": "Fewer than two store pages appeared in public search results." if _site_count < 2 else "At least two store pages appeared in public search results.",
     "plain_finding": "Your product and store pages barely appear in public search results" if _site_count < 2 else "Your store pages appear in public search results.",
     "why_it_matters": "Buyers searching Google or AI tools cannot discover your store organically." if _site_count < 2 else "Visible store pages give interested buyers another way to discover the business.", "proof_url": _search_url},
    {"check_id": 22, "pillar": 3, "name": "AI Shopping & Product Schema", "bucket": "Long-Term Growth",
     "status": "PASS" if _schema_ok else "FAIL",
     "evidence": "The product page provides product details, an offer, and a price." if _schema_ok else "The product page does not provide complete product details for shopping assistants.",
     "plain_finding": "Your product pages provide clear product details for AI shopping assistants." if _schema_ok else "Your product pages lack structured product data for AI shopping assistants",
     "why_it_matters": "Clear product details help shopping assistants understand and present your items." if _schema_ok else "ChatGPT, Perplexity, and Google AI cannot read your prices or recommend your items.", "proof_url": _product_url},
    {"check_id": 23, "pillar": 6, "name": "Social Posting Consistency", "bucket": "High-Impact Fixes",
     "status": "RISK" if _dormant else "PASS",
     "evidence": "At least one linked social profile has visible posting activity older than three months." if _dormant else "No linked profile was confirmed to have a long posting pause.",
     "plain_finding": "At least one linked social profile appears inactive or outdated" if _dormant else "The linked social profiles show recent visible activity or no confirmed long pause.",
     "why_it_matters": "Shoppers checking your social pages before buying see a quiet brand and hesitate." if _dormant else "Recent social activity reassures shoppers that the brand is present and responsive.", "proof_url": _social_url},
    {"check_id": 24, "pillar": 4, "name": "Email Domain Authentication", "bucket": "Immediate Cash Stops",
     "status": _dns_status,
     "evidence": "Important email protections are missing." if _dns_status == "FAIL" else "The main email protections are present." if _dns_status == "PASS" else "Public email protections could not be confirmed.",
     "plain_finding": "Your domain is missing email authentication protections" if _dns_status == "FAIL" else "Your domain has the main email protections in place." if _dns_status == "PASS" else "Your email protections could not be confirmed from public records.",
     "why_it_matters": "Outbound outreach and store emails risk landing straight in customers' spam folders." if _dns_status == "FAIL" else "Email protections help customer messages reach the inbox they expect.", "proof_url": _contact_url},
    {"check_id": 25, "pillar": 1, "name": "Partner & Affiliate Channel", "bucket": "Long-Term Growth",
     "status": "RISK" if _partner.get("missing", True) else "PASS",
     "evidence": "No public partner or creator signup route was found." if _partner.get("missing", True) else "A public partner or creator signup route was found.",
     "plain_finding": "Your store has no visible partner, creator, or affiliate signup path" if _partner.get("missing", True) else "Your store has a visible partner or affiliate path.",
     "why_it_matters": "You are missing free word-of-mouth traffic from creators and partners who could promote your products." if _partner.get("missing", True) else "A clear partner route helps creators and business buyers start working with the store.", "proof_url": _partner_url},
    {"check_id": 26, "pillar": 2, "name": "Mobile & QR Landing Readiness", "bucket": "High-Impact Fixes",
     "status": _mobile_status,
     "evidence": "The secure web address or phone layout creates friction for visitors arriving from a QR code." if _mobile_status == "FAIL" else "The phone landing and secure web address passed the sampled checks." if _mobile_status == "PASS" else "The phone landing or secure address could not be fully confirmed.",
     "plain_finding": "Mobile visitors or packaging QR scans hit layout overflow or redirect friction" if _mobile_status == "FAIL" else "Mobile visitors and QR scans reach a usable store page." if _mobile_status == "PASS" else "Mobile and QR landing readiness could not be fully confirmed.",
     "why_it_matters": "Anyone scanning a QR code or opening your link on a phone sees a broken mobile layout." if _mobile_status == "FAIL" else "A secure page that fits a phone helps visitors continue after scanning a code.", "proof_url": _home_url},
]
_existing_ids = {int(_stage1_as_dict(row).get("check_id", 0)) for row in _stage1_as_list(t.get("checks"))}
t["checks"] = _stage1_as_list(t.get("checks")) + [row for row in _stage1_checks if row["check_id"] not in _existing_ids]
t["root_cause_chain"] = [row for row in t["checks"] if str(row.get("status", "")).upper() in ("FAIL", "RISK")]
t["three_buckets"] = {bucket: [row.get("check_id") for row in t["checks"] if row.get("bucket") == bucket]
                       for bucket in ("Immediate Cash Stops", "High-Impact Fixes", "Long-Term Growth")}
_failures = sum(str(row.get("status", "")).upper() == "FAIL" for row in t["checks"])
_risks = sum(str(row.get("status", "")).upper() == "RISK" for row in t["checks"])
if _failures >= 6:
    t["verdict"] = "CRITICAL LEAKS DETECTED"
elif _failures >= 3 or _risks >= 6:
    t["verdict"] = "SIGNIFICANT GROWTH FRICTION"
elif _failures or _risks:
    t["verdict"] = "IMPROVEMENT OPPORTUNITIES"
else:
    t["verdict"] = "NO MAJOR ISSUES OBSERVED"
'''
    finalize_code = finalize_code.replace("\\n", "\n")
    source = _append_function_code(source, "finalize_checks", finalize_code)

    build_code = r'''
# Add camera stops for non-passing Stage 1 checks before the existing executive finale.
_home_url = str(t.get("store_url") or t.get("origin") or "")
_check_rows = {int(_stage1_as_dict(row).get("check_id", 0)): _stage1_as_dict(row) for row in _stage1_as_list(t.get("checks"))}
_existing_stop_ids = {str(item[0]) for item in stops if isinstance(item, (tuple, list)) and item}
_stage1_specs = [
    (21, "stage1_check21_indexing", 3, str(_stage1_as_dict(t.get("site_indexing_search")).get("url") or _stage1_as_dict(t.get("indexing_search")).get("url") or _home_url), "body"),
    (22, "stage1_check22_product_schema", 3, str(t.get("product_url") or _stage1_as_dict(_stage1_as_dict(t.get("pages")).get("product")).get("url") or _home_url), "main, body"),
    (23, "stage1_check23_social_activity", 6, str(next((_stage1_as_dict(row).get("profile") or _stage1_as_dict(row).get("url") for row in _stage1_as_list(_stage1_as_dict(t.get("social_activity")).get("dormant_profiles"))), _home_url)), "main, body"),
    (24, "stage1_check24_email_auth", 4, str(t.get("contact_url") or _home_url), "footer, main, body"),
    (25, "stage1_check25_partner_path", 1, str(_stage1_as_dict(t.get("partner_program")).get("proof_url") or _home_url), "footer, nav, main"),
    (26, "stage1_check26_mobile_qr", 2, _home_url, "body"),
]
for _cid, _stop_id, _pillar, _target, _selector in _stage1_specs:
    _row = _check_rows.get(_cid, {})
    if _row and str(_row.get("status", "RISK")).upper() != "PASS" and _stop_id not in _existing_stop_ids:
        stops.append((_stop_id, _cid, _pillar, _target, _selector))
'''
    source = _insert_before_empty_output(source, build_code)

    tree = ast.parse(source)
    build_node = _top_function(tree, "build_stops")
    for node in ast.walk(build_node):
        if (isinstance(node, ast.Assign) and
                any(isinstance(x, ast.Name) and x.id == "stage1_checks" for x in node.targets) and
                isinstance(node.value, ast.Set)):
            existing = {ast.literal_eval(x) for x in node.value.elts}
            missing = {21, 22, 23, 24, 25, 26} - existing
            if missing:
                position = _node_offset(source, node.value, end=True) - 1
                source = source[:position] + ", " + ", ".join(str(x) for x in sorted(missing)) + source[position:]
            break

    source = _insert_action_handler(source)
    source = _patch_report_count(source)
    source = source.replace("from __future__ import annotations\n",
                            "from __future__ import annotations\n\n" + PATCH_MARKER + "\n", 1)
    return source


def _verify(source: str, filename: str) -> None:
    ast.parse(source, filename=filename)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".py", delete=False) as handle:
        handle.write(source)
        temp_path = Path(handle.name)
    try:
        py_compile.compile(str(temp_path), doraise=True)
    finally:
        temp_path.unlink(missing_ok=True)
        Path(str(temp_path) + "c").unlink(missing_ok=True)


def main() -> int:
    target = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().with_name("main.py")
    if not target.is_file():
        print(f"ERROR: main.py not found: {target}", file=sys.stderr)
        return 2

    original = target.read_text(encoding="utf-8")
    try:
        updated = upgrade(original)
        _verify(updated, str(target))

        backup = target.with_name(target.name + ".stage1-backup")
        if not backup.exists():
            shutil.copy2(target, backup)

        temp_target = target.with_name(target.name + ".stage1-tmp")
        temp_target.write_text(updated, encoding="utf-8")
        _verify(temp_target.read_text(encoding="utf-8"), str(temp_target))
        os.replace(temp_target, target)

        py_compile.compile(str(target), doraise=True)
        print(f"Updated {target}")
        print("Installed the four self-contained helpers and wired checks 21–26.")
        print(f"Backup: {backup}")
        return 0
    except Exception as exc:
        print(f"ERROR: patch not applied: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

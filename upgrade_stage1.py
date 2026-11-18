#!/usr/bin/env python3
"""Idempotent Stage 1 checks 21–26 upgrade for the existing FastAPI/Playwright audit.

Run from the directory containing main.py:
    python upgrade_stage1.py

The script preserves the existing audit and writes main.py only after the patched
source passes Python compilation. A backup is created as main.py.stage1-backup.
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

MARKER = "# SELF_CONTAINED_STAGE1_HELPERS_CHECKS_21_26"

CHECK_TRANSLATIONS = {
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

OPENERS = {
    21: "For people trying to find the store online, the search results show: ",
    22: "When shopping assistants read the product page, the important detail is: ",
    23: "A quick look at the linked social pages shows this about recent activity: ",
    24: "For messages sent from the store's own address, the review found: ",
    25: "For creators and business partners looking to work with the store, the path is: ",
    26: "For someone opening a phone link or scanning a package code, the result is: ",
}

# SELF_CONTAINED_STAGE1_HELPERS_CHECKS_21_26
HELPERS_SOURCE = r"""
async def collect_dns_authentication(t: dict) -> None:
    # Check public SPF and DMARC TXT records using Google DNS-over-HTTPS.
    import httpx
    from urllib.parse import urlparse
    host = str(t.get("host") or urlparse(str(t.get("store_url") or t.get("origin") or "")).hostname or "").lower()
    host = host.removeprefix("www.").strip(".")
    result = {"domain": host, "spf_present": False, "dmarc_present": False,
              "both_present": False, "lookup_complete": False, "spf_records": [], "dmarc_records": []}
    if not host:
        result["error"] = "domain_unavailable"
        t["dns_authentication"] = result
        return
    async with httpx.AsyncClient(timeout=7.0, follow_redirects=True,
                                 headers={"Accept": "application/dns-json"}) as client:
        async def lookup(name: str) -> list[str]:
            response = await client.get("https://dns.google/resolve", params={"name": name, "type": "TXT"})
            response.raise_for_status()
            payload = response.json()
            return [str(row.get("data", "")).strip('"') for row in payload.get("Answer", [])
                    if int(row.get("type", 0) or 0) == 16]
        try:
            spf, dmarc = await __import__("asyncio").gather(lookup(host), lookup("_dmarc." + host))
            result.update(spf_records=spf, dmarc_records=dmarc,
                          spf_present=any(x.lower().startswith("v=spf1") for x in spf),
                          dmarc_present=any(x.lower().startswith("v=dmarc1") for x in dmarc),
                          lookup_complete=True)
        except Exception as exc:
            result["error"] = type(exc).__name__
    result["both_present"] = bool(result["spf_present"] and result["dmarc_present"])
    t["dns_authentication"] = result


def parse_jsonld_product_schema(t: dict) -> dict:
    # Parse Product/Offer JSON-LD captured from the product page.
    import json
    pages = t.get("pages") if isinstance(t.get("pages"), dict) else {}
    product_page = pages.get("product") if isinstance(pages.get("product"), dict) else (t if "json_ld" in t else {})
    raw_blocks = (product_page.get("json_ld") or product_page.get("jsonld") or
                  product_page.get("structured_data") or t.get("product_schema_source") or [])
    if isinstance(raw_blocks, str):
        raw_blocks = [raw_blocks]
    if isinstance(raw_blocks, dict):
        raw_blocks = [raw_blocks]
    nodes = []
    def walk(value):
        if isinstance(value, list):
            for item in value: walk(item)
        elif isinstance(value, dict):
            nodes.append(value)
            for key, item in value.items():
                if key in ("@graph", "mainEntity", "itemListElement") or isinstance(item, (dict, list)):
                    walk(item)
    for block in raw_blocks if isinstance(raw_blocks, list) else []:
        try:
            walk(json.loads(block) if isinstance(block, str) else block)
        except Exception:
            continue
    product = None
    offer = None
    for node in nodes:
        raw_type = node.get("@type", [])
        types = [str(x).lower().split("/")[-1] for x in (raw_type if isinstance(raw_type, list) else [raw_type])]
        if "product" in types:
            product = node
            offers = node.get("offers")
            offers = offers if isinstance(offers, list) else [offers]
            offer = next((x for x in offers if isinstance(x, dict)), None)
            if offer:
                break
    price_present = bool(offer and (offer.get("price") is not None or offer.get("lowPrice") is not None))
    availability_present = bool(offer and offer.get("availability"))
    result = {"product_found": product is not None, "offer_found": offer is not None,
              "price_present": price_present, "availability_present": availability_present,
              "aggregate_rating_present": bool(product and isinstance(product.get("aggregateRating"), dict)),
              "complete_for_shopping": bool(product is not None and offer is not None and price_present and availability_present),
              "product_name": (product or {}).get("name"),
              "price": (offer or {}).get("price", (offer or {}).get("lowPrice")),
              "currency": (offer or {}).get("priceCurrency"),
              "source_url": product_page.get("url") or t.get("product_url"),
              "parse_errors": 0, "script_count": len(raw_blocks) if isinstance(raw_blocks, list) else 0}
    t["structured_data"] = result
    return result


def summarize_social_activity(t: dict) -> dict:
    # Summarize visible social profile excerpts; do not infer hidden post dates.
    import re
    from datetime import datetime, timezone, timedelta
    profiles = t.get("social_profiles") or t.get("social_linked_profiles") or []
    if isinstance(profiles, dict): profiles = list(profiles.values())
    now = datetime.now(timezone.utc)
    dormant, dated = [], []
    for profile in profiles if isinstance(profiles, list) else []:
        if not isinstance(profile, dict): continue
        excerpt = " ".join(str(profile.get(k) or "") for k in
                           ("text_excerpt", "text", "description", "last_post", "date_excerpt"))
        age_days = None
        match = re.search(r"(\d+)\s*(minute|hour|day|week|month|year)s?\s+ago", excerpt, re.I)
        if match:
            amount, unit = int(match.group(1)), match.group(2).lower()
            factors = {"minute": 1/1440, "hour": 1/24, "day": 1, "week": 7, "month": 30, "year": 365}
            age_days = int(amount * factors[unit])
        else:
            year = re.search(r"\b(2023|2024|2025)\b", excerpt)
            if year:
                age_days = (now - datetime(int(year.group(1)), 1, 1, tzinfo=timezone.utc)).days
        if age_days is not None:
            row = {"profile": profile.get("url") or profile.get("profile_url"),
                   "days_since_post": age_days, "dormant_over_90_days": age_days >= 90}
            dated.append(row)
            profile["dormant_account"] = age_days >= 90
            if age_days >= 90: dormant.append(row)
    undated = [{"profile": x.get("url") or x.get("profile_url"), "activity_verifiable": False}
               for x in profiles if isinstance(x, dict) and not x.get("dormant_account") and
               not any(row.get("profile") == (x.get("url") or x.get("profile_url")) for row in dated)] if isinstance(profiles, list) else []
    result = {"profiles_checked": len(profiles) if isinstance(profiles, list) else 0,
              "dated_profiles": dated, "undated_profiles": undated, "dormant_profiles": dormant,
              "dormant_count": len(dormant), "date_visibility_limited": len(dated) == 0,
              "activity_verifiable": bool(dated)}
    t["social_activity"] = result
    return result


async def collect_partner_and_qr_readiness(t: dict) -> dict:
    # Find partner routes and measure HTTP-to-HTTPS and mobile-layout readiness.
    import httpx
    from urllib.parse import urljoin, urlparse
    pages = t.get("pages") if isinstance(t.get("pages"), dict) else {}
    links, seen = [], set()
    keywords = ("affiliate", "partner", "ambassador", "wholesale", "creator", "collab", "influencer")
    for page in pages.values():
        if not isinstance(page, dict): continue
        for item in page.get("links", []) or []:
            if isinstance(item, str): href, label = item, item
            elif isinstance(item, dict): href, label = str(item.get("href") or item.get("url") or ""), str(item.get("text") or item.get("label") or "")
            else: continue
            target = urljoin(str(t.get("store_url") or t.get("origin") or ""), href)
            if target and target not in seen and any(k in (target + " " + label).lower() for k in keywords):
                seen.add(target); links.append({"url": target, "label": label})
    domain = str(t.get("host") or urlparse(str(t.get("store_url") or "")).hostname or "")
    redirect = {"tested": False, "clean_https_store_destination": False}
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=8.0) as client:
            response = await client.get("http://" + domain)
            final = str(response.url)
            redirect = {"tested": True, "status_code": response.status_code,
                        "final_url": final,
                        "clean_https_store_destination": urlparse(final).scheme == "https" and
                        (urlparse(final).hostname or "").lower().removeprefix("www.") == domain.lower().removeprefix("www.")}
    except Exception as exc:
        redirect["error"] = type(exc).__name__
    mobile = t.get("mobile") if isinstance(t.get("mobile"), dict) else {}
    overflow = mobile.get("overflow")
    mobile_tested = mobile.get("tested") is True or overflow is not None
    ready = bool(redirect.get("clean_https_store_destination") and mobile_tested and overflow is False)
    result = {"partner_routes": links, "missing": not bool(links),
              "proof_url": (links[0]["url"] if links else t.get("store_url")),
              "redirect_tests": [redirect], "mobile_overflow": overflow is True,
              "mobile_tested": mobile_tested, "ready": ready}
    t["partner_program"] = {"missing": not bool(links), "routes": links,
                            "program_visible": bool(links),
                            "proof_url": result["proof_url"]}
    t["mobile_qr_readiness"] = result
    return result
"""


def _upsert_helpers(source: str) -> str:
    # Place the four self-contained helpers immediately above collect_secondary.
    helper_source = HELPERS_SOURCE.split("\n", 1)[1].rsplit(chr(34) * 3, 1)[0].strip() + "\n"
    helper_tree = ast.parse(helper_source)
    helper_names = {node.name for node in helper_tree.body
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}

    tree = ast.parse(source)
    lines = source.splitlines(keepends=True)
    offsets = []
    total = 0
    for line in lines:
        offsets.append(total)
        total += len(line)

    # Remove old top-level copies so there is exactly one definition of each helper.
    removals = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in helper_names:
            first_line = min([node.lineno] + [decorator.lineno for decorator in node.decorator_list])
            begin = offsets[first_line - 1]
            finish = offsets[node.end_lineno - 1] + len(lines[node.end_lineno - 1])
            removals.append((begin, finish))

    for begin, finish in sorted(removals, reverse=True):
        source = source[:begin] + source[finish:]

    tree = ast.parse(source)
    secondary = next((node for node in tree.body
                      if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                      and node.name == "collect_secondary"), None)
    if secondary is None:
        raise RuntimeError("collect_secondary not found")

    lines = source.splitlines(keepends=True)
    insert_at = sum(len(line) for line in lines[:secondary.lineno - 1])
    payload = helper_source.rstrip() + "\n\n\n"
    source = source[:insert_at] + payload + source[insert_at:]

    tree = ast.parse(source)
    secondary = next(node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "collect_secondary")
    lines = source.splitlines(keepends=True)
    begin = sum(len(line) for line in lines[:secondary.lineno - 1])
    finish = sum(len(line) for line in lines[:secondary.end_lineno])
    block = source[begin:finish]
    if "# SELF_CONTAINED_STAGE1_HELPER_CALLS" not in block:
        calls = (
            "    await collect_ad_and_search_evidence(t)\n"
            "    # SELF_CONTAINED_STAGE1_HELPER_CALLS\n"
            "    t['site_indexing_search'] = await discover_search(t, f\"site:{t['host']}\")\n"
            "    await collect_dns_authentication(t)\n"
            "    parse_jsonld_product_schema(t)\n"
            "    summarize_social_activity(t)\n"
            "    await collect_partner_and_qr_readiness(t)\n"
        )
        block = block.replace("    await collect_ad_and_search_evidence(t)\n", calls, 1)
        source = source[:begin] + block + source[finish:]

    if "# SELF_CONTAINED_STAGE1_HELPERS_CHECKS_21_26" not in source:
        source = source.replace(
            "from __future__ import annotations\n",
            "from __future__ import annotations\n\n# SELF_CONTAINED_STAGE1_HELPERS_CHECKS_21_26\n",
            1,
        )
    return source



def _line_offsets(source: str) -> list[int]:
    offsets, total = [], 0
    for line in source.splitlines(keepends=True):
        offsets.append(total)
        total += len(line)
    return offsets


def _node_offset(source: str, node: ast.AST, end: bool = False) -> int:
    offsets = _line_offsets(source)
    line = getattr(node, "end_lineno" if end else "lineno")
    col = getattr(node, "end_col_offset" if end else "col_offset")
    # CPython AST columns are UTF-8 byte offsets; convert to Python character offsets.
    line_text = source.splitlines(keepends=True)[line - 1]
    char_col = len(line_text.encode("utf-8")[:col].decode("utf-8", errors="ignore"))
    return offsets[line - 1] + char_col


def _find_assignment(tree: ast.Module, name: str) -> ast.Assign:
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(x, ast.Name) and x.id == name for x in node.targets):
            return node
    raise RuntimeError(f"Could not find top-level {name} assignment in main.py")


def _add_dict_entries(source: str, name: str, entries: dict) -> str:
    tree = ast.parse(source)
    assignment = _find_assignment(tree, name)
    if not isinstance(assignment.value, ast.Dict):
        raise RuntimeError(f"{name} is not a dictionary")
    existing = {}
    for key_node, value_node in zip(assignment.value.keys, assignment.value.values):
        try:
            existing[ast.literal_eval(key_node)] = ast.literal_eval(value_node)
        except Exception:
            continue
    missing = {k: v for k, v in entries.items() if k not in existing}
    if not missing:
        return source
    close = _node_offset(source, assignment.value, end=True) - 1
    rendered = "\n" + "\n".join(f"    {key!r}: {value!r}," for key, value in missing.items()) + "\n"
    return source[:close] + rendered + source[close:]


def _add_check_local(source: str) -> str:
    tree = ast.parse(source)
    assignment = _find_assignment(tree, "CHECK_LOCAL")
    if not isinstance(assignment.value, ast.Dict):
        raise RuntimeError("CHECK_LOCAL is not a dictionary")
    edits = []
    for key_node, value_node in zip(assignment.value.keys, assignment.value.values):
        lang = ast.literal_eval(key_node)
        if lang not in CHECK_TRANSLATIONS or not isinstance(value_node, ast.List):
            continue
        current = ast.literal_eval(value_node)
        if len(current) >= 26:
            continue
        if len(current) != 20:
            raise RuntimeError(f"CHECK_LOCAL[{lang!r}] has {len(current)} entries; expected 20 before upgrade")
        close = _node_offset(source, value_node, end=True) - 1
        additions = ", " + ", ".join(repr(x) for x in CHECK_TRANSLATIONS[lang])
        edits.append((close, additions))
    for pos, value in sorted(edits, reverse=True):
        source = source[:pos] + value + source[pos:]
    missing = set(CHECK_TRANSLATIONS) - {ast.literal_eval(k) for k in assignment.value.keys}
    if missing:
        raise RuntimeError("Missing CHECK_LOCAL language(s): " + ", ".join(sorted(missing)))
    return source


def _replace_once(source: str, old: str, new: str, label: str) -> str:
    count = source.count(old)
    if count == 0:
        if new in source:
            return source
        raise RuntimeError(f"Could not locate patch point for {label}")
    if count != 1:
        raise RuntimeError(f"Patch point for {label} is ambiguous ({count} matches)")
    return source.replace(old, new, 1)


def _append_to_function(source: str, function_name: str, code: str) -> str:
    tree = ast.parse(source)
    node = next((x for x in tree.body if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef)) and x.name == function_name), None)
    if node is None:
        raise RuntimeError(f"Could not find function {function_name}")
    lines = source.splitlines(keepends=True)
    insert_at = node.end_lineno
    indented = "\n".join("    " + line if line else "" for line in code.strip("\n").splitlines()) + "\n"
    lines.insert(insert_at, indented)
    return "".join(lines)


def _insert_in_function_before(source: str, function_name: str, anchor: str, code: str) -> str:
    tree = ast.parse(source)
    node = next((x for x in tree.body if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef)) and x.name == function_name), None)
    if node is None:
        raise RuntimeError(f"Could not find function {function_name}")
    start = _line_offsets(source)[node.lineno - 1]
    end = _line_offsets(source)[node.end_lineno - 1] + len(source.splitlines(keepends=True)[node.end_lineno - 1])
    block = source[start:end]
    if anchor not in block:
        raise RuntimeError(f"Could not find anchor inside {function_name}: {anchor!r}")
    if MARKER in block:
        return source
    replacement = code.rstrip() + "\n" + anchor
    block = block.replace(anchor, replacement, 1)
    return source[:start] + block + source[end:]


def upgrade(source: str) -> str:
    if MARKER in source and "# STAGE1_TRAFFIC_ORDER_CARD_ADS_PATCH" in source and "# SELF_CONTAINED_STAGE1_HELPERS_CHECKS_21_26" in source:
        return source

    # Verify core preservation requirements before touching the source.
    for required in ('GEMINI_KEY = "', 'PORT = int(os.getenv("PORT", 8000))',
                     'async def collect_storefront', 'def finalize_checks',
                     'def build_stops', 'async def execute_recorded_action',
                     'async def collect_ad_and_search_evidence', 'async def collect_secondary'):
        if required not in source:
            raise RuntimeError(f"Existing main.py does not contain required preserved feature: {required}")

    source = _upsert_helpers(source)

    # Check registry and all 15 existing language labels.
    source = _add_dict_entries(source, "CHECKS", {
        21: (3, "Search & AI Discovery Indexing", "Long-Term Growth"),
        22: (3, "AI Shopping & Product Schema", "Long-Term Growth"),
        23: (6, "Social Posting Consistency", "High-Impact Fixes"),
        24: (4, "Email Domain Authentication", "Immediate Cash Stops"),
        25: (1, "Partner & Affiliate Channel", "Long-Term Growth"),
        26: (2, "Mobile & QR Landing Readiness", "High-Impact Fixes"),
    })
    source = _add_check_local(source)
    source = _add_dict_entries(source, "CHECK_NARRATION_OPENERS", OPENERS)

    # INSPECT_JS: move the existing JSON-LD capture before the H1 collection and expose it.
    json_line = " const jsonLd=[...document.querySelectorAll('script[type=\"application/ld+json\"]')].map(s=>(s.textContent||'').trim()).filter(Boolean).slice(0,30);"
    if json_line not in source:
        raise RuntimeError("INSPECT_JS JSON-LD collection line not found")
    source = source.replace(json_line + "\n", "", 1)
    headings_anchor = " const headings=[...document.querySelectorAll('h1')]"
    if headings_anchor not in source:
        raise RuntimeError("INSPECT_JS headings anchor not found")
    source = source.replace(headings_anchor, json_line + "\n" + headings_anchor, 1)
    if "json_ld:jsonLd" not in source:
        source = _replace_once(source, "h1:headings.slice(0,5),", "h1:headings.slice(0,5),json_ld:jsonLd,", "INSPECT_JS JSON-LD result")

    # Preserve the existing storefront crawl and make its product schema snapshot explicit.
    source = _replace_once(source, '            t["pages"] = pages\n            template_errors = []',
                          '            t["pages"] = pages\n            t["product_schema_source"] = as_list(as_dict(pages.get("product")).get("json_ld"))\n            template_errors = []',
                          "storefront product schema snapshot")

    # The self-contained helper calls now populate site_indexing_search and structured_data.

    # Extend telemetry defaults without changing existing evidence keys.
    source = _replace_once(source,
        '        "indexing_search": {}, "structured_data": {}, "dns_authentication": {},',
        '        "indexing_search": {}, "site_indexing_search": {}, "structured_data": {}, "dns_authentication": {},',
        "site indexing telemetry default")

    # Add the six verdicts after the original 20 verdicts have been fully finalized.
    finalize_add = r'''
    # STAGE1_CHECKS_21_26_PATCH: six additional standalone traffic and attention checks.
    site_search = as_dict(t.get("site_indexing_search"))
    site_rows = as_list(site_search.get("results"))
    site_count = int(site_search.get("indexed_page_count", 0) or len([x for x in site_rows if host_of(str(as_dict(x).get("url", ""))) == t.get("host")]))
    schema_ready = bool(as_dict(t.get("structured_data")).get("product_found") and
                        as_dict(t.get("structured_data")).get("offer_found") and
                        as_dict(t.get("structured_data")).get("price_present"))
    social_rows = as_list(as_dict(t.get("social_activity")).get("dormant_profiles"))
    social_rows += [x for x in as_list(t.get("social_profiles")) if as_dict(x).get("dormant_account")]
    dns_result = as_dict(t.get("dns_authentication"))
    partner_result = as_dict(t.get("partner_program"))
    mobile_result = as_dict(t.get("mobile_qr_readiness"))
    mobile_redirects = as_list(mobile_result.get("redirect_tests"))
    mobile_overflow = as_dict(t.get("mobile")).get("overflow") is True or mobile_result.get("mobile_overflow") is True
    mobile_redirect_failed = bool(mobile_redirects) and not all(bool(as_dict(x).get("clean_https_store_destination")) for x in mobile_redirects)
    contact_proof = str(t.get("contact_url") or t.get("store_url") or "")
    dormant_profile = str(as_dict(social_rows[0]).get("profile") or as_dict(social_rows[0]).get("url") or "") if social_rows else ""
    partner_proof = str(partner_result.get("proof_url") or t.get("store_url") or "")
    search_proof = str(site_search.get("url") or "https://html.duckduckgo.com/html/?q=" + quote_plus("site:" + str(t.get("host", ""))))
    product_proof = str(t.get("product_url") or t.get("store_url") or "")
    mobile_status = "FAIL" if mobile_overflow or mobile_redirect_failed else "RISK" if not mobile_redirects or as_dict(t.get("mobile")).get("tested") is not True else "PASS"
    dns_known = bool(dns_result.get("lookup_complete"))
    dns_status = "FAIL" if dns_known and not dns_result.get("both_present") else "RISK" if not dns_known else "PASS"
    extra_checks = [
        check_result(21, "FAIL" if site_count < 2 else "PASS",
                     "Fewer than two public store pages appeared in the sampled search results." if site_count < 2 else "At least two public store pages appeared in the sampled search results.",
                     plain_finding="Your product and store pages barely appear in public search results" if site_count < 2 else "Your store pages appear in public search results.",
                     why_it_matters="Buyers searching Google or AI tools cannot discover your store organically." if site_count < 2 else "Visible product and store pages give interested buyers another way to find the business.",
                     proof_url=search_proof, indexed_page_count=site_count),
        check_result(22, "FAIL" if not schema_ready else "PASS",
                     "The product page does not provide complete, readable product details for shopping services." if not schema_ready else "The product page provides readable product details for shopping services.",
                     plain_finding="Your product pages lack structured product data for AI shopping assistants" if not schema_ready else "Your product pages provide clear product details for AI shopping assistants.",
                     why_it_matters="ChatGPT, Perplexity, and Google AI cannot read your prices or recommend your items." if not schema_ready else "Clear product details help shopping assistants understand and present your items.",
                     proof_url=product_proof),
        check_result(23, "RISK" if social_rows else "PASS",
                     "At least one linked social profile has no recent visible posting activity." if social_rows else "No linked social profile was confirmed to be inactive from visible dates.",
                     plain_finding="At least one linked social profile appears inactive or outdated" if social_rows else "The linked social profiles show recent visible activity or no confirmed long pause.",
                     why_it_matters="Shoppers checking your social pages before buying see a quiet brand and hesitate." if social_rows else "Recent social activity reassures shoppers that the brand is present and responsive.",
                     proof_url=dormant_profile or (as_list(t.get("social_linked_profiles")) or [t.get("store_url")])[0]),
        check_result(24, dns_status,
                     "The store's sending address is missing one or both important email protections." if dns_status == "FAIL" else "The main email protections were found." if dns_status == "PASS" else "The public email protection check could not be completed.",
                     plain_finding="Your domain is missing email authentication protections" if dns_status == "FAIL" else "Your domain has the main email protections in place." if dns_status == "PASS" else "Your email protections could not be confirmed from public records.",
                     why_it_matters="Outbound outreach and store emails risk landing straight in customers' spam folders." if dns_status == "FAIL" else "Email protections help customer messages reach the inbox they expect.",
                     proof_url=contact_proof),
        check_result(25, "RISK" if partner_result.get("missing") else "PASS",
                     "The store does not show a clear public route for creators, partners, or wholesale buyers." if partner_result.get("missing") else "A public partner or affiliate route was found.",
                     plain_finding="Your store has no visible partner, creator, or affiliate signup path" if partner_result.get("missing") else "Your store has a visible partner or affiliate path.",
                     why_it_matters="You are missing free word-of-mouth traffic from creators and partners who could promote your products." if partner_result.get("missing") else "A clear partner route helps creators and business buyers start working with the store.",
                     proof_url=partner_proof),
        check_result(26, mobile_status,
                     "The secure web address or phone layout creates friction for visitors arriving from a QR code." if mobile_status == "FAIL" else "The phone landing and secure web address passed the sampled checks." if mobile_status == "PASS" else "The phone landing or secure address could not be fully confirmed.",
                     plain_finding="Mobile visitors or packaging QR scans hit layout overflow or redirect friction" if mobile_status == "FAIL" else "Mobile visitors and QR scans reach a usable store page." if mobile_status == "PASS" else "Mobile and QR landing readiness could not be fully confirmed.",
                     why_it_matters="Anyone scanning a QR code or opening your link on a phone sees a broken mobile layout." if mobile_status == "FAIL" else "A secure page that fits a phone helps visitors continue after scanning a code.",
                     proof_url=str(t.get("store_url") or ""), mobile_viewport="375x812"),
    ]
    existing_ids = {int(as_dict(x).get("check_id", 0)) for x in as_list(t.get("checks"))}
    t["checks"] = as_list(t.get("checks")) + [x for x in extra_checks if int(x["check_id"]) not in existing_ids]
    proof_by_id = {21: search_proof, 22: product_proof, 23: dormant_profile or t.get("store_url"),
                   24: contact_proof, 25: partner_proof, 26: t.get("store_url")}
    for row in t["checks"]:
        cid = int(as_dict(row).get("check_id", 0))
        if cid in proof_by_id:
            row.setdefault("proof_url", str(proof_by_id[cid] or t.get("store_url") or ""))
    t["root_cause_chain"] = [x for x in t["checks"] if x.get("status") in ("FAIL", "RISK")]
    t["three_buckets"] = {name: [x["check_id"] for x in t["checks"] if x.get("bucket") == name]
                           for name in ("Immediate Cash Stops", "High-Impact Fixes", "Long-Term Growth")}
    fail_count = sum(x.get("status") == "FAIL" for x in t["checks"])
    risk_count = sum(x.get("status") == "RISK" for x in t["checks"])
    if fail_count >= 6:
        t["verdict"] = "CRITICAL LEAKS DETECTED"
    elif fail_count >= 3 or risk_count >= 6:
        t["verdict"] = "SIGNIFICANT GROWTH FRICTION"
    elif fail_count or risk_count:
        t["verdict"] = "IMPROVEMENT OPPORTUNITIES"
    else:
        t["verdict"] = "NO MAJOR ISSUES OBSERVED"
'''
    finalize_anchor = '    else:\n        t["verdict"] = "NO MAJOR ISSUES OBSERVED"\n'
    source = _replace_once(source, finalize_anchor, finalize_anchor + finalize_add, "checks 21–26 final verdict integration")

    # Append non-PASS Check 21–26 tuples directly to the existing stop queue.
    direct_stops = r'''    check_rows = {int(as_dict(x).get("check_id", 0)): as_dict(x) for x in as_list(t.get("checks"))}
    stage_specs = [
        (21, "check21_indexing", 3, str(as_dict(t.get("site_indexing_search")).get("url") or home), "body"),
        (22, "check22_product_schema", 3, product, "main, body"),
        (23, "check23_social_dormancy", 6, home, "main, body"),
        (24, "check24_email_auth", 4, contact, "footer, main, body"),
        (25, "check25_partner_path", 5, home, "footer, nav, main"),
        (26, "check26_mobile_qr", 2, home, "body"),
    ]
    for check_id, stop_id, pillar_id, target_url, selector in stage_specs:
        row = check_rows.get(check_id, {})
        if row and str(row.get("status", "RISK")).upper() != "PASS":
            stops.append((stop_id, check_id, pillar_id, target_url, selector))
'''
    output_anchor = "    output = []\n"
    source = _insert_in_function_before(source, "build_stops", output_anchor, direct_stops)

    # Give the six actions a dedicated evidence return in the live execution layer.
    action_anchor = '    if action == "final_summary":\n'
    action_code = '''    if action in ("check21_indexing", "check22_product_schema", "check23_social_dormancy",\n                  "check24_email_auth", "check25_partner_path", "check26_mobile_qr"):\n        evidence_map = {\n            "check21_indexing": as_dict(t.get("site_indexing_search")),\n            "check22_product_schema": as_dict(t.get("structured_data")),\n            "check23_social_dormancy": as_dict(t.get("social_activity")),\n            "check24_email_auth": as_dict(t.get("dns_authentication")),\n            "check25_partner_path": as_dict(t.get("partner_program")),\n            "check26_mobile_qr": as_dict(t.get("mobile_qr_readiness")),\n        }\n        return {"stage1_check_evidence": evidence_map.get(action, {}),\n                "plain_finding": as_dict(stop.get("check_data")).get("plain_finding", ""),\n                "why_it_matters": as_dict(stop.get("check_data")).get("why_it_matters", "")}\n\n'''
    source = _replace_once(source, action_anchor, action_code + action_anchor, "live action evidence handlers")

    # Ensure report metadata reflects all 26 checks.
    source = _replace_once(source, '"mandatory_check_count": 20,', '"mandatory_check_count": 26,', "report check count")

    # Mark the upgrade at the top-level after imports; makes repeated runs harmless.
    if MARKER not in source:
        source = source.replace('from __future__ import annotations\n',
                                'from __future__ import annotations\n\n' + MARKER + '\n', 1)
    source = apply_traffic_presentation_patch(source)
    return source


def apply_traffic_presentation_patch(source: str) -> str:
    """Put every traffic/attention scene before conversion and add the diagnosis HUD."""
    marker = "# STAGE1_TRAFFIC_ORDER_CARD_ADS_PATCH"
    if marker in source:
        return source

    def once(text: str, old: str, new: str, label: str) -> str:
        count = text.count(old)
        if count == 0:
            if new in text:
                return text
            raise RuntimeError(f"Cannot patch {label}: anchor not found")
        if count != 1:
            raise RuntimeError(f"Cannot patch {label}: anchor occurs {count} times")
        return text.replace(old, new, 1)

    source = once(source,
        'HUD_JS = r"""({banner,pointer,selector,status,finding,impact})=>{',
        'HUD_JS = r"""({banner,pointer,selector,status,finding,impact,diagnosis})=>{',
        "HUD_JS diagnosis argument")
    hud_root = "  const root=document.body||document.documentElement;if(!root)return {ok:false,reason:'body-not-ready'};"
    ad_hide = r"""  const adStyleId='__stage1_hide_third_party_ads';
  if(!document.getElementById(adStyleId)){
   const adStyle=document.createElement('style');adStyle.id=adStyleId;
   adStyle.textContent='ins.adsbygoogle,[id^="google_ads"],iframe[src*="doubleclick"],iframe[src*="googlesyndication"]{display:none!important;visibility:hidden!important;opacity:0!important;pointer-events:none!important;max-height:0!important;max-width:0!important;}';
   (document.head||root).appendChild(adStyle);
  }
  const hideThirdPartyAds=()=>{try{document.querySelectorAll('ins.adsbygoogle, [id^="google_ads"], iframe[src*="doubleclick"], iframe[src*="googlesyndication"]').forEach(el=>{el.style.setProperty('display','none','important');el.style.setProperty('visibility','hidden','important');el.style.setProperty('pointer-events','none','important');});}catch(e){}};
  hideThirdPartyAds();
  if(!window.__stage1AdObserver && document.documentElement){
   window.__stage1AdObserver=new MutationObserver(hideThirdPartyAds);
   window.__stage1AdObserver.observe(document.documentElement,{childList:true,subtree:true});
  }
"""
    source = once(source, hud_root, hud_root + "\n" + ad_hide.rstrip(), "HUD third-party ad suppression")
    diagnosis_js = r"""  if(banner==='STAGE 1 TRAFFIC DIAGNOSIS' && Array.isArray(diagnosis)){
   const card=document.createElement('section');card.id='__stage1_traffic_diagnosis';
   Object.assign(card.style,{position:'fixed',inset:'0',margin:'auto',width:'min(760px,92vw)',height:'fit-content',maxHeight:'78vh',overflow:'auto',zIndex:'2147483646',display:'block',background:'#101827',color:'#fff',border:'2px solid #38bdf8',borderRadius:'12px',padding:'22px 26px',boxShadow:'0 12px 36px rgba(0,0,0,.55)',font:'14px/1.45 Arial,sans-serif',boxSizing:'border-box'});
   const heading=document.createElement('h2');heading.textContent='STAGE 1 TRAFFIC DIAGNOSIS';
   Object.assign(heading.style,{margin:'0 0 12px',fontSize:'21px',letterSpacing:'.04em',color:'#7dd3fc'});card.appendChild(heading);
   if(!diagnosis.length){const ok=document.createElement('p');ok.textContent='No confirmed traffic or attention problems were found in the sampled evidence.';card.appendChild(ok);}
   diagnosis.forEach(item=>{const row=document.createElement('div');Object.assign(row.style,{padding:'9px 0',borderTop:'1px solid #334155'});
    const title=document.createElement('strong');title.textContent=(item.status||'RISK')+' · '+(item.name||'Traffic finding');
    const detail=document.createElement('div');detail.textContent=item.finding||item.plain_finding||'Evidence requires review.';
    const why=document.createElement('small');why.textContent=item.impact||item.why_it_matters||'';why.style.color='#cbd5e1';
    row.append(title,detail,why);card.appendChild(row);});
   root.appendChild(card);
  }
"""
    source = once(source, "  root.appendChild(hud);", diagnosis_js + "  root.appendChild(hud);", "traffic diagnosis HUD card")

    # Group the traffic categories in their requested sequence, then append the diagnosis stop.
    build_anchor = "    # Always finish with a visual executive summary, including the three action buckets and QR booking link."
    ordering = r"""    # STAGE1_TRAFFIC_ORDER_CARD_ADS_PATCH: traffic first, conversion second.
    traffic_group_order = {
        1: 0, 2: 1, 3: 2, 4: 3, 9: 4, 10: 5, 11: 6, 12: 7,
        18: 8, 19: 9, 20: 10, 21: 11, 22: 12, 23: 13,
        24: 14, 25: 15, 26: 16,
    }
    traffic_ids = set(traffic_group_order)
    traffic_items = [x for x in output if int(x.get("check", 0)) in traffic_ids]
    conversion_items = [x for x in output if int(x.get("check", 0)) not in traffic_ids]
    traffic_items.sort(key=lambda x: (traffic_group_order.get(int(x.get("check", 0)), 999),
        severity.get(str(as_dict(x.get("check_data")).get("status", "RISK")).upper(), 1),
        int(x.get("check", 0)), int(x.get("profile_index", 0))))
    conversion_items.sort(key=lambda x: (severity.get(str(as_dict(x.get("check_data")).get("status", "RISK")).upper(), 1),
        int(x.get("check", 99)), int(x.get("profile_index", 0))))
    diagnosis_rows = []
    for item in traffic_items:
        row = as_dict(item.get("check_data"))
        if str(row.get("status", "RISK")).upper() in ("FAIL", "RISK"):
            diagnosis_rows.append({"status": row.get("status", "RISK"),
                "name": row.get("name") or CHECKS.get(int(item.get("check", 0)), (0, item.get("stop_id", "Traffic check"), ""))[1],
                "finding": row.get("plain_finding") or row.get("evidence") or item.get("pointer_label", ""),
                "impact": row.get("why_it_matters", "")})
    traffic_summary_stop = {"stop_id": "stage1_traffic_summary", "check": 21, "pillar": 3,
        "bucket": "Long-Term Growth", "target_url": home, "selector": "body",
        "pointer_label": "STAGE 1 TRAFFIC DIAGNOSIS", "action": "stage1_traffic_summary",
        "check_data": {"status": "RISK" if diagnosis_rows else "PASS",
            "plain_finding": (f"{len(diagnosis_rows)} traffic and attention issue(s) need review." if diagnosis_rows else "No confirmed traffic and attention problems were found."),
            "why_it_matters": "This diagnosis consolidates paid traffic, search and AI discovery, social reputation, email protection, partner access, and mobile QR readiness before storefront conversion is reviewed."},
        "traffic_diagnosis": diagnosis_rows}
    output = traffic_items + [traffic_summary_stop] + conversion_items
"""
    source = once(source, build_anchor, ordering + "\n" + build_anchor, "traffic-first stop ordering")

    # The summary card is displayed by the same live HUD execution path.
    install_anchor = """    try:
        return as_dict(await page.evaluate(HUD_JS, {"banner": banner, "pointer": pointer,
            "selector": stop.get("selector", "body"), "status": check.get("status", "RISK"),
            "finding": finding, "impact": impact}))
"""
    install_replacement = """    diagnosis = as_list(stop.get("traffic_diagnosis")) if stop.get("stop_id") == "stage1_traffic_summary" else []
    if stop.get("stop_id") == "stage1_traffic_summary":
        banner = "STAGE 1 TRAFFIC DIAGNOSIS"
        pointer = "Traffic and attention findings before storefront conversion"
    try:
        return as_dict(await page.evaluate(HUD_JS, {"banner": banner, "pointer": pointer,
            "selector": stop.get("selector", "body"), "status": check.get("status", "RISK"),
            "finding": finding, "impact": impact, "diagnosis": diagnosis}))
"""
    source = once(source, install_anchor, install_replacement, "install_hud diagnosis data")
    action_anchor = '    if action == "final_summary":\n'
    action_code = """    if action == "stage1_traffic_summary":
        return {"stage1_traffic_diagnosis": as_list(stop.get("traffic_diagnosis")),
                "traffic_checks_completed_before_conversion": True}

"""
    source = once(source, action_anchor, action_code + action_anchor, "traffic diagnosis action")
    source = source.replace('from __future__ import annotations\n',
                            'from __future__ import annotations\n\n' + marker + '\n', 1)
    return source



def main() -> int:
    target = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().with_name("main.py")
    if not target.is_file():
        print(f"ERROR: main.py not found: {target}", file=sys.stderr)
        return 2
    original = target.read_text(encoding="utf-8")
    try:
        updated = upgrade(original)
        ast.parse(updated, filename=str(target))
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="", suffix=".py", dir=str(target.parent), delete=False) as tmp:
            tmp.write(updated)
            temp_path = Path(tmp.name)
        try:
            py_compile.compile(str(temp_path), doraise=True)
        finally:
            temp_path.unlink(missing_ok=True)
            Path(str(temp_path) + "c").unlink(missing_ok=True)
        backup = target.with_name(target.name + ".stage1-backup")
        if not backup.exists():
            shutil.copy2(target, backup)
        target.write_text(updated, encoding="utf-8")
        # Final independent parse after write.
        py_compile.compile(str(target), doraise=True)
        print(f"Updated: {target}")
        print("Checks 1–26 registered; Stage 1 checks 21–26 integrated.")
        print(f"Backup: {backup}")
        return 0
    except Exception as exc:
        print(f"ERROR: upgrade not applied: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

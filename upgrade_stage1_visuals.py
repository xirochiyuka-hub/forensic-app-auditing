#!/usr/bin/env python3
"""Idempotent visual-evidence upgrade for the Stage 1 audit in main.py.

Usage: python upgrade_stage1_visuals.py [path/to/main.py]
Edits the target in place and validates it with ast.parse and py_compile.
"""
from __future__ import annotations
import ast
import py_compile
import sys
import tempfile
from pathlib import Path

MARKER = "# SELF_CONTAINED_STAGE1_VISUALS_UPGRADE"


def replace_function(source: str, name: str, replacement: str) -> str:
    tree = ast.parse(source)
    node = next((n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name), None)
    if node is None:
        raise RuntimeError(f"Required function not found: {name}")
    lines = source.splitlines(keepends=True)
    return "".join(lines[:node.lineno - 1]) + replacement.rstrip() + "\n\n" + "".join(lines[node.end_lineno:])


def insert_after_function(source: str, name: str, insertion: str) -> str:
    tree = ast.parse(source)
    node = next((n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name), None)
    if node is None:
        raise RuntimeError(f"Required function not found: {name}")
    lines = source.splitlines(keepends=True)
    return "".join(lines[:node.end_lineno]) + "\n\n" + insertion.rstrip() + "\n\n" + "".join(lines[node.end_lineno:])


GOOGLE_SEARCH_FUNCTION = r'''async def discover_search(t: dict, query: str) -> dict:
    """Fetch Google HTML search results first, with DuckDuckGo HTML fallback."""
    from urllib.parse import parse_qs
    google_url = "https://www.google.com/search?q=" + quote_plus(query) + "&hl=en&gl=us"
    ddg_url = "https://html.duckduckgo.com/html/?q=" + quote_plus(query)
    headers = {**HTTP_HEADERS, "Accept": "text/html,application/xhtml+xml"}
    result = {"query": query, "url": google_url, "status": None, "results": [],
              "visible_results_excerpt": "", "search_engine": "google"}

    async def parse_page(response, engine):
        body = response.text[:700000]
        rows = []
        anchors = re.findall(r'<a\b([^>]*)>(.*?)</a>', body, re.I | re.S)
        for attrs, title_html in anchors:
            if engine == "duckduckgo" and "result__a" not in attrs:
                continue
            match = re.search(r'href=["\']([^"\']+)', attrs, re.I)
            if not match:
                continue
            href = html.unescape(match.group(1))
            if href.startswith("//"):
                href = "https:" + href
            if engine == "google":
                if href.startswith("/url?"):
                    href = "https://www.google.com" + href
                if "google.com/url?" in href:
                    href = parse_qs(urlparse(href).query).get("q", [href])[0]
            elif "uddg=" in href:
                href = parse_qs(urlparse(href).query).get("uddg", [href])[0]
            if not href.startswith(("http://", "https://")):
                continue
            title = safe_text(re.sub(r"<[^>]+>", " ", html.unescape(title_html)), 240)
            if title:
                rows.append({"title": title, "url": href})
            if len(rows) >= 20:
                break
        return body, rows

    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=18, headers=headers) as client:
            try:
                response = await client.get(google_url)
                body, rows = await parse_page(response, "google")
                result.update({"status": response.status_code, "results": rows,
                               "visible_results_excerpt": safe_text(re.sub(r"<[^>]+>", " ", body), 6000),
                               "result_count": len(rows),
                               "status_label": "google_results_fetched" if rows else "google_no_parseable_results"})
            except Exception as exc:
                result["google_error"] = type(exc).__name__
            if not result["results"]:
                response = await client.get(ddg_url)
                body, rows = await parse_page(response, "duckduckgo")
                result.update({"url": ddg_url, "search_engine": "duckduckgo", "status": response.status_code,
                               "results": rows, "visible_results_excerpt": safe_text(re.sub(r"<[^>]+>", " ", body), 6000),
                               "result_count": len(rows),
                               "status_label": "duckduckgo_fallback_results" if rows else "no_parseable_results"})
    except Exception as exc:
        result["error"] = type(exc).__name__
        result.setdefault("status_label", "search_fetch_failed")
    return result
'''

VISUAL_WRAPPER = r'''# SELF_CONTAINED_STAGE1_VISUALS_UPGRADE
def build_stops(t: dict) -> list[dict]:
    """Add direct live-platform evidence stops only for flagged audit checks."""
    stops = _build_stops_before_visual_upgrade(t)
    checks = {int(as_dict(x).get("check_id", 0)): as_dict(x) for x in as_list(t.get("checks"))}

    def flagged(*ids):
        return any(str(checks.get(i, {}).get("status", "")).upper() in ("FAIL", "RISK") for i in ids)

    def add_once(stop):
        if not any(as_dict(x).get("stop_id") == stop["stop_id"] for x in stops):
            stops.append(stop)

    host = str(t.get("host") or host_of(t.get("store_url", "")))
    brand = str(t.get("brand_name") or host)
    home = str(t.get("store_url") or t.get("origin") or ("https://" + host))

    def make_stop(stop_id, check_id, url, action, finding, wait=0.0):
        check = checks.get(check_id, {})
        pillar = 1 if check_id <= 4 else (3 if check_id in (21, 22) else (6 if check_id in (18, 23) else 4))
        row = {"stop_id": stop_id, "check": check_id, "pillar": pillar,
               "bucket": check.get("bucket") or "High-Impact Fixes", "target_url": url,
               "selector": "main, body", "pointer_label": finding, "plain_finding": finding,
               "action": action, "check_data": check}
        if wait:
            row["wait_after_navigation"] = wait
        return row

    # Channel 1: four independent advertising-library visits.
    if flagged(1, 2, 3, 4, 21) or t.get("active_ads_found") or as_list(as_dict(t.get("cross_platform_paid_presence")).get("visible_sponsorship_mentions")):
        ad_stops = [
            ("visual_meta_ad_library", "https://www.facebook.com/ads/library/?active_status=all&ad_type=ALL&country=ALL&q=" + quote_plus(brand) + "&search_type=keyword_unordered", "meta_ad_library"),
            ("visual_google_ads_transparency", "https://adstransparency.google.com/?region=anywhere&query=" + quote_plus(host), "google_ads_transparency"),
            ("visual_tiktok_ad_library", "https://library.tiktok.com/ads?region=all&adv_name=" + quote_plus(brand), "tiktok_ad_library"),
            ("visual_linkedin_ad_library", "https://www.linkedin.com/ad-library/search?keyword=" + quote_plus(brand), "linkedin_ad_library"),
        ]
        for sid, url, action in ad_stops:
            add_once(make_stop(sid, 1, url, action, "Live ad-library evidence: verify whether this brand has active ads and report only visible, confirmed results."))

    # Channel 2: insert AI-agent result pages immediately before the traffic summary.
    if flagged(21, 22, 9, 11, 20):
        q1 = f"What are the complaints, missing product details, or reasons not to buy from {brand} ({host})?"
        q2 = f"Is {brand} ({host}) trustworthy and what are its worst product or shipping issues?"
        ai_stops = [
            make_stop("visual_perplexity_ai", 21, "https://www.perplexity.ai/search?q=" + quote_plus(q1), "ai_agent_perplexity",
                      "When shoppers ask AI assistants about this store, weak structured product data and unresolved issues can reduce recommendation confidence.", 6.5),
            make_stop("visual_youcom_ai", 22, "https://you.com/search?q=" + quote_plus(q2) + "&tbm=youchat", "ai_agent_youcom",
                      "Incomplete product facts and unaddressed buyer concerns can weaken recommendations from AI assistants.", 6.5),
        ]
        insert_at = next((i for i, item in enumerate(stops) if as_dict(item).get("stop_id") == "stage1_traffic_summary"), len(stops))
        for offset, item in enumerate(ai_stops):
            if not any(as_dict(x).get("stop_id") == item["stop_id"] for x in stops):
                stops.insert(insert_at + offset, item)

    # Channel 3: use the store's linked profile where present, otherwise search the platform.
    if flagged(18, 23):
        links = [str(x) for x in as_list(t.get("social_links"))]
        def linked(domain):
            return next((url for url in links if domain in urlparse(url).netloc.lower()), None)
        social_stops = [
            ("visual_tiktok", linked("tiktok.com") or "https://www.tiktok.com/search?q=" + quote_plus(brand), "TikTok"),
            ("visual_youtube", linked("youtube.com") or "https://www.youtube.com/results?search_query=" + quote_plus(brand), "YouTube"),
            ("visual_instagram", linked("instagram.com") or "https://www.google.com/search?q=" + quote_plus(f'site:instagram.com "{brand}"') + "&hl=en&gl=us", "Instagram"),
        ]
        for sid, url, platform in social_stops:
            check_id = 18 if flagged(18) else 23
            add_once(make_stop(sid, check_id, url, "social_platform_visit",
                               f"Live {platform} review: confirm profile presence, recent activity, working bio links, and buyer-comment responses before reporting a problem."))

    # Channel 4: real MXToolbox lookup for Check 24.
    if flagged(24):
        add_once(make_stop("visual_email_dns_auth", 24,
                           "https://mxtoolbox.com/SuperTool.aspx?action=mx%3a" + quote_plus(host) + "&run=toolpage",
                           "email_dns_visual", "Live DNS evidence for SPF and DMARC: report only records the lookup confirms are missing or invalid."))

    # Channel 5: Check 26 is recorded at a phone viewport.
    if flagged(26):
        add_once(make_stop("visual_mobile_qr_readiness", 26, home, "mobile_qr",
                           "Mobile landing review: verify the QR destination and page layout at a real phone viewport."))
    return stops
'''


def patch_file(target: Path) -> None:
    source = target.read_text(encoding="utf-8")
    if MARKER in source:
        ast.parse(source)
        py_compile.compile(str(target), cfile=str(Path(tempfile.gettempdir()) / "stage1_visuals_existing.pyc"), doraise=True)
        return

    source = replace_function(source, "discover_search", GOOGLE_SEARCH_FUNCTION)

    tree = ast.parse(source)
    node = next((n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "build_stops"), None)
    if node is None:
        raise RuntimeError("Required function not found: build_stops")
    lines = source.splitlines(keepends=True)
    lines[node.lineno - 1] = lines[node.lineno - 1].replace("def build_stops(", "def _build_stops_before_visual_upgrade(", 1)
    source = "".join(lines)
    source = insert_after_function(source, "_build_stops_before_visual_upgrade", VISUAL_WRAPPER)

    # AI answer-generation dwell time.
    wait_anchor = '                if not final_url:\n                    # No static replacement card: keep the actual browser navigation outcome.'
    if wait_anchor in source:
        source = source.replace(wait_anchor, '                if final_url and scene.get("wait_after_navigation"):\n                    await asyncio.sleep(float(scene["wait_after_navigation"]))\n' + wait_anchor, 1)

    # Mobile Check 26: exact 375x812 capture, then restore desktop viewport after action.
    source = source.replace('is_mobile = scene.get("action") == "mobile_speed"',
                            'is_mobile = scene.get("action") in ("mobile_speed", "mobile_qr")', 1)
    source = source.replace('viewport = {"width": MOBILE_WIDTH, "height": MOBILE_HEIGHT} if is_mobile else {"width": WIDTH, "height": HEIGHT}',
                            'viewport = {"width": 375, "height": 812} if scene.get("action") == "mobile_qr" else ({"width": MOBILE_WIDTH, "height": MOBILE_HEIGHT} if is_mobile else {"width": WIDTH, "height": HEIGHT})', 1)
    action_anchor = '                    action_result = await execute_recorded_action(page, scene, t)\n                    scene["action_result"] = action_result'
    if action_anchor in source:
        source = source.replace(action_anchor, action_anchor + '\n                    if scene.get("action") == "mobile_qr":\n                        try:\n                            await page.set_viewport_size({"width": 1280, "height": 720})\n                        except Exception:\n                            pass', 1)

    # Keep both diagnosis and final-summary headers free of the forensic overlay.
    source = source.replace('("final_summary", "password_wall", "public_footprint_readiness")',
                            '("final_summary", "stage1_traffic_summary", "password_wall", "public_footprint_readiness")')
    source = source.replace('if scene.get("action") == "final_summary":\n                        try:\n                            await page.evaluate',
                            'if scene.get("action") in ("final_summary", "stage1_traffic_summary"):\n                        try:\n                            await page.evaluate', 1)

    source += "\n\n" + MARKER + "\n"
    ast.parse(source)
    temp_source = Path(tempfile.gettempdir()) / "main_stage1_visuals_syntax_check.py"
    temp_source.write_text(source, encoding="utf-8")
    py_compile.compile(str(temp_source), cfile=str(Path(tempfile.gettempdir()) / "main_stage1_visuals_syntax_check.pyc"), doraise=True)
    target.write_text(source, encoding="utf-8")


def main() -> int:
    target = Path(sys.argv[1]).expanduser() if len(sys.argv) > 1 else Path("main.py")
    if not target.is_file():
        print(f"ERROR: target file not found: {target}", file=sys.stderr)
        return 2
    try:
        patch_file(target)
    except Exception as exc:
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(f"Patched and syntax-verified: {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

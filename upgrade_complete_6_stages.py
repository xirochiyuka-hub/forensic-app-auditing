#!/usr/bin/env python3
"""Idempotent AST-based six-stage audit-engine upgrade.

Run from the project root: python upgrade_complete_6_stages.py [path/to/main.py]
The target is backed up once as main.py.pre_six_stage.bak.
"""
from __future__ import annotations

import ast
import py_compile
import re
import shutil
import sys
import tempfile
from pathlib import Path

MARKER = "# SELF_CONTAINED_COMPLETE_6_STAGES_V1"
STAGE_GROUPS = [
    ("stage1", "Stage 1 — Traffic & Attention", "stage1_traffic_summary", [1, 2, 3, 4, 9, 10, 11, 12, 18, 19, 20, 21, 22, 23, 24, 25, 26]),
    ("stage2", "Stage 2 — Capture & Lead Nurturing", "stage2_capture_summary", [13, 14, 27, 28]),
    ("stage3", "Stage 3 — Conversion & Sales", "stage3_conversion_summary", [5, 6, 7, 8, 15, 16, 17, 29]),
    ("stage4", "Stage 4 — Fulfillment & Onboarding", "stage4_fulfillment_summary", [30, 31]),
    ("stage5", "Stage 5 — Retention & Repeat Purchases", "stage5_retention_summary", [32, 33]),
    ("stage6", "Stage 6 — Referral & Advocacy", "stage6_referral_summary", [34, 35]),
]
CHECK_META = {
    29: (2, "AI Shopping Agent Checkout & DOM Readiness", "High-Impact Fixes"),
    30: (5, "Shipping & Return Policy Transparency", "Immediate Cash Stops"),
    31: (5, "Post-Purchase Support & Tracking Access", "High-Impact Fixes"),
    32: (4, "Retention CRM & Post-Purchase Flows", "High-Impact Fixes"),
    33: (4, "Subscription, Bundle & Loyalty Incentives", "Long-Term Growth"),
    34: (6, "Verified Customer Reviews & UGC Proof", "Immediate Cash Stops"),
    35: (1, "Referral & Brand Advocacy Program", "Long-Term Growth"),
}
CHECK_LABELS = {
    29: "AI shopping agent checkout readiness", 30: "Shipping and return policy transparency",
    31: "Post-purchase support and order tracking", 32: "Retention CRM and post-purchase flows",
    33: "Subscription, bundle, and loyalty incentives", 34: "Verified customer reviews and UGC proof",
    35: "Referral and brand advocacy program",
}
OPENERS = {
    29: "Next, let's check whether shopping assistants can read product prices and reach checkout. ",
    30: "Now let's check whether delivery times and return rules are clear before purchase. ",
    31: "After a purchase, customers need easy access to help and order tracking. ",
    32: "Let's check whether follow-up messages help turn first-time buyers into repeat customers. ",
    33: "Next, let's look for subscriptions, bundles, and rewards that encourage another purchase. ",
    34: "Let's check whether product pages show genuine customer reviews and buyer proof. ",
    35: "Finally, let's look for a clear way customers can refer friends to the store. ",
}

INJECTED = r'''# SELF_CONTAINED_COMPLETE_6_STAGES_V1
import inspect as _six_inspect

_six_previous_finalize_checks = globals()["finalize_checks"]
_six_previous_build_stops = globals()["build_stops"]
_six_previous_build_narration_script = globals().get("build_narration_script")
_six_previous_execute_recorded_action = globals().get("execute_recorded_action")

_SIX_STAGE_GROUPS = __SIX_STAGE_GROUPS__
_SIX_STAGE_META = __SIX_STAGE_META__
_SIX_STAGE_LABELS = __SIX_STAGE_LABELS__
_SIX_STAGE_OPENERS = __SIX_STAGE_OPENERS__

# Extend the existing metadata without replacing any established entries.
try:
    CHECKS.update(_SIX_STAGE_META)
except Exception:
    pass
try:
    CHECK_NARRATION_OPENERS.update(_SIX_STAGE_OPENERS)
except Exception:
    pass
try:
    for _six_language, _six_labels in CHECK_LOCAL.items():
        if isinstance(_six_labels, list):
            while len(_six_labels) < 35:
                _six_labels.append(_SIX_STAGE_LABELS.get(len(_six_labels) + 1, "Store readiness check"))
        elif isinstance(_six_labels, dict):
            for _six_id, _six_label in _SIX_STAGE_LABELS.items():
                _six_labels.setdefault(str(_six_id), _six_label)
                _six_labels.setdefault(_six_id, _six_label)
except Exception:
    pass

# Update common report/config dictionaries while preserving unrelated settings.
def _six_update_mandatory_count(_six_obj):
    if isinstance(_six_obj, dict):
        for _six_key, _six_value in list(_six_obj.items()):
            if _six_key == "mandatory_check_count":
                _six_obj[_six_key] = 35
            elif isinstance(_six_value, (dict, list)):
                _six_update_mandatory_count(_six_value)
    elif isinstance(_six_obj, list):
        for _six_value in _six_obj:
            _six_update_mandatory_count(_six_value)
# Update only known top-level configuration containers; avoid traversing module globals.
for _six_config_name in ("CONFIG", "REPORT_CONFIG", "AUDIT_CONFIG", "SETTINGS", "DEFAULT_CONFIG"):
    _six_config_value = globals().get(_six_config_name)
    if isinstance(_six_config_value, (dict, list)):
        _six_update_mandatory_count(_six_config_value)


def _six_dict(value):
    if isinstance(value, dict):
        return value
    if hasattr(value, "model_dump"):
        try: return value.model_dump()
        except Exception: pass
    if hasattr(value, "dict"):
        try: return value.dict()
        except Exception: pass
    return {}


def _six_list(value):
    return value if isinstance(value, list) else (list(value) if isinstance(value, tuple) else [])


def _six_add_check(rows, cid, status, finding, why, proof):
    factory = globals().get("check_result")
    if not callable(factory):
        return
    meta = CHECKS[cid]
    try:
        row = factory(cid, status, meta[1], plain_finding=finding, why_it_matters=why, proof_url=proof)
    except TypeError:
        row = factory(cid, status, meta[1])
        if isinstance(row, dict):
            row.update(plain_finding=finding, why_it_matters=why, proof_url=proof, bucket=meta[2], pillar=meta[0])
    rows.append(row)


def compute_six_stage_scores(t):
    rows = {_six_dict(x).get("check_id"): _six_dict(x) for x in _six_list(t.get("checks"))}
    scores = []
    for key, label, summary_id, check_ids in _SIX_STAGE_GROUPS:
        present = [rows[cid] for cid in check_ids if cid in rows]
        total = len(check_ids)
        passed = sum(str(row.get("status", "")).upper() == "PASS" for row in present)
        pct = round(passed * 100 / total) if total else 0
        issues = [row for row in present if str(row.get("status", "")).upper() in ("FAIL", "RISK")]
        scores.append({"stage_key": key, "stage_label": label, "summary_stop_id": summary_id,
                       "score_pct": pct, "benchmark_pct": 85, "passed_count": passed,
                       "total_count": total, "issue_count": len(issues),
                       "verdict": "On track to scale" if pct >= 85 else "Needs attention before scaling",
                       "issues": [{"check_id": r.get("check_id"), "status": r.get("status"),
                                   "name": r.get("name"), "plain_finding": r.get("plain_finding")} for r in issues]})
    t["stage_scores"] = scores
    return scores


def finalize_checks(t):
    _six_previous_finalize_checks(t)
    rows = _six_list(t.get("checks"))
    existing = {int(_six_dict(x).get("check_id", 0) or 0) for x in rows}
    pages = _six_dict(t.get("pages"))
    page_values = [_six_dict(p) for p in pages.values()]
    text_blob = " ".join(str(p.get("text_sample") or p.get("text") or "") for p in page_values).lower()
    html_blob = " ".join(str(p.get("html") or p.get("html_sample") or "") for p in page_values).lower()
    links = []
    for page in page_values:
        for link in _six_list(page.get("links")):
            link = _six_dict(link)
            links.append(str(link.get("url") or "").lower() + " " + str(link.get("text") or "").lower())
    link_blob = " ".join(links)
    home_url = str(t.get("store_url") or t.get("origin") or "")
    product_url = str(t.get("product_url") or home_url)
    combined = text_blob + " " + html_blob + " " + link_blob

    if 29 not in existing:
        structured = _six_dict(t.get("structured_data"))
        price_present = bool(structured.get("price_present") or re.search(r'"price"\s*:\s*"?\d|itemprop=["\']price|property=["\']product:price', html_blob))
        checkout = _six_dict(t.get("checkout"))
        blocked = bool(checkout.get("login_wall") or checkout.get("login_required") or not price_present or
                       re.search(r'(add to cart|buy now|checkout)', text_blob) is None)
        _six_add_check(rows, 29, "FAIL" if blocked else "PASS",
            "Product prices or purchase controls are not clearly readable to shopping assistants." if blocked else "Product prices and purchase controls are readable to shopping assistants.",
            "Clear prices and usable purchase controls help customers and shopping assistants complete an order.", product_url)
    if 30 not in existing:
        shipping = any(x in combined for x in ("shipping policy", "shipping-policy", "delivery information", "delivery time", "returns", "return policy", "return-policy", "refund policy", "refund-policy"))
        _six_add_check(rows, 30, "PASS" if shipping else "FAIL",
            "Shipping timelines and return or refund rules are visible before purchase." if shipping else "Shipping timelines or return and refund rules are missing or hard to find before purchase.",
            "Buyers need to know when an order will arrive and what happens if it needs to be returned.", product_url)
    if 31 not in existing:
        support = any(x in combined for x in ("track-your-order", "/track", "track order", "tracking", "aftership", "parcelpanel", "faq", "help center", "help-center", "support", "contact us"))
        _six_add_check(rows, 31, "PASS" if support else "RISK",
            "Customers can find support or order-tracking help." if support else "Customer support, help information, or order tracking is difficult to find.",
            "Easy access to help and tracking reduces uncertainty after an order is placed.", home_url)
    if 32 not in existing:
        providers = ("klaviyo", "omnisend", "hubspot", "activecampaign", "attentive", "postscript", "mailchimp", "drip")
        scripts = " ".join(str(x).lower() for x in _six_list(t.get("marketing_scripts")) + _six_list(t.get("detected_scripts")))
        found = any(x in (scripts + " " + html_blob) for x in providers)
        _six_add_check(rows, 32, "PASS" if found else "RISK",
            "An email or text-message follow-up platform was detected." if found else "No email or text-message follow-up platform was detected.",
            "Helpful follow-ups can bring customers back without paying to reach them again.", home_url)
    if 33 not in existing:
        incentives = any(x in combined for x in ("subscribe & save", "subscribe and save", "subscription", "bundle", "rewards", "loyalty", "vip"))
        _six_add_check(rows, 33, "PASS" if incentives else "RISK",
            "A subscription, bundle, or customer-rewards offer is visible." if incentives else "No subscription, bundle, or customer-rewards offer was found.",
            "Useful repeat-order offers give customers a reason to buy again.", product_url)
    if 34 not in existing:
        reviews = any(x in (html_blob + " " + text_blob) for x in ("judgeme", "loox", "yotpo", "stamped", "okendo", "trustpilot", "verified buyer", "verified customer", "star-rating", "customer reviews"))
        reviews = reviews or bool(re.search(r'\b[4-5](?:\.\d)?\s*(?:/\s*5|out of 5|stars?)', text_blob))
        _six_add_check(rows, 34, "PASS" if reviews else "FAIL",
            "Product pages show customer reviews or buyer-rating proof." if reviews else "Product pages do not show clear customer reviews or verified-buyer proof.",
            "Real customer feedback helps shoppers judge whether a product and store can be trusted.", product_url)
    if 35 not in existing:
        referral = any(x in combined for x in ("/refer", "referral", "refer a friend", "give $", "get $", "ambassador", "smile.io"))
        _six_add_check(rows, 35, "PASS" if referral else "RISK",
            "A customer referral or ambassador offer is visible." if referral else "No customer referral or ambassador offer was found.",
            "A simple referral offer gives satisfied customers a reason to recommend the store.", home_url)
    rows.sort(key=lambda x: int(_six_dict(x).get("check_id", 0) or 0))
    t["checks"] = rows
    t["stage_scores"] = compute_six_stage_scores(t)


def _six_get_action(args, kwargs):
    values = list(args) + list(kwargs.values())
    action = ""
    for value in values:
        if isinstance(value, str) and value in ("social_platform_visit", "meta_ad_library", "tiktok_ad_library", "stage2_capture_evidence", "stage4_fulfillment_evidence", "stage5_retention_evidence", "stage6_referral_evidence"):
            action = value
            break
    return action


def _six_page_and_brand(args, kwargs):
    page = kwargs.get("page")
    brand = kwargs.get("brand") or ""
    for value in args:
        if hasattr(value, "locator") and hasattr(value, "keyboard"):
            page = value
        elif isinstance(value, dict):
            brand = brand or str(value.get("brand") or value.get("store_name") or "")
        elif isinstance(value, str) and not brand and value not in ("social_platform_visit", "meta_ad_library", "tiktok_ad_library"):
            if len(value) < 100: brand = value
    return page, brand


if callable(_six_previous_execute_recorded_action):
    async def execute_recorded_action(*args, **kwargs):
        result = await _six_previous_execute_recorded_action(*args, **kwargs)
        action = _six_get_action(args, kwargs)
        page, brand = _six_page_and_brand(args, kwargs)
        if page is None:
            return result
        try:
            if action in ("social_platform_visit", "meta_ad_library", "tiktok_ad_library"):
                await page.keyboard.press("Escape")
                await page.wait_for_timeout(250)
                selectors = ['input[type="search"]', 'input[placeholder*="Search" i]', 'input[aria-label*="Search" i]', 'input[name="q"]', 'input[type="text"]']
                target = None
                for selector in selectors:
                    candidate = page.locator(selector).filter(visible=True).first
                    if await candidate.count() and await candidate.is_visible():
                        target = candidate
                        break
                if target is not None and brand:
                    await target.click()
                    await target.fill("")
                    for char in brand:
                        await target.type(char, delay=55)
                    await page.keyboard.press("Enter")
                    await page.wait_for_timeout(3200)
                    await page.evaluate("window.scrollBy({top:320,behavior:'smooth'})")
            elif action in ("stage2_capture_evidence", "stage4_fulfillment_evidence", "stage5_retention_evidence", "stage6_referral_evidence"):
                await page.evaluate("window.scrollTo({top:document.body.scrollHeight,behavior:'smooth'})")
                await page.wait_for_timeout(700)
                for selector in ['input[type="email"]', 'input[name*="email" i]', 'input[placeholder*="email" i]']:
                    candidate = page.locator(selector).filter(visible=True).first
                    if await candidate.count() and await candidate.is_visible():
                        await candidate.fill("audit-test@example.com")
                        break
            elif action == "stage_scorecard_summary":
                scene = next((x for x in list(args) + list(kwargs.values()) if isinstance(x, dict)), {})
                stage_key = str(scene.get("stage_key") or "stage1")
                scores = scene.get("stage_scores") or []
                score = next((x for x in scores if x.get("stage_key") == stage_key), {})
                pct = int(score.get("score_pct", scene.get("score_pct", 0)) or 0)
                issues = score.get("issues", scene.get("issues", []))
                items = "".join("<li>" + str(x.get("plain_finding") or x.get("name") or "Confirmed issue") + "</li>" for x in issues)
                markup = "<section id='__six_stage_scorecard' style='position:fixed;inset:0;z-index:2147483647;background:#101827;color:white;display:flex;flex-direction:column;align-items:center;justify-content:center;padding:5vw;font:24px Arial;text-align:center'><h1>" + stage_key.replace("stage", "Stage ") + " readiness</h1><div style='font-size:76px;font-weight:800'>" + str(pct) + "%</div><p>85%+ scale benchmark</p><ul style='text-align:left;max-width:900px'>" + items + "</ul></section>"
                await page.evaluate("""(markup) => { for (const id of ['__forensic_hud','__forensic_pointer']) { const e=document.querySelector('#'+id); if(e) e.style.display='none'; } document.querySelector('#__six_stage_scorecard')?.remove(); document.body.insertAdjacentHTML('beforeend', markup); }""", markup)
                await page.wait_for_timeout(4500)
                await page.evaluate("document.querySelector('#__six_stage_scorecard')?.remove()")
        except Exception:
            pass
        return result


def build_narration_script(t, scene, lang):
    sid = str(scene.get("stop_id") or scene.get("id") or "")
    action = str(scene.get("action") or "")
    if action == "final_summary" or sid == "final_summary":
        scores = _six_list(t.get("stage_scores")) or compute_six_stage_scores(t)
        weakest = sorted(scores, key=lambda x: int(x.get("score_pct", 0)))[:2]
        details = "; ".join(f"{x.get('stage_label')}: {x.get('score_pct')} percent" for x in weakest)
        return "Your two weakest stages are " + details + ". Scan the QR code on screen to review the findings and next steps."
    if action.startswith("visual_") or sid.startswith("visual_"):
        finding = str(scene.get("plain_finding") or "")
        why = str(scene.get("why_it_matters") or "")
        return (finding + " " + why).strip()
    prev = globals().get("_six_previous_build_narration_script"); return prev(t, scene, lang) if callable(prev) else (str(scene.get("plain_finding") or "") + " " + str(scene.get("why_it_matters") or "")).strip()


def _six_stop_id(stop):
    if isinstance(stop, dict):
        return str(stop.get("stop_id") or stop.get("id") or stop.get("action") or "")
    return str(getattr(stop, "stop_id", "") or getattr(stop, "id", "") or getattr(stop, "action", ""))


def build_stops(t):
    stops = _six_previous_build_stops(t)
    if not isinstance(stops, list):
        return stops
    indexed = {_six_stop_id(x): x for x in stops}
    # Ensure every non-passing new check has a filmable evidence stop.
    stop_check_ids = {int(_six_dict(stop).get("check", 0) or 0) for stop in stops}
    home_url = str(t.get("store_url") or t.get("origin") or "")
    product_url = str(t.get("product_url") or home_url)
    for check_data_value in _six_list(t.get("checks")):
        check_data = _six_dict(check_data_value)
        try:
            cid = int(check_data.get("check_id", 0) or 0)
        except (TypeError, ValueError):
            continue
        if cid not in (29, 30, 31, 32, 33, 34, 35):
            continue
        if str(check_data.get("status", "")).upper() == "PASS" or cid in stop_check_ids:
            continue
        pillar, check_name, bucket = _SIX_STAGE_META[cid]
        target_url = str(check_data.get("proof_url") or check_data.get("url") or (product_url if cid in (29, 33, 34) else home_url))
        stops.append({
            "stop_id": f"check_{cid}",
            "check": cid,
            "pillar": pillar,
            "bucket": bucket,
            "target_url": target_url,
            "selector": "body",
            "pointer_label": str(check_data.get("name") or check_name),
            "plain_finding": str(check_data.get("plain_finding") or check_data.get("finding") or check_name),
            "why_it_matters": str(check_data.get("why_it_matters") or "This issue can make it harder for customers to complete their purchase or return to the store."),
            "action": str(check_data.get("action") or "check_evidence"),
            "check_data": check_data,
        })
        stop_check_ids.add(cid)
    # Existing stop IDs are retained; the six stage scorecards are inserted after each stage.
    ordered = []
    check_to_stage = {str(cid): key for key, _, _, ids in _SIX_STAGE_GROUPS for cid in ids}
    def rank(stop):
        sid = _six_stop_id(stop)
        if sid in {x[2] for x in _SIX_STAGE_GROUPS}:
            return next(i * 2 + 1 for i, x in enumerate(_SIX_STAGE_GROUPS) if x[2] == sid)
        if sid == "final_summary": return 99
        cid = int(stop.get("check", 0) or 0) if isinstance(stop, dict) else 0
        if cid:
            for i, (_, _, _, ids) in enumerate(_SIX_STAGE_GROUPS):
                if cid in ids: return i * 2
        return 98
    ordered = sorted(stops, key=rank)
    # Insert one 4.5-second scorecard immediately after each stage summary stop.
    with_scorecards = []
    for stop in ordered:
        with_scorecards.append(stop)
        sid = _six_stop_id(stop)
        for stage_key, stage_label, summary_id, _ids in _SIX_STAGE_GROUPS:
            if sid == summary_id:
                with_scorecards.append({"stop_id": "stage_scorecard_summary", "action": "stage_scorecard_summary",
                                        "duration": 4.5, "stage_key": stage_key, "stage_label": stage_label,
                                        "stage_scores": t.get("stage_scores", []),
                                        "target_url": str(t.get("store_url") or t.get("origin") or ""),
                                        "selector": "body", "check": min(_ids), "pillar": 1,
                                        "bucket": "Immediate Cash Stops"})
                break
    return with_scorecards


def _six_patch_report_payload(payload, t=None):
    if isinstance(payload, dict) and isinstance(t, dict):
        payload["stage_scores"] = t.get("stage_scores", [])
    return payload

# Preserve report generation while ensuring stage percentages are included in JSON payloads.
for _six_name, _six_fn in list(globals().items()):
    if callable(_six_fn) and _six_name in ("build_report", "generate_report", "create_report") and _six_name != "_six_report_wrapped":
        def _six_make_report_wrapper(fn):
            def _wrapped(*args, **kwargs):
                result = fn(*args, **kwargs)
                if isinstance(result, dict):
                    for value in list(args) + list(kwargs.values()):
                        if isinstance(value, dict) and "stage_scores" in value:
                            result["stage_scores"] = value["stage_scores"]
                            break
                return result
            return _wrapped
        globals()[_six_name] = _six_make_report_wrapper(_six_fn)
'''


def _top_function(tree: ast.AST, name: str):
    matches = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name]
    return matches[-1] if matches else None


def _rename_function(source: str, old: str, new: str) -> str:
    tree = ast.parse(source)
    node = _top_function(tree, old)
    if node is None:
        raise RuntimeError(f"Required target function not found: {old}")
    lines = source.splitlines(keepends=True)
    line = lines[node.lineno - 1]
    pattern = r"(async\s+def\s+|def\s+)" + re.escape(old) + r"\b"
    lines[node.lineno - 1] = re.sub(pattern, lambda m: m.group(1) + new, line, count=1)
    return "".join(lines)


def _ensure_functions(source: str) -> None:
    tree = ast.parse(source)
    required = ("finalize_checks", "build_stops")
    missing = [name for name in required if _top_function(tree, name) is None]
    if missing:
        raise RuntimeError("main.py is missing required functions: " + ", ".join(missing))


def patch_source(source: str) -> str:
    if MARKER in source:
        ast.parse(source)
        return source
    _ensure_functions(source)
    source = source.replace("https://duckduckgo.com", "https://brave.com")
    injected = INJECTED.replace("__SIX_STAGE_GROUPS__", repr(STAGE_GROUPS))
    injected = injected.replace("__SIX_STAGE_META__", repr(CHECK_META))
    injected = injected.replace("__SIX_STAGE_LABELS__", repr(CHECK_LABELS))
    injected = injected.replace("__SIX_STAGE_OPENERS__", repr(OPENERS))
    source = source.rstrip() + "\n\n" + injected + "\n"
    # Compile-time structural validation before touching the deployed source.
    ast.parse(source)
    return source


def main() -> int:
    target = Path(sys.argv[1] if len(sys.argv) > 1 else "main.py").resolve()
    if not target.is_file():
        print(f"ERROR: target file not found: {target}", file=sys.stderr)
        return 2
    original = target.read_text(encoding="utf-8")
    try:
        patched = patch_source(original)
        ast.parse(patched)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".py", delete=False, dir=str(target.parent)) as tmp:
            tmp.write(patched)
            temp_path = Path(tmp.name)
        py_compile.compile(str(temp_path), doraise=True)
        if patched != original:
            backup = target.with_name(target.name + ".pre_six_stage.bak")
            if not backup.exists():
                shutil.copy2(target, backup)
            temp_path.replace(target)
        else:
            temp_path.unlink(missing_ok=True)
        print(f"Six-stage patch validated and applied: {target}")
        return 0
    except Exception as exc:
        try:
            if "temp_path" in locals():
                temp_path.unlink(missing_ok=True)
        except Exception:
            pass
        print(f"ERROR: patch not applied: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

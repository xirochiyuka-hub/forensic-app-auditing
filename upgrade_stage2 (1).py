#!/usr/bin/env python3
"""Idempotent Stage 2 patcher. Usage: python upgrade_stage2.py [main.py]."""
from __future__ import annotations
import ast, py_compile, re, shutil, sys, tempfile
from pathlib import Path
MARKER = "# SELF_CONTAINED_UPGRADE_STAGE2"
PART_A_MARKER = "# SELF_CONTAINED_UPGRADE_STAGE2_PART_A_COMPLETE"

def fn(tree, name):
    return next((n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name), None)

def rename_function(src, old, new):
    node = fn(ast.parse(src), old)
    if node is None: raise RuntimeError("Required function missing: " + old)
    lines = src.splitlines(True)
    lines[node.lineno - 1] = re.sub(r"\bdef\s+" + re.escape(old) + r"\b", "def " + new, lines[node.lineno - 1], count=1)
    return "".join(lines)

def after_function(src, name, addition):
    node = fn(ast.parse(src), name)
    if node is None: raise RuntimeError("Required function missing: " + name)
    lines = src.splitlines(True)
    return "".join(lines[:node.end_lineno]) + "\n\n" + addition.strip() + "\n\n" + "".join(lines[node.end_lineno:])

def apply_part_a_fixes(src: str) -> str:
    """Apply Stage 1 HUD, scene-order, AI/social and DMARC corrections."""
    hud_observer = ("const syncForensicHudSpacing=()=>{const hud=document.getElementById('__forensic_hud');"
        "const shown=!!hud&&getComputedStyle(hud).display!=='none'&&getComputedStyle(hud).visibility!=='hidden';"
        "if(shown){document.documentElement.style.scrollPaddingTop='96px';if(document.body)document.body.style.marginTop='96px';"
        "hud.style.padding='8px 16px';}else{if(document.body)document.body.style.marginTop='0px';"
        "document.documentElement.style.scrollPaddingTop='0px';}};"
        "syncForensicHudSpacing();if(document.body){new MutationObserver(syncForensicHudSpacing).observe(document.body,{subtree:true,childList:true,attributes:true,attributeFilter:['style','class']});}")
    anchor = "const root=document.body||document.documentElement;if(!root)return {ok:false,reason:'body-not-ready'};"
    if anchor in src:
        src = src.replace(anchor, anchor + hud_observer, 1)
    src = src.replace("padding:'12px 16px'", "padding:'8px 16px'")
    src = src.replace('padding: "12px 16px"', 'padding: "8px 16px"')

    if fn(ast.parse(src), "build_stops") and not fn(ast.parse(src), "_stage2_build_stops_with_part_a"):
        src = rename_function(src, "build_stops", "_stage2_build_stops_with_part_a")
        wrapper = r"""
def build_stops(t: dict) -> list[dict]:
    from urllib.parse import quote_plus as _stage2_quote_plus
    from urllib.parse import urlparse as _stage2_urlparse
    stops = _stage2_build_stops_with_part_a(t)
    visual_ids = {
        "visual_meta_ad_library", "visual_google_ads_transparency", "visual_tiktok_ad_library",
        "visual_perplexity_ai", "visual_youcom_ai", "visual_tiktok", "visual_youtube",
        "visual_instagram", "visual_email_dns_auth", "visual_mobile_qr_readiness",
    }
    brand = str(t.get("brand_name") or t.get("brand") or t.get("domain") or "the store")
    host = str(t.get("host") or t.get("domain") or "")
    q1 = f"What are the complaints, missing details, or reasons not to buy from {brand} ({host})?"
    q2 = f"Is {brand} ({host}) trustworthy and what are its worst product or shipping issues?"
    social_copy = {
        "visual_tiktok": ("TikTok: check the public profile, recent short-form product videos, posting activity, and buyer questions visible beneath clips.",
                          "TikTok discovery helps shoppers judge whether the brand is active and whether real buyers are engaging with its products."),
        "visual_youtube": ("YouTube: inspect the channel, recent product demonstrations, review videos, and whether comments receive useful replies.",
                           "Video demonstrations and review discussions help buyers understand products and assess whether the business supports its customers."),
        "visual_instagram": ("Instagram: inspect the public profile, recent posts, bio destination, and visible unanswered product or delivery questions.",
                             "A current profile and working bio link give social visitors a clear path to product details and support."),
    }
    visuals, ordinary = [], []
    for raw in stops:
        stop = dict(raw) if isinstance(raw, dict) else raw
        if not isinstance(stop, dict):
            ordinary.append(stop)
            continue
        sid = str(stop.get("stop_id") or "")
        if sid == "visual_linkedin_ad_library":
            continue
        if sid == "visual_perplexity_ai":
            stop["target_url"] = "https://duckduckgo.com/?q=" + _stage2_quote_plus(q1) + "&ia=web"
            stop["plain_finding"] = "Live AI-style web answer search: inspect what public sources say about complaints, missing product details, and purchase concerns. Weak structured data or unresolved issues can reduce AI recommendations."
            stop["why_it_matters"] = "Shoppers increasingly ask assistants to compare stores; incomplete facts and unresolved concerns can make a store harder to recommend."
        elif sid == "visual_youcom_ai":
            stop["target_url"] = "https://search.brave.com/search?q=" + _stage2_quote_plus(q2) + "&summary=1"
            stop["plain_finding"] = "Live AI summary search: review the available trust signals and reported product or shipping concerns, and state only what the visible sources support."
            stop["why_it_matters"] = "Clear, consistent product and service information helps answer the questions shoppers bring to AI search tools."
        elif sid == "visual_instagram":
            url = str(stop.get("target_url") or "")
            if "instagram.com" not in _stage2_urlparse(url).netloc.lower():
                stop["target_url"] = "https://duckduckgo.com/?q=" + _stage2_quote_plus(f'site:instagram.com "{brand}"')
            finding, why = social_copy[sid]
            stop["plain_finding"], stop["why_it_matters"] = finding, why
        elif sid in social_copy:
            finding, why = social_copy[sid]
            stop["plain_finding"], stop["why_it_matters"] = finding, why
        elif sid == "visual_email_dns_auth":
            url = str(stop.get("target_url") or "")
            url = re.sub(r"action=mx(?:%3[aA]|:)", "action=dmarc%3a", url, flags=re.I)
            if "action=" not in url:
                url = "https://mxtoolbox.com/SuperTool.aspx?action=dmarc%3a" + _stage2_quote_plus(host) + "&run=toolpage"
            stop["target_url"] = url
        if sid in visual_ids:
            visuals.append(stop)
        else:
            ordinary.append(stop)
    deduped_visuals, seen = [], set()
    for stop in visuals:
        sid = str(stop.get("stop_id") or "")
        if sid and sid not in seen:
            seen.add(sid)
            deduped_visuals.append(stop)
    finals = [x for x in ordinary if isinstance(x, dict) and x.get("stop_id") == "final_summary"]
    ordinary = [x for x in ordinary if not (isinstance(x, dict) and x.get("stop_id") == "final_summary")]
    stage1_at = next((i for i, x in enumerate(ordinary)
                      if isinstance(x, dict) and x.get("stop_id") == "stage1_traffic_summary"), len(ordinary))
    ordinary[stage1_at:stage1_at] = deduped_visuals
    return ordinary + finals[:1]
"""
        src = after_function(src, "_stage2_build_stops_with_part_a", wrapper)

    src = re.sub(r"https://perplexity\.ai", "https://duckduckgo.com", src)
    src = re.sub(r"https://you\.com", "https://search.brave.com", src)
    src = re.sub(r"action=mx(?:%3[aA]|:)", "action=dmarc%3a", src, flags=re.I)
    return src

def patch(src):
    if PART_A_MARKER in src:
        ast.parse(src)
        return src
    if MARKER in src:
        # Stage 2 was already applied by an earlier copy of this patcher.
        # Apply only the missing Part A corrections, preserving Stage 2 code.
        src = apply_part_a_fixes(src)
        src += "\n\n" + PART_A_MARKER + "\n"
        ast.parse(src)
        return src
    src = rename_function(src, "finalize_checks", "_stage2_original_finalize_checks")
    src = rename_function(src, "build_stops", "_stage2_original_build_stops")
    metadata = '''
CHECKS.update({
    27: (4, "Lead Capture & Opt-In Readiness", "Immediate Cash Stops"),
    28: (4, "Speed-to-Lead & Instant Follow-Up", "High-Impact Fixes"),
})
for _lang, _labels in CHECK_LOCAL.items():
    while len(_labels) < 28:
        _labels.append("Lead capture and opt-in readiness" if len(_labels) == 26 else "Instant lead response and follow-up")
CHECK_NARRATION_OPENERS.update({
    27: "Next, let's check whether interested visitors can leave their details: ",
    28: "Finally, let's check how quickly new leads receive a response: ",
})
'''
    tree = ast.parse(src)
    opener = next((n for n in tree.body if isinstance(n, ast.Assign) and any(isinstance(x, ast.Name) and x.id == "CHECK_NARRATION_OPENERS" for x in n.targets)), None)
    if opener is None: raise RuntimeError("CHECK_NARRATION_OPENERS not found")
    lines = src.splitlines(True)
    src = "".join(lines[:opener.end_lineno]) + "\n\n" + metadata + "\n" + "".join(lines[opener.end_lineno:])
    finalize = '''
def finalize_checks(t: dict) -> None:
    _stage2_original_finalize_checks(t)
    rows = list(as_list(t.get("checks")))
    ids = {int(as_dict(x).get("check_id", 0)) for x in rows}
    pages = as_dict(t.get("pages"))
    samples = [as_dict(pages.get(k)) for k in ("home", "collection", "product")]
    samples = [x for x in samples if x]
    page_text = " ".join(str(x.get("text_sample") or x.get("text") or "") for x in samples).lower()
    page_html = " ".join(str(x.get("html") or x.get("html_sample") or "") for x in samples).lower()
    forms = as_list(as_dict(t.get("dom_signals")).get("forms")) + as_list(t.get("forms"))
    form_text = " ".join(str(x).lower() for x in forms)
    terms = ("newsletter", "subscribe", "sms", "discount", "popup", "pop-up", "lead magnet", "quiz", "book a demo", "book a call", "email")
    capture_seen = any(x in page_text + " " + page_html + " " + form_text for x in terms)
    capture_scanned = bool(samples or forms or t.get("capture_scan_completed"))
    if 27 not in ids:
        if capture_scanned and (not capture_seen or t.get("lead_capture_broken") or t.get("opt_in_broken")):
            status, finding = "FAIL", "Your store has no clear lead capture or opt-in offer before visitors leave"
            impact = "Over 95% of first-time visitors leave without buying, and without capturing their email or phone you lose them forever."
        elif capture_seen:
            status, finding, impact = "PASS", "A lead capture or opt-in element was detected in the sampled storefront pages.", "A visible opt-in gives interested visitors a way to hear from the store again."
        else:
            status, finding, impact = "RISK", "Lead capture could not be confirmed from the available page evidence.", "Without verified capture evidence, returning contact with interested visitors cannot be confirmed."
        rows.append({"check_id": 27, "pillar": 4, "name": CHECKS[27][1], "bucket": CHECKS[27][2], "status": status, "plain_finding": finding, "why_it_matters": impact, "proof_url": str(t.get("store_url") or t.get("origin") or "")})
    tools = ("klaviyo", "omnisend", "hubspot", "activecampaign", "mailchimp", "attentive", "postscript", "tidio", "intercom", "crisp", "gorgias", "zendesk", "whatsapp", "wa.me")
    scripts = as_list(t.get("marketing_scripts")) + as_list(t.get("detected_scripts")) + as_list(t.get("chat_tools"))
    script_text = " ".join(str(x).lower() for x in scripts) + " " + page_html
    detected = [x for x in tools if x in script_text]
    chat = any(x in script_text for x in ("tidio", "intercom", "crisp", "gorgias", "zendesk", "whatsapp", "wa.me"))
    crm = any(x in script_text for x in ("klaviyo", "omnisend", "hubspot", "activecampaign", "mailchimp", "attentive", "postscript"))
    if 28 not in ids:
        scanned = bool(samples or scripts or t.get("followup_scan_completed"))
        if scanned and not (chat or crm):
            status, finding, impact = "RISK", "No instant chat or automated follow-up system was detected for new leads", "Slow or manual replies to buyer questions and signups cause hot prospects to buy from faster competitors."
        elif chat or crm:
            status, finding, impact = "PASS", "An instant chat or automated marketing/CRM platform was detected.", "A connected response channel can help new leads receive timely answers and follow-up."
        else:
            status, finding, impact = "RISK", "Instant chat and automated follow-up could not be confirmed from the available evidence.", "Unverified response systems may leave interested shoppers waiting for help."
        rows.append({"check_id": 28, "pillar": 4, "name": CHECKS[28][1], "bucket": CHECKS[28][2], "status": status, "plain_finding": finding, "why_it_matters": impact, "proof_url": str(t.get("store_url") or t.get("origin") or ""), "detected_platforms": detected})
    rows.sort(key=lambda x: int(x.get("check_id", 0)))
    t["checks"] = rows
    t["root_cause_chain"] = [x for x in rows if str(x.get("status", "")).upper() in ("FAIL", "RISK")]
    t["three_buckets"] = {name: [x["check_id"] for x in rows if x.get("bucket") == name] for name in ("Immediate Cash Stops", "High-Impact Fixes", "Long-Term Growth")}
'''
    src = after_function(src, "_stage2_original_finalize_checks", finalize)
    build = '''
def build_stops(t: dict) -> list[dict]:
    stops = _stage2_original_build_stops(t)
    rows = {int(as_dict(x).get("check_id", 0)): as_dict(x) for x in as_list(t.get("checks"))}
    home = str(t.get("store_url") or t.get("origin") or "")
    additions = []
    for cid in (13, 14, 27, 28):
        row = rows.get(cid)
        if row and str(row.get("status", "RISK")).upper() != "PASS":
            additions.append({"stop_id": "stage2_check_" + str(cid), "check": cid, "pillar": 4, "bucket": row.get("bucket") or CHECKS[cid][2], "target_url": row.get("proof_url") or home, "selector": "main, body", "pointer_label": row.get("plain_finding") or CHECKS[cid][1], "action": "stage2_capture_evidence", "check_data": row, "plain_finding": row.get("plain_finding", ""), "why_it_matters": row.get("why_it_matters", "")})
    additions.append({"stop_id": "stage2_capture_summary", "check": 27, "pillar": 4, "bucket": CHECKS[27][2], "target_url": home, "selector": "body", "pointer_label": "Stage 2 Capture & Nurturing Diagnosis", "action": "stage2_capture_summary", "duration": 4.5, "check_data": rows.get(27, {})})
    stage_ids = {"stage2_capture_summary", "stage2_check_13", "stage2_check_14", "stage2_check_27", "stage2_check_28"}
    stops = [x for x in stops if as_dict(x).get("stop_id") not in stage_ids]
    idx = next((i for i, x in enumerate(stops) if as_dict(x).get("stop_id") == "stage1_traffic_summary"), None)
    if idx is None: idx = next((i for i, x in enumerate(stops) if as_dict(x).get("stop_id") == "final_summary"), len(stops)) - 1
    stops[idx + 1:idx + 1] = additions
    result, seen_ids, seen_checks = [], set(), set()
    for item in stops:
        sid, cid = str(as_dict(item).get("stop_id", "")), int(as_dict(item).get("check", 0))
        if sid in seen_ids or (sid.startswith("stage2_check_") and cid in seen_checks): continue
        seen_ids.add(sid)
        if sid.startswith("stage2_check_"): seen_checks.add(cid)
        result.append(item)
    finals = [x for x in result if as_dict(x).get("stop_id") == "final_summary"]
    return [x for x in result if as_dict(x).get("stop_id") != "final_summary"] + finals[:1]
'''
    src = after_function(src, "_stage2_original_build_stops", build)
    card = '''
async def _stage2_show_capture_card(page, telemetry):
    items = []
    for cid in (13, 14, 27, 28):
        row = next((x for x in as_list(telemetry.get("checks")) if int(as_dict(x).get("check_id", 0)) == cid), None)
        if row:
            state = html.escape(str(row.get("status", "RISK")).upper())
            name = html.escape(CHECKS.get(cid, (0, "Check", ""))[1])
            finding = html.escape(str(row.get("plain_finding") or row.get("detail") or "Finding not confirmed."))
            items.append("<li><b>%s — %s</b><br>%s</li>" % (state, name, finding))
    markup = ("<div id='__stage2_capture_diagnosis' style='position:fixed;inset:0;z-index:2147483600;background:rgba(5,12,24,.96);display:flex;align-items:center;justify-content:center;font-family:Arial,sans-serif;color:white'><section style='width:86vw;max-height:82vh;overflow:auto;background:#101d31;border:2px solid #38bdf8;border-radius:18px;padding:30px 38px'><div style='color:#7dd3fc;letter-spacing:3px;font-weight:bold'>STAGE 2 / CAPTURE &amp; NURTURING</div><h1>STAGE 2 CAPTURE &amp; NURTURING DIAGNOSIS</h1><ul style='font-size:18px;line-height:1.6'>" + "".join(items) + "</ul></section></div>")
    await page.evaluate("(m) => { document.getElementById('__stage2_capture_diagnosis')?.remove(); document.body.insertAdjacentHTML('beforeend', m); }", markup)
'''
    src = after_function(src, "build_stops", card)
    src = src.replace('"mandatory_check_count": 26', '"mandatory_check_count": 28').replace("'mandatory_check_count': 26", "'mandatory_check_count': 28")
    # Summary screens are excluded from the forensic overlay where matching guards exist.
    src = src.replace('("final_summary",)', '("stage1_traffic_summary", "stage2_capture_summary", "final_summary")')
    # Insert Stage 2 card rendering into the live recorder.
    tree = ast.parse(src)
    rec = fn(tree, "record_live_scenes")
    if rec:
        lines = src.splitlines(True)
        body = "".join(lines[rec.lineno-1:rec.end_lineno])
        if "_stage2_show_capture_card(page, t)" not in body:
            match = re.search(r'(?m)^(\s*)if scene\.get\("action"\)', body)
            if match:
                indent = match.group(1)
                insertion = (indent + 'if scene.get("action") == "stage2_capture_summary":\n' +
                             indent + '    await _stage2_show_capture_card(page, t)\n' +
                             indent + '    await asyncio.sleep(4.5)\n')
                body = body[:match.start()] + insertion + body[match.start():]
                src = "".join(lines[:rec.lineno-1]) + body + "".join(lines[rec.end_lineno:])
    # Part A: retrofit the five Stage 1 recording fixes without changing the
    # Stage 2 finalize_checks/build_stops/card implementations above.
    src = apply_part_a_fixes(src)
    src += "\n\n" + MARKER + "\n" + PART_A_MARKER + "\n"
    ast.parse(src)
    return src

def main():
    target = Path(sys.argv[1] if len(sys.argv) > 1 else "main.py").expanduser()
    if not target.is_file():
        print("ERROR: target main.py not found: " + str(target), file=sys.stderr)
        return 2
    try:
        original = target.read_text(encoding="utf-8")
        updated = patch(original)
        ast.parse(updated)
        with tempfile.TemporaryDirectory() as td:
            temp = Path(td) / "main.py"
            temp.write_text(updated, encoding="utf-8")
            py_compile.compile(str(temp), cfile=str(Path(td) / "main.pyc"), doraise=True)
        if updated != original:
            backup = target.with_suffix(target.suffix + ".before_stage2")
            if not backup.exists(): shutil.copy2(target, backup)
            target.write_text(updated, encoding="utf-8")
        ast.parse(target.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as td:
            py_compile.compile(str(target), cfile=str(Path(td) / "verified.pyc"), doraise=True)
        return 0
    except Exception as exc:
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())

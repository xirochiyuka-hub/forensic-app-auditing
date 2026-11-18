#!/usr/bin/env python3
"""Idempotently append runtime wrappers to main.py and validate syntax."""
from __future__ import annotations
import ast
import os
import py_compile
import sys
import tempfile
from pathlib import Path

MARKER = "# MASTER_SYNC_6_STAGE_PATCH_V1"
PATCH = r'''
# MASTER_SYNC_6_STAGE_PATCH_V1
import inspect as _ms6_inspect
import sys as _ms6_sys

def _ms6_dict(x):
    return x if isinstance(x, dict) else getattr(x, "__dict__", {}) or {}

def _ms6_scene(args, kwargs):
    for x in list(args) + list(kwargs.values()):
        d = _ms6_dict(x)
        if any(k in d for k in ("stop_id", "action", "plain_finding", "tts_text")):
            return d
        if isinstance(x, (list, tuple)):
            for y in x:
                dy = _ms6_dict(y)
                if any(k in dy for k in ("stop_id", "action", "plain_finding", "tts_text")):
                    return dy
    return {}

def _ms6_page(args, kwargs):
    for x in list(args) + list(kwargs.values()):
        if hasattr(x, "evaluate") and hasattr(x, "url"):
            return x
        for k in ("page", "browser_page", "playwright_page"):
            p = x.get(k) if isinstance(x, dict) else getattr(x, k, None)
            if p is not None and hasattr(p, "evaluate"):
                return p
    for k in ("page", "browser_page", "current_page", "live_page"):
        p = globals().get(k)
        if p is not None and hasattr(p, "evaluate"):
            return p
    return None

def _ms6_stage(d):
    sid = str(d.get("stop_id") or d.get("id") or "").lower()
    action = str(d.get("action") or "").lower()
    names = [
        ("stage1", "stage1_traffic_summary", "Traffic & Visibility"),
        ("stage2", "stage2_capture_summary", "Lead Capture"),
        ("stage3", "stage3_conversion_summary", "Conversion"),
        ("stage4", "stage4_fulfillment_summary", "Fulfillment"),
        ("stage5", "stage5_retention_summary", "Retention"),
        ("stage6", "stage6_referral_summary", "Referral"),
    ]
    for key, stop, title in names:
        if sid == stop or (action == "stage_scorecard_summary" and key in sid):
            return key, title
    if action == "stage_scorecard_summary":
        import re
        m = re.search(r"([1-6])", sid)
        if m:
            return names[int(m.group(1))-1][0], names[int(m.group(1))-1][2]
    return None

def _ms6_scores(t_obj=None):
    fn = globals().get("compute_six_stage_scores")
    if isinstance(t_obj, dict):
        if "stage_scores" in t_obj:
            return t_obj["stage_scores"]
        if callable(fn):
            try:
                return fn(t_obj)
            except TypeError:
                pass
            except Exception:
                pass
    if isinstance(t_obj, dict) and "stage_scores" in t_obj:
        return t_obj["stage_scores"]
    if not callable(fn):
        return None
    fallback_t = globals().get("t")
    if isinstance(fallback_t, dict) and "stage_scores" in fallback_t:
        return fallback_t["stage_scores"]
    for args in ((fallback_t,), ()):
        try:
            return fn(*args)
        except TypeError:
            continue
        except Exception:
            return None
    return None

def _ms6_score(scores, key):
    aliases = {
        "stage1": ("stage1", "stage_1", "traffic", "visibility"),
        "stage2": ("stage2", "stage_2", "capture", "lead_capture"),
        "stage3": ("stage3", "stage_3", "conversion"),
        "stage4": ("stage4", "stage_4", "fulfillment", "shipping"),
        "stage5": ("stage5", "stage_5", "retention"),
        "stage6": ("stage6", "stage_6", "referral"),
    }
    item = None
    if isinstance(scores, dict):
        for k in aliases[key]:
            if k in scores:
                item = scores[k]
                break
    elif isinstance(scores, (list, tuple)):
        item = scores[int(key[-1])-1] if len(scores) >= int(key[-1]) else None
    if isinstance(item, (int, float)):
        return float(item), []
    if isinstance(item, dict):
        pct = None
        for k in ("readiness", "readiness_score", "percentage", "score", "percent"):
            try:
                pct = float(str(item[k]).replace("%", ""))
                break
            except Exception:
                pass
        issues = item.get("confirmed_issues", item.get("issues", item.get("leaks", [])))
        if not isinstance(issues, (list, tuple)):
            issues = [issues] if issues else []
        return pct, [str(x) for x in issues]
    return None, []

async def _ms6_scorecard(page, d, args=(), kwargs={}):
    stage = _ms6_stage(d)
    if not stage or page is None:
        return
    t_arg = next((x for x in list(args) + list(kwargs.values()) if isinstance(x, dict) and ("checks" in x or "stage_scores" in x)), None)
    key, title = stage
    pct, issues = _ms6_score(_ms6_scores(t_arg), key)
    if pct is None:
        for k in ("readiness", "readiness_score", "percentage", "score"):
            try:
                pct = float(str(d[k]).replace("%", ""))
                break
            except Exception:
                pass
    pct = pct or 0
    color = "#22c55e" if pct >= 85 else ("#f59e0b" if pct >= 55 else "#ef4444")
    li = "".join("<li>" + str(x).replace("&", "&amp;").replace("<", "&lt;") + "</li>" for x in issues[:8])
    if not li:
        li = "<li>No confirmed issues supplied for this stage.</li>"
    js = """() => {
      for (const id of ['__forensic_hud','__forensic_pointer']) {
        const e=document.getElementById(id); if(e)e.style.setProperty('display','none','important');
      }
      document.body.style.marginTop='0px';
      document.getElementById('__six_stage_scorecard')?.remove();
      const e=document.createElement('div'); e.id='__six_stage_scorecard';
      e.style.cssText='position:fixed;inset:0;z-index:2147483647;background:#030712;display:flex;align-items:center;justify-content:center;color:white;font-family:Arial;text-align:center;padding:40px';
      e.innerHTML=`<div style="max-width:850px;border:3px solid COLOR;border-radius:24px;padding:42px;background:#111827"><h1>TITLE</h1><div style="font-size:76px;font-weight:800;color:COLOR">PCT%</div><h2>Readiness Score vs. 85%+ Scale Benchmark</h2><div style="text-align:left"><b>Confirmed issues</b><ul>ISSUES</ul></div></div>`;
      document.body.appendChild(e);
    }"""
    js = js.replace("COLOR", color).replace("TITLE", title).replace("PCT", str(round(pct))).replace("ISSUES", li)
    try:
        await page.evaluate(js)
        await page.wait_for_timeout(4500)
    except Exception:
        pass
    try:
        await page.evaluate("document.getElementById('__six_stage_scorecard')?.remove()")
    except Exception:
        pass

async def _ms6_actions(page, d, args, kwargs):
    if page is None:
        return
    sid = str(d.get("stop_id") or d.get("id") or "").lower()
    action = str(d.get("action") or "").lower()
    url = str(getattr(page, "url", "")).lower()
    brand = str(d.get("brand") or d.get("host") or d.get("domain") or "")
    ad = any(x in sid + " " + url for x in ("meta_ad_library", "google_ads_transparency", "tiktok_ad_library"))
    social = "social_platform_visit" in action or "social_platform_visit" in sid
    lead = any(x in sid for x in ("check_13", "check_14", "check_27", "check_28", "newsletter", "chat", "lead"))
    long_scroll = any(("check_" + str(n)) in sid for n in (5,6,7,8,15,16,17,29,30,31,32,33,34,35))
    try:
        if ad:
            await page.keyboard.press("Escape")
            try:
                loc = page.locator('input[type="search"], input[placeholder*="Search" i], input[aria-label*="Search" i], input[type="text"]').first
                if await loc.is_visible(timeout=700):
                    await loc.fill(brand); await loc.press("Enter"); await page.wait_for_timeout(2200)
            except Exception:
                pass
            await page.evaluate("window.scrollBy({top:280,behavior:'smooth'})")
        elif social and "youtube.com" in url:
            await page.evaluate("if(location.pathname.startsWith('/results'))window.scrollBy({top:260,behavior:'smooth'})")
        elif social and "tiktok.com" in url:
            await page.keyboard.press("Escape")
            await page.evaluate("window.scrollBy({top:300,behavior:'smooth'})")
        elif lead:
            await page.evaluate("window.scrollTo({top:document.body.scrollHeight,behavior:'smooth'})")
            await page.wait_for_timeout(1000)
            try:
                e = page.locator('input[type="email"]').first
                if await e.is_visible(timeout=700):
                    await e.fill("audit-test@example.com")
                    await e.evaluate("(x)=>{x.style.outline='4px solid #f59e0b'}")
            except Exception:
                pass
            await page.evaluate("for(const e of document.querySelectorAll('form,footer,[class*=chat i],[id*=chat i]'))e.style.outline='3px solid #f59e0b'")
        elif long_scroll:
            for _ in range(3):
                await page.evaluate("window.scrollBy({top:380,behavior:'smooth'})")
                await page.wait_for_timeout(1800)
        else:
            await page.evaluate("window.scrollBy({top:180,behavior:'smooth'})")
    except Exception:
        pass

def _ms6_tts(d):
    sid = str(d.get("stop_id") or d.get("id") or "").lower()
    action = str(d.get("action") or "").lower()
    stage = _ms6_stage(d)
    if stage:
        key, title = stage
        pct, issues = _ms6_score(_ms6_scores(), key)
        pct = round(pct or 0)
        d["tts_text"] = f"{title}. Readiness score {pct} percent versus the 85 percent scale benchmark. {len(issues)} active confirmed leaks."
    elif any(x in sid for x in ("meta_ad_library", "google_ads_transparency", "tiktok_ad_library")):
        platform = "Meta Ad Library" if "meta" in sid else ("Google Ads Transparency Center" if "google" in sid else "TikTok Ad Library")
        d["tts_text"] = f"{platform}: this stop checks the brand's active advertising, visible creative, offers, and acquisition footprint. " + str(d.get("plain_finding") or "")
    elif "social_platform_visit" in action or any(x in sid for x in ("youtube", "instagram", "tiktok")):
        platform = next((x for x in ("TikTok", "YouTube", "Instagram") if x.lower() in sid), "Social platform")
        d["tts_text"] = f"{platform}: this stop reviews public social presence, content consistency, audience signals, and the path from discovery to the business. " + str(d.get("plain_finding") or "")
    elif "final_summary" in sid:
        vals = []
        for i, title in enumerate(("Traffic & Visibility","Lead Capture","Conversion","Fulfillment","Retention","Referral"), 1):
            p, _ = _ms6_score(_ms6_scores(), "stage"+str(i))
            if p is not None: vals.append((p,title))
        vals.sort()
        weak = " and ".join(f"{n} at {round(p)} percent" for p,n in vals[:2]) if vals else "the two weakest revenue stages"
        d["tts_text"] = f"The two weakest stages are {weak}. Scan the QR code to view the executive summary and prioritize next actions."

def _ms6_wrap(name, factory):
    fn = globals().get(name)
    if not callable(fn) or getattr(fn, "_master_sync_wrapped", False):
        return
    wrapped = factory(fn)
    wrapped._master_sync_wrapped = True
    globals()[name] = wrapped

def _ms6_hud_factory(fn):
    async def wrapped(*args, **kwargs):
        result = fn(*args, **kwargs)
        if _ms6_inspect.isawaitable(result):
            result = await result
        page = _ms6_page(args, kwargs)
        d = _ms6_scene(args, kwargs)
        if page is not None:
            if _ms6_stage(d):
                # Execute the camera movement first, then place the scorecard over
                # the live recording for its full display interval.
                await _ms6_actions(page, d, args, kwargs)
                await _ms6_scorecard(page, d, args, kwargs)
            else:
                try:
                    await page.evaluate("document.getElementById('__six_stage_scorecard')?.remove()")
                except Exception:
                    pass
                await _ms6_actions(page, d, args, kwargs)
        return result
    return wrapped

def _ms6_record_factory(fn):
    if _ms6_inspect.isasyncgenfunction(fn):
        async def wrapped(*args, **kwargs):
            async for item in fn(*args, **kwargs):
                d = _ms6_scene((item,), {})
                _ms6_tts(d)
                yield item
        return wrapped
    if _ms6_inspect.iscoroutinefunction(fn):
        async def wrapped(*args, **kwargs):
            d = _ms6_scene(args, kwargs); _ms6_tts(d)
            p = _ms6_page(args, kwargs)
            result = await fn(*args, **kwargs)
            seq = result if isinstance(result, (list, tuple)) else [result]
            for item in seq:
                sd = _ms6_scene((item,), {}) or d
                _ms6_tts(sd)
            return result
        return wrapped
    if _ms6_inspect.isgeneratorfunction(fn):
        def wrapped(*args, **kwargs):
            for item in fn(*args, **kwargs):
                d = _ms6_scene((item,), {}); _ms6_tts(d)
                yield item
        return wrapped
    def wrapped(*args, **kwargs):
        d = _ms6_scene(args, kwargs); _ms6_tts(d)
        p = _ms6_page(args, kwargs)
        result = fn(*args, **kwargs)
        seq = result if isinstance(result, (list, tuple)) else [result]
        for item in seq:
            sd = _ms6_scene((item,), {}) or d
            _ms6_tts(sd)
        return result
    return wrapped

def _ms6_narration_factory(fn):
    if _ms6_inspect.iscoroutinefunction(fn):
        async def wrapped(*args, **kwargs):
            result = await fn(*args, **kwargs)
            if isinstance(result, dict): _ms6_tts(result)
            elif isinstance(result, (list, tuple)):
                for item in result: _ms6_tts(_ms6_dict(item))
            return result
        return wrapped
    def wrapped(*args, **kwargs):
        result = fn(*args, **kwargs)
        if isinstance(result, dict): _ms6_tts(result)
        elif isinstance(result, (list, tuple)):
            for item in result: _ms6_tts(_ms6_dict(item))
        return result
    return wrapped

try:
    _ms6_wrap("install_hud", _ms6_hud_factory)
    _ms6_wrap("record_live_scenes", _ms6_record_factory)
    for _n in ("build_tts_text","build_narration","build_voiceover_text","generate_narration","prepare_narration","build_scene_narration","make_tts_text"):
        _ms6_wrap(_n, _ms6_narration_factory)
except Exception as _e:
    print("MASTER_SYNC_6_STAGE_PATCH_V1 install warning:", _e, file=_ms6_sys.stderr)
# END MASTER_SYNC_6_STAGE_PATCH_V1
'''

def main() -> int:
    target = Path(os.environ.get("MAIN_PY", "main.py")).resolve()
    if not target.is_file():
        print(f"ERROR: main.py not found: {target}", file=sys.stderr)
        return 2
    source = target.read_text(encoding="utf-8")
    updated = source.replace("https://google.com", "https://brave.com")
    updated = updated.replace("http://google.com", "https://brave.com")
    updated = source.replace("https://google.com", "https://brave.com")
    updated = updated.replace("http://google.com", "https://brave.com")
    if MARKER not in updated:
        updated = updated.rstrip() + "\n\n" + PATCH.strip() + "\n"
    try:
        ast.parse(updated, filename=str(target))
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".py", dir=target.parent, delete=False) as tmp:
            tmp.write(updated)
            temp = tmp.name
        try:
            py_compile.compile(temp, doraise=True)
        finally:
            try: os.unlink(temp)
            except OSError: pass
        target.write_text(updated, encoding="utf-8")
        py_compile.compile(str(target), doraise=True)
    except Exception as exc:
        print(f"ERROR: validation failed; main.py unchanged: {exc}", file=sys.stderr)
        return 1
    print(f"Patched and syntax-validated {target}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())

"""main.py — 6-pillar / 20-check live forensic storefront audit.

Requirements:
    pip install fastapi uvicorn httpx playwright edge-tts qrcode
    playwright install chromium
    Install FFmpeg + FFprobe and place both on PATH.

Run:
    python main.py

The audit uses public, unauthenticated pages only. It never submits checkout,
newsletter, contact, payment, or coupon forms. Add-to-cart is attempted only in
an isolated browser context and no order is placed.
"""
from __future__ import annotations

import asyncio
import base64
import difflib
import html
import ipaddress
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus, urljoin, urlparse
if Path(__file__).with_name("upgrade_stage1.py").exists() and "# SELF_CONTAINED_STAGE1_HELPERS_CHECKS_21_26" not in Path(__file__).read_text(encoding="utf-8"):
    subprocess.run([sys.executable, str(Path(__file__).with_name("upgrade_stage1.py"))], check=True)
    os.execv(sys.executable, [sys.executable] + sys.argv)

import httpx
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from playwright.async_api import async_playwright

# ---------------------------------------------------------------------------
# Configuration header — values intentionally kept exactly as requested.
# ---------------------------------------------------------------------------
GEMINI_KEY = "AQ.Ab8RN6IKcDL1RVmrnqLQhzYI5FjdF69bry-3jYoKt_cqYTSWeg"
GEMINI_MODEL = "gemini-3.8-flash"
GEMINI_MODEL_FALLBACK = "gemini-3.5-flash-lite"
GEMINI_MODEL_LAST_RESORT = "gemini-flash-latest"
AGENCY_NAME = "AI Growth & Conversion Lab"
AGENCY_BOOKING_URL = "https://calendly.com"
MAX_CONCURRENT_AUDITS = 1
HOST = "0.0.0.0"
PORT = int(os.getenv("PORT", 8000))
BROWSER_ARGS = ["--disable-dev-shm-usage", "--no-sandbox", "--disable-gpu", "--disable-blink-features=AutomationControlled", "--renderer-process-limit=1", "--disable-extensions", "--disable-background-networking", "--mute-audio"]

BASE_DIR = Path(__file__).resolve().parent
OUT_DIR = BASE_DIR / "audit_output"
OUT_DIR.mkdir(parents=True, exist_ok=True)
WIDTH, HEIGHT = 1280, 720
MOBILE_WIDTH, MOBILE_HEIGHT = 375, 812
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36")
HTTP_HEADERS = {"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"}
SCENE_TARGET_SECONDS = 4.6
CRAWLERS = ("GPTBot", "ClaudeBot", "PerplexityBot")
SOCIAL_HOSTS = ("instagram.com", "tiktok.com", "youtube.com", "facebook.com", "x.com",
                "pinterest.com", "linktr.ee")
BIO_HOSTS = SOCIAL_HOSTS + ("beacons.ai", "stan.store", "bio.link")

LANGUAGES: dict[str, tuple[str, str]] = {
    "en": ("English", "en-US-EmmaNeural"),
    "no": ("Norwegian", "nb-NO-PernilleNeural"),
    "nb": ("Norwegian", "nb-NO-PernilleNeural"),
    "nn": ("Norwegian", "nb-NO-PernilleNeural"),
    "zh": ("Chinese", "zh-CN-XiaoxiaoNeural"),
    "es": ("Spanish", "es-ES-ElviraNeural"),
    "fr": ("French", "fr-FR-DeniseNeural"),
    "de": ("German", "de-DE-KatjaNeural"),
    "pt": ("Portuguese", "pt-BR-FranciscaNeural"),
    "ar": ("Arabic", "ar-SA-ZariyahNeural"),
    "ja": ("Japanese", "ja-JP-NanamiNeural"),
    "ko": ("Korean", "ko-KR-SunHiNeural"),
    "sv": ("Swedish", "sv-SE-SofieNeural"),
    "da": ("Danish", "da-DK-ChristelNeural"),
    "nl": ("Dutch", "nl-NL-ColetteNeural"),
    "it": ("Italian", "it-IT-ElsaNeural"),
    "pl": ("Polish", "pl-PL-ZofiaNeural"),
}

# All HUD labels have native-language fallback text. Gemini supplies the
# evidence-specific spoken script and may refine these labels in the same locale.
PILLARS = {
    1: "Paid Advertising & Acquisition Leaks",
    2: "Website & Conversion Rate Leaks",
    3: "SEO & Content Leaks",
    4: "Email, CRM & Retention Leaks",
    5: "Tech Stack & Operational Bloat",
    6: "Brand Reputation & Social Leaks",
}
CHECKS = {
    1: (1, "Wasted Ad Spend", "Immediate Cash Stops"),
    2: (1, "Negative Keyword Gaps", "Immediate Cash Stops"),
    3: (1, "Retargeting Blind Spots", "Immediate Cash Stops"),
    4: (1, "Ad Fatigue", "Immediate Cash Stops"),
    5: (2, "Page Load Speed", "High-Impact Fixes"),
    6: (2, "Broken Funnels & 404 Errors", "High-Impact Fixes"),
    7: (2, "Checkout Friction", "High-Impact Fixes"),
    8: (2, "Unclear Value Proposition", "High-Impact Fixes"),
    9: (3, "Keyword Cannibalization", "Long-Term Growth"),
    10: (3, "Dead or Outdated Content", "Long-Term Growth"),
    11: (3, "Technical Crawl Blocks", "Long-Term Growth"),
    12: (3, "Local SEO Neglect", "Long-Term Growth"),
    13: (4, "Missing Automated Flows", "Long-Term Growth"),
    14: (4, "Dead Email Lists", "Long-Term Growth"),
    15: (4, "Slow Lead Response", "High-Impact Fixes"),
    16: (5, "Redundant SaaS Tools", "Immediate Cash Stops"),
    17: (5, "Heavy Third-Party Scripts", "High-Impact Fixes"),
    18: (6, "Unclaimed or Ghost Handles", "High-Impact Fixes"),
    19: (6, "Unanswered Buying Intent", "High-Impact Fixes"),
    20: (6, "Negative Search Results", "Long-Term Growth"),
}

PILLAR_LOCAL = {
    "en": ["PAID ADS & ACQUISITION", "WEBSITE & CONVERSION", "SEO & CONTENT", "EMAIL & RETENTION", "TECH STACK", "BRAND & SOCIAL"],
    "nb": ["BETALT ANNONSE & KUNDETILGANG", "NETTSIDE & KONVERTERING", "SEO & INNHOLD", "E-POST & KUNDEPLEIE", "TEKNOLOGISTAKK", "MERKEVARE & SOSIALE MEDIER"],
    "zh": ["付费广告与获客", "网站与转化", "搜索优化与内容", "邮件与客户留存", "技术栈与运营", "品牌声誉与社交媒体"],
    "es": ["PUBLICIDAD Y ADQUISICIÓN", "WEB Y CONVERSIÓN", "SEO Y CONTENIDO", "EMAIL Y FIDELIZACIÓN", "TECNOLOGÍA", "MARCA Y REDES SOCIALES"],
    "fr": ["PUBLICITÉ ET ACQUISITION", "SITE WEB ET CONVERSION", "SEO ET CONTENU", "EMAIL ET FIDÉLISATION", "ÉCOSYSTÈME TECHNIQUE", "MARQUE ET RÉSEAUX SOCIAUX"],
    "de": ["BEZAHLTE WERBUNG & AKQUISE", "WEBSITE & KONVERSION", "SEO & INHALTE", "E-MAIL & BINDUNG", "TECH-STACK", "MARKE & SOZIALE MEDIEN"],
    "pt": ["ANÚNCIOS E AQUISIÇÃO", "SITE E CONVERSÃO", "SEO E CONTEÚDO", "EMAIL E RETENÇÃO", "PILHA TECNOLÓGICA", "MARCA E REDES SOCIAIS"],
    "ar": ["الإعلانات المدفوعة والاستحواذ", "الموقع والتحويل", "تحسين البحث والمحتوى", "البريد والاحتفاظ", "التقنيات والتشغيل", "العلامة والوسائط الاجتماعية"],
    "ja": ["広告と顧客獲得", "ウェブサイトと成約", "SEOとコンテンツ", "メールと顧客維持", "技術構成", "ブランドとSNS"],
    "ko": ["유료 광고 및 고객 확보", "웹사이트 및 전환", "SEO 및 콘텐츠", "이메일 및 고객 유지", "기술 스택", "브랜드 및 소셜"],
    "sv": ["BETALD ANNONSERING & KUNDFÖRVÄRV", "WEBBPLATS & KONVERTERING", "SEO & INNEHÅLL", "E-POST & KUNDVÅRD", "TEKNIKSTACK", "VARUMÄRKE & SOCIALA MEDIER"],
    "da": ["BETALT ANNONCERING & KUNDEERHVERVELSE", "WEBSITE & KONVERTERING", "SEO & INDHOLD", "E-MAIL & KUNDEPLEJE", "TEKNOLOGISTAK", "BRAND & SOCIALE MEDIER"],
    "nl": ["BETAALDE ADVERTENTIES & ACQUISITIE", "WEBSITE & CONVERSIE", "SEO & CONTENT", "E-MAIL & RETENTIE", "TECH-STACK", "MERK & SOCIAL MEDIA"],
    "it": ["PUBBLICITÀ E ACQUISIZIONE", "SITO WEB E CONVERSIONE", "SEO E CONTENUTI", "EMAIL E FIDELIZZAZIONE", "STACK TECNOLOGICO", "BRAND E SOCIAL"],
    "pl": ["REKLAMA I POZYSKIWANIE", "STRONA I KONWERSJA", "SEO I TREŚCI", "EMAIL I RETENCJA", "STOS TECHNOLOGICZNY", "MARKA I MEDIA SPOŁECZNOŚCIOWE"],
}

# Short, translated check labels; index 0 is check 1, etc.
CHECK_LOCAL = {
    "en": ["Wasted ad spend", "Negative keyword gaps", "Missing retargeting pixels", "Ad creative fatigue", "Desktop and mobile speed", "Broken funnel and dead links", "Checkout and payment friction", "Above-fold offer clarity", "Duplicate search titles", "Dead or stale content", "Robots and AI crawler blocks", "Local business search signals", "Welcome and cart automations", "Newsletter capture quality", "Contact response experience", "Overlapping SaaS tools", "Third-party script weight", "Social handles and bio links", "Unanswered buying questions", "Brand reputation search"],
    "nb": ["Bortkastet annonsebudsjett", "Negative søkeord", "Manglende retargeting-piksler", "Annonsetretthet", "Hastighet på mobil og PC", "Brutte kjøpsløp og døde lenker", "Friksjon i kassen", "Tydelig tilbud over bretten", "Dupliserte søketitler", "Dødt eller utdatert innhold", "Robots- og AI-blokkering", "Lokale søkesignaler", "Velkomst- og handlekurvflyter", "Kvalitet på nyhetsbrevskjema", "Kontakt- og svartid", "Overlappende SaaS-verktøy", "Tunge tredjepartsskript", "Sosiale kontoer og biolenker", "Ubesvarte kjøpsspørsmål", "Søk etter omdømme"],
    "zh": ["广告浪费", "否定关键词缺口", "再营销像素缺失", "广告创意疲劳", "桌面与手机速度", "购买流程与失效链接", "结账与支付阻力", "首屏价值主张", "重复搜索标题", "失效或过时内容", "机器人与AI爬虫限制", "本地搜索信息", "欢迎与弃购自动化", "邮件订阅质量", "联系响应体验", "重复SaaS工具", "第三方脚本负载", "社交账号与简介链接", "未回复的购买问题", "品牌口碑搜索"],
    "es": ["Gasto publicitario desperdiciado", "Brechas de palabras negativas", "Píxeles de retargeting ausentes", "Fatiga creativa", "Velocidad móvil y escritorio", "Embudo roto y enlaces caídos", "Fricción en el pago", "Claridad de la oferta inicial", "Títulos SEO duplicados", "Contenido obsoleto o roto", "Bloqueos de robots y bots IA", "Señales de SEO local", "Flujos de bienvenida y carrito", "Calidad del formulario de email", "Respuesta del contacto", "Herramientas SaaS duplicadas", "Peso de scripts externos", "Perfiles sociales y enlaces", "Preguntas de compra sin respuesta", "Búsqueda de reputación"],
    "fr": ["Dépenses publicitaires perdues", "Mots-clés négatifs manquants", "Pixels de retargeting absents", "Fatigue des créations", "Vitesse mobile et ordinateur", "Tunnel cassé et liens morts", "Friction au paiement", "Clarté de l'offre initiale", "Titres SEO dupliqués", "Contenu mort ou ancien", "Blocages robots et IA", "Signaux SEO locaux", "Automatisations accueil et panier", "Qualité du formulaire email", "Réponse du contact", "Outils SaaS redondants", "Poids des scripts tiers", "Profils sociaux et liens bio", "Questions d'achat sans réponse", "Recherche de réputation"],
    "de": ["Verschwendete Werbeausgaben", "Fehlende negative Keywords", "Fehlende Retargeting-Pixel", "Anzeigenmüdigkeit", "Desktop- und Mobiltempo", "Defekter Funnel und tote Links", "Reibung im Checkout", "Klares Angebot im ersten Sichtbereich", "Doppelte SEO-Titel", "Veraltete oder tote Inhalte", "Robots- und KI-Sperren", "Lokale Suchsignale", "Willkommens- und Warenkorbflows", "Qualität der E-Mail-Anmeldung", "Kontakt- und Antworterlebnis", "Doppelte SaaS-Tools", "Umfang externer Skripte", "Social-Profile und Biolinks", "Unbeantwortete Kaufanfragen", "Markenreputationssuche"],
    "pt": ["Desperdício em anúncios", "Lacunas de palavras negativas", "Pixels de retargeting ausentes", "Fadiga dos anúncios", "Velocidade no computador e celular", "Funil quebrado e links mortos", "Atrito no checkout", "Clareza da oferta inicial", "Títulos SEO duplicados", "Conteúdo antigo ou quebrado", "Bloqueios de robôs e IA", "Sinais de SEO local", "Fluxos de boas-vindas e carrinho", "Qualidade do cadastro de email", "Resposta do contato", "Ferramentas SaaS redundantes", "Peso dos scripts externos", "Perfis sociais e links da bio", "Perguntas de compra sem resposta", "Busca de reputação da marca"],
    "ar": ["هدر الإنفاق الإعلاني", "فجوات الكلمات السلبية", "غياب وحدات إعادة الاستهداف", "إرهاق الإعلانات", "سرعة الهاتف والحاسوب", "مسار شراء وروابط معطلة", "عوائق إتمام الشراء", "وضوح العرض أعلى الصفحة", "عناوين بحث مكررة", "محتوى قديم أو ميت", "حظر الروبوتات والذكاء الاصطناعي", "إشارات البحث المحلي", "رسائل الترحيب والسلة", "جودة الاشتراك البريدي", "تجربة التواصل والرد", "أدوات SaaS مكررة", "ثقل البرامج الخارجية", "حسابات وروابط التواصل", "أسئلة شراء بلا رد", "بحث سمعة العلامة"],
    "ja": ["広告費の浪費", "除外キーワードの不足", "リターゲティングタグ不足", "広告クリエイティブの疲労", "PCとモバイルの速度", "購入導線とリンク切れ", "チェックアウトの摩擦", "ファーストビューの訴求", "重複するSEOタイトル", "古い内容やリンク切れ", "robotsとAIクローラー制限", "ローカル検索情報", "歓迎・カゴ落ち自動化", "メール登録フォーム", "問い合わせ対応", "SaaSツールの重複", "外部スクリプトの負荷", "SNSアカウントとリンク", "購入質問への未回答", "ブランド評判の検索"],
    "ko": ["광고비 낭비", "제외 키워드 누락", "리타겟팅 픽셀 누락", "광고 소재 피로", "PC 및 모바일 속도", "구매 경로와 끊긴 링크", "결제 단계 마찰", "첫 화면 가치 제안", "중복 SEO 제목", "오래되거나 끊긴 콘텐츠", "robots 및 AI 크롤러 차단", "지역 검색 신호", "환영 및 장바구니 자동화", "이메일 구독 양식", "문의 응답 경험", "중복 SaaS 도구", "외부 스크립트 부하", "소셜 계정과 프로필 링크", "답변 없는 구매 질문", "브랜드 평판 검색"],
    "sv": ["Slösade annonskostnader", "Luckor i negativa sökord", "Saknade retargetingpixlar", "Annonströtthet", "Hastighet på dator och mobil", "Trasig köpresa och döda länkar", "Friktion i kassan", "Tydligt erbjudande ovanför vecket", "Duplicerade SEO-titlar", "Dött eller inaktuellt innehåll", "Robots- och AI-blockeringar", "Lokal söksynlighet", "Välkomst- och varukorgsflöden", "Kvalitet på e-postformulär", "Kontakt och svarstid", "Överlappande SaaS-verktyg", "Tunga tredjepartsskript", "Sociala konton och biolänkar", "Obesvarade köpfrågor", "Varumärkessökning"],
    "da": ["Spildte annonceudgifter", "Manglende negative søgeord", "Manglende retargeting-pixels", "Annonceudmattelse", "Hastighed på computer og mobil", "Brudt købsflow og døde links", "Friktion i betaling", "Klar værdi over folden", "Dublerede SEO-titler", "Dødt eller forældet indhold", "Robots- og AI-blokeringer", "Lokale søgesignaler", "Velkomst- og kurvflows", "Kvalitet af emailformular", "Kontakt og svartid", "Overlappende SaaS-værktøjer", "Tunge tredjepartsscripts", "Sociale profiler og biolinks", "Ubesvarede købsspørgsmål", "Søgning efter omdømme"],
    "nl": ["Verspilde advertentiekosten", "Ontbrekende negatieve zoekwoorden", "Ontbrekende retargetingpixels", "Advertentiemoeheid", "Desktop- en mobiele snelheid", "Defecte funnel en dode links", "Wrijving bij afrekenen", "Duidelijk aanbod boven de vouw", "Dubbele SEO-titels", "Dode of verouderde inhoud", "Robots- en AI-blokkades", "Lokale zoeksignalen", "Welkomst- en winkelwagenflows", "Kwaliteit van e-mailinschrijving", "Contact- en reactietijd", "Dubbele SaaS-tools", "Zware scripts van derden", "Sociale accounts en biolinks", "Onbeantwoorde koopvragen", "Merkreputatie zoeken"],
    "it": ["Spesa pubblicitaria sprecata", "Lacune nelle parole negative", "Pixel di retargeting assenti", "Affaticamento degli annunci", "Velocità desktop e mobile", "Funnel rotto e link non validi", "Attrito nel checkout", "Chiarezza dell'offerta iniziale", "Titoli SEO duplicati", "Contenuti obsoleti o mancanti", "Blocchi robots e crawler IA", "Segnali SEO locali", "Flussi benvenuto e carrello", "Qualità iscrizione email", "Esperienza di contatto e risposta", "Strumenti SaaS ridondanti", "Peso degli script esterni", "Profili social e link bio", "Domande d'acquisto senza risposta", "Ricerca reputazione del brand"],
    "pl": ["Zmarnowane wydatki reklamowe", "Braki wykluczających słów", "Brak pikseli remarketingowych", "Zmęczenie reklamami", "Szybkość komputera i telefonu", "Uszkodzony lejek i martwe linki", "Tarcia przy płatności", "Jasna oferta na pierwszym ekranie", "Duplikaty tytułów SEO", "Nieaktualne lub martwe treści", "Blokady robots i botów AI", "Lokalne sygnały wyszukiwania", "Automatyzacje powitalne i koszyka", "Jakość formularza email", "Kontakt i czas odpowiedzi", "Zduplikowane narzędzia SaaS", "Ciężkie skrypty zewnętrzne", "Profile społecznościowe i linki", "Pytania zakupowe bez odpowiedzi", "Wyniki reputacji marki"],
}

PILLAR_WORD = {"en": "PILLAR", "nb": "SØYLE", "zh": "支柱", "es": "PILAR", "fr": "PILIER", "de": "SÄULE", "pt": "PILAR", "ar": "المحور", "ja": "柱", "ko": "기둥", "sv": "PELARE", "da": "SØJLE", "nl": "PIJLER", "it": "PILASTRO", "pl": "FILAR"}
CHECK_WORD = {"en": "CHECK", "nb": "KONTROLL", "zh": "检查", "es": "REVISIÓN", "fr": "CONTRÔLE", "de": "PRÜFUNG", "pt": "VERIFICAÇÃO", "ar": "فحص", "ja": "確認", "ko": "점검", "sv": "KONTROLL", "da": "KONTROL", "nl": "CONTROLE", "it": "CONTROLLO", "pl": "KONTROLA"}
BUCKET_LOCAL = {
    "en": ["Immediate Cash Stops", "High-Impact Fixes", "Long-Term Growth"],
    "nb": ["Umiddelbare kostnadskutt", "Tiltak med stor effekt", "Langsiktig vekst"],
    "zh": ["立即止损", "高影响修复", "长期增长"],
    "es": ["Frenos de gasto inmediatos", "Mejoras de alto impacto", "Crecimiento a largo plazo"],
    "fr": ["Arrêts immédiats des dépenses", "Correctifs à fort impact", "Croissance à long terme"],
    "de": ["Sofortige Kostenstopps", "Korrekturen mit hoher Wirkung", "Langfristiges Wachstum"],
    "pt": ["Cortes imediatos de desperdício", "Correções de alto impacto", "Crescimento de longo prazo"],
    "ar": ["إيقاف الهدر فوراً", "إصلاحات عالية التأثير", "نمو طويل الأجل"],
    "ja": ["直ちに止める無駄", "効果の高い修正", "長期的な成長"],
    "ko": ["즉시 중단할 낭비", "영향력 높은 개선", "장기 성장"],
    "sv": ["Stoppa kostnader direkt", "Åtgärder med stor effekt", "Långsiktig tillväxt"],
    "da": ["Stop omkostninger straks", "Forbedringer med stor effekt", "Langsigtet vækst"],
    "nl": ["Directe kostenstops", "Verbeteringen met grote impact", "Groei op lange termijn"],
    "it": ["Arresto immediato degli sprechi", "Correzioni ad alto impatto", "Crescita a lungo termine"],
    "pl": ["Natychmiastowe ograniczenie strat", "Poprawki o dużym wpływie", "Długoterminowy wzrost"],
}

PHASES = {
    "queued": "Queued for the audit worker",
    "collecting": "Visiting the live storefront and collecting evidence",
    "researching": "Checking public ads, search, crawl rules and social links",
    "narrating": "Creating the three-bucket narration in the storefront language",
    "recording": "Recording live browser stops and evidence pointers",
    "compiling": "Synchronizing narration, VTT subtitles and video",
    "complete": "The audit video and report are ready",
    "failed": "The audit failed; inspect the error detail",
}

app = FastAPI(title="6-Pillar Live Forensic Digital Footprint Audit")
POOL = ThreadPoolExecutor(max_workers=MAX_CONCURRENT_AUDITS)
LOCK = threading.RLock()
TASKS: dict[str, dict[str, Any]] = {}

# ---------------------------------------------------------------------------
# Defensive data, URL and process helpers.
# ---------------------------------------------------------------------------
def as_dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def as_list(value: Any) -> list:
    return value if isinstance(value, list) else []


def safe_text(value: Any, limit: int = 500) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def normalize_url(raw: str) -> str | None:
    raw = (raw or "").strip()
    if not raw:
        return None
    if not re.match(r"^https?://", raw, re.I):
        raw = "https://" + raw
    try:
        parsed = urlparse(raw)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return None
        if any(ch.isspace() for ch in parsed.netloc) or parsed.username or parsed.password:
            return None
        return f"{parsed.scheme}://{parsed.netloc}{parsed.path}".rstrip("/")
    except ValueError:
        return None


def host_of(raw: str) -> str:
    try:
        return (urlparse(raw).hostname or "").lower().removeprefix("www.")
    except Exception:
        return ""


def is_ignored_ad_destination(raw: str) -> bool:
    """Exclude ad-library platform, consent, and policy navigation from product candidates."""
    try:
        parsed = urlparse(str(raw))
        host = (parsed.hostname or "").lower().removeprefix("www.")
        if not host:
            return True
        blocked = ("youtube.com", "google.com", "facebook.com", "instagram.com")
        if any(host == item or host.endswith("." + item) for item in blocked):
            return True
        return "consent." in host or "policies." in host
    except Exception:
        return True


def domain_anchored_query(domain: str, brand: str, terms: str) -> str:
    """Anchor every public search to the exact store domain to avoid generic-name collisions."""
    domain = str(domain or "").strip().lower().removeprefix("www.")
    brand = str(brand or domain).strip()
    anchor = f'"{domain}" OR "{brand}"' if domain and brand.lower() != domain else f'"{domain}"'
    return f"{anchor} {terms}".strip()


@lru_cache(maxsize=1024)
def is_public_host(host: str) -> bool:
    """Reject localhost and private/reserved targets to reduce SSRF exposure."""
    if not host or host.lower() in {"localhost", "localhost.localdomain"}:
        return False
    try:
        records = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
        ips = {ipaddress.ip_address(item[4][0].split("%", 1)[0]) for item in records}
        return bool(ips) and all(ip.is_global for ip in ips)
    except Exception:
        return False


async def safe_http_get(client: httpx.AsyncClient, url: str, max_redirects: int = 6):
    """GET a public URL while validating each redirect target to reduce SSRF risk."""
    current = url
    response = None
    for _ in range(max_redirects + 1):
        parsed = urlparse(current)
        if parsed.scheme not in ("http", "https") or not is_public_host(parsed.hostname or ""):
            return response, current, "non_public_url_or_redirect_blocked"
        response = await client.get(current, follow_redirects=False)
        if response.status_code not in (301, 302, 303, 307, 308):
            return response, str(response.url), None
        location = response.headers.get("location")
        if not location:
            return response, str(response.url), None
        current = urljoin(str(response.url), location)
    return response, current, "redirect_limit_exceeded"


async def install_public_network_guard(context) -> None:
    """Block local/private/reserved network requests inside the Chromium context."""
    async def guard(route):
        try:
            parsed = urlparse(route.request.url)
            if parsed.scheme in ("http", "https") and not is_public_host(parsed.hostname or ""):
                await route.abort("blockedbyclient")
            else:
                await route.continue_()
        except Exception:
            try:
                await route.abort()
            except Exception:
                pass
    await context.route("**/*", guard)


def run_command(args: list[str], timeout: int = 180) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)


def new_id() -> str:
    return f"{int(time.time() * 1000)}-{uuid.uuid4().hex[:8]}"


def update_task(task_id: str, **values) -> None:
    with LOCK:
        if task_id in TASKS:
            TASKS[task_id].update(values)
            status = TASKS[task_id].get("status", "queued")
            TASKS[task_id]["message"] = PHASES.get(status, values.get("message", "Working"))


def ffprobe_duration(path: Path) -> float:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise RuntimeError("ffprobe is missing from PATH.")
    result = run_command([ffprobe, "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=noprint_wrappers=1:nokey=1", str(path)], 60)
    if result.returncode:
        raise RuntimeError("ffprobe failed: " + (result.stderr or "")[-300:])
    try:
        duration = float(result.stdout.strip())
        if duration <= 0:
            raise ValueError
        return duration
    except ValueError as exc:
        raise RuntimeError(f"Unable to read duration for {path.name}.") from exc


def lang_key(lang: str) -> str:
    value = (lang or "en").lower().replace("_", "-").split("-")[0]
    if value in ("no", "nn"):
        return "nb"
    return value if value in LANGUAGES else "en"


def detect_language(html_lang: str, visible_text: str) -> str:
    """Infer the rendered language from the declared locale and visible text."""
    declared = (html_lang or "").lower().replace("_", "-").split("-")[0]
    declared_key = lang_key(declared) if declared in LANGUAGES else ""
    text = (visible_text or "")[:16000]
    # Strong script signals override a conflicting theme locale when visible copy
    # clearly renders in another writing system.
    script_match = None
    if re.search(r"[\u3040-\u30ff]", text):
        script_match = "ja"
    elif re.search(r"[\uac00-\ud7af]", text):
        script_match = "ko"
    elif re.search(r"[\u0600-\u06ff]", text):
        script_match = "ar"
    elif re.search(r"[\u4e00-\u9fff]", text):
        script_match = "zh"
    if script_match:
        return script_match

    stopwords = {
        "nb": r"\b(og|det|som|ikke|med|for|til|fra|en|et|på|av|vi|du|er|har|kan)\b",
        "sv": r"\b(och|det|som|inte|med|för|till|från|en|ett|på|av|vi|du|är|har)\b",
        "da": r"\b(og|det|som|ikke|med|for|til|fra|en|et|på|af|vi|du|er|har)\b",
        "nl": r"\b(en|het|de|een|niet|met|voor|van|naar|bij|dat|dit|u|is|zijn)\b",
        "it": r"\b(il|lo|la|gli|le|che|non|con|per|una|uno|di|del|della|sono)\b",
        "pl": r"\b(i|oraz|jest|nie|dla|z|na|w|do|się|który|oraz|jestem)\b",
        "es": r"\b(el|la|los|las|que|para|con|envío|tienda|una|del|por|es|son)\b",
        "fr": r"\b(le|la|les|des|pour|avec|livraison|boutique|une|est|pas|vous|et)\b",
        "de": r"\b(der|die|das|und|für|mit|versand|ein|eine|nicht|ist|wir|sind)\b",
        "pt": r"\b(para|com|uma|mais|frete|loja|você|que|não|dos|das|é|são)\b",
        "en": r"\b(the|and|for|with|your|shop|shipping|free|return|buy|cart|is|are)\b",
    }
    low = text.lower()
    scores = {code: len(re.findall(pattern, low)) for code, pattern in stopwords.items()}
    winner = max(scores, key=scores.get) if scores else "en"
    # Keep a valid html[lang] declaration unless rendered text strongly contradicts it.
    if declared_key:
        if winner != declared_key and scores.get(winner, 0) >= max(6, scores.get(declared_key, 0) + 4):
            return winner
        return declared_key
    return winner if scores.get(winner, 0) >= 3 else "en"


def empty_telemetry(url: str) -> dict:
    parsed = urlparse(url)
    return {
        "store_url": url, "origin": f"{parsed.scheme}://{parsed.netloc}",
        "host": host_of(url), "brand_name": "", "platform": "unknown",
        "detected_lang": "en", "html_lang": "", "text_sample": "",
        "pages": {}, "visited_urls": {}, "navigation_status": {},
        "navigation_errors": {}, "load_times_ms": {},
        "pixels": {"meta_pixel": False, "tiktok_pixel": False, "google_ads": False},
        "network_by_surface": {}, "request_urls": [], "js_errors": [],
        "broken_responses": [], "mobile": {"tested": False, "overflow": None},
        "social_links": [], "social_profiles": [], "social_intent": [],
        "ad_library": {}, "ad_destination_tests": [], "negative_keyword_search": {},
        "ad_fatigue": {}, "funnel": {}, "checkout": {}, "value_proposition": {},
        "seo_comparison": {}, "dead_content": {}, "robots": {}, "local_seo": {},
        "email_automation": {}, "newsletter": {}, "contact": {},
        "saas_tools": {}, "third_party_scripts": {}, "social_identity": {},
        "negative_reputation": {}, "checks": [], "three_buckets": {},
        "recording_stops": [], "verdict": "UNVERIFIED",
    }


async def fetch_text(client: httpx.AsyncClient, url: str, max_chars: int = 1_200_000) -> tuple[int | None, str, str | None]:
    try:
        response, final_url, error = await safe_http_get(client, url)
        if response is None:
            return None, "", error or "request_failed"
        if error:
            return response.status_code, response.text[:max_chars], error
        return response.status_code, response.text[:max_chars], None
    except Exception as exc:
        return None, "", type(exc).__name__


# ---------------------------------------------------------------------------
# Live browser scripts and page inspection.
# ---------------------------------------------------------------------------
INSPECT_JS = r"""() => {
 const visible=e=>{if(!e)return false;const r=e.getBoundingClientRect(),s=getComputedStyle(e);
   return r.width>1&&r.height>1&&s.display!=='none'&&s.visibility!=='hidden'&&Number(s.opacity||1)>.05;};
 const fullBodyText=document.body?.innerText||'';
 const text=fullBodyText.slice(0,10000);
 const templatePatterns=[/Liquid error[^\n]*/ig,/Could not find asset[^\n]*/ig,/SyntaxError[^\n]*/ig,/Fatal error[^\n]*/ig,/Undefined variable[^\n]*/ig,/404 Not Found[^\n]*/ig];
 const visibleTemplateErrors=[];
 for(const pattern of templatePatterns){for(const match of fullBodyText.matchAll(pattern)){
   const exact=(match[0]||'').trim().slice(0,260);if(!exact)continue;
   let target=null;
   for(const el of document.querySelectorAll('body *')){if(!visible(el))continue;const own=(el.innerText||'').trim();
     if(own&&own.includes(exact)&&(!target||(target.innerText||'').length>own.length))target=el;}
   if(target){target.setAttribute('data-forensic-template-error','true');}
   if(!visibleTemplateErrors.some(x=>x.text===exact))visibleTemplateErrors.push({text:exact,selector:target?'[data-forensic-template-error="true"]':'body'});
 }}
 const controls=[...document.querySelectorAll('button,input,select,textarea,[role=button]')].filter(visible);
 const unlabeled=controls.filter(e=>!(e.getAttribute('aria-label')||e.getAttribute('aria-labelledby')||
   e.title||e.innerText?.trim()||e.value||e.closest('label')||(e.id&&document.querySelector('label[for="'+CSS.escape(e.id)+'"]'))));
 const cta=[...document.querySelectorAll('button,a,[role=button],input[type=submit]')].find(e=>
   visible(e)&&/add to cart|add to bag|buy now|shop now|order now|köp nu|comprar|acheter|jetzt kaufen/i
   .test(e.innerText||e.value||e.getAttribute('aria-label')||''));
 let ctaData=null;if(cta){const r=cta.getBoundingClientRect(),s=getComputedStyle(cta);
   const rgb=v=>{const m=(v||'').match(/[\d.]+/g);return m?m.slice(0,3).map(Number):null;};
   const lum=c=>{const a=c.map(v=>{v/=255;return v<=.04045?v/12.92:Math.pow((v+.055)/1.055,2.4);});return .2126*a[0]+.7152*a[1]+.0722*a[2];};
   const fg=rgb(s.color),bg=rgb(s.backgroundColor);let contrast=null;
   if(fg&&bg&&!/rgba\([^)]*,\s*0\s*\)$/.test(s.backgroundColor)){const a=lum(fg),b=lum(bg);contrast=(Math.max(a,b)+.05)/(Math.min(a,b)+.05);}
   ctaData={text:(cta.innerText||cta.value||'').trim().slice(0,100),above_fold:r.top<720,
     top:Math.round(r.top),contrast:contrast===null?null:Math.round(contrast*100)/100};}
 const scripts=[...document.querySelectorAll('script[src]')].map(s=>s.src).filter(Boolean);
 const links=[...document.querySelectorAll('a[href]')].map(a=>({url:a.href,text:(a.innerText||a.getAttribute('aria-label')||'').trim().slice(0,140),
   footer:!!a.closest('footer')||!!a.closest('[role=contentinfo]')}));
 const social=links.map(x=>x.url).filter(u=>/(instagram|tiktok|youtube|facebook|pinterest|x)\.com|linktr\.ee|beacons\.ai|stan\.store|bio\.link/i.test(u));
 const forms=[...document.querySelectorAll('form')].filter(visible).map(f=>({action:f.action||'',method:(f.method||'get').toLowerCase(),
   fields:[...f.querySelectorAll('input,select,textarea')].map(i=>({type:i.type||i.tagName.toLowerCase(),name:i.name||'',required:!!i.required,
   placeholder:i.placeholder||'',autocomplete:i.autocomplete||''})),text:(f.innerText||'').slice(0,500)}));
 const ext=scripts.filter(u=>{try{return new URL(u).hostname!==location.hostname&&!new URL(u).hostname.endsWith('.'+location.hostname)}catch(e){return false;}});
 const headings=[...document.querySelectorAll('h1')].filter(visible).map(h=>(h.innerText||'').trim()).filter(Boolean);
 const robots=document.querySelector('meta[name="robots" i]')?.content||document.querySelector('meta[name="googlebot" i]')?.content||'';
 const paymentText=(document.body?.innerText||'').match(/.{0,60}(apple pay|paypal|google pay|klarna|shop pay|express checkout|express payment).{0,80}/ig)||[];
 const buyerTerms=(document.body?.innerText||'').split(/\n+/).map(x=>x.trim()).filter(x=>
   /\b(price|how much|link|buy|pris|kjøpe|cena|cuánto|combien|prix|preis|quanto|preço)\b/i.test(x)).slice(0,30);
 const nav=performance.getEntriesByType('navigation')[0];const timing=performance.timing;
 return {url:location.href,title:document.title||'',lang:document.documentElement.lang||'',
   h1:headings.slice(0,5),text,text_length:text.length,visible_template_errors:visibleTemplateErrors,shopify:!!window.Shopify||/cdn\.shopify\.com/.test(document.documentElement.innerHTML),
   controls:controls.length,unlabeled:unlabeled.length,unlabeled_samples:unlabeled.slice(0,8).map(e=>e.tagName.toLowerCase()),
   cta:ctaData,scripts,external_scripts:ext,links:links.slice(0,500),social_links:[...new Set(social)],forms,
   robots_meta:robots,has_password:!!document.querySelector('input[type=password]'),
   payment_text:paymentText.slice(0,12),buyer_terms:buyerTerms,
   overflow:document.documentElement.scrollWidth>innerWidth,scroll_width:document.documentElement.scrollWidth,inner_width:innerWidth,
   navigation_timing:nav?{duration:Math.round(nav.duration||0),response_ms:Math.round(nav.responseEnd||0),
      dom_content_loaded_ms:Math.round(nav.domContentLoadedEventEnd||0),load_event_ms:Math.round(nav.loadEventEnd||0),
      transfer_size:nav.transferSize||0,encoded_body_size:nav.encodedBodySize||0}:null,
   legacy_timing:timing?{load_ms:timing.loadEventEnd&&timing.navigationStart?timing.loadEventEnd-timing.navigationStart:null,
      dom_ms:timing.domContentLoadedEventEnd&&timing.navigationStart?timing.domContentLoadedEventEnd-timing.navigationStart:null}:null,
   footer_text:(document.querySelector('footer')?.innerText||'').slice(0,3000),
   chat_widgets:[...document.querySelectorAll('[id*=chat i],[class*=chat i],[aria-label*=chat i]')].slice(0,20).map(e=>({tag:e.tagName,id:e.id,cls:String(e.className).slice(0,100)}))};
}"""

HUD_JS = r"""({banner,pointer,selector,status,finding,impact})=>{
 try{
  const root=document.body||document.documentElement;if(!root)return {ok:false,reason:'body-not-ready'};
  const old=document.getElementById('__forensic_hud');if(old)old.remove();
  const hud=document.createElement('div');hud.id='__forensic_hud';
  const color=status==='FAIL'?'#ff174f':status==='RISK'?'#f59e0b':'#10b981';
  hud.innerHTML='';
  const badge=document.createElement('span');badge.textContent=(status||'EVIDENCE');
  Object.assign(badge.style,{display:'inline-block',background:color,color:'#fff',padding:'3px 9px',marginRight:'10px',borderRadius:'4px',fontWeight:'900'});
  const title=document.createElement('div');title.textContent=banner;
  const line1=document.createElement('div');line1.textContent=(finding||pointer||'');
  const line2=document.createElement('div');line2.textContent=(impact||'');
  hud.append(badge,title,line1,line2);
  Object.assign(hud.style,{position:'fixed',top:'0',left:'0',width:'100%',zIndex:'2147483647',
   background:'#090d16',color:'#fff',borderBottom:'3px solid '+color,padding:'10px 18px',
   font:'bold 14px Arial,sans-serif',lineHeight:'1.35',boxSizing:'border-box',
   boxShadow:'0 4px 18px rgba(0,0,0,.45)',pointerEvents:'none',direction:'inherit'});
  root.appendChild(hud);
  let target=null;const selectors=(selector||'body').split(',').map(x=>x.trim());
  for(const sel of selectors){try{target=document.querySelector(sel);if(target)break;}catch(e){}}
  if(!target && (selector||'').includes('data-forensic-template-error')){
   const rx=/(Liquid error|Could not find asset|SyntaxError|Fatal error|Undefined variable|404 Not Found)/i;
   for(const el of document.querySelectorAll('body *')){const st=getComputedStyle(el),r=el.getBoundingClientRect(),txt=(el.innerText||'').trim();
    if(r.width>1&&r.height>1&&st.display!=='none'&&st.visibility!=='hidden'&&txt&&rx.test(txt)&&(!target||(target.innerText||'').length>txt.length))target=el;}
   if(target)target.setAttribute('data-forensic-template-error','true');
  }
  if(!target)target=document.querySelector('main')||document.querySelector('h1')||root;
  try{target.scrollIntoView({behavior:'instant',block:'center'});}catch(e){try{target.scrollIntoView(true);}catch(x){}}
  try{target.style.outline='4px solid #ff174f';target.style.outlineOffset='3px';target.dataset.forensicOutline='1';}catch(e){}
  const r=target.getBoundingClientRect();
  const pointerNode=document.createElement('div');pointerNode.id='__forensic_pointer';pointerNode.textContent='● '+(pointer||'');
  Object.assign(pointerNode.style,{position:'fixed',zIndex:'2147483647',
   top:Math.max(100,Math.min(innerHeight-55,r.top))+'px',left:Math.max(8,Math.min(innerWidth-420,r.left))+'px',
   maxWidth:'400px',padding:'8px 11px',background:'#ff174f',color:'#fff',border:'2px solid #fff',
   borderRadius:'5px',font:'bold 13px Arial,sans-serif',boxShadow:'0 0 18px #ff174f',pointerEvents:'none'});
  root.appendChild(pointerNode);return {ok:true,target:target.tagName||'document',rect:{top:r.top,left:r.left,width:r.width,height:r.height}};
 }catch(e){return {ok:false,error:String(e)}}
}"""


async def launch_chromium(playwright):
    return await playwright.chromium.launch(headless=True, args=BROWSER_ARGS)


async def safe_new_page(context, current_page=None, page_registry=None, video_registry=None, force_new: bool = False):
    """Create a replacement tab after TargetClosedError/page crash."""
    page_registry = page_registry if isinstance(page_registry, list) else []
    video_registry = video_registry if isinstance(video_registry, list) else []
    try:
        if not force_new and current_page is not None and not current_page.is_closed():
            return current_page
    except Exception:
        pass
    page = await context.new_page()
    page_registry.append(page)
    try:
        page.on("crash", lambda: None)
    except Exception:
        pass
    try:
        if page.video:
            video_registry.append(page.video)
    except Exception:
        pass
    return page


async def resilient_goto(page, url: str, timeout_ms: int = 12000):
    """Try DOMContentLoaded, then commit; use www fallback only for same origin."""
    parsed = urlparse(url)
    candidates = [url]
    host = parsed.hostname or ""
    if host and not host.lower().startswith("www."):
        candidates.append(parsed._replace(netloc="www." + parsed.netloc).geturl())
    attempts, last_error = [], None
    for candidate in candidates:
        for wait_until in ("domcontentloaded", "commit"):
            try:
                response = await page.goto(candidate, wait_until=wait_until, timeout=timeout_ms)
                return response, candidate, {"attempts": attempts}
            except Exception as exc:
                last_error = type(exc).__name__
                attempts.append({"url": candidate, "wait_until": wait_until, "error": last_error})
                if "targetclosed" in str(exc).lower() or "target closed" in str(exc).lower() or "page crashed" in str(exc).lower():
                    break
    return None, None, {"attempts": attempts, "last_error": last_error}


async def safe_visit(context, url: str, current_page=None, page_registry=None, video_registry=None,
                     timeout_ms: int = 14000):
    page_registry = page_registry if isinstance(page_registry, list) else []
    video_registry = video_registry if isinstance(video_registry, list) else []
    page = await safe_new_page(context, current_page, page_registry, video_registry)
    try:
        response, final_url, error = await resilient_goto(page, url, timeout_ms)
        last_error = str(as_dict(error).get("last_error", "")).lower()
        if not final_url and any(key in last_error for key in ("targetclosed", "target closed", "page crashed")):
            page = await safe_new_page(context, page, page_registry, video_registry, force_new=True)
            response, final_url, error = await resilient_goto(page, url, timeout_ms)
        return page, response, final_url, error
    except Exception as exc:
        if any(key in str(exc).lower() for key in ("target closed", "targetclosed", "page crashed", "browser has been closed")):
            page = await safe_new_page(context, None, page_registry, video_registry, force_new=True)
            response, final_url, error = await resilient_goto(page, url, timeout_ms)
            return page, response, final_url, error
        return page, None, None, {"last_error": type(exc).__name__}


async def install_hud(page, t: dict, stop: dict, lang: str) -> dict:
    lk = lang_key(lang)
    pnum = int(stop.get("pillar", 1))
    cnum = int(stop.get("check", 1))
    pillar_names = PILLAR_LOCAL.get(lk, PILLAR_LOCAL["en"])
    check_names = CHECK_LOCAL.get(lk, CHECK_LOCAL["en"])
    banner = (f"{PILLAR_WORD.get(lk, 'PILLAR')} {pnum}/6 [{pillar_names[pnum-1]}] — "
              f"{CHECK_WORD.get(lk, 'CHECK')} {cnum}/20 [{check_names[cnum-1]}]")
    stop["localized_hud"] = banner
    pointer = str(stop.get("pointer_label") or check_names[cnum-1])
    check = as_dict(stop.get("check_data"))
    finding = str(check.get("plain_finding") or check.get("evidence") or "")
    impact = str(check.get("why_it_matters") or "")
    try:
        return as_dict(await page.evaluate(HUD_JS, {"banner": banner, "pointer": pointer,
            "selector": stop.get("selector", "body"), "status": check.get("status", "RISK"),
            "finding": finding, "impact": impact}))
    except Exception as exc:
        return {"ok": False, "error": type(exc).__name__}


def collect_request(t: dict, surface: str, request_url: str) -> None:
    low = request_url.lower()
    urls = t.setdefault("request_urls", [])
    if len(urls) < 2500:
        urls.append({"surface": surface, "url": request_url[:600]})
    coverage = t.setdefault("network_by_surface", {}).setdefault(surface, {
        "meta_pixel": False, "tiktok_pixel": False, "google_ads": False, "requests": 0
    })
    coverage["requests"] += 1
    if "connect.facebook.net" in low or "facebook.com/tr" in low or "facebook.com/tr?" in low:
        coverage["meta_pixel"] = True
        t["pixels"]["meta_pixel"] = True
    if "analytics.tiktok.com" in low or "tiktok.com/i18n/pixel" in low or "tiktok.com/api/pixel" in low:
        coverage["tiktok_pixel"] = True
        t["pixels"]["tiktok_pixel"] = True
    if "googleadservices.com" in low or "googleads.g.doubleclick.net" in low:
        coverage["google_ads"] = True
        t["pixels"]["google_ads"] = True


async def inspect_current_page(page) -> dict:
    try:
        return as_dict(await page.evaluate(INSPECT_JS))
    except Exception as exc:
        return {"inspection_error": type(exc).__name__}


# ---------------------------------------------------------------------------
# Storefront collection: all direct inspection takes place on the live site.
# ---------------------------------------------------------------------------
async def collect_storefront(t: dict) -> None:
    if not is_public_host(t["host"]):
        raise RuntimeError("The submitted URL does not resolve to a public internet host.")
    errors, broken, pages = [], [], {}
    async with async_playwright() as p:
        browser = await launch_chromium(p)
        context = await browser.new_context(viewport={"width": WIDTH, "height": HEIGHT},
                                            user_agent=USER_AGENT, ignore_https_errors=False)
        await install_public_network_guard(context)
        page = await context.new_page()
        surface = {"name": "homepage"}
        page.on("request", lambda req: collect_request(t, surface["name"], req.url))
        page.on("pageerror", lambda err: errors.append(safe_text(err, 240)) if len(errors) < 40 else None)
        page.on("response", lambda resp: broken.append({"url": resp.url[:400], "status": resp.status})
                if resp.status in (404, 410, 500, 502, 503, 504) and len(broken) < 100 else None)

        async def visit(url: str, label: str, timeout_ms: int = 12000):
            surface["name"] = label
            started = time.monotonic()
            nonlocal page
            previous_page = page
            page, response, final_url, failure = await safe_visit(context, url, page, timeout_ms=timeout_ms)
            if page is not previous_page:
                page.on("request", lambda req: collect_request(t, surface["name"], req.url))
                page.on("pageerror", lambda err: errors.append(safe_text(err, 240)) if len(errors) < 40 else None)
                page.on("response", lambda resp: broken.append({"url": resp.url[:400], "status": resp.status})
                        if resp.status in (404, 410, 500, 502, 503, 504) and len(broken) < 100 else None)
            if not final_url:
                t.setdefault("navigation_errors", {})[label] = as_dict(failure)
                t.setdefault("navigation_status", {})[label] = None
                return None, {}
            status = response.status if response else None
            data = await inspect_current_page(page)
            pages[label] = data
            t.setdefault("visited_urls", {})[label] = page.url or final_url
            t.setdefault("navigation_status", {})[label] = status
            t.setdefault("load_times_ms", {})[label] = round((time.monotonic() - started) * 1000)
            return status, data

        try:
            status, home = await visit(t["store_url"], "homepage")
            if not home:
                raise RuntimeError("The homepage did not render in Chromium after resilient navigation.")
            t["store_url"] = t.get("visited_urls", {}).get("homepage", t["store_url"])
            parsed = urlparse(t["store_url"])
            t["origin"] = f"{parsed.scheme}://{parsed.netloc}"
            t["host"] = host_of(t["store_url"])
            t["platform"] = "Shopify" if home.get("shopify") else "unknown"
            t["html_lang"] = safe_text(home.get("lang"), 20)
            t["detected_lang"] = detect_language(t["html_lang"], home.get("text", ""))
            t["text_sample"] = safe_text(home.get("text"), 6000)
            title = safe_text(home.get("title"), 180)
            h1 = as_list(home.get("h1"))
            t["brand_name"] = re.split(r"\s*[|–—:]\s*", title)[0].strip() or (h1[0] if h1 else t["host"])
            t["social_links"] = list(dict.fromkeys(as_list(home.get("social_links"))))
            t["home_snapshot"] = {k: home.get(k) for k in ("title", "h1", "cta", "robots_meta", "forms", "scripts", "external_scripts", "footer_text", "payment_text")}

            # A password wall is not a public storefront. Stop here rather than treating
            # the lock screen as a product, cart, checkout, pixel, or conversion journey.
            home_text_lower = str(home.get("text") or "").lower()
            password_url = "/password" in str(page.url or t.get("store_url", "")).lower()
            password_copy = any(marker in home_text_lower for marker in ("enter store password", "opening soon"))
            if bool(home.get("has_password")) and (password_url or password_copy):
                t["store_password_locked"] = True
                t["password_wall_url"] = str(page.url or t.get("store_url", ""))
                t["password_wall_text"] = safe_text(home.get("text"), 1200)
                t["pages"] = {"homepage": home, "collection": {}, "product": {}, "cart": {}, "checkout": {}}
                t["product_url"] = None
                t["cta"] = as_dict(home.get("cta"))
                t["js_errors"] = []
                t["broken_responses"] = []
                t["storefront_template_errors"] = []
                t["social_links"] = list(dict.fromkeys(as_list(home.get("social_links"))))
                t["all_script_urls"] = []
                t["external_script_urls"] = []
                t["contact_url"] = t["origin"] + "/pages/contact"
                t["password_wall_note"] = ("The storefront is locked behind a password wall. Paid traffic and search crawlers "
                                            "cannot reach products until the public storefront is launched.")
                return

            t["store_password_locked"] = False
            collection_url = t["origin"] + "/collections/all"
            await visit(collection_url, "collection")
            collection = as_dict(pages.get("collection"))
            product_url = None
            try:
                product_url = await page.evaluate("""() => {const a=[...document.querySelectorAll('a[href*="/products/"]')]
                    .find(x=>{const r=x.getBoundingClientRect();return r.width>2&&r.height>2;});return a?a.href:null;}""")
            except Exception:
                pass
            if not product_url:
                # Try first product link discovered on the homepage or collection snapshot.
                for source in (collection, home):
                    for link in as_list(source.get("links")):
                        href = as_dict(link).get("url", "")
                        if "/products/" in str(href):
                            product_url = href
                            break
                    if product_url:
                        break
            t["product_url"] = product_url
            if product_url:
                surface["name"] = "product"
                await visit(product_url, "product")
            else:
                pages["product"] = {}

            surface["name"] = "cart"
            await visit(t["origin"] + "/cart", "cart")
            surface["name"] = "checkout"
            await visit(t["origin"] + "/checkout", "checkout")

            # Capture form, script and link evidence from the homepage, collection and product.
            t["pages"] = pages
            template_errors = []
            for page_label in ("homepage", "collection", "product"):
                page_data = as_dict(pages.get(page_label))
                for error_item in as_list(page_data.get("visible_template_errors")):
                    item = as_dict(error_item)
                    if item.get("text"):
                        template_errors.append({"page": page_label, "url": t.get("visited_urls", {}).get(page_label, t.get("store_url")),
                                                "text": safe_text(item.get("text"), 260),
                                                "selector": item.get("selector") or '[data-forensic-template-error="true"]'})
            t["storefront_template_errors"] = template_errors
            combined_social = []
            for page_label in ("homepage", "collection", "product"):
                combined_social.extend(as_list(as_dict(pages.get(page_label)).get("social_links")))
            t["social_links"] = list(dict.fromkeys(str(x) for x in combined_social if str(x).startswith(("http://", "https://"))))
            t["js_errors"] = errors
            t["broken_responses"] = broken
            t["cta"] = as_dict(home.get("cta"))
            t["social_links"] = list(dict.fromkeys(t["social_links"] + [
                u for label in ("collection", "product") for u in as_list(as_dict(pages.get(label)).get("social_links"))
            ]))
            contact_candidates = []
            for label in ("homepage", "collection", "product"):
                for link in as_list(as_dict(pages.get(label)).get("links")):
                    href = str(as_dict(link).get("url", ""))
                    if href.startswith(t["origin"]) and "contact" in urlparse(href).path.lower():
                        contact_candidates.append(href)
            t["contact_url"] = next(iter(dict.fromkeys(contact_candidates)), t["origin"] + "/pages/contact")
            scripts = []
            for label in ("homepage", "collection", "product"):
                scripts.extend(as_list(as_dict(pages.get(label)).get("scripts")))
            t["all_script_urls"] = list(dict.fromkeys(scripts))
            externals = []
            for label in ("homepage", "collection", "product"):
                externals.extend(as_list(as_dict(pages.get(label)).get("external_scripts")))
            t["external_script_urls"] = list(dict.fromkeys(externals))
        finally:
            try:
                await context.close()
            except Exception:
                pass
            try:
                await browser.close()
            except Exception:
                pass

    # Do not run a second viewport or storefront checks against a password wall.
    if t.get("store_password_locked"):
        t["mobile"] = {"tested": False, "overflow": None, "reason": "Skipped: storefront is password locked."}
        t["speed_measurements"] = {"desktop": {}, "mobile": {"tested": False}}
        return

    # Isolated mobile viewport: measure the live home page at 375x812.
    async with async_playwright() as p:
        browser = await launch_chromium(p)
        mobile_context = await browser.new_context(viewport={"width": MOBILE_WIDTH, "height": MOBILE_HEIGHT},
                                                   user_agent=USER_AGENT, is_mobile=True, has_touch=True)
        await install_public_network_guard(mobile_context)
        mobile_page = await mobile_context.new_page()
        try:
            response, final_url, failure = await resilient_goto(mobile_page, t["store_url"], 16000)
            if final_url:
                mobile_data = await inspect_current_page(mobile_page)
                t["mobile"] = {
                    "tested": True, "viewport": f"{MOBILE_WIDTH}x{MOBILE_HEIGHT}",
                    "overflow": bool(mobile_data.get("overflow")),
                    "scroll_width": mobile_data.get("scroll_width"),
                    "inner_width": mobile_data.get("inner_width"),
                    "load_timing": as_dict(mobile_data.get("navigation_timing")),
                    "http_status": response.status if response else None,
                }
            else:
                t["mobile"] = {"tested": False, "overflow": None,
                               "error": as_dict(failure).get("last_error", "navigation_failed")}
        except Exception as exc:
            t["mobile"] = {"tested": False, "overflow": None, "error": type(exc).__name__}
        finally:
            await mobile_context.close()
            await browser.close()
    home_timing = as_dict(as_dict(t.get("pages")).get("homepage")).get("navigation_timing")
    t["speed_measurements"] = {"desktop": {**as_dict(home_timing),
        "legacy_timing": as_dict(as_dict(as_dict(t.get("pages")).get("homepage")).get("legacy_timing")),
        "navigation_elapsed_ms": as_dict(t.get("load_times_ms")).get("homepage")}}


def classify_scripts(t: dict) -> None:
    urls = as_list(t.get("external_script_urls"))
    hosts, tools = set(), []
    patterns = {
        "analytics": ("google-analytics", "googletagmanager", "segment.io", "segment.com", "amplitude", "mixpanel", "heap.io", "hotjar", "clarity.ms"),
        "advertising": ("facebook.net", "connect.facebook", "tiktok", "googleadservices", "doubleclick", "pinterest"),
        "email_crm": ("klaviyo", "mailchimp", "omnisend", "privy", "attentive", "sailthru"),
        "popup": ("privy", "justuno", "wisepops", "optimonk", "powr"),
        "chat": ("intercom", "zendesk", "gorgias", "tidio", "crisp", "drift", "tawk"),
        "reviews": ("judge.me", "yotpo", "stamped", "okendo", "loox", "trustpilot"),
        "consent": ("cookiebot", "onetrust", "iubenda", "consentmanager"),
    }
    for raw in urls:
        try:
            host = (urlparse(raw).hostname or "").lower()
        except Exception:
            continue
        if not host:
            continue
        hosts.add(host)
        categories = [cat for cat, needles in patterns.items() if any(x in host or x in raw.lower() for x in needles)]
        tools.append({"url": raw[:600], "host": host, "categories": categories})
    counts: dict[str, int] = {}
    for item in tools:
        for category in as_list(item.get("categories")):
            counts[category] = counts.get(category, 0) + 1
    overlaps = {key: value for key, value in counts.items() if value > 1}
    t["saas_tools"] = {"external_script_count": len(urls), "distinct_external_hosts": len(hosts),
                       "category_counts": counts, "overlapping_categories": overlaps,
                       "tools": tools[:200]}
    t["third_party_scripts"] = {"count": len(urls), "heavy_threshold": 25,
                                "flagged": len(urls) >= 25,
                                "resource_timing": "Captured in browser where available; transfer sizes vary by cache and consent."}


def detect_email_and_contact(t: dict) -> None:
    pages = as_dict(t.get("pages"))
    home = as_dict(pages.get("homepage"))
    all_forms = as_list(home.get("forms"))
    form_fields = [field for form in all_forms for field in as_list(as_dict(form).get("fields"))]
    newsletter_forms = [form for form in all_forms if any("email" in str(as_dict(f).get("type", "")).lower()
                                                            or "email" in str(as_dict(f).get("name", "")).lower()
                                                            for f in as_list(as_dict(form).get("fields")))]
    script_text = " ".join(as_list(t.get("all_script_urls"))).lower()
    providers = {name: any(token in script_text for token in tokens) for name, tokens in {
        "Klaviyo": ("klaviyo",), "Mailchimp": ("mailchimp", "list-manage.com"),
        "Omnisend": ("omnisend",), "Privy": ("privy",), "Attentive": ("attentive",)
    }.items()}
    email_provider_present = any(providers.values())
    trigger_words = [term for term in ("welcome", "abandoned", "cart", "checkout", "signup", "subscribe")
                     if term in script_text or term in safe_text(home.get("text"), 6000).lower()]
    t["email_automation"] = {"providers_detected": providers, "provider_present": email_provider_present,
                             "visible_capture_forms": len(newsletter_forms),
                             "potential_trigger_terms": trigger_words,
                             "welcome_flow_verified": False, "abandoned_cart_flow_verified": False,
                             "note": "Front-end scripts and capture elements do not prove that back-end automation flows are configured or delivering."}
    double_optin_signals = any("double" in str(x).lower() or "confirm" in str(x).lower() or "opt-in" in str(x).lower()
                               for x in (form_fields + as_list(t.get("all_script_urls"))))
    preference_fields = [f for f in form_fields if as_dict(f).get("type") in ("checkbox", "select", "radio")]
    t["newsletter"] = {"forms": newsletter_forms[:12], "email_field_count": sum(
        1 for f in form_fields if "email" in str(as_dict(f).get("type", "")).lower()
        or "email" in str(as_dict(f).get("name", "")).lower()),
        "segmentation_fields": len(preference_fields), "double_optin_signals": bool(double_optin_signals),
        "static_or_unsegmented_risk": bool(newsletter_forms) and not preference_fields and not double_optin_signals,
        "form_submit_performed": False}


async def check_internal_links(t: dict) -> None:
    links = []
    for label in ("homepage", "collection", "product"):
        for item in as_list(as_dict(as_dict(t.get("pages")).get(label)).get("links")):
            href = str(as_dict(item).get("url", ""))
            if href.startswith(t["origin"]) and any(x in urlparse(href).path.lower() for x in ("/blogs", "/pages", "/collections")):
                links.append({"url": href, "text": as_dict(item).get("text", ""), "footer": as_dict(item).get("footer", False)})
    unique = []
    seen = set()
    for item in links:
        if item["url"] not in seen:
            seen.add(item["url"])
            unique.append(item)
    unique = unique[:45]
    results = []
    async with httpx.AsyncClient(follow_redirects=False, timeout=12, headers=HTTP_HEADERS) as client:
        sem = asyncio.Semaphore(8)
        async def probe(item):
            async with sem:
                try:
                    response, final_url, error = await safe_http_get(client, item["url"])
                    if response is None:
                        return {**item, "status": None, "error": error or "request_failed"}
                    return {**item, "status": response.status_code, "final_url": final_url,
                            "empty_collection": "/collections/" in urlparse(item["url"]).path and
                                not bool(re.search(r"product-card|product-grid|product__title|\"Product\"", response.text, re.I)),
                            "error": error}
                except Exception as exc:
                    return {**item, "status": None, "error": type(exc).__name__}
        results = await asyncio.gather(*(probe(item) for item in unique))
    text = " ".join(safe_text(as_dict(as_dict(t.get("pages")).get(label)).get("text"), 5000)
                    for label in ("homepage", "collection", "product"))
    years = re.findall(r"\b(?:20(?:1[5-9]|2[0-9]))\b", text)
    current_year = datetime.now().year
    t["dead_content"] = {"links_tested": len(results), "results": results,
                         "dead_links": [x for x in results if x.get("status") in (404, 410) or x.get("error")],
                         "empty_collections": [x for x in results if x.get("empty_collection")],
                         "year_mentions": sorted(set(years)),
                         "possible_outdated_years": sorted({int(y) for y in years if int(y) < current_year - 1}),
                         "note": "Year mentions are only review candidates; not every historical year is stale content."}


async def check_robots(t: dict) -> None:
    robots_url = t["origin"] + "/robots.txt"
    async with httpx.AsyncClient(follow_redirects=False, timeout=15, headers=HTTP_HEADERS) as client:
        status, body, error = await fetch_text(client, robots_url, 250000)
    rules: dict[str, list[str]] = {}
    agents: list[str] = []
    for line in body.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.lower().startswith("user-agent:"):
            agents = [line.split(":", 1)[1].strip()]
        elif line.lower().startswith("disallow:") and agents:
            for agent in agents:
                rules.setdefault(agent, []).append(line.split(":", 1)[1].strip())
    pages = as_dict(t.get("pages"))
    meta_robots = {name: as_dict(pages.get(name)).get("robots_meta", "") for name in ("homepage", "product", "collection")}
    crawler_state = {}
    for bot in CRAWLERS:
        disallows = rules.get(bot, rules.get("*", []))
        crawler_state[bot] = {"disallow_rules": disallows, "blocked_all": "/" in disallows,
                              "has_relevant_disallow": any(x in ("/products", "/collections", "/") for x in disallows)}
    t["robots"] = {"url": robots_url, "http_status": status, "error": error,
                    "disallow_rules": rules, "crawler_access": crawler_state,
                    "meta_robots": meta_robots,
                    "noindex_detected": {k: "noindex" in str(v).lower() for k, v in meta_robots.items()},
                    "raw_excerpt": body[:10000]}


async def discover_search(t: dict, query: str) -> dict:
    """Fetch the lightweight public HTML search endpoint and retain exact result URLs."""
    url = "https://html.duckduckgo.com/html/?q=" + quote_plus(query)
    headers = {**HTTP_HEADERS, "Accept": "text/html,application/xhtml+xml"}
    result = {"query": query, "url": url, "status": None, "results": [], "visible_results_excerpt": ""}
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=18, headers=headers) as client:
            response = await client.get(url)
            result["status"] = response.status_code
            body = response.text[:700000]
            result["visible_results_excerpt"] = safe_text(re.sub(r"<[^>]+>", " ", body), 6000)
            anchors = re.findall(r'<a\b([^>]*)>(.*?)</a>', body, re.I|re.S)
            for attrs, title_html in anchors:
                if "result__a" not in attrs:
                    continue
                href_match = re.search(r'href=["\']([^"\']+)', attrs, re.I)
                if not href_match:
                    continue
                href = html.unescape(href_match.group(1))
                title = safe_text(re.sub(r"<[^>]+>", " ", html.unescape(title_html)), 240)
                if href.startswith("//"):
                    href = "https:" + href
                if "uddg=" in href:
                    from urllib.parse import parse_qs
                    href = parse_qs(urlparse(href).query).get("uddg", [href])[0]
                result["results"].append({"title": title, "url": href})
                if len(result["results"]) >= 20:
                    break
            result["result_count"] = len(result["results"])
            result["status_label"] = "results_fetched" if result["results"] else "no_parseable_results"
    except Exception as exc:
        result["error"] = type(exc).__name__
        result["status_label"] = "search_fetch_failed"
    if not as_list(result.get("results")):
        bing_url = "https://www.bing.com/search?q=" + quote_plus(query)
        try:
            async with httpx.AsyncClient(follow_redirects=True, timeout=18, headers=headers) as client:
                response = await client.get(bing_url)
                body = response.text[:700000]
                rows = re.findall(r'<li class="b_algo"[^>]*>(.*?)</li>', body, re.I|re.S)
                for row in rows[:20]:
                    match = re.search(r'<h2[^>]*>\s*<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', row, re.I|re.S)
                    if match:
                        result["results"].append({"title": safe_text(re.sub(r"<[^>]+>", " ", html.unescape(match.group(2))), 240),
                                                  "url": html.unescape(match.group(1))})
                if result["results"]:
                    result.update({"url": bing_url, "status": response.status_code, "status_label": "bing_fallback_results"})
                    result["visible_results_excerpt"] = " | ".join(x["title"] for x in result["results"])
        except Exception as exc:
            result["bing_error"] = type(exc).__name__
    return result


async def crawl_social_profiles(t: dict) -> None:
    """Visit every store-linked public social profile, collect public outbound links and buyer-intent text."""
    profiles = list(dict.fromkeys(str(x) for x in as_list(t.get("social_links")) if str(x).startswith(("https://", "http://"))))
    t["social_linked_profiles"] = profiles
    profile_results, outbound = [], []
    if not profiles:
        t["social_profiles"] = []
        t["social_outbound_tests"] = []
        t["social_intent"] = []
        return
    async with async_playwright() as p:
        browser = await launch_chromium(p)
        context = await browser.new_context(viewport={"width": WIDTH, "height": HEIGHT}, user_agent=USER_AGENT)
        await install_public_network_guard(context)
        try:
            for profile in profiles:
                record = {"url": profile, "status": None, "outbound_links": [], "buyer_intent_lines": []}
                page = await context.new_page()
                try:
                    response, final_url, failure = await resilient_goto(page, profile, 10000)
                    record.update({"final_url": final_url, "status": response.status if response else None,
                                   "navigation_error": as_dict(failure).get("last_error")})
                    if final_url:
                        try:
                            await page.wait_for_function("document.body && document.body.innerText.trim().length > 30", timeout=3500)
                        except Exception:
                            pass
                        data = await inspect_current_page(page)
                        record["text_excerpt"] = safe_text(data.get("text"), 3500)
                        links = await page.evaluate("""() => [...document.querySelectorAll('a[href]')].map(a=>({url:a.href,text:(a.innerText||a.getAttribute('aria-label')||'').trim()})).filter(x=>/^https?:/i.test(x.url))""")
                        record["outbound_links"] = as_list(links)
                        record["buyer_intent_lines"] = as_list(data.get("buyer_terms"))[:30]
                        for item in record["outbound_links"]:
                            href = str(as_dict(item).get("url", ""))
                            host = host_of(href)
                            if href and host and host not in SOCIAL_HOSTS and is_public_host(host):
                                outbound.append({"source_profile": profile, "url": href, "anchor_text": as_dict(item).get("text", "")})
                except Exception as exc:
                    record["error"] = type(exc).__name__
                finally:
                    try: await page.close()
                    except Exception: pass
                profile_results.append(record)
        finally:
            try: await context.close()
            except Exception: pass
            try: await browser.close()
            except Exception: pass
    # Test exact public outbound URLs with redirects enabled; retain source profile and final destination.
    tested = []
    async with httpx.AsyncClient(follow_redirects=True, timeout=12, headers=HTTP_HEADERS) as client:
        for item in list({x["url"]: x for x in outbound}.values()):
            try:
                response, final_url, error = await safe_http_get(client, item["url"])
                final_host = host_of(str(final_url or ""))
                original_host = host_of(item["url"])
                wrong_store_redirect = original_host == t.get("host") and bool(final_host) and final_host != t.get("host")
                tested.append({**item, "status": response.status_code if response else None,
                               "final_url": str(final_url or ""), "wrong_store_redirect": wrong_store_redirect,
                               "broken": bool(response and response.status_code in (404,410)) or wrong_store_redirect,
                               "error": error})
            except Exception as exc:
                tested.append({**item, "status": None, "final_url": "", "broken": False, "error": type(exc).__name__})
    t["social_profiles"] = profile_results
    t["social_outbound_tests"] = tested
    t["social_intent"] = [x for profile in profile_results for x in as_list(profile.get("buyer_intent_lines"))]


async def collect_ad_and_search_evidence(t: dict) -> None:
    brand = t.get("brand_name") or t.get("host")
    domain = t.get("host")
    queries = {
        "negative_keyword_search": domain_anchored_query(domain, brand, "free OR jobs OR login OR refund"),
        "local_seo": domain_anchored_query(domain, brand, "hours OR address OR reviews"),
        "ghost_handles_search": domain_anchored_query(domain, brand, 'site:instagram.com OR site:tiktok.com'),
        "buyer_intent_search": domain_anchored_query(domain, brand, 'site:instagram.com OR site:tiktok.com (price OR "how much" OR link OR buy OR pris OR kjøpe)'),
        "negative_reputation": domain_anchored_query(domain, brand, "scam OR reviews OR complaints"),
    }
    for key, query in queries.items():
        t[key] = await discover_search(t, query)
    local_text = " ".join(as_dict(x).get("title", "") + " " + as_dict(x).get("url", "") for x in as_list(as_dict(t.get("local_seo")).get("results")))
    t["local_seo"]["signals_in_results"] = {"address": bool(re.search(r"address|location|street|road|lagos|hours", local_text, re.I)),
        "hours": bool(re.search(r"hours|open|closed", local_text, re.I)), "reviews": bool(re.search(r"review|rating", local_text, re.I))}
    t["negative_keyword_search"]["matched_result_lines"] = [x.get("title", "") for x in as_list(t["negative_keyword_search"].get("results")) if re.search(r"free|jobs|login|refund", x.get("title", ""), re.I)]
    t["negative_keyword_search"]["irrelevant_terms_visible"] = sorted({term for term in ("free", "jobs", "login", "refund") if any(re.search(r"\b"+term+r"\b", x, re.I) for x in t["negative_keyword_search"]["matched_result_lines"])})
    t["negative_keyword_search"]["brand_mentioned"] = bool(t["negative_keyword_search"]["results"])
    t["buyer_intent_search"]["buyer_intent_result_snippets"] = [x.get("title", "") for x in as_list(t["buyer_intent_search"].get("results")) if re.search(r"price|how much|buy|link|pris|kjøpe", x.get("title", ""), re.I)]
    reputation_titles = [x.get("title", "") for x in as_list(t["negative_reputation"].get("results"))]
    t["negative_reputation"]["visible_results_excerpt"] = " | ".join(reputation_titles)
    t["negative_reputation"]["reputation_terms_in_results"] = [x for x in reputation_titles if re.search(r"scam|complaint|fraud|negative review|bad review", x, re.I)]
    # Visit the two ad transparency surfaces live in a separate reconnaissance pass.
    meta_query = f'"{domain}" OR "{brand}"'
    meta = f"https://www.facebook.com/ads/library/?active_status=all&ad_type=ALL&country=ALL&q={quote_plus(meta_query)}&search_type=keyword_unordered"
    google_ads = f"https://adstransparency.google.com/?region=anywhere&domain={quote_plus(domain)}"
    ad_data = {}
    async with async_playwright() as p:
        browser = await launch_chromium(p)
        context = await browser.new_context(viewport={"width": WIDTH, "height": HEIGHT}, user_agent=USER_AGENT)
        await install_public_network_guard(context)
        try:
            for key, target in (("meta", meta), ("google_transparency", google_ads)):
                page = await context.new_page()
                try:
                    response, final_url, failure = await resilient_goto(page, target, 12000)
                    try: await page.wait_for_function("document.body && document.body.innerText.trim().length > 60", timeout=3500)
                    except Exception: pass
                    body = ""
                    candidates = []
                    if final_url:
                        body = safe_text((await inspect_current_page(page)).get("text"), 10000)
                        candidates = await page.evaluate("""() => [...new Set([...document.querySelectorAll('a[href]')].map(a=>a.href).filter(u=>{
                          if(!/^https?:/i.test(u))return false;try{const h=new URL(u).hostname.toLowerCase().replace(/^www\\./,'');
                            return !['youtube.com','google.com','facebook.com','instagram.com'].some(x=>h===x||h.endsWith('.'+x))&&
                              !h.includes('consent.')&&!h.includes('policies.');}catch(e){return false;}}))]""")
                    ad_data[key] = {"url": final_url or target, "requested_url": target, "http_status": response.status if response else None,
                                    "visible_text_excerpt": body[:4500], "candidate_destinations": as_list(candidates),
                                    "navigation_error": as_dict(failure).get("last_error"), "visible_ad_marker_count": len(re.findall(r"sponsored|active ads?|started running|library id", body, re.I))}
                except Exception as exc:
                    ad_data[key] = {"url": target, "candidate_destinations": [], "error": type(exc).__name__}
                finally:
                    try: await page.close()
                    except Exception: pass
        finally:
            try: await context.close()
            except Exception: pass
            try: await browser.close()
            except Exception: pass
    t["ad_library"] = ad_data
    candidates = list(dict.fromkeys(u for u in (as_list(as_dict(ad_data.get("meta")).get("candidate_destinations")) + as_list(as_dict(ad_data.get("google_transparency")).get("candidate_destinations"))) if not is_ignored_ad_destination(u)))
    visible_ad_marker_count = sum(int(as_dict(ad_data.get(key)).get("visible_ad_marker_count") or 0) for key in ("meta", "google_transparency"))
    t["active_ads_found"] = bool(visible_ad_marker_count > 0 or len(candidates) > 0)
    t["ad_evidence_summary"] = {"visible_ad_marker_count": visible_ad_marker_count,
                                 "candidate_destination_count": len(candidates),
                                 "active_ads_found": t["active_ads_found"]}
    await test_ad_destinations(t, candidates)
    meta_body = safe_text(as_dict(ad_data.get("meta")).get("visible_text_excerpt"), 8000)
    date_snippets = re.findall(r"(?:started running|first shown|started on|start date)\s*(?:on)?\s*[:\-]?\s*(.{0,35})", meta_body, re.I)
    parsed_dates = []
    for snippet in date_snippets:
        match = re.search(r"(20\d{2}-\d{1,2}-\d{1,2}|[A-Za-z]{3,9}\s+\d{1,2},?\s+20\d{2})", snippet)
        if match:
            for fmt in ("%Y-%m-%d", "%B %d %Y", "%b %d %Y"):
                try:
                    dt = datetime.strptime(match.group(1).replace(",", ""), fmt).date()
                    days = (datetime.now(timezone.utc).date()-dt).days
                    parsed_dates.append({"date": dt.isoformat(), "days_running_minimum": max(days,0), "stale_over_90_days": days>=90})
                    break
                except ValueError: pass
    t["ad_fatigue"] = {"date_evidence": date_snippets[:20], "parsed_start_dates": parsed_dates,
                       "stale_creatives": [x for x in parsed_dates if x["stale_over_90_days"]],
                       "months_running_verified": bool(parsed_dates)}


async def probe_funnel_and_contact(t: dict) -> None:
    """Run safe, isolated purchase-path and contact-page probes before verdicts are finalized."""
    origin = t.get("origin", "")
    route_log = []
    async with async_playwright() as p:
        browser = await launch_chromium(p)
        context = await browser.new_context(viewport={"width": WIDTH, "height": HEIGHT}, user_agent=USER_AGENT)
        await install_public_network_guard(context)
        try:
            page = await context.new_page()
            targets = [t.get("store_url") or origin + "/", origin + "/collections/all"]
            if t.get("product_url"):
                targets.append(t["product_url"])
            for target in targets:
                try:
                    response, final_url, failure = await resilient_goto(page, target, 12000)
                    item = {"url": target, "final_url": final_url, "status": response.status if response else None,
                            "error": as_dict(failure).get("last_error") if not final_url else None}
                    route_log.append(item)
                    if final_url and "/products/" in urlparse(final_url).path:
                        try:
                            selects = page.locator("select")
                            for idx in range(min(await selects.count(), 3)):
                                if await selects.nth(idx).locator("option").count() > 1:
                                    await selects.nth(idx).select_option(index=1, timeout=1000)
                                    item["variant_selection"] = "select_changed"; break
                            if not item.get("variant_selection"):
                                radios = page.locator('input[type="radio"][name*="option" i]')
                                for idx in range(min(await radios.count(), 6)):
                                    radio = radios.nth(idx)
                                    if await radio.is_enabled() and not await radio.is_checked():
                                        await radio.check(timeout=1000, force=True)
                                        item["variant_selection"] = "radio_changed"; break
                        except Exception as exc:
                            item["variant_selection"] = "not_available:" + type(exc).__name__
                        try:
                            add = page.locator('product-form button[type="submit"],form[action*="/cart/add"] button[type="submit"],button[name="add"],[data-add-to-cart]').first
                            if await add.count():
                                await add.click(timeout=1600, force=True)
                                item["add_to_cart"] = "clicked_in_isolated_context"
                                try: await page.wait_for_timeout(900)
                                except Exception: pass
                            else:
                                item["add_to_cart"] = "button_not_found"
                        except Exception as exc:
                            item["add_to_cart"] = "not_clicked:" + type(exc).__name__
                except Exception as exc:
                    route_log.append({"url": target, "error": type(exc).__name__})
            for target in (origin + "/cart", origin + "/checkout"):
                try:
                    response, final_url, failure = await resilient_goto(page, target, 12000)
                    item = {"url": target, "final_url": final_url, "status": response.status if response else None,
                            "error": as_dict(failure).get("last_error") if not final_url else None}
                    if final_url:
                        data = await inspect_current_page(page)
                        item["password_field"] = bool(data.get("has_password"))
                        item["payment_text"] = as_list(data.get("payment_text"))
                        item["text_excerpt"] = safe_text(data.get("text"), 1800)
                        if urlparse(final_url).path.rstrip("/") == "/cart":
                            item["discount_input_visible"] = await page.locator('input[name*="discount" i],input[placeholder*="discount" i],input[name*="coupon" i]').count() > 0
                    route_log.append(item)
                except Exception as exc:
                    route_log.append({"url": target, "error": type(exc).__name__})
            t["funnel"] = {"route_log": route_log, "variant_selection_attempted": any(x.get("variant_selection") for x in route_log),
                           "add_to_cart_attempted": any(x.get("add_to_cart") for x in route_log),
                           "discount_input_tested": any("discount_input_visible" in x for x in route_log),
                           "checkout_submission": False}
            failing = next((x for x in route_log if x.get("status") in (404,410,500,502,503,504) or x.get("error")), None)
            t["funnel"]["proof_url"] = (failing or {}).get("final_url") or (failing or {}).get("url") or (t.get("product_url") or origin + "/collections/all")
            contact_url = t.get("contact_url") or origin + "/pages/contact"
            try:
                response, final_url, failure = await resilient_goto(page, contact_url, 12000)
                if not final_url or (response and response.status >= 400):
                    fallback = origin + "/contact"
                    response, final_url, failure = await resilient_goto(page, fallback, 12000)
                data = await inspect_current_page(page) if final_url else {}
                text_value = safe_text(data.get("text"), 7500)
                t["contact"] = {"url": final_url or contact_url, "http_status": response.status if response else None,
                    "required_field_count": sum(1 for form in as_list(data.get("forms")) for field in as_list(as_dict(form).get("fields")) if as_dict(field).get("required")),
                    "form_count": len(as_list(data.get("forms"))),
                    "live_chat_widget": bool(as_list(data.get("chat_widgets"))) or bool(re.search(r"live chat|chat with us|message us|chat now", text_value, re.I)),
                    "auto_reply_confirmation_visible": bool(re.search(r"thank you|we.ve received|message sent|we will get back", text_value, re.I)),
                    "form_submitted": False, "navigation_error": as_dict(failure).get("last_error")}
                t["contact_url"] = final_url or contact_url
            except Exception as exc:
                t["contact"] = {"url": contact_url, "error": type(exc).__name__, "form_count": 0, "required_field_count": 0,
                                 "live_chat_widget": False, "auto_reply_confirmation_visible": False, "form_submitted": False}
        finally:
            try: await context.close()
            except Exception: pass
            try: await browser.close()
            except Exception: pass


async def collect_secondary(t: dict) -> None:
    await asyncio.gather(check_internal_links(t), check_robots(t), return_exceptions=False)
    await probe_funnel_and_contact(t)
    await crawl_social_profiles(t)
    await collect_ad_and_search_evidence(t)
    classify_scripts(t)
    detect_email_and_contact(t)
    home = as_dict(as_dict(t.get("pages")).get("homepage"))
    h1 = as_list(home.get("h1"))
    cta = as_dict(home.get("cta"))
    t["value_proposition"] = {"h1": h1[0] if h1 else None, "cta": cta,
                              "headline_above_fold": bool(h1),
                              "cta_above_fold": cta.get("above_fold"),
                              "understood_offer_verified": False,
                              "note": "The H1 and visible CTA are recorded as evidence; immediate comprehension is a qualitative judgement."}
    pages = as_dict(t.get("pages"))
    title_rows = []
    for name in ("homepage", "collection", "product"):
        obj = as_dict(pages.get(name))
        title_rows.append({"page": name, "url": as_dict(t.get("visited_urls")).get(name),
                           "title": safe_text(obj.get("title"), 250),
                           "h1": safe_text((as_list(obj.get("h1")) or [""])[0], 250)})
    duplicate_groups: list[str] = []
    near_duplicate_groups: list[dict] = []
    for field in ("title", "h1"):
        normalized: dict[str, list[str]] = {}
        values = []
        for row in title_rows:
            value = re.sub(r"[^a-z0-9]+", " ", str(row.get(field, "")).lower()).strip()
            if value:
                normalized.setdefault(value, []).append(row["page"])
                values.append((row["page"], value))
        duplicate_groups.extend([f"{field}:{','.join(items)}" for items in normalized.values() if len(items) > 1])
        for i, (left_page, left) in enumerate(values):
            for right_page, right in values[i+1:]:
                similarity = difflib.SequenceMatcher(None, left, right).ratio()
                left_tokens, right_tokens = set(left.split()), set(right.split())
                overlap = len(left_tokens & right_tokens) / max(1, len(left_tokens | right_tokens))
                if left_page != right_page and (similarity >= 0.82 or overlap >= 0.8) and left != right:
                    near_duplicate_groups.append({"field": field, "pages": [left_page, right_page],
                                                   "similarity": round(max(similarity, overlap), 3)})
    duplicate_proof = next((row.get("url") for row in title_rows if row.get("url") and any(row.get("page") in group for group in duplicate_groups)), None)
    t["seo_comparison"] = {"pages": title_rows, "duplicate_exact_titles_or_h1": duplicate_groups,
                            "near_duplicate_titles_or_h1": near_duplicate_groups,
                            "duplicate_proof_url": duplicate_proof,
                            "cannibalization_risk": bool(duplicate_groups or near_duplicate_groups)}
    checkout = as_dict(pages.get("checkout"))
    cart = as_dict(pages.get("cart"))
    pay_text = " ".join(as_list(checkout.get("payment_text"))) + " " + safe_text(checkout.get("text"), 4000)
    payment_brands = {name: name.lower() in pay_text.lower() for name in ("Apple Pay", "PayPal", "Google Pay", "Klarna", "Shop Pay")}
    t["checkout"] = {"cart_http_status": as_dict(t.get("navigation_status")).get("cart"),
                     "checkout_http_status": as_dict(t.get("navigation_status")).get("checkout"),
                     "forced_account_password_field": bool(checkout.get("has_password")),
                     "login_wall_text": bool(re.search(r"sign in to continue|log in to continue|create an account to continue", safe_text(checkout.get("text"), 5000), re.I)),
                     "shipping_fee_visible": bool(re.search(r"shipping.{0,30}(\$|€|£|\d)|delivery.{0,30}(\$|€|£|\d)", pay_text, re.I)),
                     "express_payment_gateways": payment_brands,
                     "cart_discount_input_visible": any("discount" in (str(as_dict(x).get("name", "")) + str(as_dict(x).get("placeholder", ""))).lower()
                                                          for form in as_list(cart.get("forms")) for x in as_list(as_dict(form).get("fields"))),
                     "payment_or_checkout_submitted": False,
                     "note": "Shipping and express-payment visibility can be restricted until checkout details are entered; no personal or payment data was submitted."}


# ---------------------------------------------------------------------------
# The complete 20-check plan and three-bucket grouping.
# ---------------------------------------------------------------------------
def build_stops(t: dict) -> list[dict]:
    origin, brand = t["origin"], t.get("brand_name") or t["host"]
    if t.get("store_password_locked"):
        home = t.get("password_wall_url") or t.get("store_url") or origin
        note = ("The storefront is currently locked behind a password wall, so paid traffic and search crawlers "
                "cannot reach any products yet. Check pre-launch email capture, public search visibility, and "
                "social footprint before removing the password.")
        checks = [
            {"check_id": 14, "name": "Pre-launch email capture", "status": "RISK", "bucket": "High-Impact Fixes",
             "plain_finding": "The storefront is password-locked; public visitors cannot verify the pre-launch email capture experience.",
             "why_it_matters": "A visible signup page can collect interested visitors before the product catalog launches."},
            {"check_id": 11, "name": "Public search and social footprint", "status": "RISK", "bucket": "Long-Term Growth",
             "plain_finding": "The password wall prevents public crawlers and shoppers from reaching product pages.",
             "why_it_matters": "Search visibility and public product discovery can only be assessed after the storefront is accessible."},
            {"check_id": 1, "name": "Pre-launch executive action summary", "status": "RISK", "bucket": "Immediate Cash Stops",
             "plain_finding": note,
             "why_it_matters": "Launching the public storefront is the prerequisite for validating product pages, paid traffic destinations, and checkout."},
        ]
        t["checks"] = checks
        t["three_buckets"] = {"Immediate Cash Stops": ["password_wall_summary"],
                               "High-Impact Fixes": ["password_wall_prelaunch"],
                               "Long-Term Growth": ["password_wall_footprint"]}
        return [
            {"stop_id": "password_wall_prelaunch", "check": 14, "pillar": 4,
             "bucket": "High-Impact Fixes", "target_url": home, "selector": "body",
             "pointer_label": "Live storefront password lock wall + pre-launch email capture check",
             "action": "password_wall", "check_data": checks[0]},
            {"stop_id": "password_wall_footprint", "check": 11, "pillar": 3,
             "bucket": "Long-Term Growth", "target_url": "https://html.duckduckgo.com/html/?q=" + quote_plus(domain_anchored_query(t.get("host", ""), brand, "site:indexed products social profiles")),
             "selector": "body", "pointer_label": "Public search and social footprint readiness",
             "action": "public_footprint_readiness", "check_data": checks[1]},
            {"stop_id": "final_summary", "check": 1, "pillar": 1,
             "bucket": "Immediate Cash Stops", "target_url": home, "selector": "body",
             "pointer_label": "Pre-launch executive action summary + QR code",
             "action": "final_summary", "check_data": checks[2]},
        ]
    domain = t["host"]
    q1 = quote_plus(domain_anchored_query(domain, brand, "free OR jobs OR login OR refund"))
    qlocal = quote_plus(domain_anchored_query(domain, brand, "hours OR address OR reviews"))
    qghost = quote_plus(domain_anchored_query(domain, brand, "site:instagram.com OR site:tiktok.com"))
    qbuyer = quote_plus(domain_anchored_query(domain, brand, 'site:instagram.com OR site:tiktok.com (price OR "how much" OR link OR buy OR pris OR kjøpe)'))
    qreputation = quote_plus(domain_anchored_query(domain, brand, "scam OR reviews OR complaints"))
    meta_query = f'"{domain}" OR "{brand}"'
    meta = f"https://www.facebook.com/ads/library/?active_status=all&ad_type=ALL&country=ALL&q={quote_plus(meta_query)}&search_type=keyword_unordered"
    google_ads = f"https://adstransparency.google.com/?region=anywhere&domain={quote_plus(domain)}"
    home = t["store_url"]
    product = t.get("product_url") or origin + "/collections/all"
    contact = t.get("contact_url") or origin + "/pages/contact"
    active_ads = bool(t.get("active_ads_found"))
    stops = []
    if active_ads:
        stops.extend([
            ("meta_ad_library", 1, 1, meta, "main, body"),
            ("google_ads_transparency", 1, 1, google_ads, "main, body"),
            ("ad_fatigue", 4, 1, meta, "main, body"),
        ])
    else:
        # No active campaigns were visible: show the live product page, not empty ad-library pages.
        stops.append(("missed_paid_growth", 1, 1, product, "main, body"))
    stops.extend([
        ("negative_keywords", 2, 1, as_dict(t.get("negative_keyword_search")).get("url") or "https://html.duckduckgo.com/html/?q=" + q1, "body"),
        ("retargeting_pixels", 3, 1, product, "main, body"),
        ("desktop_speed", 5, 2, home, "body"),
        ("mobile_speed", 5, 2, home, "body"),
        ("broken_funnel", 6, 2, t.get("funnel", {}).get("proof_url") or origin + "/collections/all", "a[href*=\"/products/\"], main"),
        ("checkout_friction", 7, 2, origin + "/checkout", "form, main, body"),
        ("value_proposition", 8, 2, home, "h1"),
        ("keyword_cannibalization", 9, 3, origin + "/collections/all", "h1, main, body"),
        ("dead_content", 10, 3, origin + "/blogs", "main, footer"),
        # Keep crawler diagnostics on the live product page; never film raw robots.txt.
        ("crawl_blocks", 11, 3, product, "main, body"),
        ("local_seo", 12, 3, as_dict(t.get("local_seo")).get("url") or "https://html.duckduckgo.com/html/?q=" + qlocal, "body"),
        ("missing_automations", 13, 4, home, "form, footer"),
        ("newsletter_list", 14, 4, home, "input[type=email], footer"),
        ("slow_lead_response", 15, 4, contact, "form"),
        ("redundant_saas", 16, 5, home, "footer, main, body"),
        ("heavy_scripts", 17, 5, product, "main, body"),
        ("ghost_handles_search", 18, 6, as_dict(t.get("ghost_handles_search")).get("url") or "https://html.duckduckgo.com/html/?q=" + qghost, "body"),
        ("buyer_intent_search", 19, 6, as_dict(t.get("buyer_intent_search")).get("url") or "https://html.duckduckgo.com/html/?q=" + qbuyer, "body"),
        ("negative_reputation", 20, 6, as_dict(t.get("negative_reputation")).get("url") or "https://html.duckduckgo.com/html/?q=" + qreputation, "body"),
    ])
    output = []
    unique_profiles = []
    for raw in as_list(t.get("social_links")):
        try:
            parsed = urlparse(str(raw))
            h = (parsed.hostname or "").lower().removeprefix("www.")
            if parsed.scheme not in ("http", "https") or not any(h == x or h.endswith("." + x) for x in BIO_HOSTS):
                continue
            url = f"{parsed.scheme}://{parsed.netloc}{parsed.path}".rstrip("/")
            if url not in unique_profiles:
                unique_profiles.append(url)
        except Exception:
            continue
    t["social_linked_profiles"] = unique_profiles
    profile_stops = [{"stop_id": f"social_profile_{index:02d}", "check": 18, "pillar": 6,
                      "bucket": CHECKS[18][2], "target_url": profile, "selector": "main, body",
                      "pointer_label": CHECKS[18][1], "action": "social_profile", "profile_index": index}
                     for index, profile in enumerate(unique_profiles, 1)]
    for stop_id, check_id, pillar, target, selector in stops:
        action = "retargeting_pixels" if stop_id == "missed_paid_growth" else stop_id
        output.append({"stop_id": stop_id, "check": check_id, "pillar": pillar,
                       "bucket": CHECKS[check_id][2], "target_url": target,
                       "selector": selector, "pointer_label": CHECKS[check_id][1], "action": action})
        if stop_id == "ghost_handles_search":
            output.extend(profile_stops)
    checks_by_id = {int(as_dict(x).get("check_id", 0)): as_dict(x) for x in as_list(t.get("checks"))}
    severity = {"FAIL": 0, "RISK": 1, "PASS": 2}
    for item in output:
        check_data = checks_by_id.get(int(item.get("check", 0)), {})
        item["check_data"] = check_data
        if item.get("stop_id") in ("dead_content", "broken_funnel", "slow_lead_response"):
            item["target_url"] = str(check_data.get("proof_url") or item.get("target_url") or home)
        if item.get("stop_id") == "broken_funnel" and t.get("storefront_template_errors"):
            first_error = as_dict(t["storefront_template_errors"][0])
            item["target_url"] = str(first_error.get("url") or item.get("target_url") or home)
            item["selector"] = '[data-forensic-template-error="true"]' 
        item["pointer_label"] = safe_text(check_data.get("plain_finding") or item.get("pointer_label"), 220)
        item["selector"] = item.get("selector") or "main, body"
    for index, destination in enumerate([x for x in as_list(t.get("ad_destination_tests")) if x.get("dead") or x.get("sold_out_text")], 1):
        destination_url = str(destination.get("url") or destination.get("final_url") or "")
        if destination_url and is_public_host(host_of(destination_url)) and checks_by_id.get(1, {}).get("status") != "PASS":
            output.append({"stop_id": f"ad_destination_{index:02d}", "check": 1, "pillar": 1,
                "bucket": CHECKS[1][2], "target_url": destination_url, "selector": "main, h1, body",
                "pointer_label": "Unavailable advertised product", "action": "ad_destination",
                "check_data": checks_by_id.get(1, {})})
    for index, broken_link in enumerate([x for x in as_list(t.get("social_outbound_tests")) if x.get("broken")], 1):
        source, destination = str(broken_link.get("source_profile") or ""), str(broken_link.get("url") or "")
        if source:
            output.append({"stop_id": f"social_source_broken_{index:02d}", "check": 18, "pillar": 6,
                "bucket": CHECKS[18][2], "target_url": source, "selector": "a[href], main, body",
                "pointer_label": "Broken social bio link source", "action": "social_profile", "check_data": checks_by_id.get(18, {})})
        if destination and is_public_host(host_of(destination)):
            output.append({"stop_id": f"social_destination_broken_{index:02d}", "check": 18, "pillar": 6,
                "bucket": CHECKS[18][2], "target_url": destination, "selector": "main, body",
                "pointer_label": "Broken social destination", "action": "social_destination",
                "check_data": checks_by_id.get(18, {}), "source_profile": source})
    template_error = next(iter(as_list(t.get("storefront_template_errors"))), None)
    for item in output:
        if not item.get("check_data"):
            item["check_data"] = checks_by_id.get(int(item.get("check", 0)), {})
        if template_error and item.get("stop_id") == "broken_funnel":
            item["target_url"] = str(template_error.get("url") or home)
            item["selector"] = '[data-forensic-template-error="true"]'
    output = [item for item in output if str(as_dict(item.get("check_data")).get("status", "RISK")).upper() != "PASS"]
    output.sort(key=lambda item: (severity.get(str(as_dict(item.get("check_data")).get("status", "RISK")).upper(), 1),
                                  int(item.get("check", 99)), int(item.get("profile_index", 0))))
    # Always finish with a visual executive summary, including the three action buckets and QR booking link.
    priority = [x for x in as_list(t.get("checks")) if str(x.get("status", "")).upper() in ("FAIL", "RISK")]
    priority.sort(key=lambda x: (severity.get(str(x.get("status", "RISK")).upper(), 1), int(x.get("check_id", 99))))
    summary_check = int(priority[0].get("check_id", 1)) if priority else 1
    output.append({"stop_id": "final_summary", "check": summary_check, "pillar": CHECKS[summary_check][0],
                   "bucket": CHECKS[summary_check][2], "target_url": home, "selector": "body",
                   "pointer_label": "Executive revenue leak summary", "action": "final_summary",
                   "check_data": checks_by_id.get(summary_check, {})})
    return output

CHECK_NARRATION_OPENERS = {
    1: "First, the paid-growth picture is worth checking: ",
    2: "Next, let's separate useful searches from irrelevant traffic: ",
    3: "On measurement, the important detail is this: ",
    4: "Turning to campaign freshness, here's what stands out: ",
    5: "For site speed, the observed result is: ",
    6: "At the buying-journey stage, this is the key issue: ",
    7: "Before a customer pays, one point deserves attention: ",
    8: "Looking at the first impression, the evidence shows: ",
    9: "For organic discovery, the relevant finding is: ",
    10: "On the content side, here's what the review found: ",
    11: "Crawler access is another important foundation: ",
    12: "For local trust signals, the current picture is: ",
    13: "After a visitor shows interest, follow-up matters: ",
    14: "For building an audience before launch, note this: ",
    15: "When shoppers need help, this is what we observed: ",
    16: "Looking at the store's software stack, the finding is: ",
    17: "The storefront's third-party scripts also tell us: ",
    18: "Across social discovery, the evidence points to: ",
    19: "For shoppers researching a purchase, this is relevant: ",
    20: "Finally, on public reputation, the review found: ",
}


def fallback_narration(lang: str, stop: dict) -> str:
    """Speak the exact same evidence strings shown in the forensic HUD."""
    if stop.get("action") == "final_summary":
        closing = {
            "en": "We found practical opportunities to recover sales. Start with the three highest priorities, then book a strategy session so we can plan the fixes around your store.",
            "es": "Hemos encontrado oportunidades prácticas para recuperar ventas. Empieza por las tres prioridades principales y reserva una sesión estratégica para planificar las mejoras de tu tienda.",
            "fr": "Nous avons identifié des pistes concrètes pour récupérer des ventes. Commencez par les trois priorités et réservez une session stratégique pour planifier les améliorations.",
            "de": "Wir haben konkrete Chancen zur Umsatzsteigerung gefunden. Beginnen Sie mit den drei wichtigsten Punkten und buchen Sie ein Strategiegespräch, um die Verbesserungen zu planen.",
            "pt": "Encontrámos oportunidades práticas para recuperar vendas. Comece pelas três prioridades e agende uma sessão estratégica para planear as melhorias da sua loja.",
            "nb": "Vi har funnet konkrete muligheter for å hente tilbake salg. Start med de tre viktigste punktene, og bestill en strategisamtale for å planlegge forbedringene.",
            "zh": "我们发现了切实可行的销售提升机会。请先处理最重要的三个问题，然后预约策略会议，共同制定适合您商店的改进计划。",
            "ja": "売上を取り戻すための具体的な改善点が見つかりました。優先度の高い三つから着手し、戦略相談を予約して改善計画を立てましょう。",
            "ko": "매출을 회복할 수 있는 실질적인 개선 기회를 찾았습니다. 가장 중요한 세 가지부터 시작하고 전략 상담을 예약해 개선 계획을 세워보세요.",
        }
        return closing.get(lang_key(lang), closing["en"])
    check = as_dict(stop.get("check_data"))
    finding = str(check.get("plain_finding") or check.get("evidence") or "The sampled storefront presented an opportunity to improve the buying journey.").strip()
    impact = str(check.get("why_it_matters") or "Reviewing this point can help make the customer journey clearer and easier to complete.").strip()
    # Per-stop opener is assigned before narration generation; repeated profile scenes
    # receive distinct variants even when they belong to the same numbered check.
    lead = str(stop.get("narration_opener") or CHECK_NARRATION_OPENERS.get(
        int(stop.get("check", 1)), "One more point from the review is: "))
    narration = lead + finding
    if narration and narration[-1] not in ".!?。！？؟":
        narration += "."
    narration += " " + impact
    if narration and narration[-1] not in ".!?。！？؟":
        narration += "."
    return narration


def gemini_text(payload: Any) -> str:
    candidates = as_list(as_dict(payload).get("candidates"))
    if not candidates:
        return ""
    parts = as_list(as_dict(as_dict(candidates[0]).get("content")).get("parts"))
    return "".join(str(as_dict(part).get("text", "")) for part in parts).strip()


def narration_units(value: str, lang: str) -> int:
    if lang in ("zh", "ja", "ko"):
        return len(re.findall(r"[\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af]", value))
    return len(re.findall(r"[\w’'-]+", value, re.UNICODE))


def is_complete_narration(value: str, lang: str) -> bool:
    text_value = safe_text(value, 1000).strip()
    if not text_value or not re.search(r"[.!?。！？؟]$", text_value):
        return False
    units = narration_units(text_value, lang)
    return 35 <= units <= 75 if lang in ("zh", "ja", "ko") else 18 <= units <= 32


def generate_narration(t: dict, stops: list[dict]) -> list[dict]:
    lang = lang_key(t.get("detected_lang", "en"))
    lang_name = LANGUAGES.get(lang, LANGUAGES["en"])[0]
    seen_checks = {}
    opener_variants = {
        18: ["Across social discovery, the evidence points to: ", "On the linked-profile side, here's what appeared: ",
             "For this next social profile, the result is: ", "Checking another public profile, we found: "]
    }
    for stop in stops:
        check_id = int(stop.get("check", 1))
        occurrence = seen_checks.get(check_id, 0)
        seen_checks[check_id] = occurrence + 1
        variants = opener_variants.get(check_id)
        stop["narration_opener"] = (variants[occurrence % len(variants)] if variants else
                                    CHECK_NARRATION_OPENERS.get(check_id, "One more point from the review is: "))
    brief = [{"stop_id": x["stop_id"], "check": x["check"], "opener": x.get("narration_opener"), "pillar": x["pillar"],
              "pillar_name": PILLARS[x["pillar"]], "check_name": CHECKS[x["check"]][1],
              "bucket": x["bucket"], "url": x["target_url"], "status": as_dict(x.get("check_data")).get("status"),
              "finding": as_dict(x.get("check_data")).get("plain_finding"),
              "why_it_matters": as_dict(x.get("check_data")).get("why_it_matters"),
              "is_final_summary": x.get("action") == "final_summary"} for x in stops]
    prompt = (
        "Create valid JSON with exactly two keys: buckets and scenes. The three buckets are Immediate Cash Stops, "
        "High-Impact Fixes, and Long-Term Growth; localize every heading into " + lang_name + ". "
        "Return one scene for each supplied stop in the same order, with stop_id, bucket, narration, hud_check, "
        "pointer_label, finding, and why_it_matters. Use varied, conversational consultant language; do not repeat "
        "a numbered-check opener or robotic 'this matters because' formula. Every non-summary check has a unique "
        "natural transition opener based on its check number; do not reuse the previous scene's opening phrase. "
        "Connect scenes naturally. "
        "Each non-summary narration MUST begin with that stop's exact supplied opener string; no two adjacent scenes may share an opener. "
        "Each narration must be one or two complete grammatical sentences ending with proper punctuation. Never cut a sentence to fit a timer. "
        "The supplied finding and why_it_matters strings are the single source of truth: include both strings verbatim in narration, "
        "and return them unchanged in finding and why_it_matters. Do not translate, paraphrase, shorten, or contradict them. "
        "Every scene must use the storefront language for any connective wording. Avoid developer jargon, code syntax, raw field names, booleans, "
        "HTTP status notation, and unverified claims. Use plain business-owner language. Mention only supplied evidence. "
        "For the final_summary scene, narrate a concise closing invitation to book a strategy session and explain "
        "that the three priority fixes are based on the confirmed findings. Keep exact stop_id values. No Markdown fences.\n"
        "STOREFRONT LANGUAGE: " + lang_name + "\nEVIDENCE: " + json.dumps({"brand": t.get("brand_name"),
        "host": t.get("host"), "active_ads_found": t.get("active_ads_found"), "checks": t.get("checks")},
        ensure_ascii=False, default=str)[:10000] + "\nSTOPS: " + json.dumps(brief, ensure_ascii=False)[:22000]
    )
    errors = []
    if GEMINI_KEY:
        try:
            with httpx.Client(timeout=httpx.Timeout(45, connect=12), headers=HTTP_HEADERS) as client:
                for model in (GEMINI_MODEL, GEMINI_MODEL_FALLBACK, GEMINI_MODEL_LAST_RESORT):
                    endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
                    try:
                        response = client.post(endpoint, params={"key": GEMINI_KEY}, json={
                            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.45,
                                                 "maxOutputTokens": max(6000, len(stops) * 220)},
                        })
                        if response.status_code >= 400:
                            errors.append(f"{model}: HTTP {response.status_code}")
                            continue
                        raw = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", gemini_text(response.json()), flags=re.I)
                        payload = as_dict(json.loads(raw))
                        generated = as_list(payload.get("scenes"))
                        bucket_payload = payload.get("buckets")
                        bucket_count = len(bucket_payload) if isinstance(bucket_payload, (list, dict)) else 0
                        by_id = {str(as_dict(x).get("stop_id")): as_dict(x) for x in generated}
                        if bucket_count == 3 and all(stop["stop_id"] in by_id for stop in stops):
                            out = []
                            for stop in stops:
                                row = by_id[stop["stop_id"]]
                                check_data = as_dict(stop.get("check_data"))
                                canonical_finding = str(check_data.get("plain_finding") or check_data.get("evidence") or "").strip()
                                canonical_impact = str(check_data.get("why_it_matters") or "").strip()
                                narration = safe_text(row.get("narration"), 3000).strip()
                                exact_evidence_present = bool(canonical_finding and canonical_finding in narration and
                                                              (not canonical_impact or canonical_impact in narration))
                                expected_opener = str(stop.get("narration_opener") or "")
                                distinct_opener_present = (stop.get("action") == "final_summary" or
                                                           (expected_opener and narration.startswith(expected_opener)))
                                complete_sentence = bool(narration and re.search(r"[.!?。！？؟]$", narration))
                                if not exact_evidence_present or not distinct_opener_present or not complete_sentence:
                                    narration = fallback_narration(lang, stop)
                                copy = dict(stop)
                                copy.update({"spoken_narration": narration,
                                             "localized_finding": canonical_finding,
                                             "localized_impact": canonical_impact,
                                             "localized_check": safe_text(row.get("hud_check"), 160) or CHECK_LOCAL.get(lang, CHECK_LOCAL["en"])[stop["check"] - 1],
                                             "pointer_label": safe_text(row.get("pointer_label"), 180) or CHECK_LOCAL.get(lang, CHECK_LOCAL["en"])[stop["check"] - 1],
                                             "localized_bucket": safe_text(row.get("bucket"), 100)})
                                out.append(copy)
                            t["narration_source"] = model
                            t["narration_bucket_headings"] = payload.get("buckets")
                            t["three_buckets"] = {name: [x["stop_id"] for x in out if x.get("bucket") == name]
                                                   for name in ("Immediate Cash Stops", "High-Impact Fixes", "Long-Term Growth")}
                            return out
                        errors.append(f"{model}: incomplete scene set")
                    except Exception as exc:
                        errors.append(f"{model}: {type(exc).__name__}")
        except Exception as exc:
            errors.append("Gemini client: " + type(exc).__name__)
    t["narration_error"] = "; ".join(errors)[:1000]
    t["narration_source"] = "localized evidence-based fallback"
    out = []
    for stop in stops:
        copy = dict(stop)
        narration = fallback_narration(lang, stop)
        check_data = as_dict(stop.get("check_data"))
        copy["spoken_narration"] = narration
        copy["localized_finding"] = str(check_data.get("plain_finding") or check_data.get("evidence") or "")
        copy["localized_impact"] = str(check_data.get("why_it_matters") or "")
        copy["localized_check"] = CHECK_LOCAL.get(lang, CHECK_LOCAL["en"])[stop["check"] - 1]
        copy["pointer_label"] = copy["localized_check"]
        copy["localized_bucket"] = BUCKET_LOCAL.get(lang, BUCKET_LOCAL["en"])[
            {"Immediate Cash Stops": 0, "High-Impact Fixes": 1, "Long-Term Growth": 2}.get(stop["bucket"], 0)]
        out.append(copy)
    t["three_buckets"] = {"Immediate Cash Stops": [x["stop_id"] for x in out if x["bucket"] == "Immediate Cash Stops"],
                           "High-Impact Fixes": [x["stop_id"] for x in out if x["bucket"] == "High-Impact Fixes"],
                           "Long-Term Growth": [x["stop_id"] for x in out if x["bucket"] == "Long-Term Growth"]}
    return out


# ---------------------------------------------------------------------------
# Live check execution and report evidence.
# ---------------------------------------------------------------------------
def check_result(check_id: int, status: str, evidence: str, **extra) -> dict:
    normalized = str(status or "RISK").upper()
    if normalized not in ("FAIL", "RISK", "PASS"):
        normalized = "RISK"
    return {"check_id": check_id, "name": CHECKS[check_id][1], "pillar": CHECKS[check_id][0],
            "bucket": CHECKS[check_id][2], "status": normalized, "evidence": safe_text(evidence, 1400), **extra}


async def test_ad_destinations(t: dict, urls: list[str]) -> list[dict]:
    unique = list(dict.fromkeys(u for u in urls if isinstance(u, str) and u.startswith(("http://", "https://"))
                                and not is_ignored_ad_destination(u)))
    output = []
    async with httpx.AsyncClient(follow_redirects=False, timeout=12, headers=HTTP_HEADERS) as client:
        for url in unique:
            try:
                if not is_public_host(host_of(url)):
                    output.append({"url": url[:700], "status": None, "dead": False,
                                   "sold_out_text": False, "error": "non_public_destination_rejected"})
                    continue
                response, final_url, error = await safe_http_get(client, url)
                if response is None:
                    output.append({"url": url[:700], "status": None, "dead": False,
                                   "sold_out_text": False, "error": error or "request_failed"})
                    continue
                body = response.text[:250000].lower()
                sold = any(term in body for term in ("sold out", "out of stock", "currently unavailable", "unavailable"))
                output.append({"url": url[:700], "status": response.status_code,
                               "dead": response.status_code in (404, 410), "sold_out_text": sold,
                               "final_url": str(final_url)[:700], "error": error})
            except Exception as exc:
                output.append({"url": url[:700], "status": None, "dead": False,
                               "sold_out_text": False, "error": type(exc).__name__})
    t["ad_destination_tests"] = output
    return output


async def execute_recorded_action(page, stop: dict, t: dict) -> dict:
    action = stop["action"]
    result: dict[str, Any] = {}
    origin = t["origin"]

    if action == "password_wall":
        locked_note = ("This storefront is currently locked behind a password wall. Paid traffic and search crawlers "
                       "cannot reach products yet. Confirm the pre-launch email signup is available on the public "
                       "launch page before sending visitors here.")
        await page.evaluate("""message => {
          const id='password-wall-audit-note'; let node=document.getElementById(id);
          if(!node){node=document.createElement('div');node.id=id;document.body.appendChild(node);}
          node.textContent=message; Object.assign(node.style,{position:'fixed',left:'24px',right:'24px',bottom:'24px',zIndex:'2147483646',
          padding:'18px 22px',borderRadius:'14px',background:'#111d31',color:'#fff',font:'600 18px Arial',
          border:'2px solid #e4ad52',boxShadow:'0 8px 30px #0009'});
        }""", locked_note)
        return {"password_locked": True, "message": locked_note, "storefront_checks_skipped": True}

    if action == "public_footprint_readiness":
        return {"password_locked": True,
                "message": "Public product indexing and social-to-product journeys cannot be fully verified until the password wall is removed.",
                "search_query": domain_anchored_query(t.get("host", ""), t.get("brand_name", ""), "indexed products social profiles")}

    if action == "final_summary":
        try:
            await page.evaluate("""() => {
              for (const id of ['__forensic_hud','__forensic_pointer']) { const el=document.getElementById(id); if(el) el.remove(); }
            }""")
        except Exception:
            pass
        checks = [x for x in as_list(t.get("checks")) if str(x.get("status", "")).upper() in ("FAIL", "RISK")]
        checks.sort(key=lambda x: (0 if str(x.get("status")).upper() == "FAIL" else 1, int(x.get("check_id", 99))))
        top_three = checks[:3]
        buckets = {name: [x for x in checks if x.get("bucket") == name]
                   for name in ("Immediate Cash Stops", "High-Impact Fixes", "Long-Term Growth")}
        lang = lang_key(t.get("detected_lang", "en"))
        labels = {
            "en": ("EXECUTIVE REVENUE LEAK SUMMARY", "TOP PRIORITIES FROM AUDIT EVIDENCE", "IMMEDIATE CASH STOPS", "HIGH-IMPACT FIXES", "LONG-TERM GROWTH", "Book a strategy session", "Scan to book with", "Evidence-led growth plan"),
            "es": ("RESUMEN EJECUTIVO DE FUGAS DE INGRESOS", "TRES PRIORIDADES DE LA AUDITORÍA", "ACCIONES INMEDIATAS", "MEJORAS DE ALTO IMPACTO", "CRECIMIENTO A LARGO PLAZO", "Reserva una sesión estratégica", "Escanea para reservar con", "Plan de crecimiento basado en evidencia"),
            "fr": ("SYNTHÈSE EXÉCUTIVE DES PERTES DE REVENUS", "TROIS PRIORITÉS ISSUES DE L’AUDIT", "ACTIONS IMMÉDIATES", "AMÉLIORATIONS À FORT IMPACT", "CROISSANCE À LONG TERME", "Réserver une session stratégique", "Scanner pour réserver avec", "Plan de croissance fondé sur les preuves"),
            "de": ("EXECUTIVE-ZUSAMMENFASSUNG DER UMSATZVERLUSTE", "DREI PRIORITÄTEN AUS DEM AUDIT", "SOFORTMASSNAHMEN", "MASSNAHMEN MIT HOHER WIRKUNG", "LANGFRISTIGES WACHSTUM", "Strategiegespräch buchen", "Scannen und buchen bei", "Evidenzbasierter Wachstumsplan"),
            "pt": ("RESUMO EXECUTIVO DE PERDAS DE RECEITA", "TRÊS PRIORIDADES DA AUDITORIA", "AÇÕES IMEDIATAS", "MELHORIAS DE ALTO IMPACTO", "CRESCIMENTO A LONGO PRAZO", "Agende uma sessão estratégica", "Escaneie para agendar com", "Plano de crescimento baseado em evidências"),
        }
        labels = labels.get(lang, labels["en"])
        booking_url = AGENCY_BOOKING_URL
        try:
            import qrcode
            qr = qrcode.make(booking_url)
            buffer = io.BytesIO()
            qr.save(buffer, format="PNG")
            qr_src = "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
            result["qr_code_scannable"] = True
        except Exception as exc:
            result["qr_generation_error"] = type(exc).__name__
            qr_src = ""
            # Secondary pure-SVG rendering path when the PNG image backend is unavailable.
            try:
                import qrcode
                from qrcode.image.svg import SvgPathImage
                svg_qr = qrcode.make(booking_url, image_factory=SvgPathImage)
                buffer = io.BytesIO()
                svg_qr.save(buffer)
                svg_bytes = buffer.getvalue()
                qr_src = "data:image/svg+xml;base64," + base64.b64encode(svg_bytes).decode("ascii")
                result["qr_code_scannable"] = True
            except Exception as svg_exc:
                result["qr_svg_generation_error"] = type(svg_exc).__name__
                # Try the dependency-light Segno SVG backend before the visible fallback.
                try:
                    import segno
                    svg_buffer = io.BytesIO()
                    segno.make(booking_url, error="M").save(svg_buffer, kind="svg", scale=5, border=2)
                    qr_src = "data:image/svg+xml;base64," + base64.b64encode(svg_buffer.getvalue()).decode("ascii")
                    result["qr_code_scannable"] = True
                except Exception as segno_exc:
                    result["qr_segno_generation_error"] = type(segno_exc).__name__
                    result["qr_code_scannable"] = False
                    # Keep a visible, actionable fallback rather than an empty QR slot.
                    fallback_svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="160" height="160" viewBox="0 0 160 160">'
                                '<rect width="160" height="160" fill="white"/><rect x="8" y="8" width="144" height="144" fill="none" stroke="#111" stroke-width="4"/>'
                                '<text x="80" y="72" text-anchor="middle" font-family="Arial" font-size="12" fill="#111">SCAN / BOOK</text>'
                                '<text x="80" y="91" text-anchor="middle" font-family="Arial" font-size="8" fill="#111">Open booking link</text></svg>')
                    qr_src = "data:image/svg+xml;base64," + base64.b64encode(fallback_svg.encode("utf-8")).decode("ascii")
        action_items = {
            1: "Launch a measured test campaign only after the product page and tracking are ready.",
            2: "Review search terms weekly and exclude clearly unrelated queries in the ad account.",
            3: "Install and verify retargeting measurement on product and cart journeys.",
            4: "Compare creative age with results before refreshing underperforming ads.",
            5: "Compress large images, remove unnecessary scripts, and retest mobile loading.",
            6: "Repair the failing destination and retest the complete product-to-checkout journey.",
            7: "Offer guest checkout and clearly display trusted express payment choices.",
            8: "Rewrite the first screen around the product benefit and one clear next action.",
            9: "Assign one primary search topic to each important collection or product page.",
            10: "Repair broken links and refresh or remove empty, outdated pages.",
            11: "Review crawler access for product pages and publish complete product information.",
            12: "Publish consistent business details, opening hours, location, and review links.",
            13: "Set up and test welcome and abandoned-cart follow-up sequences.",
            14: "Add useful signup preferences and group subscribers by shopping interest.",
            15: "Set a clear response promise and add an immediate contact confirmation.",
            16: "Audit overlapping subscriptions and keep one tool for each essential job.",
            17: "Remove unused third-party tools and measure the page again.",
            18: "Repair the social bio destination and verify every public profile link.",
            19: "Answer recurring buying questions beside the relevant product and purchase link.",
            20: "Review the specific search results and respond to substantiated customer concerns.",
        }
        def card_items(rows):
            if not rows:
                return '<li>No priority was identified in this category from the public review.</li>'
            return "".join(f'<li><b>{html.escape(str(x.get("name", "Priority")))}</b><span>{html.escape(str(x.get("plain_finding", "")))}</span><span><b>Next action:</b> {html.escape(action_items.get(int(x.get("check_id", 0)), "Review this finding and confirm the best next step."))}</span></li>' for x in rows[:3])
        top_html = card_items(top_three)
        summary_buckets = {name: [x for x in top_three if x.get("bucket") == name]
                           for name in ("Immediate Cash Stops", "High-Impact Fixes", "Long-Term Growth")}
        bucket_html = "<h2>ACTION ROADMAP</h2>" + "".join(f'<section><h3>{html.escape(title)}</h3><ul>{card_items(summary_buckets[bucket])}</ul></section>'
            for bucket, title in (("Immediate Cash Stops", labels[2]), ("High-Impact Fixes", labels[3]), ("Long-Term Growth", labels[4])))
        summary_html = f"""<div id="executive-audit-summary"><style>
        #executive-audit-summary{{position:fixed;inset:0;width:100vw;height:100vh;z-index:2147483647;background:linear-gradient(135deg,#070b13,#111d31);color:#f4f7fb;font-family:Arial,sans-serif;overflow:hidden;padding:18px 24px;display:flex;align-items:center;justify-content:center;box-sizing:border-box}}
        #executive-audit-summary .panel{{width:min(1232px,100%);max-height:100%;overflow:hidden;box-sizing:border-box;border:1px solid #334761;border-radius:18px;background:#0c1422;box-shadow:0 18px 55px #0009;padding:16px 20px}}
        #executive-audit-summary .eyebrow{{color:#56e5b0;font-size:11px;font-weight:700;letter-spacing:1.6px}}
        #executive-audit-summary h1{{font-size:22px;line-height:1.15;margin:6px 0 10px}}#executive-audit-summary h2{{font-size:13px;color:#56e5b0;margin:5px 0}}
        #executive-audit-summary h3{{font-size:12px;color:#dce8f7;margin:5px 0 3px}}
        #executive-audit-summary ul{{padding-left:16px;margin:4px 0}}#executive-audit-summary li{{font-size:12px;line-height:1.2;margin:4px 0;color:#f3f6fa}}
        #executive-audit-summary li span{{display:block;color:#aebbd0;font-size:12px;margin-top:2px;line-height:1.2}}
        #executive-audit-summary .grid{{display:grid;grid-template-columns:1.05fr 1fr;gap:14px;align-items:start}}
        #executive-audit-summary section{{background:#121f32;border:1px solid #263b56;border-radius:11px;padding:8px 10px;margin:4px 0}}
        #executive-audit-summary .qr{{display:flex;align-items:center;gap:12px;margin-top:8px;padding:8px 12px;border-radius:12px;background:#16263b;min-height:84px;box-sizing:border-box}}
        #executive-audit-summary img{{width:76px;height:76px;flex:0 0 76px;object-fit:contain;background:white;padding:4px;border-radius:6px}}
        #executive-audit-summary .cta{{font-size:16px;font-weight:700;color:#56e5b0}}#executive-audit-summary small{{color:#aebbd0;font-size:10px}}
        #executive-audit-summary p{{margin:4px 0;font-size:12px}}
        @media(max-width:760px){{#executive-audit-summary{{padding:8px}}#executive-audit-summary .panel{{padding:10px}}#executive-audit-summary .grid{{grid-template-columns:1fr;gap:6px}}#executive-audit-summary h1{{font-size:18px}}#executive-audit-summary .qr{{margin-top:5px}}}}
        </style><div class="panel"><div class="eyebrow">{html.escape(AGENCY_NAME)}</div><h1>{html.escape(labels[0])}</h1>
        <div class="grid"><section><h2>{html.escape(labels[1])}</h2><ul>{top_html}</ul></section><div>{bucket_html}</div></div>
        <div class="qr">{('<img alt="Booking QR code" src="'+qr_src+'">') if qr_src else ''}<div><div class="cta">{html.escape(labels[5])}</div>
        <p>{html.escape(labels[6])} <b>{html.escape(AGENCY_NAME)}</b></p><small>{html.escape(labels[7])}<br>{html.escape(booking_url)}</small></div></div></div></div>"""
        await page.evaluate("markup => { const old=document.getElementById('executive-audit-summary'); if(old)old.remove(); const wrap=document.createElement('div'); wrap.innerHTML=markup; document.body.appendChild(wrap.firstElementChild); }", summary_html)
        result.update({"summary_rendered": True, "priority_check_ids": [x.get("check_id") for x in top_three],
                       "bucket_counts": {k: len(v) for k, v in buckets.items()}, "booking_url": booking_url,
                       "qr_code_rendered": bool(qr_src),
                       "qr_code_scannable": bool(result.get("qr_code_scannable", False))})
        return result

    async def sample_ad_destination(candidates: list[str]) -> dict:
        for candidate in candidates[:12]:
            try:
                parsed_candidate = urlparse(str(candidate))
                if parsed_candidate.scheme not in ("http", "https") or is_ignored_ad_destination(candidate) or not is_public_host(parsed_candidate.hostname or ""):
                    continue
                response, final_url, failure = await resilient_goto(page, str(candidate), 2200)
                if not final_url:
                    continue
                await install_hud(page, t, stop, t.get("detected_lang", "en"))
                destination_data = await inspect_current_page(page)
                destination_text = safe_text(destination_data.get("text"), 6000).lower()
                return {"requested_url": str(candidate)[:600], "final_url": page.url,
                        "http_status": response.status if response else None,
                        "dead": bool(response and response.status in (404, 410)),
                        "sold_out_text": any(term in destination_text for term in
                                              ("sold out", "out of stock", "currently unavailable", "unavailable")),
                        "page_text_excerpt": destination_text[:1200]}
            except Exception as exc:
                return {"requested_url": str(candidate)[:600], "error": type(exc).__name__}
        return {"tested_on_camera": False, "reason": "No safe public ad destination link was available on the visible page."}

    if action in ("meta_ad_library", "ad_fatigue"):
        data = await inspect_current_page(page)
        body = safe_text(data.get("text"), 12000)
        # Ad destination candidates from live ad-library anchor elements.
        try:
            candidates = await page.evaluate("""() => [...document.querySelectorAll('a[href]')].map(a=>a.href)
              .filter(u=>{if(!/^https?:/i.test(u))return false;try{const h=new URL(u).hostname.toLowerCase().replace(/^www\\./,'');
                return !['youtube.com','google.com','facebook.com','instagram.com'].some(x=>h===x||h.endsWith('.'+x))&&!h.includes('consent.')&&!h.includes('policies.');}catch(e){return false;}})""")
        except Exception:
            candidates = []
        if action == "meta_ad_library":
            ad_markers = len(re.findall(r"sponsored|active ads?|started running|library id", body, re.I))
            t.setdefault("ad_library", {})["meta"] = {"url": page.url, "http_status": stop.get("navigation_status"),
                                                       "visible_text_excerpt": body[:4000],
                                                       "candidate_destinations": candidates,
                                                       "visible_ad_marker_count": ad_markers,
                                                       "active_ad_language": "Visible ad-library text only; account-level export not available."}
            result["candidate_destination_count"] = len(candidates)
            result["visible_ad_marker_count"] = ad_markers
            result["preflight_destination_tests"] = as_list(t.get("ad_destination_tests"))[:8]
        else:
            dates = re.findall(r"(?:started running|first shown|started on|start date)\s*(?:on)?\s*[:\-]?\s*(.{0,35})", body, re.I)
            parsed_dates = []
            for snippet in dates:
                candidate = re.search(r"(20\d{2}-\d{1,2}-\d{1,2}|[A-Za-z]{3,9}\s+\d{1,2},?\s+20\d{2}|\d{1,2}\s+[A-Za-z]{3,9}\s+20\d{2})", snippet)
                if not candidate:
                    continue
                raw_date = candidate.group(1).replace(",", "")
                parsed_date = None
                for fmt in ("%Y-%m-%d", "%B %d %Y", "%b %d %Y", "%d %B %Y", "%d %b %Y"):
                    try:
                        parsed_date = datetime.strptime(raw_date, fmt).date()
                        break
                    except ValueError:
                        continue
                if parsed_date:
                    days = (datetime.now(timezone.utc).date() - parsed_date).days
                    parsed_dates.append({"date": parsed_date.isoformat(), "days_running_minimum": max(0, days),
                                         "stale_over_90_days": days >= 90})
            t["ad_fatigue"] = {"date_evidence": dates[:20], "parsed_start_dates": parsed_dates,
                               "stale_creatives": [x for x in parsed_dates if x["stale_over_90_days"]],
                               "months_running_verified": bool(parsed_dates),
                               "visible_excerpt": body[:2500],
                               "note": "Only explicit visible start dates are used; unchanged creative history cannot be inferred from a single snapshot."}
            result["start_date_snippets"] = dates[:8]
            result["parsed_start_dates"] = parsed_dates
        return result
    if action == "google_ads_transparency":
        data = await inspect_current_page(page)
        body = safe_text(data.get("text"), 10000)
        try:
            candidates = await page.evaluate("""() => [...new Set([...document.querySelectorAll('a[href]')].map(a=>a.href).filter(u=>{
              if(!/^https?:/i.test(u))return false;try{const h=new URL(u).hostname.toLowerCase().replace(/^www\\./,'');
                return !['youtube.com','google.com','facebook.com','instagram.com'].some(x=>h===x||h.endsWith('.'+x))&&
                  !h.includes('consent.')&&!h.includes('policies.');}catch(e){return false;}}))]""")
        except Exception:
            candidates = []
        t.setdefault("ad_library", {})["google_transparency"] = {"url": page.url, "visible_text_excerpt": body[:3500],
                                                                  "candidate_destinations": candidates}
        result["visible_text_characters"] = len(body)
        result["candidate_destination_count"] = len(candidates)
        result["preflight_destination_tests"] = as_list(t.get("ad_destination_tests"))[:8]
        return result
    if action == "ad_destination":
        data = await inspect_current_page(page)
        text_value = safe_text(data.get("text"), 5000)
        return {"destination_url": page.url, "http_status": stop.get("navigation_status"),
                "sold_out_visible": bool(re.search(r"sold out|out of stock|unavailable", text_value, re.I)),
                "page_text_excerpt": text_value[:1600]}
    if action == "negative_keywords":
        data = await inspect_current_page(page)
        body = safe_text(data.get("text"), 10000)
        brand = str(t.get("brand_name", "")).lower()
        lines = [line.strip() for line in body.splitlines() if line.strip()]
        result_lines = [line for line in lines if not any(marker in line.lower() for marker in
                        ("search query", "search results", "duckduckgo", "free or jobs or login or refund"))]
        matched_lines = [line for line in result_lines if re.search(r"\b(free|jobs|login|refund)\b", line, re.I)][:20]
        terms = sorted({term for term in ("free", "jobs", "login", "refund")
                        if any(re.search(r"\b" + term + r"\b", line, re.I) for line in matched_lines)})
        t["negative_keyword_search"] = {"query": page.url, "visible_results_excerpt": body[:4500],
                                        "irrelevant_terms_visible": terms, "matched_result_lines": matched_lines[:12],
                                        "brand_mentioned": brand in " ".join(matched_lines).lower() if brand else None}
        result.update({"irrelevant_terms_visible": terms, "brand_mentioned": t["negative_keyword_search"]["brand_mentioned"]})
        return result
    if action == "retargeting_pixels":
        data = await inspect_current_page(page)
        surface = "product_recording"
        result["coverage"] = as_dict(t.get("network_by_surface"))
        result["pixels_seen"] = as_dict(t.get("pixels"))
        result["note"] = "The report distinguishes requests observed on product/cart surfaces from unobserved requests."
        return result
    if action == "desktop_speed":
        data = await inspect_current_page(page)
        t.setdefault("speed_measurements", {})["desktop"] = as_dict(data.get("navigation_timing"))
        t["speed_measurements"]["desktop"]["legacy_timing"] = as_dict(data.get("legacy_timing"))
        t["speed_measurements"]["desktop"]["navigation_elapsed_ms"] = as_dict(t.get("load_times_ms")).get("homepage")
        milliseconds = (t["speed_measurements"]["desktop"].get("load_event_ms") or
                        t["speed_measurements"]["desktop"].get("navigation_elapsed_ms") or 0)
        speed_words = {"en": ("SLOW", "OK"), "nb": ("TREG", "OK"), "zh": ("较慢", "正常"),
                       "es": ("LENTO", "CORRECTO"), "fr": ("LENT", "CORRECT"), "de": ("LANGSAM", "OK"),
                       "pt": ("LENTO", "OK"), "ar": ("بطيء", "جيد"), "ja": ("遅い", "正常"),
                       "ko": ("느림", "정상"), "sv": ("LÅNGSAM", "OK"), "da": ("LANGSOM", "OK"),
                       "nl": ("TRAAG", "OK"), "it": ("LENTO", "OK"), "pl": ("WOLNO", "OK")}
        slow_word, ok_word = speed_words.get(lang_key(t.get("detected_lang")), speed_words["en"])
        stop["pointer_label"] = f"{slow_word if milliseconds > 4000 else ok_word} · {int(milliseconds)} ms"
        return {"desktop_timing": t["speed_measurements"]["desktop"]}
    if action == "mobile_speed":
        data = await inspect_current_page(page)
        t["mobile_recording_measurement"] = {"viewport": f"{MOBILE_WIDTH}x{MOBILE_HEIGHT}",
            "timing": as_dict(data.get("navigation_timing")), "legacy_timing": as_dict(data.get("legacy_timing")),
            "overflow": data.get("overflow"),
            "scroll_width": data.get("scroll_width"), "inner_width": data.get("inner_width")}
        milliseconds = (as_dict(data.get("legacy_timing")).get("load_ms") or
                        as_dict(data.get("navigation_timing")).get("load_event_ms") or 0)
        speed_words = {"en": ("SLOW MOBILE", "MOBILE OK"), "nb": ("TREG MOBIL", "MOBIL OK"),
                       "zh": ("手机较慢", "手机正常"), "es": ("MÓVIL LENTO", "MÓVIL OK"),
                       "fr": ("MOBILE LENT", "MOBILE OK"), "de": ("MOBIL LANGSAM", "MOBIL OK"),
                       "pt": ("CELULAR LENTO", "CELULAR OK"), "ar": ("الهاتف بطيء", "الهاتف جيد"),
                       "ja": ("モバイル低速", "モバイル正常"), "ko": ("모바일 느림", "모바일 정상"),
                       "sv": ("LÅNGSAM MOBIL", "MOBIL OK"), "da": ("LANGSOM MOBIL", "MOBIL OK"),
                       "nl": ("TRAGE MOBIEL", "MOBIEL OK"), "it": ("MOBILE LENTO", "MOBILE OK"),
                       "pl": ("WOLNY MOBIL", "MOBIL OK")}
        slow_word, ok_word = speed_words.get(lang_key(t.get("detected_lang")), speed_words["en"])
        stop["pointer_label"] = f"{slow_word if milliseconds > 4000 else ok_word} · {int(milliseconds)} ms"
        return t["mobile_recording_measurement"]
    if action == "broken_funnel":
        route_log = []
        paths = [origin + "/", origin + "/collections/all"]
        if t.get("product_url"):
            paths.append(t["product_url"])
        paths += [origin + "/cart", origin + "/checkout"]
        current = page
        for target in paths:
            started = time.monotonic()
            try:
                response, final_url, failure = await resilient_goto(current, target, 6000)
                if final_url:
                    await install_hud(current, t, stop, t.get("detected_lang", "en"))
                route_log.append({"url": target, "final_url": current.url if final_url else None,
                                  "status": response.status if response else None,
                                  "elapsed_ms": round((time.monotonic() - started) * 1000),
                                  "error": as_dict(failure).get("last_error") if not final_url else None})
                if final_url and "/products/" in urlparse(final_url).path:
                    try:
                        selects = current.locator("select")
                        for idx in range(min(await selects.count(), 3)):
                            if await selects.nth(idx).locator("option").count() > 1:
                                await selects.nth(idx).select_option(index=1, timeout=700)
                                route_log[-1]["variant_selection"] = "select_changed"
                                break
                        if not route_log[-1].get("variant_selection"):
                            radios = current.locator('input[type="radio"][name*="option" i]')
                            for idx in range(min(await radios.count(), 6)):
                                radio = radios.nth(idx)
                                if await radio.is_enabled() and not await radio.is_checked():
                                    await radio.check(timeout=700, force=True)
                                    route_log[-1]["variant_selection"] = "radio_changed"
                                    break
                        if not route_log[-1].get("variant_selection"):
                            variant_buttons = current.locator('[data-option-value], [data-variant-id], button[aria-pressed="false"]')
                            if await variant_buttons.count():
                                await variant_buttons.first.click(timeout=700, force=True)
                                route_log[-1]["variant_selection"] = "variant_button_clicked"
                        if not route_log[-1].get("variant_selection"):
                            route_log[-1]["variant_selection"] = "variant_control_not_found"
                    except Exception as exc:
                        route_log[-1]["variant_selection"] = "not_available_or_blocked:" + type(exc).__name__
                    try:
                        add = current.locator('product-form button[type="submit"], form[action*="/cart/add"] button[type="submit"], button[name="add"], [data-add-to-cart]').first
                        if await add.count() == 0:
                            add = current.get_by_text(re.compile(r"add to cart|add to bag|add to basket|añadir al carrito|ajouter au panier|in den warenkorb|lägg i varukorg|legg i handlekurv", re.I)).first
                        await add.click(timeout=1200, force=True)
                        route_log[-1]["add_to_cart"] = "clicked_in_isolated_context"
                    except Exception as exc:
                        route_log[-1]["add_to_cart"] = "not_clicked:" + type(exc).__name__
                if final_url and urlparse(final_url).path.rstrip("/") == "/cart":
                    route_log[-1]["discount_input_visible"] = await current.locator(
                        'input[name*="discount" i],input[placeholder*="discount" i],input[name*="coupon" i],'
                        'input[placeholder*="coupon" i],input[name*="promo" i],input[placeholder*="rabatt" i],'
                        'input[placeholder*="descuento" i],input[name*="discount_code" i]'
                    ).count() > 0
            except Exception as exc:
                route_log.append({"url": target, "error": type(exc).__name__})
        t["funnel"] = {"route_log": route_log, "variant_selection_attempted": any(x.get("variant_selection") for x in route_log),
                       "add_to_cart_attempted": any(x.get("add_to_cart") for x in route_log),
                       "discount_input_tested": any("discount_input_visible" in x for x in route_log),
                       "checkout_submission": False}
        return t["funnel"]
    if action == "checkout_friction":
        data = await inspect_current_page(page)
        text = safe_text(data.get("text"), 9000)
        payment = {name: bool(re.search(re.escape(name), text, re.I)) for name in
                   ("Apple Pay", "PayPal", "Google Pay", "Klarna", "Shop Pay")}
        shipping_snippets = re.findall(r".{0,60}(?:shipping|delivery|freight).{0,80}", text, re.I)
        t["checkout"].update({"recorded_password_field": bool(data.get("has_password")),
                             "recorded_payment_gateways": payment,
                             "recorded_shipping_snippets": shipping_snippets[:10],
                             "recorded_login_wall": bool(re.search(r"sign in to continue|log in to continue|create an account", text, re.I))})
        return t["checkout"]
    if action == "value_proposition":
        data = await inspect_current_page(page)
        t["value_proposition"].update({"recorded_h1": as_list(data.get("h1"))[:3],
                                       "recorded_cta": as_dict(data.get("cta")),
                                       "headline_top": as_list(data.get("h1"))[:1]})
        return t["value_proposition"]
    if action == "keyword_cannibalization":
        # The two comparison routes are live navigations performed in this stop.
        rows = []
        for label, url in (("homepage", t["store_url"]), ("collection", origin + "/collections/all"),
                           ("product", t.get("product_url"))):
            if not url:
                continue
            try:
                response, final_url, _ = await resilient_goto(page, url, 5200)
                if final_url:
                    await install_hud(page, t, stop, t.get("detected_lang", "en"))
                snap = await inspect_current_page(page) if final_url else {}
                rows.append({"page": label, "url": page.url if final_url else url,
                             "status": response.status if response else None,
                             "title": snap.get("title"), "h1": as_list(snap.get("h1"))[:2]})
            except Exception as exc:
                rows.append({"page": label, "error": type(exc).__name__})
        t["seo_comparison"]["recorded_pages"] = rows
        return {"recorded_pages": rows, "duplicate_groups": t["seo_comparison"].get("duplicate_exact_titles_or_h1", [])}
    if action == "dead_content":
        result = {"dead_links": as_list(as_dict(t.get("dead_content")).get("dead_links"))[:15],
                  "empty_collections": as_list(as_dict(t.get("dead_content")).get("empty_collections"))[:10]}
        target = next((x.get("url") for x in result["dead_links"] if x.get("url")), None)
        if target:
            try:
                response, final_url, _ = await resilient_goto(page, target, 5000)
                if final_url:
                    await install_hud(page, t, stop, t.get("detected_lang", "en"))
                result["live_dead_link_check"] = {"url": target, "status": response.status if response else None,
                                                  "rendered_url": page.url if final_url else None}
            except Exception as exc:
                result["live_dead_link_check"] = {"url": target, "error": type(exc).__name__}
        t["dead_content"]["recorded_test"] = result
        return result
    if action == "crawl_blocks":
        data = await inspect_current_page(page)
        t["robots"]["recorded_robots_page"] = {"url": page.url, "text_excerpt": safe_text(data.get("text"), 3000)}
        return t["robots"]
    if action == "local_seo":
        data = await inspect_current_page(page)
        text = safe_text(data.get("text"), 10000)
        lines = [line for line in text.splitlines() if line.strip()]
        result_lines = [line for line in lines if not re.search(r"duckduckgo|search results|search query|hours OR address OR reviews", line, re.I)]
        result_text = " ".join(result_lines)
        signs = {"hours": bool(re.search(r"opening hours|business hours|\bhours\b|åpningstid|öppettider", result_text, re.I)),
                 "address": bool(re.search(r"\b(address|location|street|adresse|dirección)\b", result_text, re.I)),
                 "reviews": bool(re.search(r"reviews?|rating|avis|bewertungen|reseñas", result_text, re.I))}
        t["local_seo"] = {"query": page.url, "visible_excerpt": text[:4500],
                          "result_snippets": result_lines[:20], "signals_in_results": signs}
        return t["local_seo"]
    if action in ("missing_automations", "newsletter_list"):
        data = await inspect_current_page(page)
        if action == "missing_automations":
            return t["email_automation"]
        t["newsletter"]["recorded_forms"] = as_list(data.get("forms"))[:10]
        t["newsletter"]["recorded_scripts"] = as_list(data.get("scripts"))[:120]
        return t["newsletter"]
    if action == "slow_lead_response":
        data = await inspect_current_page(page)
        contact_text = safe_text(data.get("text"), 7500)
        instant_chat = bool(as_list(data.get("chat_widgets"))) or bool(re.search(r"live chat|chat with us|message us|chat now", contact_text, re.I))
        t["contact"] = {"url": page.url, "http_status": stop.get("navigation_status"),
                        "required_field_count": sum(1 for form in as_list(data.get("forms"))
                                                     for field in as_list(as_dict(form).get("fields")) if as_dict(field).get("required")),
                        "form_count": len(as_list(data.get("forms"))), "live_chat_widget": instant_chat,
                        "auto_reply_confirmation_visible": bool(re.search(r"thank you|we.ve received|message sent|we will get back", contact_text, re.I)),
                        "form_submitted": False}
        return t["contact"]
    if action in ("redundant_saas", "heavy_scripts"):
        data = await inspect_current_page(page)
        scripts = as_list(data.get("external_scripts"))
        hosts = sorted({host_of(x) for x in scripts if host_of(x)})
        if action == "redundant_saas":
            t["saas_tools"]["recorded_script_count"] = len(scripts)
            t["saas_tools"]["recorded_hosts"] = hosts
            return t["saas_tools"]
        transfer = await page.evaluate("""() => performance.getEntriesByType('resource').filter(x=>x.initiatorType==='script')
            .reduce((a,x)=>({count:a.count+1,bytes:a.bytes+(x.transferSize||0)}),{count:0,bytes:0})""")
        t["third_party_scripts"].update({"recorded_external_scripts": len(scripts), "recorded_hosts": hosts,
                                         "resource_timing": as_dict(transfer)})
        return t["third_party_scripts"]
    if action == "ghost_handles_search":
        data = await inspect_current_page(page)
        text = safe_text(data.get("text"), 9000)
        t["social_identity"] = {"ghost_search_url": page.url, "search_excerpt": text[:4500],
                                "store_linked_candidates": as_list(t.get("social_linked_profiles")),
                                "search_index_confirms_ownership": False}
        return t["social_identity"]
    if action == "social_destination":
        data = await inspect_current_page(page)
        return {"source_profile": stop.get("source_profile"), "destination_url": page.url,
                "http_status": stop.get("navigation_status"), "page_text_excerpt": safe_text(data.get("text"), 1800)}
    if action == "social_profile":
        data = await inspect_current_page(page)
        text = safe_text(data.get("text"), 12000)
        host = host_of(page.url)
        store_host = host_of(t["store_url"])
        outbound = []
        try:
            outbound = await page.evaluate("""() => [...document.querySelectorAll('a[href]')].map(a=>a.href).slice(0,300)""")
        except Exception:
            pass
        store_bio_link = next((u for u in outbound if host_of(u) == store_host), None)
        if not store_bio_link:
            store_bio_link = next((u for u in outbound if any(host_of(u) == h or host_of(u).endswith("." + h)
                                                               for h in ("linktr.ee", "beacons.ai", "stan.store", "bio.link"))), None)
        intent_lines = [line.strip() for line in text.splitlines() if re.search(
            r"\b(price|how much|link|buy|pris|kjøpe|cena|cuánto|combien|prix|preis|quanto|preço)\b", line, re.I)][:30]
        profile = {"url": page.url, "platform_host": host, "loaded": bool(text),
                   "http_status": stop.get("navigation_status"), "store_bio_link": store_bio_link,
                   "buyer_intent_snippets": intent_lines, "public_text_excerpt": text[:2000]}
        t.setdefault("social_profiles", []).append(profile)
        t.setdefault("social_intent", []).extend(intent_lines)
        return profile
    if action == "buyer_intent_search":
        data = await inspect_current_page(page)
        text = safe_text(data.get("text"), 10000)
        result_lines = [line for line in text.splitlines() if line.strip() and not re.search(r"duckduckgo|search results|price OR|how much OR", line, re.I)]
        terms = [line for line in result_lines if re.search(r"\b(price|how much|link|buy|pris|kjøpe)\b", line, re.I)][:30]
        t["buyer_intent_search"] = {"query": page.url, "results_excerpt": text[:3500], "buyer_intent_result_snippets": terms}
        return t["buyer_intent_search"]
    if action == "negative_reputation":
        data = await inspect_current_page(page)
        text = safe_text(data.get("text"), 12000)
        try:
            result_links = await page.evaluate("""() => [...document.querySelectorAll('a[href]')].filter(a=>a.innerText.trim())
                .map(a=>({title:a.innerText.trim().slice(0,180),url:a.href})).filter(x=>/^https?:/.test(x.url))
                """)
        except Exception:
            result_links = []
        t["negative_reputation"] = {"query": page.url, "visible_results_excerpt": text[:6000],
                                    "result_links": as_list(result_links),
                                    "result_count_visible": len(as_list(result_links)),
                                    "reputation_terms_in_results": [x for x in as_list(result_links)
                                        if re.search(r"scam|review|complaint|fraud", safe_text(as_dict(x).get("title"), 180), re.I)]}
        return t["negative_reputation"]
    return result


def finalize_checks(t: dict) -> None:
    px = as_dict(t.get("pixels"))
    network = as_dict(t.get("network_by_surface"))
    product_cov = as_dict(network.get("product"))
    cart_cov = as_dict(network.get("cart"))
    ad_dest = as_list(t.get("ad_destination_tests"))
    ad_library = as_dict(t.get("ad_library"))
    meta_data = as_dict(ad_library.get("meta"))
    google_data = as_dict(ad_library.get("google_transparency"))
    active_ads = bool(t.get("active_ads_found") or as_dict(t.get("ad_evidence_summary")).get("active_ads_found"))
    fatigue = as_dict(t.get("ad_fatigue"))
    speed = as_dict(as_dict(t.get("speed_measurements")).get("desktop"))
    mobile = as_dict(t.get("mobile"))
    funnel = as_dict(t.get("funnel"))
    checkout = as_dict(t.get("checkout"))
    value = as_dict(t.get("value_proposition"))
    seo = as_dict(t.get("seo_comparison"))
    content = as_dict(t.get("dead_content"))
    robots = as_dict(t.get("robots"))
    local = as_dict(t.get("local_seo"))
    email = as_dict(t.get("email_automation"))
    newsletter = as_dict(t.get("newsletter"))
    contact = as_dict(t.get("contact"))
    saas = as_dict(t.get("saas_tools"))
    heavy = as_dict(t.get("third_party_scripts"))
    socials = as_list(t.get("social_profiles"))
    buyer = as_dict(t.get("buyer_intent_search"))
    reputation = as_dict(t.get("negative_reputation"))
    search_negative = as_dict(t.get("negative_keyword_search"))
    broken = as_list(t.get("broken_responses"))
    dead_ad_count = sum(bool(x.get("dead") or x.get("sold_out_text")) for x in ad_dest)
    template_error = next(iter(as_list(t.get("storefront_template_errors"))), None)
    template_error_text = safe_text(as_dict(template_error).get("text"), 260) if template_error else ""
    missing_retargeting = not any(as_dict(x).get("meta_pixel") for x in (product_cov, cart_cov)) and not any(as_dict(x).get("tiktok_pixel") for x in (product_cov, cart_cov))
    checks = [
        check_result(1, "FAIL" if dead_ad_count else "PASS" if active_ads else "RISK",
                     "No active campaigns were visible in the public ad libraries." if not active_ads else
                     (f"Public ad libraries showed campaign activity, and {dead_ad_count} advertised destinations appeared unavailable." if dead_ad_count else "Public ad-library activity was visible, but campaign performance could not be verified from public pages."),
                     destination_tests=ad_dest[:10], active_ads_found=active_ads),
        check_result(2, "RISK" if search_negative.get("brand_mentioned") and search_negative.get("irrelevant_terms_visible") else
                     "RISK" if not as_list(search_negative.get("results")) else "PASS",
                     "Some visible search results appear to match unrelated searches rather than purchase-ready shoppers." if search_negative.get("irrelevant_terms_visible") else "No clear evidence of irrelevant search traffic was visible in the sampled public results."),
        check_result(3, "FAIL" if missing_retargeting else
                     "RISK" if not all(any(as_dict(x).get(k) for x in (product_cov, cart_cov)) for k in ("meta_pixel", "tiktok_pixel", "google_ads")) else "PASS",
                     "No Meta or TikTok tracking signals were detected on the product or cart pages." if missing_retargeting else "At least one major advertising measurement signal was observed on the product or cart journey."),
        check_result(4, "PASS" if not active_ads else "FAIL" if as_list(fatigue.get("stale_creatives")) else
                     "RISK" if not as_list(fatigue.get("parsed_start_dates")) else "PASS",
                     "No active ads were visible, so creative fatigue is not applicable to the public evidence reviewed." if not active_ads else
                     ("Some visible advertising creatives have been running for more than three months." if as_list(fatigue.get("stale_creatives")) else "Creative age could not be confirmed from the public ad-library snapshot.")),
        check_result(5, "RISK" if not speed else ("FAIL" if (speed.get("load_event_ms") or speed.get("navigation_elapsed_ms") or 0) > 4000 else "PASS"),
                     "The desktop storefront took longer than four seconds to load in the measured visit." if (speed.get("load_event_ms") or speed.get("navigation_elapsed_ms") or 0) > 4000 else "The sampled desktop visit did not show a major loading delay."),
        check_result(6, "FAIL" if template_error or any(x.get("status") in (404, 410, 500, 502, 503, 504) for x in broken) or any(as_dict(x).get("status") in (404, 410, 500, 502, 503, 504) for x in as_list(funnel.get("route_log"))) else "RISK" if not funnel else "PASS",
                     (f"Exposed template code error visible on the live storefront: {template_error_text}" if template_error else
                      "At least one important page in the shopping journey returned an error during the test." if (broken or any(as_dict(x).get("status") in (404,410,500,502,503,504) for x in as_list(funnel.get("route_log")))) else
                      "The sampled product-to-cart journey did not reveal a confirmed broken page.")),
        check_result(7, "FAIL" if checkout.get("forced_account_password_field") or checkout.get("login_wall_text") else "RISK" if not checkout.get("checkout_http_status") or not any(as_dict(checkout.get("express_payment_gateways")).values()) else "PASS",
                     "Checkout appears to require an account or does not clearly present faster payment choices." if checkout.get("forced_account_password_field") or checkout.get("login_wall_text") or not any(as_dict(checkout.get("express_payment_gateways")).values()) else "The public checkout inspection showed at least one faster payment option."),
        check_result(8, "FAIL" if not value.get("h1") or value.get("cta_above_fold") is False else "RISK" if value.get("cta_above_fold") is None else "PASS",
                     "The first screen does not clearly present the main offer and next step." if not value.get("h1") or value.get("cta_above_fold") is False else "The main offer and a primary next step were visible near the top of the page."),
        check_result(9, "FAIL" if seo.get("cannibalization_risk") else "PASS" if seo.get("pages") else "RISK",
                     "Several pages appear to compete for the same search topic." if seo.get("cannibalization_risk") else "The sampled pages did not show confirmed competing titles or headings."),
        check_result(10, "FAIL" if as_list(content.get("dead_links")) else "RISK" if as_list(content.get("empty_collections")) or as_list(content.get("possible_outdated_years")) else "PASS",
                     "Some internal links lead to missing pages or empty collections." if as_list(content.get("dead_links")) or as_list(content.get("empty_collections")) else "The sampled content pages did not show confirmed broken destinations."),
        check_result(11, "FAIL" if any(as_dict(v).get("blocked_all") or as_dict(v).get("has_relevant_disallow") for v in as_dict(robots.get("crawler_access")).values()) or any(as_dict(robots.get("noindex_detected")).values()) else "RISK" if robots.get("http_status") != 200 else "PASS",
                     "Some search or AI discovery crawlers may be blocked from important store pages." if any(as_dict(v).get("blocked_all") or as_dict(v).get("has_relevant_disallow") for v in as_dict(robots.get("crawler_access")).values()) or any(as_dict(robots.get("noindex_detected")).values()) else "No major crawler restriction was confirmed in the sampled product-page checks."),
        check_result(12, "RISK" if not any(as_dict(local.get("signals_in_results")).values()) else "PASS" if as_list(local.get("results")) else "RISK",
                     "Public search results did not clearly surface the store's location, opening hours, and customer review details." if not any(as_dict(local.get("signals_in_results")).values()) else "Some local business details were visible in sampled search results."),
        check_result(13, "RISK" if not email.get("provider_present") else "RISK",
                     "A welcome or abandoned-cart follow-up sequence could not be confirmed from the public storefront."),
        check_result(14, "RISK" if newsletter.get("static_or_unsegmented_risk") or not newsletter.get("forms") else "PASS",
                     "The signup experience does not visibly collect enough preferences to tailor follow-up messages." if newsletter.get("static_or_unsegmented_risk") or not newsletter.get("forms") else "A visible signup path was found on the storefront."),
        check_result(15, "RISK" if not contact.get("live_chat_widget") and not contact.get("auto_reply_confirmation_visible") else "PASS" if contact else "RISK",
                     "Customers may not receive a clear confirmation or immediate help after contacting the store." if not contact.get("live_chat_widget") and not contact.get("auto_reply_confirmation_visible") else "The contact journey showed a visible support or confirmation signal."),
        check_result(16, "RISK" if as_dict(saas.get("overlapping_categories")) else "PASS" if saas else "RISK",
                     "Several store tools may be performing overlapping jobs and adding avoidable cost or complexity." if as_dict(saas.get("overlapping_categories")) else "No clear overlap between store tools was confirmed from the public scripts reviewed."),
        check_result(17, "FAIL" if heavy.get("count", 0) >= 40 else "RISK" if heavy.get("count", 0) >= 25 else "PASS" if heavy else "RISK",
                     "A large number of third-party tools may be slowing down the shopping experience." if heavy.get("count", 0) >= 25 else "The sampled pages did not show an unusually large number of third-party tools."),
        check_result(18, "FAIL" if any(as_dict(x).get("broken") for x in as_list(t.get("social_outbound_tests"))) else "RISK" if not as_list(t.get("social_linked_profiles")) else "PASS",
                     "At least one social profile sends visitors to a broken or incorrect destination." if any(as_dict(x).get("broken") for x in as_list(t.get("social_outbound_tests"))) else "The storefront's visible social profiles did not show a confirmed broken destination."),
        check_result(19, "RISK" if as_list(t.get("social_intent")) or as_list(buyer.get("buyer_intent_result_snippets")) else "PASS" if buyer else "RISK",
                     "Public posts and search snippets contain buying questions that deserve a clearer answer or direct purchase link." if as_list(t.get("social_intent")) or as_list(buyer.get("buyer_intent_result_snippets")) else "No clear unanswered buying question was found in the sampled public results."),
        check_result(20, "RISK" if as_list(reputation.get("reputation_terms_in_results")) else "PASS" if as_list(reputation.get("results")) else "RISK",
                     "Some sampled search results contain reputation-related language that should be reviewed in context." if as_list(reputation.get("reputation_terms_in_results")) else "The sampled reputation search did not surface a confirmed negative result."),
    ]
    proof_map = {
        1: t.get("product_url") or t.get("store_url"),
        2: as_dict(t.get("negative_keyword_search")).get("url") or t.get("store_url"),
        3: t.get("product_url") or t.get("store_url"), 4: meta_data.get("url") or t.get("product_url") or t.get("store_url"),
        5: t.get("store_url"), 6: (as_dict(template_error).get("url") if template_error else None) or as_dict(t.get("funnel")).get("proof_url") or t.get("origin", "") + "/collections/all",
        7: t.get("origin", "") + "/checkout", 8: t.get("store_url"), 9: t.get("origin", "") + "/collections/all",
        10: (as_list(content.get("dead_links")) or [{}])[0].get("url") or t.get("origin", "") + "/blogs",
        11: t.get("product_url") or t.get("store_url"), 12: as_dict(t.get("local_seo")).get("url") or t.get("store_url"),
        13: t.get("store_url"), 14: t.get("store_url"), 15: t.get("contact_url") or t.get("origin", "") + "/pages/contact",
        16: t.get("store_url"), 17: t.get("product_url") or t.get("store_url"),
        18: next((x.get("source_profile") for x in as_list(t.get("social_outbound_tests")) if x.get("broken")), None) or (as_list(t.get("social_linked_profiles")) or [t.get("store_url")])[0],
        19: as_dict(t.get("buyer_intent_search")).get("url") or t.get("store_url"), 20: as_dict(t.get("negative_reputation")).get("url") or t.get("store_url"),
    }
    finding_templates = {
        1: ("No active campaigns were visible in the public ad libraries; this is a missed paid-growth opportunity, not evidence of wasted ad spend." if not active_ads else
            "Public ad libraries showed campaign activity, but some advertised destinations appeared unavailable." if dead_ad_count else
            "Public ad-library activity was visible, but campaign performance could not be verified from public pages."),
        2: "Some sampled search results may attract visitors looking for unrelated information rather than products.",
        3: "No Meta or TikTok tracking signals were detected on the product or cart pages.",
        4: "No active ads were visible, so creative fatigue cannot be assessed from this public review." if not active_ads else "Some visible advertising creatives may have been running for an extended period.",
        5: "The storefront took longer than four seconds to load in the sampled desktop visit." if (speed.get("load_event_ms") or speed.get("navigation_elapsed_ms") or 0) > 4000 else "The sampled desktop visit loaded without a major delay.",
        6: (f"Exposed template code error visible on the live storefront: {template_error_text}" if template_error else
            "At least one important step in the shopping journey returned an error." if checks[5]["status"] == "FAIL" else
            "No confirmed broken shopping step appeared in the sampled journey."),
        7: "Checkout does not clearly offer a fast, low-friction path for every shopper." if not any(as_dict(checkout.get("express_payment_gateways")).values()) else "A faster payment choice was visible in the sampled checkout.",
        8: "The first screen does not clearly explain the main offer and the next step." if not value.get("h1") or value.get("cta_above_fold") is False else "The main offer and next step are visible near the top of the page.",
        9: "Several pages may be competing for the same search topic." if seo.get("cannibalization_risk") else "No clear competing page titles or headings were confirmed.",
        10: "Some internal destinations are missing, empty, or appear out of date." if as_list(content.get("dead_links")) or as_list(content.get("empty_collections")) else "No confirmed dead content destination appeared in the sampled pages.",
        11: "Important product pages may be harder for search and AI shopping assistants to discover." if checks[10]["status"] == "FAIL" else "No major crawler restriction was confirmed on the sampled product page.",
        12: "Public search results do not clearly surface key local business details." if not any(as_dict(local.get("signals_in_results")).values()) else "Some local business information appears in sampled search results.",
        13: "A welcome or abandoned-cart follow-up journey could not be confirmed from public pages.",
        14: "The visible signup journey offers limited signals for tailoring messages to different shoppers." if newsletter.get("static_or_unsegmented_risk") else "A visible signup path was found on the storefront.",
        15: "The contact journey does not clearly promise an immediate response or confirmation." if not contact.get("live_chat_widget") and not contact.get("auto_reply_confirmation_visible") else "A support or confirmation signal was visible in the contact journey.",
        16: "Some store tools may overlap in what they do, creating avoidable cost or complexity." if as_dict(saas.get("overlapping_categories")) else "No clear tool overlap was confirmed from the public scripts reviewed.",
        17: "The storefront loads a large collection of third-party tools." if heavy.get("count", 0) >= 25 else "The sampled pages did not show an unusually large collection of third-party tools.",
        18: ("At least one linked social profile sends visitors to a broken or incorrect destination." if any(as_dict(x).get("broken") for x in as_list(t.get("social_outbound_tests"))) else
             "No social profiles are linked from the storefront." if not as_list(t.get("social_linked_profiles")) else
             "The linked social profiles were checked and no broken redirects were confirmed."),
        19: "Public conversations include buying questions that deserve a clear answer and purchase path." if as_list(t.get("social_intent")) or as_list(buyer.get("buyer_intent_result_snippets")) else "No clear unanswered buying question appeared in the sampled public results.",
        20: "Some sampled search results contain reputation-related language that deserves a closer review." if as_list(reputation.get("reputation_terms_in_results")) else "No confirmed negative reputation result appeared in the sampled search.",
    }
    impact_templates = {
        1: "Without active campaigns, the store may be missing opportunities to reach new buyers; this review does not assume any ad budget is being wasted.",
        2: "Irrelevant visitors are less likely to buy, so paid and organic attention may not turn into qualified product interest.",
        3: "Visitors can browse and leave without creating reliable audiences for relevant follow-up advertising.",
        4: "Creative fatigue is only meaningful when campaigns are active, so no fatigue claim is made when none are visible.",
        5: "Long waits can cause shoppers, especially on phones, to leave before products are fully usable.",
        6: ("Visible storefront template errors can break page content or shopping controls, stopping customers before checkout." if template_error else
            "A broken step can interrupt a ready buyer and prevent an otherwise likely order."),
        7: "Extra effort or uncertainty at payment can make a shopper abandon a nearly completed order.",
        8: "Visitors need to understand the value quickly or they may leave before exploring the products.",
        9: "Competing pages can divide search visibility and make it harder for the right product page to rank.",
        10: "Broken destinations interrupt browsing and can weaken confidence in the store.",
        11: "If discovery systems cannot reach product information, shoppers may not find the store through search or AI recommendations.",
        12: "Nearby shoppers need accurate location, hours, and trust signals before deciding to visit or contact the business.",
        13: "Timely follow-up can bring interested subscribers and cart visitors back while their intent is still high.",
        14: "Relevant messages are more useful to shoppers and can improve the chance of a return visit.",
        15: "A clear response expectation reassures high-intent shoppers that help is available before they choose another seller.",
        16: "Overlapping subscriptions can increase monthly costs and create inconsistent tracking or customer experiences.",
        17: "Too many external tools can delay the page and make product browsing feel less responsive.",
        18: ("A broken bio link can lose a ready-to-buy social visitor before they reach the store." if any(as_dict(x).get("broken") for x in as_list(t.get("social_outbound_tests"))) else
             "Linking social profiles gives followers a direct path to browse products and become customers." if as_list(t.get("social_linked_profiles")) else
             "Without linked social profiles, interested followers have no clear route from the storefront to your social channels."),
        19: "Unanswered questions create hesitation at the exact moment a shopper is considering a purchase.",
        20: "Unaddressed reputation concerns can create doubt before a shopper has seen the product or service.",
    }
    for row in checks:
        cid = int(row["check_id"])
        row["proof_url"] = str(proof_map.get(cid) or t.get("store_url") or "")
        row["secondary_proof_url"] = str(next((x.get("url") for x in as_list(t.get("social_outbound_tests")) if x.get("broken")), "") if cid == 18 else "")
        row["plain_finding"] = finding_templates[cid]
        row["why_it_matters"] = impact_templates[cid]
    t["checks"] = checks
    t["root_cause_chain"] = [x for x in checks if x["status"] in ("FAIL", "RISK")]
    t["three_buckets"] = {name: [x["check_id"] for x in checks if x["bucket"] == name]
                           for name in ("Immediate Cash Stops", "High-Impact Fixes", "Long-Term Growth")}
    fails = sum(x["status"] == "FAIL" for x in checks)
    risks = sum(x["status"] == "RISK" for x in checks)
    if fails >= 6:
        t["verdict"] = "CRITICAL LEAKS DETECTED"
    elif fails >= 3 or risks >= 6:
        t["verdict"] = "SIGNIFICANT GROWTH FRICTION"
    elif fails or risks:
        t["verdict"] = "IMPROVEMENT OPPORTUNITIES"
    else:
        t["verdict"] = "NO MAJOR ISSUES OBSERVED"


# ---------------------------------------------------------------------------
# Audio, subtitles, recording and FFmpeg composition.
# ---------------------------------------------------------------------------
def stamp(seconds: float) -> str:
    ms = max(0, round(seconds * 1000))
    hours, ms = divmod(ms, 3_600_000)
    minutes, ms = divmod(ms, 60_000)
    secs, ms = divmod(ms, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}.{ms:03d}"


def parse_vtt_time(value: str) -> float:
    h, m, rest = value.split(":")
    s, milli = rest.split(".")
    return int(h) * 3600 + int(m) * 60 + int(s) + int(milli) / 1000


def merge_vtt(vtt_files: list[Path], durations: list[float], output: Path) -> None:
    merged = ["WEBVTT", ""]
    offset = 0.0
    for path, duration in zip(vtt_files, durations):
        if path.exists():
            raw = path.read_text(encoding="utf-8", errors="replace")
            raw = re.sub(r"^WEBVTT[^\n]*\n", "", raw.strip(), flags=re.I)
            blocks = re.split(r"\n\s*\n", raw)
            for block in blocks:
                m = re.search(r"(\d{2}:\d{2}:\d{2}\.\d{3})\s+-->\s+(\d{2}:\d{2}:\d{2}\.\d{3})(?:[^\n]*)\n(.*)", block, re.S)
                if not m:
                    continue
                try:
                    start = offset + parse_vtt_time(m.group(1))
                    end = min(offset + duration, offset + parse_vtt_time(m.group(2)))
                    caption = safe_text(m.group(3), 900)
                    if caption and end > start:
                        merged.extend([f"{stamp(start)} --> {stamp(end)}", caption, ""])
                except Exception:
                    continue
        offset += duration
    output.write_text("\n".join(merged), encoding="utf-8")


def synthesize_scenes(task_id: str, scenes: list[dict], lang: str) -> tuple[list[Path], list[float], list[Path]]:
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise RuntimeError("FFmpeg and FFprobe must be installed and available on PATH.")
    if not shutil.which("edge-tts"):
        raise RuntimeError("Missing edge-tts command. Install it with: python -m pip install edge-tts")
    voice = LANGUAGES.get(lang_key(lang), LANGUAGES["en"])[1]
    audio_files, durations, vtt_files = [], [], []
    ffmpeg = shutil.which("ffmpeg")
    for index, scene in enumerate(scenes, 1):
        raw_audio = OUT_DIR / f"raw_{task_id}_{index:02d}.mp3"
        audio = OUT_DIR / f"voice_{task_id}_{index:02d}.mp3"
        vtt = OUT_DIR / f"voice_{task_id}_{index:02d}.vtt"
        narration = str(scene.get("spoken_narration") or fallback_narration(lang, scene))
        result = run_command([shutil.which("edge-tts"), "--voice", voice, "--rate=+0%", "--text", narration,
                              "--write-media", str(raw_audio), "--write-subtitles", str(vtt)], 180)
        if result.returncode or not raw_audio.exists() or not vtt.exists() or raw_audio.stat().st_size == 0:
            raise RuntimeError(f"edge-tts scene {index} failed: {(result.stderr or '')[-350:]}")
        original_duration = ffprobe_duration(raw_audio)
        # Preserve the complete natural voice clip. Add silence only to reach the visual minimum.
        minimum_duration = 7.5 if scene.get("action") == "final_summary" else 4.5
        if original_duration < minimum_duration:
            padding = minimum_duration - original_duration
            normalized = run_command([ffmpeg, "-y", "-i", str(raw_audio), "-af", f"apad=pad_dur={padding:.3f}",
                                      "-t", f"{minimum_duration:.3f}", "-c:a", "libmp3lame", "-q:a", "3", str(audio)], 90)
            if normalized.returncode or not audio.exists():
                raise RuntimeError(f"Audio padding failed for scene {index}: {(normalized.stderr or '')[-300:]}")
        else:
            shutil.copy2(raw_audio, audio)
        duration = ffprobe_duration(audio)
        scene["audio_duration_seconds"] = round(duration, 3)
        scene["voice"] = voice
        audio_files.append(audio)
        durations.append(duration)
        vtt_files.append(vtt)
        raw_audio.unlink(missing_ok=True)
    return audio_files, durations, vtt_files


def concatenate_audio(task_id: str, files: list[Path]) -> Path:
    listing = OUT_DIR / f"audio_concat_{task_id}.txt"
    output = OUT_DIR / f"narration_{task_id}.mp3"
    listing.write_text("".join("file '" + str(p).replace("'", "'\\''") + "'\n" for p in files), encoding="utf-8")
    result = run_command([shutil.which("ffmpeg"), "-y", "-f", "concat", "-safe", "0", "-i", str(listing),
                          "-c:a", "libmp3lame", "-q:a", "3", str(output)], 300)
    listing.unlink(missing_ok=True)
    if result.returncode or not output.exists() or output.stat().st_size == 0:
        raise RuntimeError("Audio concatenation failed: " + (result.stderr or "")[-500:])
    return output


async def record_live_scenes(task_id: str, t: dict, scenes: list[dict], durations: list[float]) -> Path:
    """Record each stop as a separate live-page clip; recover crashes and fit video to narration."""
    raw_dir = OUT_DIR / f"record_{task_id}"
    raw_dir.mkdir(exist_ok=True)
    scene_clips: list[Path] = []
    ffmpeg = shutil.which("ffmpeg")
    async with async_playwright() as p:
        browser = await launch_chromium(p)
        for index, scene in enumerate(scenes):
            scene = as_dict(scene)
            is_mobile = scene.get("action") == "mobile_speed"
            viewport = {"width": MOBILE_WIDTH, "height": MOBILE_HEIGHT} if is_mobile else {"width": WIDTH, "height": HEIGHT}
            try:
                if not browser.is_connected():
                    browser = await launch_chromium(p)
                context = await browser.new_context(viewport=viewport, user_agent=USER_AGENT,
                                                    is_mobile=is_mobile, has_touch=is_mobile,
                                                    record_video_dir=str(raw_dir),
                                                    record_video_size={"width": WIDTH, "height": HEIGHT})
                await install_public_network_guard(context)
            except Exception:
                try:
                    await browser.close()
                except Exception:
                    pass
                browser = await launch_chromium(p)
                context = await browser.new_context(viewport=viewport, user_agent=USER_AGENT,
                                                    is_mobile=is_mobile, has_touch=is_mobile,
                                                    record_video_dir=str(raw_dir),
                                                    record_video_size={"width": WIDTH, "height": HEIGHT})
                await install_public_network_guard(context)
            page_registry, video_registry = [], []
            page = None
            recording_started = time.monotonic()
            start = recording_started
            stop_url = str(scene.get("target_url") or t["store_url"])
            surface = str(scene.get("surface") or scene.get("action") or scene.get("stop_id"))
            scene_webms: list[Path] = []
            try:
                page = await context.new_page()
                page_registry.append(page)
                if page.video:
                    video_registry.append(page.video)
                page.on("request", lambda req, s=surface: collect_request(t, s, req.url))
                response, final_url, failure = await resilient_goto(page, stop_url, 12000)
                last_error = str(as_dict(failure).get("last_error", "")).lower()
                if not final_url and (page.is_closed() or "page crashed" in last_error or "targetclosed" in last_error):
                    page = await safe_new_page(context, page, page_registry, video_registry, force_new=True)
                    page.on("request", lambda req, s=surface: collect_request(t, s, req.url))
                    response, final_url, failure = await resilient_goto(page, stop_url, 12000)
                if (not final_url or (response is not None and response.status >= 400)) and scene.get("action") == "slow_lead_response":
                    fallback_contact = t["origin"] + "/contact"
                    page = await safe_new_page(context, page, page_registry, video_registry, force_new=page.is_closed())
                    page.on("request", lambda req, s=surface: collect_request(t, s, req.url))
                    response, final_url, failure = await resilient_goto(page, fallback_contact, 3000)
                if not final_url:
                    # No static replacement card: keep the actual browser navigation outcome.
                    scene["navigation_error"] = as_dict(failure).get("last_error", "navigation_failed")
                else:
                    try:
                        await page.wait_for_function("document.body && document.body.innerText.trim().length > 60", timeout=4000)
                    except Exception:
                        pass
                    try:
                        await page.evaluate("window.scrollBy(0,250)")
                    except Exception:
                        pass
                    if scene.get("action") in ("meta_ad_library", "google_ads_transparency"):
                        try:
                            body_text = await page.locator("body").inner_text(timeout=1200)
                            if len(body_text.strip()) < 80 or re.search(r"log in|sign in|no ads found|no results", body_text, re.I):
                                search_box = page.locator('input[type="search"],input[type="text"]').first
                                if await search_box.count():
                                    await search_box.fill(str(t.get("brand_name") or t.get("host")))
                                    await search_box.press("Enter")
                                    try: await page.wait_for_load_state("domcontentloaded", timeout=2500)
                                    except Exception: pass
                                    try: await page.wait_for_function("document.body && document.body.innerText.trim().length > 60", timeout=2000)
                                    except Exception: pass
                        except Exception:
                            pass
                    start = time.monotonic()
                    scene["recording_ready_offset"] = round(max(0.0, start - recording_started), 3)
                    scene["navigation_status"] = response.status if response else None
                    scene["rendered_url"] = page.url
                    if scene.get("action") not in ("final_summary", "password_wall", "public_footprint_readiness"):
                        await install_hud(page, t, scene, t.get("detected_lang", "en"))
                    action_result = await execute_recorded_action(page, scene, t)
                    scene["action_result"] = action_result
                    if scene.get("action") == "final_summary":
                        try:
                            await page.evaluate("""() => { for (const id of ['__forensic_hud','__forensic_pointer']) {
                              const el=document.getElementById(id); if(el) el.remove(); } }""")
                        except Exception:
                            pass
                    # On each owned social profile, follow its direct store link or public bio-link hop.
                    if scene.get("action") == "social_profile":
                        remaining = max(0.0, durations[index] - (time.monotonic() - start))
                        if remaining > 2.0:
                            await asyncio.sleep(min(1.2, remaining / 2))
                        try:
                            clicked = await page.evaluate("""storeHost => {const a=[...document.querySelectorAll('a[href]')].find(x=>{
                              try{const h=new URL(x.href).hostname.replace(/^www\\./,'');return h===storeHost||
                                /(^|\\.)(linktr\\.ee|beacons\\.ai|stan\\.store|bio\\.link)$/.test(h)}catch(e){return false}});
                              if(!a)return null;a.click();return a.href;}""", host_of(t["store_url"]))
                            scene["bio_link_clicked"] = bool(clicked)
                            if clicked:
                                try:
                                    await page.wait_for_load_state("domcontentloaded", timeout=2200)
                                except Exception:
                                    pass
                                if host_of(page.url) != host_of(t["store_url"]):
                                    try:
                                        redirected = await page.evaluate("""storeHost => {const a=[...document.querySelectorAll('a[href]')].find(x=>{
                                          try{return new URL(x.href).hostname.replace(/^www\\./,'')===storeHost}catch(e){return false}});
                                          if(!a)return null;a.click();return a.href;}""", host_of(t["store_url"]))
                                        scene["bio_second_hop_clicked"] = bool(redirected)
                                        if redirected:
                                            try:
                                                await page.wait_for_load_state("domcontentloaded", timeout=2200)
                                            except Exception:
                                                pass
                                    except Exception:
                                        pass
                                scene["bio_redirect_final_url"] = page.url
                                await install_hud(page, t, scene, t.get("detected_lang", "en"))
                        except Exception as exc:
                            scene["bio_link_click_error"] = type(exc).__name__
                    if scene.get("action") not in ("final_summary", "password_wall", "public_footprint_readiness"):
                        scene["hud_result"] = await install_hud(page, t, scene, t.get("detected_lang", "en"))
                target_duration = durations[index] if index < len(durations) else SCENE_TARGET_SECONDS
                remaining = max(0.0, target_duration - (time.monotonic() - start))
                if remaining:
                    await asyncio.sleep(remaining)
            except Exception as exc:
                scene["recording_error"] = type(exc).__name__
                target_duration = durations[index] if index < len(durations) else SCENE_TARGET_SECONDS
                remaining = max(0.0, target_duration - (time.monotonic() - start))
                if remaining:
                    await asyncio.sleep(remaining)
            finally:
                for registered in page_registry:
                    try:
                        if not registered.is_closed():
                            await registered.close()
                    except Exception:
                        pass
                try:
                    await context.close()
                except Exception:
                    pass
                for video in video_registry:
                    try:
                        path = Path(await video.path())
                        if path.exists() and path.stat().st_size:
                            scene_webms.append(path)
                    except Exception:
                        continue
                raw_video_seconds = 0.0
                for path in scene_webms:
                    try:
                        raw_video_seconds += ffprobe_duration(path)
                    except Exception:
                        pass
                if scene_webms:
                    recording_offset = float(scene.get("recording_ready_offset", 0.0) or 0.0)
                    usable_video_seconds = max(0.0, raw_video_seconds - recording_offset)
                    scene_input = scene_webms[0]
                    if len(scene_webms) > 1:
                        part_list = OUT_DIR / f"scene_parts_{task_id}_{index:02d}.txt"
                        part_list.write_text("".join("file '" + str(x).replace("'", "'\\''") + "'\n" for x in scene_webms),
                                             encoding="utf-8")
                        joined = OUT_DIR / f"scene_joined_{task_id}_{index:02d}.webm"
                        joined_result = run_command([ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(part_list),
                                                      "-c:v", "libvpx-vp9", "-deadline", "realtime", str(joined)], 240)
                        part_list.unlink(missing_ok=True)
                        if joined_result.returncode == 0 and joined.exists():
                            scene_input = joined
                            try:
                                raw_video_seconds = ffprobe_duration(joined)
                                usable_video_seconds = max(0.0, raw_video_seconds - recording_offset)
                            except Exception:
                                pass
                        else:
                            # Filter-concat fallback handles differing WebM time bases/codecs.
                            concat_inputs = [ffmpeg, "-y"]
                            for raw_path in scene_webms:
                                concat_inputs.extend(["-i", str(raw_path)])
                            video_inputs = "".join(f"[{part}:v:0]" for part in range(len(scene_webms)))
                            fallback_join = OUT_DIR / f"scene_joined_fallback_{task_id}_{index:02d}.mp4"
                            concat_filter = f"{video_inputs}concat=n={len(scene_webms)}:v=1:a=0[v]"
                            concat_inputs.extend(["-filter_complex", concat_filter, "-map", "[v]", "-an",
                                                  "-c:v", "libx264", "-preset", "ultrafast", "-crf", "27",
                                                  "-r", "15", "-pix_fmt", "yuv420p", str(fallback_join)])
                            fallback_result = run_command(concat_inputs, 300)
                            if fallback_result.returncode == 0 and fallback_join.exists() and fallback_join.stat().st_size:
                                scene_input = fallback_join
                                raw_video_seconds = ffprobe_duration(fallback_join)
                                usable_video_seconds = max(0.0, raw_video_seconds - recording_offset)
                            else:
                                scene_input = None
                                scene["webm_concat_error"] = (fallback_result.stderr or joined_result.stderr or "")[-500:]
                    else:
                        scene_input = scene_input if len(scene_webms) == 1 else None
                    audio_duration = durations[index] if index < len(durations) else SCENE_TARGET_SECONDS
                    fitted_duration = max(usable_video_seconds, audio_duration, 0.5)
                    padding = max(0.0, fitted_duration - usable_video_seconds)
                    clip = OUT_DIR / f"scene_clip_{task_id}_{index:02d}.mp4"
                    filters = f"tpad=stop_mode=clone:stop_duration={padding:.3f}" if padding > 0.02 else "null"
                    if scene_input is not None:
                        input_args = [ffmpeg, "-y"]
                        if recording_offset > 0.05:
                            input_args += ["-ss", f"{recording_offset:.3f}"]
                        input_args += ["-i", str(scene_input), "-vf", filters, "-an",
                                       "-t", f"{fitted_duration:.3f}", "-c:v", "libx264", "-preset", "ultrafast",
                                       "-crf", "27", "-r", "15", "-pix_fmt", "yuv420p", str(clip)]
                        fitted = run_command(input_args, 240)
                        if fitted.returncode == 0 and clip.exists() and clip.stat().st_size:
                            scene_clips.append(clip)
                            try:
                                fitted_duration = ffprobe_duration(clip)
                            except Exception:
                                pass
                        else:
                            scene["clip_transcode_error"] = (fitted.stderr or "")[-300:]
                else:
                    fitted_duration = 0.0
                t.setdefault("recorded_video_durations", []).append(round(fitted_duration, 3))
                t.setdefault("recording_stops", []).append({
                    "stop_id": scene.get("stop_id"), "check_id": scene.get("check"),
                    "pillar": scene.get("pillar"), "target_url": stop_url,
                    "audio_seconds": round(durations[index] if index < len(durations) else 0, 3),
                    "video_seconds": round(fitted_duration, 3),
                    "total_stop_seconds": round(time.monotonic() - start, 3),
                    "navigation_status": scene.get("navigation_status"),
                    "navigation_error": scene.get("navigation_error"),
                    "action_result": scene.get("action_result", {}),
                })
        try:
            await browser.close()
        except Exception:
            pass
    if len(scene_clips) != len(scenes):
        raise RuntimeError(f"Live recording incomplete: {len(scene_clips)} of {len(scenes)} scene clips were produced; refusing to misalign narration and video.")
    # All per-stop clips use the same H.264 settings, enabling stable concatenation.
    video_path = OUT_DIR / f"visual_{task_id}.mp4"
    listing = OUT_DIR / f"video_concat_{task_id}.txt"
    listing.write_text("".join("file '" + str(p).replace("'", "'\\''") + "'\n" for p in scene_clips), encoding="utf-8")
    result = run_command([ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(listing),
                          "-an", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "27", "-r", "15",
                          "-pix_fmt", "yuv420p", str(video_path)], 900)
    listing.unlink(missing_ok=True)
    if result.returncode or not video_path.exists() or video_path.stat().st_size == 0:
        raise RuntimeError("Live-stop video concatenation failed: " + (result.stderr or "")[-800:])
    return video_path


def sync_audio_durations(task_id: str, audio_files: list[Path], video_durations: list[float],
                         audio_durations: list[float]) -> list[float]:
    """Pad each narration clip to its paired recorded-page duration for scene-level sync."""
    ffmpeg = shutil.which("ffmpeg")
    synchronized = []
    for index, (audio, original) in enumerate(zip(audio_files, audio_durations)):
        video_duration = video_durations[index] if index < len(video_durations) else original
        target = max(float(original), float(video_duration), 0.1)
        actual = ffprobe_duration(audio)
        if target > actual + 0.035:
            temp = audio.with_name(audio.stem + "_sync.mp3")
            result = run_command([ffmpeg, "-y", "-i", str(audio), "-af", f"apad=pad_dur={target-actual:.3f}",
                                  "-t", f"{target:.3f}", "-c:a", "libmp3lame", "-q:a", "3", str(temp)], 120)
            if result.returncode or not temp.exists():
                raise RuntimeError(f"Could not sync narration clip {index+1}: {(result.stderr or '')[-250:]}")
            temp.replace(audio)
        synchronized.append(ffprobe_duration(audio))
    return synchronized


def compile_video(task_id: str, video: Path, audio: Path, vtt: Path) -> tuple[Path, bool]:
    ffmpeg = shutil.which("ffmpeg")
    output = OUT_DIR / f"audit_{task_id}.mp4"
    probe = run_command([ffmpeg, "-hide_banner", "-filters"], 40)
    has_subtitles = bool(re.search(r"\bsubtitles\b", probe.stdout or ""))
    args = [ffmpeg, "-y", "-i", str(video), "-i", str(audio)]
    if has_subtitles and vtt.exists():
        subtitle_path = str(vtt.resolve()).replace("\\", "/")
        escaped = subtitle_path.replace(":", r"\:").replace("'", r"\'")
        force_style = "FontName=DejaVu Sans,FontSize=18,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BackColour=&H99000000,BorderStyle=3,Outline=2,MarginV=28"
        args += ["-vf", f"subtitles=filename='{escaped}':force_style='{force_style}'"]
    args += ["-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264", "-preset", "ultrafast",
             "-crf", "27", "-r", "15", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
             "-shortest", "-movflags", "+faststart", str(output)]
    result = run_command(args, 1200)
    if result.returncode or not output.exists() or output.stat().st_size == 0:
        raise RuntimeError("FFmpeg final mux failed: " + (result.stderr or "")[-800:])
    return output, has_subtitles and vtt.exists()


# ---------------------------------------------------------------------------
# Report, cleanup and batch task worker.
# ---------------------------------------------------------------------------
def compact_data(t: dict) -> dict:
    omit = {"text_sample", "raw_excerpt"}
    return {k: v for k, v in as_dict(t).items() if k not in omit}


def write_report(task_id: str, url: str, t: dict, scenes: list[dict], durations: list[float],
                 video_path: Path, captions_burned: bool) -> Path:
    total = sum(durations)
    report = {"task_id": task_id, "store_url": url, "generated_at_utc": datetime.now(timezone.utc).isoformat(),
              "system": "6-Pillar, 20-Point Live Forensic Digital Footprint Audit",
              "pillar_count": 6, "mandatory_check_count": 20,
              "completed_check_ids": [as_dict(x).get("check_id") for x in as_list(t.get("checks"))],
              "language": t.get("detected_lang"), "voice": LANGUAGES.get(lang_key(t.get("detected_lang")), LANGUAGES["en"])[1],
              "verdict": t.get("verdict"), "three_buckets": t.get("three_buckets"),
              "stop_count": len(scenes), "scene_durations_seconds": [round(x, 3) for x in durations],
              "narration_total_seconds": round(total, 3), "runtime_target_seconds": [90, 130],
              "runtime_within_target": 90 <= total <= 130, "captions_burned": captions_burned,
              "video_file_bytes": video_path.stat().st_size if video_path.exists() else 0,
              "checks": t.get("checks"), "scenes": [{k: v for k, v in x.items() if k != "spoken_narration"} |
                                                       {"spoken_narration": x.get("spoken_narration")} for x in scenes],
              "telemetry": compact_data(t),
              "limitations": ["No authenticated ad-account, analytics, CRM, or order data was accessed.",
                              "Public social profiles may restrict comments or post text to signed-in users.",
                              "No checkout, payment, newsletter, coupon, or contact form was submitted.",
                              "A browser request not observed during the audit is not proof that a vendor is never installed."]}
    path = OUT_DIR / f"audit_{task_id}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return path


def cleanup(paths: list[Path]) -> None:
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass


def run_audit(task_id: str, url: str) -> None:
    temporary: list[Path] = []
    try:
        missing = [name for name in ("ffmpeg", "ffprobe", "edge-tts") if shutil.which(name) is None]
        if missing:
            raise RuntimeError("Missing required executables on PATH: " + ", ".join(missing) + ".")
        update_task(task_id, status="collecting", progress=4)
        telemetry = empty_telemetry(url)
        asyncio.run(collect_storefront(telemetry))
        update_task(task_id, status="researching", progress=22)
        asyncio.run(collect_secondary(telemetry))
        # Reconnaissance and all 20 verdicts are finalized before narration or filming.
        finalize_checks(telemetry)
        stops = build_stops(telemetry)
        update_task(task_id, status="narrating", progress=30, language=telemetry.get("detected_lang"),
                    check_count=20, stop_count=len(stops))
        scenes = generate_narration(telemetry, stops)
        audio_files, durations, vtt_files = synthesize_scenes(task_id, scenes, telemetry.get("detected_lang", "en"))
        temporary.extend(audio_files + vtt_files)
        update_task(task_id, status="recording", progress=48, narration_seconds=round(sum(durations), 2),
                    stop_count=len(scenes))
        video = asyncio.run(record_live_scenes(task_id, telemetry, scenes, durations))
        temporary.append(video)
        durations = sync_audio_durations(task_id, audio_files,
                                         as_list(telemetry.get("recorded_video_durations")), durations)
        merged_vtt = OUT_DIR / f"captions_{task_id}.vtt"
        merge_vtt(vtt_files, durations, merged_vtt)
        temporary.append(merged_vtt)
        merged_audio = concatenate_audio(task_id, audio_files)
        temporary.append(merged_audio)
        total_audio = sum(durations)
        telemetry["narration_total_seconds"] = round(total_audio, 3)
        telemetry["narration_scene_count"] = len(scenes)
        update_task(task_id, status="compiling", progress=85)
        output, captions_burned = compile_video(task_id, video, merged_audio, merged_vtt)
        report_path = write_report(task_id, url, telemetry, scenes, durations, output, captions_burned)
        with LOCK:
            TASKS[task_id].update({"status": "complete", "progress": 100, "message": PHASES["complete"],
                                   "verdict": telemetry.get("verdict"), "language": telemetry.get("detected_lang"),
                                   "check_count": 20, "stop_count": len(scenes),
                                   "narration_seconds": round(total_audio, 2),
                                   "runtime_within_target": 90 <= total_audio <= 130,
                                   "download": f"/download/{task_id}", "report": f"/report/{task_id}",
                                   "error": None})
    except Exception as exc:
        traceback.print_exc()
        update_task(task_id, status="failed", error=f"{type(exc).__name__}: {exc}", progress=100)
    finally:
        cleanup(temporary)
        for pattern in (f"raw_{task_id}_*.mp3", f"voice_{task_id}_*.mp3", f"voice_{task_id}_*.vtt",
                        f"narration_{task_id}.mp3", f"captions_{task_id}.vtt", f"visual_{task_id}.mp4",
                        f"audio_concat_{task_id}.txt", f"video_concat_{task_id}.txt",
                        f"scene_clip_{task_id}_*.mp4", f"scene_joined_{task_id}_*.webm",
                        f"scene_joined_fallback_{task_id}_*.mp4",
                        f"scene_parts_{task_id}_*.txt"):
            for file in OUT_DIR.glob(pattern):
                try:
                    file.unlink(missing_ok=True)
                except OSError:
                    pass
        shutil.rmtree(OUT_DIR / f"record_{task_id}", ignore_errors=True)


# ---------------------------------------------------------------------------
# Mission Control UI and required FastAPI routes.
# ---------------------------------------------------------------------------
INDEX_HTML = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>AI Growth & Conversion Lab — Live Audit Mission Control</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#070b13;color:#eaf0f7;font:15px Arial,sans-serif;min-height:100vh;display:grid;place-items:center;padding:24px}
main{width:min(760px,100%);background:#101a2b;border:1px solid #273a56;border-radius:18px;padding:30px;box-shadow:0 25px 80px #0008}
.kicker{color:#38e6ad;letter-spacing:2px;font-size:12px;font-weight:bold}h1{font-size:32px;margin:12px 0}p{color:#aebbd0;line-height:1.55}label{display:block;margin:22px 0 8px;color:#d9e5f4}textarea{width:100%;background:#080f1c;border:1px solid #344963;border-radius:10px;padding:14px;color:#fff;font:14px/1.6 monospace;resize:vertical}
button{width:100%;background:#38e6ad;color:#06130f;font-weight:bold;border:0;border-radius:10px;padding:15px;margin-top:15px;cursor:pointer;font-size:15px}small{color:#8395ad}
</style></head><body><main><div class="kicker">6 PILLARS · 20 CHECKS · LIVE BROWSER RECORDING</div><h1>Forensic Digital Footprint Audit</h1>
<p>Submit one public storefront URL per line. Each client receives 20 evidence checks, a localized narration track, synchronized subtitles, a live browser video, and a JSON report. Checkout and lead forms are inspected but never submitted.</p>
<form method="post" action="/audit"><label for="store_urls">Storefront URLs</label><textarea id="store_urls" name="store_urls" rows="7" required placeholder="https://store-one.example&#10;https://store-two.example"></textarea>
<button type="submit">Run 6-Pillar Live Audit</button></form><p><small>Batch limit: 25 URLs · Worker concurrency: 1 · Chromium + FFmpeg + edge-tts required.</small></p></main></body></html>"""


def tracker_html(task_ids: list[str]) -> str:
    with LOCK:
        rows = [dict(TASKS.get(tid, {})) for tid in task_ids]
    cards = "".join(
        f'''<article class="card" data-id="{html.escape(str(item.get("task_id")))}"><div class="top"><b>{html.escape(str(item.get("url", "")))}</b><span class="status">QUEUED</span></div>
        <div class="track"><i></i></div><p class="message">Queued</p><div class="actions"></div></article>'''
        for item in rows
    )
    ids = json.dumps(task_ids)
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Audit Mission Control</title>
<style>body{{margin:0;background:#070b13;color:#eaf0f7;font:15px Arial;padding:26px}}main{{max-width:1000px;margin:auto}}h1{{font-size:30px}}.muted{{color:#9aabc2}}.card{{background:#111c2e;border:1px solid #2a3c58;border-radius:14px;padding:20px;margin:15px 0}}.top{{display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap}}.status{{color:#38e6ad;font-weight:bold}}.track{{height:9px;background:#263650;border-radius:9px;margin:17px 0;overflow:hidden}}.track i{{display:block;height:100%;width:0;background:#38e6ad}}.message{{color:#aebbd0}}a{{color:#38e6ad;margin-right:15px}}</style></head><body><main><h1>Batch Mission Control</h1><p class="muted">Each storefront runs as an independent audit. Maximum concurrent audits: 1.</p>{cards}</main>
<script>const ids={ids};async function poll(){{let pending=false;for(const id of ids){{try{{const r=await fetch('/status/'+id);const d=await r.json();const e=document.querySelector('[data-id="'+id+'"]');if(!e)continue;e.querySelector('.track i').style.width=(d.progress||0)+'%';e.querySelector('.message').textContent=d.message||d.status;e.querySelector('.status').textContent=(d.verdict||d.status||'').toUpperCase();if(d.status==='complete')e.querySelector('.actions').innerHTML='<a href="/download/'+id+'">Download video</a><a href="/report/'+id+'">JSON report</a>';else if(d.status==='failed')e.querySelector('.actions').textContent=d.error||'Audit failed';else pending=true;}}catch(x){{pending=true;}}}}if(pending)setTimeout(poll,1800);}}poll();</script></body></html>"""


@app.get("/", response_class=HTMLResponse)
async def index():
    return HTMLResponse(INDEX_HTML)


@app.post("/audit", response_class=HTMLResponse)
async def submit_audit(request: Request):
    body = (await request.body()).decode("utf-8", errors="replace")
    from urllib.parse import parse_qs
    values = parse_qs(body).get("store_urls", [""])[0]
    urls = []
    for candidate in re.split(r"[\n,;\r]+", values):
        normalized = normalize_url(candidate)
        if normalized and normalized not in urls:
            urls.append(normalized)
    if not urls:
        return HTMLResponse(INDEX_HTML.replace("</form>", '<p style="color:#ff617f">Enter at least one valid public URL.</p></form>'), status_code=400)
    if len(urls) > 25:
        return HTMLResponse(INDEX_HTML.replace("</form>", '<p style="color:#ff617f">Maximum 25 URLs per batch.</p></form>'), status_code=400)
    ids = []
    for url in urls:
        task_id = new_id()
        ids.append(task_id)
        with LOCK:
            TASKS[task_id] = {"task_id": task_id, "url": url, "status": "queued", "progress": 0,
                              "message": PHASES["queued"], "error": None}
        POOL.submit(run_audit, task_id, url)
    return HTMLResponse(tracker_html(ids))


@app.get("/status/{task_id}")
async def task_status(task_id: str):
    with LOCK:
        item = TASKS.get(task_id)
        if not item:
            return JSONResponse({"error": "Task not found"}, status_code=404)
        return JSONResponse({k: v for k, v in item.items() if k != "url"})


@app.get("/download/{task_id}")
async def download(task_id: str):
    with LOCK:
        item = TASKS.get(task_id)
        ready = bool(item and item.get("status") == "complete")
    path = OUT_DIR / f"audit_{task_id}.mp4"
    if not ready or not path.exists():
        return JSONResponse({"error": "Video is not ready"}, status_code=404)
    return FileResponse(path, media_type="video/mp4", filename=f"forensic-audit-{task_id}.mp4")


@app.get("/report/{task_id}")
async def report(task_id: str):
    with LOCK:
        item = TASKS.get(task_id)
        ready = bool(item and item.get("status") == "complete")
    path = OUT_DIR / f"audit_{task_id}.json"
    if not ready or not path.exists():
        return JSONResponse({"error": "Report is not ready"}, status_code=404)
    return FileResponse(path, media_type="application/json", filename=f"forensic-audit-{task_id}.json")


if __name__ == "__main__":
    uvicorn.run(app, host=HOST, port=PORT)

import base64
from datetime import datetime
import json
import os
import re
import time
import urllib.parse
from playwright.sync_api import sync_playwright
import requests

# কনফিগারেশন
BLURT_USER = (os.environ.get("BLURT_USERNAME") or "").strip() or "aburihan1"
SEREY_USER = (os.environ.get("SEREY_USERNAME") or "").strip() or "raihan123"
SEREY_PASSWORD = os.environ.get("SEREY_POSTING_KEY")

BLURT_NODES = [
    "https://rpc.blurt.world",
    "https://blurt-rpc.saboin.com",
    "https://rpc.blurt.one",
    "https://rpc.beblurt.com",
    "https://blurtrpc.dagobert.uk",
]

DATA_FILE = "automation_data.json"
MAX_DAILY_POSTS = 2
DAY_IN_SECONDS = 86400

BASE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
        " (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8"
    ),
}


def blurt_call(method, params):
    payload = {"jsonrpc": "2.0", "method": method, "params": params, "id": 1}
    for node in BLURT_NODES:
        try:
            res = requests.post(node, json=payload, timeout=10).json()
            if "result" in res and res["result"]:
                return res["result"]
        except Exception:
            continue
    return None


def load_data():
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r") as f:
                return json.load(f)
        except Exception:
            pass
    return {"queue": [], "posted": [], "timestamps": []}


def save_data(data):
    with open(DATA_FILE, "w") as f:
        json.dump(data, f, indent=2)


def fetch_blurt_posts(posted_set):
    print(
        f"📡 ব্লার্ট থেকে @{BLURT_USER}-এর পোস্ট সংগ্রহ করা হচ্ছে...",
        flush=True,
    )
    new_permlinks = []

    try:
        bridge_posts = blurt_call(
            "bridge.get_account_posts",
            {"sort": "posts", "account": BLURT_USER, "limit": 50},
        )
        if bridge_posts:
            for p in reversed(bridge_posts):
                plink = p.get("permlink")
                if (
                    plink
                    and plink not in posted_set
                    and plink not in new_permlinks
                ):
                    new_permlinks.append(plink)
    except Exception as e:
        print(f"Bridge পোস্ট ফেচ নোটিশ: {e}", flush=True)

    if not new_permlinks:
        try:
            author_posts = blurt_call(
                "condenser_api.get_discussions_by_author_before_date",
                [BLURT_USER, "", "", 50],
            )
            if author_posts:
                for p in reversed(author_posts):
                    plink = p.get("permlink")
                    if (
                        plink
                        and plink not in posted_set
                        and plink not in new_permlinks
                    ):
                        new_permlinks.append(plink)
        except Exception as e:
            print(f"Author পোস্ট ফেচ নোটিশ: {e}", flush=True)

    print(
        f"✅ ব্লার্ট থেকে মোট {len(new_permlinks)}টি আনপোস্টেড পোস্ট পাওয়া গেছে!",
        flush=True,
    )
    return new_permlinks


def get_post_details(permlink):
    return blurt_call("condenser_api.get_content", [BLURT_USER, permlink])


def is_post_live_on_serey(title):
    try:
        url = f"https://global-api.serey.io/api/v2/serey-web/list-by-author?author={SEREY_USER}&limit=5&offset=0"
        r = requests.get(url, headers=BASE_HEADERS, timeout=12)
        if r.status_code == 200:
            posts = r.json().get("posts", [])
            for p in posts:
                p_title = p.get("title", "")
                if (
                    title.strip().lower() in p_title.strip().lower()
                    or p_title.strip().lower() in title.strip().lower()
                ):
                    return True
    except Exception:
        pass
    return False


def clear_welcome_banner(page):
    try:
        page.evaluate(
            """() => {
            document.querySelectorAll('button').forEach(b => {
                if (b.innerText && b.innerText.trim() === 'Close') b.click();
            });
            document.querySelectorAll('.ant-modal-root, [role="dialog"], .ant-modal, .ant-modal-mask').forEach(el => {
                if (el.innerText && el.innerText.includes('Welcome to Serey')) {
                    el.remove();
                }
            });
            document.body.style.overflow = 'auto';
            localStorage.setItem('serey_no_cookie_notice_seen', 'true');
        }"""
        )
    except Exception:
        pass


def perform_serey_login(page):
    if page.locator("text=/Sign up.*Log in/i").count() == 0:
        return True

    try:
        login_trigger = page.locator("text=/Sign up.*Log in/i").first
        if login_trigger.is_visible():
            login_trigger.click(force=True)
            time.sleep(2)
    except Exception:
        pass

    try:
        user_input = page.locator(
            "input[placeholder='Username'], input[placeholder*='sername' i]"
        ).first
        pass_input = page.locator(
            "input[placeholder='Password'], input[type='password']"
        ).first

        if user_input.is_visible() and pass_input.is_visible():
            user_input.click(force=True)
            user_input.fill(SEREY_USER, force=True)
            time.sleep(0.5)

            pass_input.click(force=True)
            pass_input.fill(SEREY_PASSWORD, force=True)
            time.sleep(0.5)

            blue_login = page.locator(
                ".ant-modal button:has-text('Log in'):not(:has-text('phrase')),"
                " [role='dialog']"
                " button:has-text('Log in'):not(:has-text('phrase')),"
                " button.ant-btn-primary"
            ).first
            if blue_login.is_visible():
                blue_login.click(force=True)
            pass_input.press("Enter")

            for _ in range(12):
                time.sleep(1)
                if page.locator("text=/Sign up.*Log in/i").count() == 0:
                    return True
            return True
    except Exception:
        pass
    return False


def make_safe_image_url(url):
    if "wikimedia.org" in url or "picsum.photos" in url:
        return f"https://wsrv.nl/?url={urllib.parse.quote(url)}"
    return url


def convert_markdown_to_serey_html(raw_body):
    text = re.sub(r"</?div[^>]*>", "", raw_body, flags=re.IGNORECASE)
    text = re.sub(r"</?center[^>]*>", "", text, flags=re.IGNORECASE)

    def replace_img(match):
        img_url = match.group(1).strip()
        safe_url = make_safe_image_url(img_url)
        return (
            '<p style="text-align: center;"><img src="'
            + safe_url
            + '" style="max-width: 100%; border-radius: 8px;" /></p>'
        )

    text = re.sub(
        r"!\[.*?\]\s*\(\s*(https?://[^\s\)]+)\s*\)",
        replace_img,
        text,
        flags=re.DOTALL,
    )

    def replace_standalone_img(match):
        img_url = match.group(0).strip()
        safe_url = make_safe_image_url(img_url)
        return (
            '<p style="text-align: center;"><img src="'
            + safe_url
            + '" style="max-width: 100%; border-radius: 8px;" /></p>'
        )

    text = re.sub(
        r"^(https?://[^\s]+?\.(?:png|jpg|jpeg|gif|webp)(?:\?[^\s]*)?)$",
        replace_standalone_img,
        text,
        flags=re.MULTILINE | re.IGNORECASE,
    )

    text = re.sub(r"\*\*\*(.+?)\*\*\*", r"<strong><em>\1</em></strong>", text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"\*(.+?)\*", r"<em>\1</em>", text)

    paragraphs = text.split("\n\n")
    html_parts = []
    for p in paragraphs:
        p_clean = p.strip()
        if not p_clean:
            continue
        if (
            p_clean.startswith("<h")
            or p_clean.startswith("<p")
            or "<img" in p_clean
        ):
            html_parts.append(p_clean)
        else:
            p_with_breaks = p_clean.replace("\n", "<br/>")
            html_parts.append(f"<p>{p_with_breaks}</p>")

    return "".join(html_parts)


def convert_and_save_standard_jpeg(content_bytes):
    target_path = os.path.abspath("temp_final_thumbnail.jpg")
    try:
        from io import BytesIO
        from PIL import Image

        img = Image.open(BytesIO(content_bytes))
        rgb_img = img.convert("RGB")
        rgb_img.thumbnail((1200, 800))
        rgb_img.save(target_path, "JPEG", quality=90)
        print("✅ থাম্বনেইল স্ট্যান্ডার্ড JPEG ফরম্যাটে প্রস্তুত!", flush=True)
        return target_path
    except Exception:
        with open(target_path, "wb") as f:
            f.write(content_bytes)
        return target_path


def download_safe_image(img_url):
    """অনলাইন ছবি ডাউনলোড ও স্ট্যান্ডার্ড JPEG ফরম্যাটে সংরক্ষণ"""
    if not img_url:
        return None

    if str(img_url).startswith("data:image"):
        try:
            _, b64_data = img_url.split(",", 1)
            img_bytes = base64.b64decode(b64_data)
            return convert_and_save_standard_jpeg(img_bytes)
        except Exception as e:
            print(f"Base64 ডিকোড নোটিশ: {e}", flush=True)

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
            " (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
        ),
        "Accept": (
            "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8"
        ),
    }

    test_urls = [img_url, make_safe_image_url(img_url)]
    for url in test_urls:
        try:
            r = requests.get(url, headers=headers, timeout=20)
            if r.status_code == 200 and len(r.content) > 1000:
                print(
                    f"✅ কভার ছবি ডাউনলোড সফল ({len(r.content)} bytes)",
                    flush=True,
                )
                return convert_and_save_standard_jpeg(r.content)
        except Exception:
            try:
                r = requests.get(url, headers=headers, timeout=20, verify=False)
                if r.status_code == 200 and len(r.content) > 1000:
                    return convert_and_save_standard_jpeg(r.content)
            except Exception:
                pass

    fallback_url = "https://images.unsplash.com/photo-1509391365360-2e959784a276?w=1200&auto=format&fit=crop&q=80"
    try:
        r = requests.get(fallback_url, timeout=15)
        if r.status_code == 200:
            return convert_and_save_standard_jpeg(r.content)
    except Exception:
        pass

    return None


def find_first_image_url(post_info, body):
    # ১. json_metadata থেকে ইমেজ খোঁজা
    try:
        meta_str = post_info.get("json_metadata", "{}")
        meta = json.loads(meta_str) if isinstance(meta_str, str) else meta_str
        images = meta.get("image", [])
        if images and len(images) > 0:
            first_img = str(images[0]).strip()
            if first_img.startswith("http") or first_img.startswith("data:image"):
                return first_img
    except Exception:
        pass

    # ২. বেস৬৪ ইমেজ
    b64_match = re.search(r"(data:image\/[a-zA-Z]+;base64,[A-Za-z0-9+/=]+)", body)
    if b64_match:
        return b64_match.group(1).strip()

    # ৩. Markdown ইমেজ ![alt](url)
    md_matches = re.findall(r"!\[.*?\]\s*\(\s*([^\s\)\"\']+)\s*\)", body)
    for url in md_matches:
        u = url.strip()
        if u.startswith("http") or u.startswith("data:image"):
            return u

    # ৪. HTML <img> ট্যাগ
    html_matches = re.findall(
        r'<img[^>]+src=["\']([^"\']+)["\']', body, re.IGNORECASE
    )
    for url in html_matches:
        u = url.strip()
        if u.startswith("http") or u.startswith("data:image"):
            return u

    # ৫. সরাসরি ইমেজ লিঙ্ক
    raw_matches = re.findall(
        r"(https?://[^\s<>\"\']+?\.(?:png|jpg|jpeg|gif|webp)(?:\?[^\s<>\"\']*)?)",
        body,
        re.IGNORECASE,
    )
    if raw_matches:
        return raw_matches[0].strip()

    # ৬. Blurt / Steemit সিডিএন প্রক্সি লিঙ্ক
    special_matches = re.findall(
        r"(https?://(?:rpc\.blurt\.blog|images\.blurt\.blog|img\.blurt\.world|cdn\.steemitimages\.com)/[^\s<>\"\']+)",
        body,
        re.IGNORECASE,
    )
    if special_matches:
        return special_matches[0].strip()

    return "https://images.unsplash.com/photo-1509391365360-2e959784a276?w=1200&auto=format&fit=crop&q=80"


def upload_thumbnail_to_serey(page, thumb_file_path):
    """সেরির পেজে থাম্বনেইল নিশ্চিতভাবে আপলোড ও ভেরিফাই করার ফাংশন"""
    if not thumb_file_path or not os.path.exists(thumb_file_path):
        print("⚠️ থাম্বনেইল ফাইল পাওয়া যায়নি!", flush=True)
        return False

    print(
        f"🖼️ কভার থাম্বনেইল আপলোড করা হচ্ছে: {os.path.basename(thumb_file_path)}...",
        flush=True,
    )

    try:
        page.wait_for_selector(
            ".ant-upload, input[type='file'], div:has-text('Thumbnail')",
            state="attached",
            timeout=10000,
        )
    except Exception:
        pass

    upload_done = False

    # পদ্ধতি ১: Playwright-এর সরাসরি set_input_files ব্যবহার (সবচেয়ে নির্ভরযোগ্য)
    try:
        file_inputs = page.locator(
            ".ant-upload input[type='file'],"
            " div:has-text('Thumbnail') input[type='file'],"
            " .ant-upload-select-picture-card input[type='file'],"
            " input[type='file']"
        )
        if file_inputs.count() > 0:
            file_inputs.first.set_input_files(thumb_file_path)
            print(
                "✅ input[type='file'] এ সরাসরি থাম্বনেইল ফাইল সেট করা হয়েছে!",
                flush=True,
            )
            upload_done = True
    except Exception as e:
        print(f"সরাসরি ইনপুট নোটিশ: {e}", flush=True)

    # পদ্ধতি ২: ফাইল চুজারের মাধ্যমে আপলোড
    if not upload_done:
        try:
            with page.expect_file_chooser(timeout=6000) as fc_info:
                trigger = page.locator(
                    ".ant-upload-select-picture-card,"
                    " div:has-text('Thumbnail') .ant-upload,"
                    " .ant-upload"
                ).first
                trigger.scroll_into_view_if_needed()
                trigger.click(force=True)
            fc_info.value.set_files(thumb_file_path)
            print("✅ FileChooser দিয়ে থাম্বনেইল ফাইল সেট করা হয়েছে!", flush=True)
            upload_done = True
        except Exception as e:
            print(f"FileChooser ফলব্যাক নোটিশ: {e}", flush=True)

    # পদ্ধতি ৩: আনহাইড করে ফাইল পাঠানো
    if not upload_done:
        try:
            page.evaluate("""() => {
                document.querySelectorAll("input[type='file']").forEach(el => {
                    el.style.display = 'block';
                });
            }""")
            page.set_input_files("input[type='file']", thumb_file_path)
            print("✅ JS Unhide করে ইনপুটে ফাইল সেট করা হয়েছে!", flush=True)
            upload_done = True
        except Exception as e:
            print(f"Unhide ফলব্যাক নোটিশ: {e}", flush=True)

    # থাম্বনেইল সার্ভারে সেভ হয়ে প্রিভিউ বা (Reset) আসা পর্যন্ত অপেক্ষা
    print(
        "⏳ সেরি সার্ভারে থাম্বনেইল প্রসেসিং ও প্রিভিউ কনফার্মেশন অপেক্ষা...",
        flush=True,
    )
    for s in range(25):
        time.sleep(1)
        is_ready = page.evaluate("""() => {
            const hasImg = !!document.querySelector('.ant-upload-list-item img, .ant-upload-list img, .ant-upload-select-picture-card img');
            const hasDone = !!document.querySelector('.ant-upload-list-item-done, .ant-upload-list-item');
            const hasReset = Array.from(document.querySelectorAll('*')).some(el => {
                const text = el.innerText || '';
                return text.includes('Reset') || text.includes('(Reset)');
            });
            return hasImg || hasDone || hasReset;
        }""")
        if is_ready:
            print(
                f"🎉 থাম্বনেইল সফলভাবে আপলোড ও দৃশ্যমান হয়েছে ({s+1} সেকেন্ডে)!",
                flush=True,
            )
            time.sleep(2)
            return True

    print(
        "⚠️ থাম্বনেইল প্রিভিউ নিশ্চিত হতে পারেনি, পরবর্তী ধাপে যাওয়া হচ্ছে...",
        flush=True,
    )
    return upload_done


def select_smart_category(page, selector_index, target_keywords, exclude_words):
    page.evaluate(
        """(idx) => {
        const modal = document.querySelector('.ant-modal, [role="dialog"]');
        if (modal) {
            const selectors = modal.querySelectorAll('.ant-select-selector');
            if (selectors.length > idx) {
                selectors[idx].dispatchEvent(new MouseEvent('mousedown', { bubbles: true }));
                selectors[idx].click();
            }
        }
    }""",
        selector_index,
    )
    time.sleep(1.5)

    options = page.locator(
        ".ant-select-item-option:visible, [role='option']:visible"
    )
    count = options.count()

    clicked = False
    if count > 0:
        for i in range(count):
            opt_text = options.nth(i).inner_text().strip().lower()
            if any(ex in opt_text for ex in exclude_words):
                continue
            if any(k.lower() in opt_text for k in target_keywords):
                options.nth(i).click(force=True)
                print(
                    f"✅ ড্রপডাউন {selector_index+1}: সঠিক অপশন নির্বাচিত ->"
                    f" {opt_text}",
                    flush=True,
                )
                clicked = True
                break

        if not clicked:
            for i in range(count):
                opt_text = options.nth(i).inner_text().strip().lower()
                if not any(ex in opt_text for ex in exclude_words):
                    options.nth(i).click(force=True)
                    clicked = True
                    break
    else:
        page.keyboard.press("ArrowDown")
        page.keyboard.press("Enter")

    time.sleep(1)


def handle_category_modal(page, title, body):
    print("⏳ ক্যাটাগরি মোডাল হ্যান্ডেল করা হচ্ছে...", flush=True)
    text = (title + " " + body).lower()

    exclude_words = ["football", "soccer"]
    if any(
        w in text
        for w in "splinterlands game card battle sports quest pack".split()
    ):
        cat_keywords = ["gaming", "games", "sports", "entertainment"]
        sub_cat_keywords = ["gaming", "esports", "games", "general"]
    elif any(w in text for w in "photo photography camera nature flower".split()):
        cat_keywords = ["photography", "art", "photos"]
        sub_cat_keywords = ["nature", "landscape", "general", "photography"]
    elif any(w in text for w in "crypto bitcoin blurt hive token".split()):
        cat_keywords = ["crypto", "technology", "blockchain"]
        sub_cat_keywords = ["crypto", "blockchain", "general"]
    else:
        cat_keywords = ["lifestyle", "daily", "general"]
        sub_cat_keywords = ["daily", "life", "general"]

    try:
        time.sleep(2)
        if page.locator("text=/reached your daily limit/i").count() > 0:
            print(
                "⚠️ Serey-র দৈনিক ৫টি পোস্টের সীমা পূর্ণ হয়েছে! 'Schedule post'"
                " বাটনে ক্লিক করে শিডিউল করা হচ্ছে...",
                flush=True,
            )
            sched_btn = page.locator("button:has-text('Schedule post')").first
            if sched_btn.is_visible():
                sched_btn.click(force=True)
                time.sleep(3)
                return True

        page.wait_for_selector(
            ".ant-modal, [role='dialog']", state="visible", timeout=8000
        )
        time.sleep(1.5)

        select_smart_category(page, 0, cat_keywords, exclude_words)
        select_smart_category(page, 1, sub_cat_keywords, exclude_words)

        page.evaluate(
            """() => {
            const modal = document.querySelector('.ant-modal, [role="dialog"]');
            if (modal) {
                const btns = Array.from(modal.querySelectorAll('button'));
                const pBtn = btns.find(b => b.innerText && b.innerText.trim() === 'Publish');
                if (pBtn) pBtn.click();
            }
        }"""
        )
        time.sleep(3)
        return True
    except Exception as e:
        print(f"ক্যাটাগরি মোডাল নোটিশ: {e}", flush=True)
    return False


def post_with_browser(title, body, thumbnail_url):
    print("🌐 ভার্চুয়াল ক্রোম ব্রাউজার চালু করা হচ্ছে...", flush=True)

    thumb_file_path = download_safe_image(thumbnail_url)
    formatted_body = convert_markdown_to_serey_html(body)

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=[
                "--no-sandbox",
                "--disable-setuid-sandbox",
                "--disable-dev-shm-usage",
                "--disable-blink-features=AutomationControlled",
            ],
        )

        context = browser.new_context(
            viewport={"width": 1366, "height": 900},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
                " (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
            ),
        )

        page = context.new_page()

        try:
            print("✍️ পোস্ট লেখার পেজে যাওয়া হচ্ছে (/write/new)...", flush=True)
            page.goto(
                "https://bengali.serey.io/write/new",
                timeout=45000,
                wait_until="domcontentloaded",
            )
            time.sleep(3)

            clear_welcome_banner(page)

            perform_serey_login(page)
            clear_welcome_banner(page)

            page.wait_for_selector(
                "div[contenteditable='true'], .ql-editor,"
                " [placeholder*='content' i]",
                state="visible",
                timeout=30000,
            )
            time.sleep(1)

            # ১. টাইটেল পূরণ
            print(f"✍️ টাইটেল বসানো হচ্ছে: {title}", flush=True)
            title_input = page.locator(
                "textarea[name='title'], input[name='title'],"
                " textarea[placeholder*='itle' i], input[placeholder*='itle'"
                " i]"
            ).first
            title_input.scroll_into_view_if_needed()
            title_input.click(force=True)
            title_input.fill(title, force=True)
            time.sleep(1)

            clear_welcome_banner(page)

            # ২. কভার থাম্বনেইল ছবি আপলোড (উন্নত নির্ভরযোগ্য মেথড)
            if thumb_file_path and os.path.exists(thumb_file_path):
                upload_thumbnail_to_serey(page, thumb_file_path)

            clear_welcome_banner(page)

            # ৩. মূল কনটেন্ট পূরণ
            print("✍️ ব্লগের মূল কন্টেন্ট ও ছবি বসানো হচ্ছে...", flush=True)
            editor = page.locator(
                "div[contenteditable='true'], .ql-editor,"
                " [placeholder*='content' i]"
            ).first
            editor.scroll_into_view_if_needed()
            editor.click(force=True)
            time.sleep(1)

            page.evaluate(
                """([selector, html]) => {
                const el = document.querySelector(selector) || document.querySelector("div[contenteditable='true']");
                if (el) {
                    el.focus();
                    el.innerHTML = '';
                    try { document.execCommand('insertHTML', false, html); } catch(e){}
                    if (!el.innerHTML || el.innerHTML.trim() === '') {
                        el.innerHTML = html;
                    }
                    el.dispatchEvent(new Event('input', { bubbles: true }));
                    el.dispatchEvent(new Event('change', { bubbles: true }));
                }
            }""",
                [
                    "div[contenteditable='true'], .ql-editor,"
                    " [placeholder*='content' i]",
                    formatted_body,
                ],
            )
            time.sleep(3)

            print("✅ ব্লগের কন্টেন্ট ও ছবি সফলভাবে লোড হয়েছে!", flush=True)
            clear_welcome_banner(page)

            # ৪. প্রথম Publish বাটনে ক্লিক
            print("🚀 প্রথম Publish বাটনে ক্লিক করা হচ্ছে...", flush=True)
            page.evaluate(
                """() => {
                window.scrollTo(0, document.body.scrollHeight);
                const btns = Array.from(document.querySelectorAll('button'));
                const pubBtn = btns.find(b => b.textContent.trim() === 'Publish' && !b.closest('.ant-modal') && !b.closest('[role="dialog"]'));
                if (pubBtn) pubBtn.click();
            }"""
            )
            time.sleep(4)

            # ৫. ক্যাটাগরি মোডাল ও ফাইনাল Publish
            handle_category_modal(page, title, body)

            # ৬. পোস্ট লাইভ হওয়ার অপেক্ষা
            print("⏳ পোস্ট লাইভ হওয়ার অপেক্ষা করা হচ্ছে...", flush=True)
            for wait_round in range(1, 8):
                time.sleep(3)
                current_url = page.url.lower()

                if (
                    f"/authors/{SEREY_USER.lower()}" in current_url
                    and "write" not in current_url
                ):
                    print(f"🎉🎉 পোস্ট সফলভাবে লাইভ হয়েছে: {title}", flush=True)
                    page.screenshot(path="serey_post_result.png")
                    browser.close()
                    return True

                if is_post_live_on_serey(title):
                    print(
                        f"🎉🎉 পোস্টটি সেরি প্রোফাইলে লাইভ পাওয়া গেছে: {title}",
                        flush=True,
                    )
                    page.screenshot(path="serey_post_result.png")
                    browser.close()
                    return True

            page.screenshot(path="serey_post_result.png")
        except Exception as e:
            print(f"❌ ব্রাউজার অটোমেশন এরর: {e}", flush=True)
            try:
                page.screenshot(path="serey_post_result.png")
            except Exception:
                pass
        finally:
            browser.close()
            if thumb_file_path and os.path.exists(thumb_file_path):
                try:
                    os.remove(thumb_file_path)
                except Exception:
                    pass

    return False


def main():
    print("বট চালু হচ্ছে...", flush=True)
    if not SEREY_PASSWORD:
        print("ত্রুটি: SEREY_POSTING_KEY পাওয়া যায়নি!", flush=True)
        return

    data = load_data()
    current_time = time.time()
    data["timestamps"] = [
        t
        for t in data.get("timestamps", [])
        if current_time - t < DAY_IN_SECONDS
    ]

    if len(data["timestamps"]) >= MAX_DAILY_POSTS:
        print(
            f"আজকের দৈনিক সীমা ({MAX_DAILY_POSTS} টি পোস্ট) পূর্ণ হয়েছে।"
            " পরবর্তী ২৪ ঘণ্টার জন্য অপেক্ষা করা হচ্ছে।",
            flush=True,
        )
        return

    posted_set = set(data.get("posted", []))

    if not data.get("queue"):
        fetched_permlinks = fetch_blurt_posts(posted_set)
        data["queue"] = fetched_permlinks
        save_data(data)

    if not data["queue"]:
        print("পোস্ট করার মতো কোনো নতুন পোস্ট পাওয়া যায়নি।", flush=True)
        return

    permlink_to_post = data["queue"].pop(0)
    post_info = get_post_details(permlink_to_post)

    if not post_info or "title" not in post_info:
        data.setdefault("posted", []).append(permlink_to_post)
        save_data(data)
        return

    title = post_info.get("title", "")
    body = post_info.get("body", "")
    first_image_url = find_first_image_url(post_info, body)

    print(f"\nপ্রসেস করা হচ্ছে: {title}", flush=True)
    print(f"🖼️ পোস্টের প্রথম ছবি (থাম্বনেইল): {first_image_url[:60]}...", flush=True)

    success = post_with_browser(title, body, first_image_url)

    if success:
        data.setdefault("posted", []).append(permlink_to_post)
        data.setdefault("timestamps", []).append(current_time)
        print("ডাটা সেভ করা হয়েছে।")
    else:
        data["queue"].append(permlink_to_post)

    save_data(data)
    print("\nপ্রক্রিয়া সম্পূর্ণ হয়েছে।")


if __name__ == "__main__":
    main()

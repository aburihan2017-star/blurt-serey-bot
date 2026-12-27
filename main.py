import base64
from datetime import datetime
import json
import os
import re
import time
import urllib.parse
from playwright.sync_api import sync_playwright
import requests
import urllib3

# SSL সতর্কবার্তা বন্ধ রাখা
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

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


def make_safe_image_url(url):
    if "wikimedia.org" in url or "picsum.photos" in url:
        return f"https://wsrv.nl/?url={urllib.parse.quote(url)}"
    return url


def extract_all_images(post_info, body):
    """ব্লার্ট পোস্ট থেকে ক্রমানুসারে সব ছবির লিঙ্ক খুঁজে বের করা"""
    found_urls = []

    # ১. json_metadata থেকে ইমেজ তালিকা
    try:
        meta_str = post_info.get("json_metadata", "{}")
        meta = json.loads(meta_str) if isinstance(meta_str, str) else meta_str
        if isinstance(meta, dict):
            images = meta.get("image", [])
            if isinstance(images, list):
                for img in images:
                    if img and isinstance(img, str) and img.strip().startswith("http"):
                        found_urls.append(img.strip())
    except Exception:
        pass

    # ২. Markdown ফরম্যাটের ছবি ![alt](url)
    md_imgs = re.findall(r"!\[.*?\]\s*\(\s*([^\s\)\"\']+)\s*\)", body)
    for u in md_imgs:
        u = u.strip()
        if u.startswith("http") and u not in found_urls:
            found_urls.append(u)

    # ৩. HTML ফরম্যাটের ছবি <img src="...">
    html_imgs = re.findall(r'<img[^>]+src=["\'](https?://[^"\']+)["\']', body, re.IGNORECASE)
    for u in html_imgs:
        u = u.strip()
        if u not in found_urls:
            found_urls.append(u)

    # ৪. সরাসরি এক্সটেনশনযুক্ত লিঙ্ক (.png, .jpg ইত্যাদি)
    raw_urls = re.findall(
        r"(https?://[^\s<>\"\']+?\.(?:png|jpg|jpeg|gif|webp)(?:\?[^\s<>\"\']*)?)",
        body,
        re.IGNORECASE,
    )
    for u in raw_urls:
        u = u.strip()
        if u not in found_urls:
            found_urls.append(u)

    # ৫. Ecency / Blurt / Steemit সিডিএন প্রক্সি লিঙ্ক
    cdn_urls = re.findall(
        r"(https?://(?:rpc\.blurt\.blog|images\.blurt\.blog|img\.blurt\.world|images\.ecency\.com|cdn\.steemitimages\.com)/[^\s<>\"\']+)",
        body,
        re.IGNORECASE,
    )
    for u in cdn_urls:
        u = u.strip()
        if u not in found_urls:
            found_urls.append(u)

    return found_urls


def download_blurt_thumbnail(image_urls):
    """ব্রাউজার চালুর পূর্বেই ব্লার্টের ছবি নিশ্চিতভাবে লোকাল ডিস্কে সেভ করা"""
    target_file = os.path.abspath("blurt_thumbnail.jpg")

    if os.path.exists(target_file):
        try:
            os.remove(target_file)
        except Exception:
            pass

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
            " (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
        ),
        "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
    }

    for idx, img_url in enumerate(image_urls):
        print(f"📥 ব্লার্টের ছবি ({idx+1}/{len(image_urls)}) ডাউনলোড করা হচ্ছে: {img_url[:70]}...", flush=True)
        test_urls = [img_url, make_safe_image_url(img_url)]
        for url in test_urls:
            try:
                r = requests.get(url, headers=headers, timeout=20, verify=False)
                if r.status_code == 200 and len(r.content) > 1000:
                    try:
                        from io import BytesIO
                        from PIL import Image

                        img = Image.open(BytesIO(r.content))
                        rgb_img = img.convert("RGB")
                        rgb_img.thumbnail((1200, 800))
                        rgb_img.save(target_file, "JPEG", quality=90)
                    except Exception:
                        with open(target_file, "wb") as f:
                            f.write(r.content)

                    if os.path.exists(target_file) and os.path.getsize(target_file) > 1000:
                        size_kb = os.path.getsize(target_file) // 1024
                        print(f"✅ ব্লার্টের থাম্বনেইল সফলভাবে ডিস্কে সেভ হয়েছে! (ফাইল: blurt_thumbnail.jpg, সাইজ: {size_kb} KB)", flush=True)
                        return target_file
            except Exception as e:
                print(f"ডাউনলোড চেষ্টা নোটিশ: {e}", flush=True)

    # ফলব্যাক ছবি (যদি পোস্টে কোনো ছবি না থাকে)
    fallback_url = "https://images.unsplash.com/photo-1509391365360-2e959784a276?w=1200&auto=format&fit=crop&q=80"
    try:
        print("⚠️ ব্লার্টের কোনো ছবি ডাউনলোড করা যায়নি, ফলব্যাক ছবি ডাউনলোড করা হচ্ছে...", flush=True)
        r = requests.get(fallback_url, timeout=15)
        if r.status_code == 200 and len(r.content) > 1000:
            with open(target_file, "wb") as f:
                f.write(r.content)
            return target_file
    except Exception:
        pass

    return None


def convert_markdown_to_serey_html(raw_body):
    text = re.sub(r"</?div[^>]*>", "", raw_body, flags=re.IGNORECASE)
    text = re.sub(r"</?center[^>]*>", "", text, flags=re.IGNORECASE)

    def replace_img(match):
        img_url = match.group(1).strip()
        safe_url = make_safe_image_url(img_url)
        return f'<p style="text-align: center;"><img src="{safe_url}" style="max-width: 100%; border-radius: 8px;" /></p>'

    text = re.sub(
        r"!\[.*?\]\s*\(\s*(https?://[^\s\)]+)\s*\)",
        replace_img,
        text,
        flags=re.DOTALL,
    )

    def replace_standalone_img(match):
        img_url = match.group(0).strip()
        safe_url = make_safe_image_url(img_url)
        return f'<p style="text-align: center;"><img src="{safe_url}" style="max-width: 100%; border-radius: 8px;" /></p>'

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
                " [role='dialog'] button:has-text('Log in'):not(:has-text('phrase')),"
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


def upload_thumbnail_to_serey(page, thumb_file_path):
    """সেরির পেইজে ডাউনলোড করা ফাইলটি থাম্বনেইল ফিল্ডে সঠিকভাবে আপলোড করা"""
    if not thumb_file_path or not os.path.exists(thumb_file_path):
        print("⚠️ কোনো থাম্বনেইল ফাইল খুঁজে পাওয়া যায়নি!", flush=True)
        return False

    print("🖼️ ডাউনলোড করা থাম্বনেইল সেরির Thumbnail বক্সে বসানো হচ্ছে...", flush=True)

    # Quill এডিটরের ফাইল ইনপুট বাদ দিয়ে শুধুমাত্র Thumbnail ইনপুট চিহ্নিত করা
    input_ready = page.evaluate("""() => {
        // ১. Ant Design picture-card ভেতরে থাকা ইনপুট
        const picInput = document.querySelector('.ant-upload-select-picture-card input[type="file"]') ||
                         document.querySelector('.ant-upload input[type="file"]');
        if (picInput) {
            picInput.id = 'target_serey_thumbnail_input';
            return true;
        }

        // ২. 'Thumbnail' লেবেলের আশপাশের ইনপুট
        const allEls = Array.from(document.querySelectorAll('*'));
        const thumbLabel = allEls.find(el => el.innerText && el.innerText.trim() === 'Thumbnail' && el.children.length === 0);
        if (thumbLabel) {
            let parent = thumbLabel.parentElement;
            for (let i = 0; i < 6 && parent; i++) {
                const inp = parent.querySelector('input[type="file"]');
                if (inp && !inp.classList.contains('ql-image')) {
                    inp.id = 'target_serey_thumbnail_input';
                    return true;
                }
                parent = parent.parentElement;
            }
        }

        // ৩. Quill ছাড়া যেকোনো ইনপুট
        const nonQuill = Array.from(document.querySelectorAll('input[type="file"]')).find(i => 
            !i.classList.contains('ql-image') && !i.closest('.ql-toolbar') && !i.closest('.ql-editor')
        );
        if (nonQuill) {
            nonQuill.id = 'target_serey_thumbnail_input';
            return true;
        }
        return false;
    }""")

    uploaded = False

    # ১. সরাসরি ইনপুটে ফাইল সেট করা
    if input_ready:
        try:
            target_input = page.locator("#target_serey_thumbnail_input")
            target_input.set_input_files(thumb_file_path)
            # React এর চেঞ্জ ইভেন্ট পাঠানো
            page.evaluate("""() => {
                const inp = document.getElementById('target_serey_thumbnail_input');
                if (inp) {
                    inp.dispatchEvent(new Event('input', { bubbles: true }));
                    inp.dispatchEvent(new Event('change', { bubbles: true }));
                }
            }""")
            print("✅ লোকাল থাম্বনেইল ফাইল সরাসরি ইনপুট বক্সে সেট করা হয়েছে!", flush=True)
            uploaded = True
        except Exception as e:
            print(f"সরাসরি ইনপুট সেট নোটিশ: {e}", flush=True)

    # ২. ফলব্যাক হিসেবে FileChooser ব্যবহার
    if not uploaded:
        try:
            with page.expect_file_chooser(timeout=5000) as fc_info:
                add_card = page.locator(
                    ".ant-upload-select-picture-card,"
                    " div:has-text('Thumbnail') .ant-upload,"
                    " .ant-upload"
                ).first
                add_card.scroll_into_view_if_needed()
                add_card.click(force=True)
            fc_info.value.set_files(thumb_file_path)
            print("✅ FileChooser দিয়ে থাম্বনেইল ফাইল সেট করা হয়েছে!", flush=True)
            uploaded = True
        except Exception as e:
            print(f"FileChooser নোটিশ: {e}", flush=True)

    # থাম্বনেইল ক্লাউডে প্রসেস হয়ে প্রিভিউ লোড হওয়া পর্যন্ত অপেক্ষা
    print("⏳ সেরি ক্লাউডে থাম্বনেইল সেভ ও প্রিভিউ আসার অপেক্ষা করা হচ্ছে...", flush=True)
    for s in range(25):
        time.sleep(1)
        preview_status = page.evaluate("""() => {
            const previewImgs = Array.from(document.querySelectorAll('.ant-upload-list-item img, .ant-upload-list img, .ant-upload-select-picture-card img'));
            const hasRealImg = previewImgs.some(img => img.src && (img.src.startsWith('http') || img.src.startsWith('blob:') || img.src.startsWith('data:')));
            if (hasRealImg) return true;

            const hasDoneCard = document.querySelectorAll('.ant-upload-list-item-done, .ant-upload-list-item').length > 0;
            const hasResetText = Array.from(document.querySelectorAll('*')).some(el => {
                const t = (el.innerText || '').toLowerCase();
                return t.includes('reset') || t.includes('(reset)');
            });
            return hasDoneCard || hasResetText;
        }""")
        if preview_status:
            print(f"🎉 কভার থাম্বনেইল সফলভাবে যুক্ত ও দৃশ্যমান হয়েছে ({s+1} সেকেন্ডে)!", flush=True)
            time.sleep(2)
            return True

    print("⚠️ থাম্বনেইল প্রিভিউ নিশ্চিত হতে পারেনি, পোস্ট করার প্রক্রিয়া চালিয়ে নেওয়া হচ্ছে...", flush=True)
    return uploaded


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

    options = page.locator(".ant-select-item-option:visible, [role='option']:visible")
    count = options.count()

    clicked = False
    if count > 0:
        for i in range(count):
            opt_text = options.nth(i).inner_text().strip().lower()
            if any(ex in opt_text for ex in exclude_words):
                continue
            if any(k.lower() in opt_text for k in target_keywords):
                options.nth(i).click(force=True)
                print(f"✅ ক্যাটাগরি অপশন নির্বাচিত: {opt_text}", flush=True)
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
    if any(w in text for w in "splinterlands game card battle sports quest pack".split()):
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
            print("⚠️ দৈনিক পোস্টের সীমা পূর্ণ হয়েছে! 'Schedule post' করা হচ্ছে...", flush=True)
            sched_btn = page.locator("button:has-text('Schedule post')").first
            if sched_btn.is_visible():
                sched_btn.click(force=True)
                time.sleep(3)
                return True

        page.wait_for_selector(".ant-modal, [role='dialog']", state="visible", timeout=8000)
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


def post_with_browser(title, body, thumb_file_path):
    print("🌐 ভার্চুয়াল ক্রোম ব্রাউজার চালু করা হচ্ছে...", flush=True)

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
                "div[contenteditable='true'], .ql-editor, [placeholder*='content' i]",
                state="visible",
                timeout=30000,
            )
            time.sleep(1)

            # ১. টাইটেল বসানো
            print(f"✍️ টাইটেল বসানো হচ্ছে: {title}", flush=True)
            title_input = page.locator(
                "textarea[name='title'], input[name='title'],"
                " textarea[placeholder*='itle' i], input[placeholder*='itle' i]"
            ).first
            title_input.scroll_into_view_if_needed()
            title_input.click(force=True)
            title_input.fill(title, force=True)
            time.sleep(1)

            clear_welcome_banner(page)

            # ২. ডাউনলোড করা থাম্বনেইল ফাইলটি আপলোড করা
            if thumb_file_path and os.path.exists(thumb_file_path):
                upload_thumbnail_to_serey(page, thumb_file_path)

            clear_welcome_banner(page)

            # ৩. মূল কন্টেন্ট বসানো
            print("✍️ ব্লগের মূল কন্টেন্ট ও ছবি বসানো হচ্ছে...", flush=True)
            editor = page.locator(
                "div[contenteditable='true'], .ql-editor, [placeholder*='content' i]"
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
                    "div[contenteditable='true'], .ql-editor, [placeholder*='content' i]",
                    formatted_body,
                ],
            )
            time.sleep(3)

            print("✅ ব্লগের কন্টেন্ট ও ছবি লোড সম্পন্ন!", flush=True)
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

            # ৫. ক্যাটাগরি মোডাল এবং চূড়ান্ত Publish
            handle_category_modal(page, title, body)

            # ৬. পোস্ট লাইভ হওয়া পর্যন্ত অপেক্ষা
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
                    print(f"🎉🎉 পোস্টটি সেরি প্রোফাইলে লাইভ পাওয়া গেছে: {title}", flush=True)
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

    return False


def main():
    print("বট চালু হচ্ছে...", flush=True)
    if not SEREY_PASSWORD:
        print("ত্রুটি: SEREY_POSTING_KEY পাওয়া যায়নি!", flush=True)
        return

    data = load_data()
    current_time = time.time()
    data["timestamps"] = [
        t for t in data.get("timestamps", []) if current_time - t < DAY_IN_SECONDS
    ]

    if len(data["timestamps"]) >= MAX_DAILY_POSTS:
        print(
            f"আজকের দৈনিক সীমা ({MAX_DAILY_POSTS} টি পোস্ট) পূর্ণ হয়েছে। পরবর্তী ২৪ ঘণ্টার জন্য অপেক্ষা করা হচ্ছে।",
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

    print(f"\n==========================================", flush=True)
    print(f"📌 প্রসেস করা হচ্ছে: {title}", flush=True)

    # ধাপ ১: ব্লার্টের পোস্ট থেকে সব ছবির লিঙ্ক সংগ্রহ
    image_urls = extract_all_images(post_info, body)
    print(f"🖼️ ব্লার্ট পোস্টে মোট {len(image_urls)}টি ছবির লিঙ্ক পাওয়া গেছে।", flush=True)

    # ধাপ ২: ব্রাউজার চালু করার আগেই ব্লার্টের প্রথম থাম্বনেইল ডিস্কে ডাউনলোড করা
    downloaded_thumb_file = download_blurt_thumbnail(image_urls)

    # ধাপ ৩: ব্রাউজার চালু করে ডাউনলোড করা ফাইল দিয়ে পোস্ট করা
    success = post_with_browser(title, body, downloaded_thumb_file)

    # ধাপ ৪: আপলোড শেষ হলে অস্থায়ী থাম্বনেইল ফাইলটি মুছে ফেলা
    if downloaded_thumb_file and os.path.exists(downloaded_thumb_file):
        try:
            os.remove(downloaded_thumb_file)
        except Exception:
            pass

    if success:
        data.setdefault("posted", []).append(permlink_to_post)
        data.setdefault("timestamps", []).append(current_time)
        print("✅ ডাটা সফলভাবে সেভ করা হয়েছে।")
    else:
        data["queue"].append(permlink_to_post)

    save_data(data)
    print("==========================================\nপ্রক্রিয়া সম্পূর্ণ হয়েছে।")


if __name__ == "__main__":
    main()

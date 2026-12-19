from datetime import datetime, timedelta
import json
import os
import re
import time
import urllib.parse
from playwright.sync_api import sync_playwright
import requests

# কনফিগারেশন
BLURT_USER = "aburihan1"
SEREY_USER = os.environ.get("SEREY_USERNAME", "raihan123")
SEREY_PASSWORD = os.environ.get("SEREY_POSTING_KEY")

BLURT_NODES = [
    "https://blurt-rpc.saboin.com",
    "https://rpc.blurt.one",
    "https://rpc.beblurt.com",
    "https://blurtrpc.dagobert.uk",
    "https://rpc.blurt.world",
]

DATA_FILE = "automation_data.json"
MAX_DAILY_POSTS = 10
DAY_IN_SECONDS = 72000

BASE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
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
    """১ বছর আগের পোস্ট এবং আনপোস্টেড পোস্ট খুঁজে বের করার স্মার্ট ফাংশন"""
    print("📡 ব্লার্ট লাইভ নোড থেকে পোস্ট খোঁজা হচ্ছে...", flush=True)
    new_permlinks = []

    # ধাপ ১: প্রথমে ১ বছর আগের পোস্টগুলো খোঁজা
    try:
        one_year_ago = datetime.utcnow() - timedelta(days=365)
        before_date = one_year_ago.strftime("%Y-%m-%dT%H:%M:%S")
        old_posts = blurt_call(
            "condenser_api.get_discussions_by_author_before_date",
            [BLURT_USER, "", before_date, 40],
        )
        if old_posts:
            for p in reversed(old_posts):
                plink = p.get("permlink")
                if (
                    plink
                    and plink not in posted_set
                    and plink not in new_permlinks
                ):
                    new_permlinks.append(plink)
    except Exception as e:
        print(f"১ বছর পুরনো পোস্ট ফেচ নোটিশ: {e}", flush=True)

    # ধাপ ২: ১ বছর আগের পোস্ট না পেলে বা সব পোস্ট হয়ে থাকলে সাম্প্রতিক পোস্টগুলো খোঁজা
    if not new_permlinks:
        print(
            "ℹ️ ১ বছর আগের নতুন পোস্ট নেই, সাম্প্রতিক আর্কাইভ খোঁজা হচ্ছে...",
            flush=True,
        )
        try:
            now_date = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%S")
            recent_posts = blurt_call(
                "condenser_api.get_discussions_by_author_before_date",
                [BLURT_USER, "", now_date, 50],
            )
            if not recent_posts:
                recent_posts = blurt_call(
                    "condenser_api.get_discussions_by_blog",
                    [{"tag": BLURT_USER, "limit": 50}],
                )
            if recent_posts:
                for p in reversed(recent_posts):
                    plink = p.get("permlink")
                    if (
                        plink
                        and plink not in posted_set
                        and plink not in new_permlinks
                    ):
                        new_permlinks.append(plink)
        except Exception as e:
            print(f"সাম্প্রতিক পোস্ট ফেচ নোটিশ: {e}", flush=True)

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


def dismiss_welcome_banner(page):
    try:
        close_btn = page.locator(
            "button:has-text('Close'), .no-cookie-notice-overlay"
            " button:has-text('Close')"
        ).first
        if close_btn.count() > 0 and close_btn.is_visible():
            print("🍪 'Welcome to Serey' ব্যানার বন্ধ করা হচ্ছে...", flush=True)
            close_btn.click(force=True)
            time.sleep(1)
    except Exception:
        pass

    page.evaluate(
        """() => {
            document.querySelectorAll('.no-cookie-notice-overlay, [class*="cookie"]').forEach(el => el.remove());
            document.body.style.overflow = 'auto';
            localStorage.setItem('serey_no_cookie_notice_seen', 'true');
        }"""
    )
    time.sleep(1)


def handle_login_modal(page):
    try:
        user_input = page.get_by_placeholder("Username")
        pass_input = page.get_by_placeholder("Private Key or Password")

        if user_input.count() > 0 and user_input.is_visible():
            print(
                "🔑 সেরি Log In মোডাল সামনে এসেছে! ইউজারনেম ও পাসওয়ার্ড পূরণ"
                " করা হচ্ছে...",
                flush=True,
            )
            user_input.click(force=True)
            user_input.fill(SEREY_USER)
            time.sleep(0.5)

            pass_input.click(force=True)
            pass_input.fill(SEREY_PASSWORD)
            time.sleep(0.5)

            login_btn = page.get_by_role("button", name="Log In", exact=True)
            if login_btn.count() > 0 and login_btn.is_visible():
                login_btn.click(force=True)
            else:
                pass_input.press("Enter")

            try:
                page.wait_for_selector(
                    "input[placeholder='Username']",
                    state="hidden",
                    timeout=15000,
                )
                print("✅ লগইন মোডাল সফলভাবে বন্ধ হয়েছে!", flush=True)
            except Exception:
                pass
            time.sleep(3)
            return True
    except Exception as e:
        print(f"লগইন মোডাল হ্যান্ডেল নোটিশ: {e}", flush=True)
    return False


def make_safe_image_url(url):
    if "wikimedia.org" in url or "picsum.photos" in url:
        return f"https://wsrv.nl/?url={urllib.parse.quote(url)}"
    return url


def convert_markdown_to_serey_html(raw_body):
    def replace_img(match):
        raw_url = match.group(1).strip()
        safe_url = make_safe_image_url(raw_url)
        return f'<p style="text-align: center;"><img src="{safe_url}" style="max-width: 100%; border-radius: 8px;" /></p>'

    body = re.sub(
        r"!\[.*?\]\s*\(\s*(https?://[^\s\)]+)\s*\)",
        replace_img,
        raw_body,
        flags=re.DOTALL,
    )

    paragraphs = body.split("\n\n")
    html_parts = []
    for p in paragraphs:
        p_clean = p.strip()
        if not p_clean:
            continue
        if "<img" in p_clean:
            html_parts.append(p_clean)
        elif p_clean.startswith("## "):
            html_parts.append(f"<h2>{p_clean[3:]}</h2>")
        elif p_clean.startswith("# "):
            html_parts.append(f"<h1>{p_clean[2:]}</h1>")
        else:
            html_parts.append(f"<p>{p_clean.replace(chr(10), '<br/>')}</p>")

    return "".join(html_parts)


def download_safe_image(img_url, target_path):
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
            " (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
        ),
        "Referer": "https://commons.wikimedia.org/",
    }
    try:
        r = requests.get(img_url, headers=headers, timeout=15)
        if r.status_code == 200 and len(r.content) > 1000:
            with open(target_path, "wb") as f:
                f.write(r.content)
            print(f"✅ ছবি ডাউনলোড সফল ({len(r.content)} bytes)", flush=True)
            return True
    except Exception:
        pass

    try:
        proxy_url = make_safe_image_url(img_url)
        r = requests.get(proxy_url, timeout=15)
        if r.status_code == 200 and len(r.content) > 1000:
            with open(target_path, "wb") as f:
                f.write(r.content)
            print(
                f"✅ প্রক্সি দিয়ে ছবি ডাউনলোড সফল ({len(r.content)} bytes)",
                flush=True,
            )
            return True
    except Exception:
        pass

    fallback_url = "https://images.unsplash.com/photo-1509391365360-2e959784a276?w=1200&auto=format&fit=crop&q=80"
    try:
        r = requests.get(fallback_url, timeout=15)
        if r.status_code == 200:
            with open(target_path, "wb") as f:
                f.write(r.content)
            print("✅ ব্যাকআপ ছবি প্রস্তুত!", flush=True)
            return True
    except Exception:
        pass

    return False


def find_first_image_url(post_info, body):
    # ১. Markdown লিঙ্ক
    md_match = re.search(
        r"!\[.*?\]\s*\(\s*([^\s\)\"\']+)\s*\)", body, re.DOTALL
    )
    if md_match:
        url = md_match.group(1).strip()
        if url.startswith("http"):
            return url

    # ২. HTML লিঙ্ক
    html_match = re.search(
        r'<img[^>]+src=["\'](https?://[^"\']+)["\']', body, re.IGNORECASE
    )
    if html_match:
        return html_match.group(1).strip()

    # ৩. json_metadata
    try:
        meta_str = post_info.get("json_metadata", "{}")
        meta = json.loads(meta_str) if isinstance(meta_str, str) else meta_str
        images = meta.get("image", [])
        if images and len(images) > 0 and images[0].startswith("http"):
            return images[0]
    except Exception:
        pass

    return "https://images.unsplash.com/photo-1509391365360-2e959784a276?w=1200&auto=format&fit=crop&q=80"


def post_with_browser(title, body, thumbnail_url):
    print("🌐 ভার্চুয়াল ক্রোম ব্রাউজার চালু করা হচ্ছে...", flush=True)

    thumb_file_path = os.path.abspath("temp_final_thumbnail.jpg")
    print(f"📥 থাম্বনেইল ডাউনলোড প্রক্রিয়া শুরু: {thumbnail_url}", flush=True)
    download_success = download_safe_image(thumbnail_url, thumb_file_path)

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

        context.add_init_script("""
            try {
                localStorage.setItem('serey_no_cookie_notice_seen', 'true');
            } catch(e) {}
        """)

        page = context.new_page()

        try:
            print("✍️ পোস্ট লেখার পেজে যাওয়া হচ্ছে (/write/new)...", flush=True)
            page.goto(
                "https://bengali.serey.io/write/new",
                timeout=45000,
                wait_until="domcontentloaded",
            )
            time.sleep(3)

            dismiss_welcome_banner(page)

            try:
                header_login = page.get_by_text("Sign up / Log in", exact=True)
                if header_login.count() > 0 and header_login.is_visible():
                    header_login.click(force=True)
                    time.sleep(2)
                    handle_login_modal(page)
            except Exception:
                pass

            print(
                "⏳ এডিটর এবং ফর্ম লোড হওয়ার অপেক্ষা করা হচ্ছে...", flush=True
            )
            page.wait_for_selector(
                ".ql-editor, div[contenteditable='true']",
                state="visible",
                timeout=30000,
            )
            time.sleep(1)

            # ১. টাইটেল বসানো
            print("✍️ টাইটেল বসানো হচ্ছে...", flush=True)
            title_input = page.locator(
                "textarea[name='title'], input[name='title'],"
                " textarea[placeholder*='itle' i], input[placeholder*='itle'"
                " i]"
            ).first
            title_input.scroll_into_view_if_needed()
            title_input.click(force=True)
            title_input.fill(title, force=True)
            time.sleep(1)

            # ২. থাম্বনেইল ছবি আপলোড (Thumbnail [Add] Box)
            if download_success and os.path.exists(thumb_file_path):
                print(
                    "🖼️ Serey-এর কভার থাম্বনেইল বক্সে ছবি আপলোড করা হচ্ছে...",
                    flush=True,
                )
                thumb_uploaded = False

                try:
                    with page.expect_file_chooser(timeout=4000) as fc_info:
                        add_elem = (
                            page.locator("div:has-text('Thumbnail')")
                            .locator("..")
                            .locator(".ant-upload, text='Add'")
                            .first
                        )
                        if not add_elem.is_visible():
                            add_elem = page.locator("text='Add'").first
                        add_elem.click(force=True)
                    file_chooser = fc_info.value
                    file_chooser.set_files(thumb_file_path)
                    thumb_uploaded = True
                    print(
                        "✅ FileChooser দিয়ে থাম্বনেইল ফাইলে সফলভাবে পাঠানো"
                        " হয়েছে!",
                        flush=True,
                    )
                except Exception as e:
                    print(f"FileChooser ট্রাই নোটিশ: {e}", flush=True)

                if not thumb_uploaded:
                    try:
                        thumb_inputs = page.locator(
                            "div:has-text('Thumbnail') input[type='file'],"
                            " .ant-upload input[type='file']"
                        )
                        if thumb_inputs.count() > 0:
                            target_input = thumb_inputs.first
                            target_input.set_input_files(thumb_file_path)
                            page.evaluate("""() => {
                                const inputs = document.querySelectorAll("input[type='file']");
                                inputs.forEach(inp => {
                                    inp.dispatchEvent(new Event('change', { bubbles: true }));
                                    inp.dispatchEvent(new Event('input', { bubbles: true }));
                                });
                            }""")
                            print(
                                "✅ JavaScript ইভেন্ট সহ থাম্বনেইল ইনপুট ফায়ার করা"
                                " হয়েছে!",
                                flush=True,
                            )
                    except Exception as e:
                        print(f"ইনপুট নোটিশ: {e}", flush=True)

                print(
                    "⏳ থাম্বনেইল ক্লাউডে সেভ ও প্রিভিউ হওয়ার অপেক্ষা (১৫"
                    " সেকেন্ড)...",
                    flush=True,
                )
                time.sleep(15)

            # ৩. এডিটরে কন্টেন্ট ও ছবি বসানো
            print("✍️ ব্লগের আসল ছবি ও কন্টেন্ট বসানো হচ্ছে...", flush=True)
            editor = page.locator(
                ".ql-editor, div[contenteditable='true']"
            ).first
            editor.scroll_into_view_if_needed()
            editor.click(force=True)
            page.evaluate(
                """([selector, html]) => {
                    const el = document.querySelector(selector);
                    if (el) { 
                        el.innerHTML = html; 
                        el.dispatchEvent(new Event('input', { bubbles: true })); 
                    }
                }""",
                [".ql-editor", formatted_body],
            )
            time.sleep(3)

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

            logged_in_now = handle_login_modal(page)
            if logged_in_now:
                print(
                    "🚀 লগইন শেষে আবার Publish বাটনে ক্লিক করা হচ্ছে...",
                    flush=True,
                )
                page.evaluate(
                    """() => {
                        window.scrollTo(0, document.body.scrollHeight);
                        const btns = Array.from(document.querySelectorAll('button'));
                        const pubBtn = btns.find(b => b.textContent.trim() === 'Publish' && !b.closest('.ant-modal') && !b.closest('[role="dialog"]'));
                        if (pubBtn) pubBtn.click();
                    }"""
                )
                time.sleep(3)

            # ৫. 'Preparing to publish' মোডাল শেষ হওয়া পর্যন্ত অপেক্ষা
            print(
                "⏳ 'Preparing to publish' প্রসেসিং শেষ হওয়ার অপেক্ষা...",
                flush=True,
            )
            try:
                page.wait_for_selector(
                    "text='Preparing to publish'", state="detached", timeout=40000
                )
                print(
                    "✅ ইমেজ প্রসেসিং ও প্রিপেয়ারিং সম্পন্ন হয়েছে!", flush=True
                )
            except Exception:
                pass
            time.sleep(2)

            # ৬. ক্যাটাগরি মোডাল যদি ড্রপডাউন সিলেক্ট করতে বলে
            try:
                cat_dropdown = page.locator(
                    ".ant-select-selection-search-input, .ant-select"
                ).first
                if cat_dropdown.count() > 0 and cat_dropdown.is_visible():
                    cat_dropdown.click(force=True)
                    time.sleep(1)
                    first_opt = page.locator(
                        ".ant-select-item-option, [role='option']"
                    ).first
                    if first_opt.count() > 0 and first_opt.is_visible():
                        first_opt.click(force=True)
                        time.sleep(0.5)
            except Exception:
                pass

            # ৭. ক্যাটাগরি মোডালের ফাইনাল নীল Publish বাটনে ক্লিক
            cat_publish_btn = page.locator(
                "div[role='dialog'] button:has-text('Publish'), .ant-modal"
                " button:has-text('Publish')"
            ).last
            if cat_publish_btn.count() > 0 and cat_publish_btn.is_visible():
                print(
                    "🎯 ক্যাটাগরি মোডালের ফাইনাল নীল Publish বাটনে ক্লিক করা"
                    " হচ্ছে...",
                    flush=True,
                )
                cat_publish_btn.click(force=True)
            else:
                page.evaluate("""() => {
                    const modal = document.querySelector('div[role="dialog"], .ant-modal');
                    if (modal) {
                        const btns = Array.from(modal.querySelectorAll('button'));
                        const finalBtn = btns.find(b => b.textContent.trim() === 'Publish');
                        if (finalBtn) finalBtn.click();
                    }
                }""")

            # সাবমিটের পর পেজ আপডেট ও স্ক্রিনশট
            print("⏳ পোস্ট লাইভ হওয়ার অপেক্ষা করা হচ্ছে...", flush=True)
            for wait_round in range(1, 8):
                time.sleep(3)
                current_url = page.url.lower()

                if (
                    f"/authors/{SEREY_USER.lower()}" in current_url
                    and "write" not in current_url
                ):
                    print(
                        f"🎉🎉 ব্রাউজার সফলভাবে পোস্ট পেজে রিডাইরেক্ট হয়েছে:"
                        f" {title}",
                        flush=True,
                    )
                    page.screenshot(path="serey_post_result.png")
                    browser.close()
                    return True

                if is_post_live_on_serey(title):
                    print(
                        "🎉🎉 পোস্টটি ১০০% নিশ্চিতভাবে সেরি প্রোফাইলে লাইভ পাওয়া"
                        f" গেছে: {title}",
                        flush=True,
                    )
                    page.screenshot(path="serey_post_result.png")
                    browser.close()
                    return True

                print(f"অপেক্ষা করা হচ্ছে ({wait_round}/7)...", flush=True)

            page.screenshot(path="serey_post_result.png")
        except Exception as e:
            print(f"❌ ব্রাউজার অটোমেশন এরর: {e}", flush=True)
            try:
                page.screenshot(path="serey_post_result.png")
            except Exception:
                pass
        finally:
            browser.close()
            if os.path.exists(thumb_file_path):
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
            f"আজকের দৈনিক সীমা ({MAX_DAILY_POSTS} টি পোস্ট) পূর্ণ হয়েছে।",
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
    print(f"🖼️ পোস্টের প্রথম ছবি (থাম্বনেইল): {first_image_url}", flush=True)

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

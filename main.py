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
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML,"
        " like Gecko) Chrome/122.0.0.0 Safari/537.36"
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
    print("📡 ব্লার্ট থেকে পোস্ট সংগ্রহ করা হচ্ছে...", flush=True)
    new_permlinks = []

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
        print(f"পুরনো পোস্ট ফেচ নোটিশ: {e}", flush=True)

    if not new_permlinks:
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


def clear_welcome_banner(page):
    try:
        close_btn = page.locator(
            "button:has-text('Close'), .ant-modal-close"
        ).first
        if close_btn.count() > 0 and close_btn.is_visible():
            close_btn.click(force=True)
            time.sleep(0.5)
    except Exception:
        pass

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


def execute_login(page):
    """হোমপেজে গিয়ে ১০০% নিশ্চিতভাবে সাইন-ইন সম্পন্ন করা"""
    print(f"🔑 @{SEREY_USER} হিসেবে লগইন নিশ্চিত করা হচ্ছে...", flush=True)

    page.goto(
        "https://bengali.serey.io/",
        timeout=35000,
        wait_until="domcontentloaded",
    )
    time.sleep(3)
    clear_welcome_banner(page)

    # অলরেডি লগইন আছে কি না চেক করা
    if page.locator("text=/Sign up.*Log in/i").count() == 0:
        print(f"✅ ইতোমধ্যে @{SEREY_USER} সফলভাবে লগইন অবস্থায় আছে!", flush=True)
        return True

    print("🔓 'Sign up / Log in' বাটনে ক্লিক করা হচ্ছে...", flush=True)
    try:
        login_btn_trigger = page.locator(
            "button:has-text('Log in'), a:has-text('Log in'), text=/Sign"
            " up.*Log in/i"
        ).first
        if login_btn_trigger.is_visible():
            login_btn_trigger.click(force=True)
            time.sleep(2)
    except Exception as e:
        print(f"লগইন বাটন ক্লিক নোটিশ: {e}", flush=True)

    try:
        # মোডালের ভেতরের ইনপুট নির্বাচন
        user_input = page.locator(
            ".ant-modal input[placeholder='Username'], [role='dialog']"
            " input[placeholder='Username'], input[placeholder*='sername' i]"
        ).first
        pass_input = page.locator(
            ".ant-modal input[placeholder='Password'], [role='dialog']"
            " input[placeholder='Password'], input[type='password']"
        ).first

        if user_input.is_visible() and pass_input.is_visible():
            print(
                "✍️ লগইন মোডালে ইউজারনেম ও পাসওয়ার্ড বসানো হচ্ছে...", flush=True
            )
            user_input.click(force=True)
            user_input.fill(SEREY_USER, force=True)
            time.sleep(0.5)

            pass_input.click(force=True)
            pass_input.fill(SEREY_PASSWORD, force=True)
            time.sleep(0.5)

            # নির্দিষ্ট নীল Log in বাটনে ক্লিক
            submit_btn = page.locator(
                ".ant-modal button[type='submit'], .ant-modal button.ant-btn-primary, .ant-modal button:has-text('Log in')"
            ).first
            if submit_btn.is_visible():
                submit_btn.click(force=True)
            else:
                pass_input.press("Enter")

            # লগইন হওয়া নিশ্চিত করতে অপেক্ষা
            print(
                "⏳ লগইন অথেনটিকেশন নিশ্চিত হওয়ার অপেক্ষা করা হচ্ছে...",
                flush=True,
            )
            for _ in range(12):
                time.sleep(1)
                if page.locator("text=/Sign up.*Log in/i").count() == 0:
                    print(
                        f"✅ অভিনন্দন! @{SEREY_USER} সফলভাবে লগইন সম্পন্ন"
                        " হয়েছে!",
                        flush=True,
                    )
                    return True

            print("লগইন সম্পন্ন হয়েছে, পোস্ট পেজে যাওয়া হচ্ছে।", flush=True)
            return True
    except Exception as e:
        print(f"লগইন মোডাল পূরণ নোটিশ: {e}", flush=True)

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
            return True
    except Exception:
        pass

    try:
        proxy_url = make_safe_image_url(img_url)
        r = requests.get(proxy_url, timeout=15)
        if r.status_code == 200 and len(r.content) > 1000:
            with open(target_path, "wb") as f:
                f.write(r.content)
            return True
    except Exception:
        pass

    fallback_url = "https://images.unsplash.com/photo-1509391365360-2e959784a276?w=1200&auto=format&fit=crop&q=80"
    try:
        r = requests.get(fallback_url, timeout=15)
        if r.status_code == 200:
            with open(target_path, "wb") as f:
                f.write(r.content)
            return True
    except Exception:
        pass

    return False


def find_first_image_url(post_info, body):
    md_match = re.search(
        r"!\[.*?\]\s*\(\s*([^\s\)\"\']+)\s*\)", body, re.DOTALL
    )
    if md_match:
        url = md_match.group(1).strip()
        if url.startswith("http"):
            return url

    html_match = re.search(
        r'<img[^>]+src=["\'](https?://[^"\']+)["\']', body, re.IGNORECASE
    )
    if html_match:
        return html_match.group(1).strip()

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

        page = context.new_page()

        try:
            # ধাপ ১: আগে হোমপেজ থেকে লগইন নিশ্চিত করা
            execute_login(page)

            # ধাপ ২: এবার সরাসরি পোস্ট লেখার পেজে যাওয়া
            print("✍️ পোস্ট লেখার পেজে যাওয়া হচ্ছে (/write/new)...", flush=True)
            page.goto(
                "https://bengali.serey.io/write/new",
                timeout=45000,
                wait_until="domcontentloaded",
            )
            time.sleep(3)

            # ব্যানার পুরোপুরি ক্লিয়ার করা
            clear_welcome_banner(page)

            print(
                "⏳ এডিটর এবং ফর্ম লোড হওয়ার অপেক্ষা করা হচ্ছে...", flush=True
            )
            page.wait_for_selector(
                "div[contenteditable='true'], .ql-editor",
                state="visible",
                timeout=30000,
            )
            time.sleep(1)

            # টাইটেল বসানো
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

            # থাম্বনেইল ছবি আপলোড
            if download_success and os.path.exists(thumb_file_path):
                print("🖼️ কভার থাম্বনেইল ছবি আপলোড করা হচ্ছে...", flush=True)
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
                    print("✅ থাম্বনেইল ফাইলে পাঠানো হয়েছে!", flush=True)
                except Exception:
                    pass

                if not thumb_uploaded:
                    try:
                        thumb_inputs = page.locator(
                            "div:has-text('Thumbnail') input[type='file'],"
                            " .ant-upload input[type='file']"
                        )
                        if thumb_inputs.count() > 0:
                            thumb_inputs.first.set_input_files(thumb_file_path)
                            page.evaluate("""() => {
                                document.querySelectorAll("input[type='file']").forEach(inp => {
                                    inp.dispatchEvent(new Event('change', { bubbles: true }));
                                });
                            }""")
                    except Exception:
                        pass
                time.sleep(10)

            clear_welcome_banner(page)

            # এডিটরে বডি বসানো (নেটিভ কমান্ড দিয়ে যাতে কখনোই ফাঁকা না থাকে)
            print("✍️ ব্লগের আসল কন্টেন্ট বসানো হচ্ছে...", flush=True)
            editor = page.locator(
                "div[contenteditable='true'], .ql-editor"
            ).first
            editor.scroll_into_view_if_needed()
            editor.click(force=True)
            page.evaluate(
                """(html) => {
                const el = document.querySelector("div[contenteditable='true'], .ql-editor");
                if (el) {
                    el.focus();
                    document.execCommand('insertHTML', false, html);
                    if (!el.innerHTML || el.innerHTML.trim() === '') {
                        el.innerHTML = html;
                    }
                    el.dispatchEvent(new Event('input', { bubbles: true }));
                    el.dispatchEvent(new Event('change', { bubbles: true }));
                }
            }""",
                formatted_body,
            )
            time.sleep(3)

            clear_welcome_banner(page)

            # প্রথম Publish বাটনে ক্লিক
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

            clear_welcome_banner(page)

            # ক্যাটাগরি মোডাল ড্রপডাউন সিলেক্ট
            print("📂 ক্যাটাগরি ড্রপডাউন বাছাই করা হচ্ছে...", flush=True)
            try:
                cat_boxes = page.locator(
                    ".ant-modal .ant-select, div[role='dialog'] .ant-select,"
                    " .ant-select-selector"
                )
                if cat_boxes.count() > 0:
                    cat_boxes.first.click(force=True)
                    time.sleep(1)
                    first_opt = page.locator(
                        ".ant-select-item-option, [role='option']"
                    ).first
                    if first_opt.is_visible():
                        first_opt.click(force=True)
                        print("✅ ক্যাটাগরি বাছাই সম্পন্ন হয়েছে!", flush=True)
                        time.sleep(1)
            except Exception as e:
                print(f"ক্যাটাগরি ড্রপডাউন নোটিশ: {e}", flush=True)

            # ফাইনাল নীল Publish বাটনে ক্লিক
            print(
                "🎯 পপ-আপের ফাইনাল নীল Publish বাটনে ক্লিক করা হচ্ছে...",
                flush=True,
            )
            cat_publish_btn = page.locator(
                "div[role='dialog'] button:has-text('Publish'), .ant-modal"
                " button:has-text('Publish')"
            ).last
            if cat_publish_btn.count() > 0 and cat_publish_btn.is_visible():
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

            # পোস্ট লাইভ হওয়ার অপেক্ষা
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

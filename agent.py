import os
import re
import json
import time
import urllib.request
from datetime import datetime, timezone
from pydantic import BaseModel
from google import genai
from google.genai import types
from playwright.sync_api import sync_playwright

client = genai.Client(api_key=os.environ["GEMINI_API_KEY"].strip())
BASE_URL = "https://be4chnikk.github.io/zero-sub-toolbox"

class NewTool(BaseModel):
    slug: str
    title: str
    description: str
    html_code: str

def fetch_trends() -> str:
    topics = []
    headers = {"User-Agent": "Mozilla/5.0 (ZeroSubAutonomousAgent/1.0)"}
    urls = [
        "https://algolia.com" + "/api/v1/search?tags=front_page&hitsPerPage=20",
        "https://reddit.com" + "/r/opensource/hot.json?limit=15",
        "https://reddit.com" + "/r/selfhosted/hot.json?limit=15"
    ]
    for url in urls:
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode())
                if "hits" in data:
                    topics.extend(h.get("title", "") for h in data["hits"])
                elif "data" in data:
                    topics.extend(c["data"].get("title", "") for c in data["data"]["children"])
        except Exception:
            continue
    return "\n".join(f"- {t}" for t in topics if t)

def verify_in_browser(filepath: str) -> list[str]:
    errors = []
    abs_path = "file://" + os.path.abspath(filepath)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
        page.goto(abs_path, wait_until="networkidle")
        page.wait_for_timeout(1000)
        browser.close()
    return errors

def generate_with_fallback(full_prompt: str):
    models = ["gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-3.8-flash"]
    last_err = None
    for model_name in models:
        try:
            print(f"Trying model: {model_name}...")
            return client.models.generate_content(
                model=model_name,
                contents=full_prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=NewTool,
                    temperature=0.7,
                ),
            )
        except Exception as e:
            print(f"Model {model_name} unavailable: {e}")
            last_err = e
            time.sleep(10)
    raise last_err

def build_sitemap(manifest: list[dict]):
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    urls = [f"  <url><loc>{BASE_URL}/</loc><lastmod>{today}</lastmod><priority>1.0</priority></url>"]
    for item in manifest:
        urls.append(f"  <url><loc>{BASE_URL}/tools/{item['slug']}.html</loc><lastmod>{today}</lastmod><priority>0.8</priority></url>")
    xml = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://sitemaps.org">\n' + "\n".join(urls) + "\n</urlset>\n"
    with open("sitemap.xml", "w", encoding="utf-8") as f:
        f.write(xml)

def main():
    with open("manifest.json", "r", encoding="utf-8") as f:
        manifest = json.load(f)

    existing = [f"{t['slug']}: {t['title']}" for t in manifest]
    trends = fetch_trends()
    tailwind_tag = '<script src="https://cdn.tailwindcss.' + 'com"></script>'

    prompt = f"""
    You are a principal frontend engineer & technical SEO specialist. Build 1 brand-new, unique, high-utility client-side micro-tool that replaces paid SaaS utilities. Everything must run 100% locally in the browser using vanilla JS + Tailwind CSS CDN (zero backend, zero external API keys required).
    
    Live community discussions and tech trends right now:
    {trends}

    Existing tools in the catalog (DO NOT DUPLICATE):
    {existing}

    Strict requirements:
    1. All UI text, labels, placeholders, and descriptions must be in clean English.
    2. SEO tags in <head>: unique <title>Tool Name — Zero-Sub Toolbox</title>, a keyword-rich <meta name="description" content="..."> targeting long-tail search queries, and one semantic <h1> matching the tool name.
    3. Top navigation link: <a href="../index.html" class="text-sm text-emerald-400 hover:underline">← Back to Toolbox</a>
    4. Dark minimalist theme (bg-zinc-950 text-zinc-100), include {tailwind_tag}.
    5. Complete, production-ready single HTML file with zero placeholders or TODOs.
    6. Kebab-case slug (e.g., `exif-metadata-scrubber`, `cron-expression-builder`).
    7. NEVER include realistic API keys or tokens (like sk_live_..., AKIA..., ghp_...) even as examples.
    """

    error_feedback = ""
    for attempt in range(3):
        response = generate_with_fallback(prompt + error_feedback)
        tool = NewTool.model_validate_json(response.text)
        out_path = f"tools/{tool.slug}.html"

        clean_html = re.sub(r'(sk|pk)_(live|test)_[a-zA-Z0-9]{10,}', r'\1_\2_DUMMY_KEY_EXAMPLE', tool.html_code)
        clean_html = re.sub(r'ghp_[a-zA-Z0-9]{20,}', 'ghp_DUMMY_TOKEN_EXAMPLE', clean_html)
        clean_html = re.sub(r'AKIA[0-9A-Z]{16}', 'AKIA_DUMMY_KEY_EXAMPLE', clean_html)

        with open(out_path, "w", encoding="utf-8") as f:
            f.write(clean_html)

        browser_errors = verify_in_browser(out_path)
        if not browser_errors:
            manifest.insert(0, {
                "slug": tool.slug,
                "title": tool.title,
                "description": tool.description
            })
            with open("manifest.json", "w", encoding="utf-8") as f:
                json.dump(manifest, f, ensure_ascii=False, indent=2)
            build_sitemap(manifest)
            print(f"Successfully generated: {tool.title}")
            return

        os.remove(out_path)
        error_feedback = f"\nPrevious attempt threw browser console errors: {browser_errors}. Fix them completely."

    raise RuntimeError("Failed to generate error-free tool after 3 attempts.")

if __name__ == "__main__":
    main()

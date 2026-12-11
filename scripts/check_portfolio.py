"""Check every portfolio page and its same-origin HTML/CSS resources."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import time
from urllib.parse import urldefrag, urljoin, urlsplit
from urllib.request import Request, urlopen


class References(HTMLParser):
    def __init__(self):
        super().__init__()
        self.urls = set()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        for key in ('src', 'poster'):
            if attrs.get(key):
                self.urls.add(attrs[key])
        if tag in ('a', 'link') and attrs.get('href'):
            self.urls.add(attrs['href'])
        if attrs.get('srcset') and not attrs['srcset'].startswith('data:'):
            self.urls.update(item.strip().split()[0] for item in attrs['srcset'].split(',') if item.strip())
        self.urls.update(css_urls(attrs.get('style', '')))


def css_urls(text):
    return {match.group(2).strip() for match in re.finditer(r'url\(\s*([\'"]?)(.*?)\1\s*\)', text, re.S)}


def fetch(url):
    error = None
    for attempt in range(3):
        try:
            request = Request(url, headers={'User-Agent': 'Portfolio-Link-Check/1.0'})
            with urlopen(request, timeout=30) as response:
                content_type = response.headers.get_content_type()
                body = response.read() if content_type in ('text/html', 'text/css') else b''
                return url, content_type, body.decode('utf-8', errors='replace'), None
        except Exception as exc:
            error = str(exc)
            if attempt < 2:
                time.sleep(5 * (attempt + 1))
    return url, '', '', error


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url', default='https://rotov-saity.ru/')
    parser.add_argument('--index', default='index.html')
    args = parser.parse_args()
    source = Path(args.index).read_text(encoding='utf-8')
    match = re.search(r'<script\b[^>]*\bid=[\'"]data[\'"][^>]*>(.*?)</script>', source, re.S)
    if not match:
        raise SystemExit('Portfolio data block was not found')
    data = json.loads(match.group(1))
    cases = data['cases']
    if not cases:
        raise SystemExit('Portfolio case list is empty')
    origin = urlsplit(args.base_url).netloc
    pending = {args.base_url, *(case['url'] for case in cases)}
    for ref in [data.get('photo'), *(case.get(key) for case in cases for key in ('desktop', 'mobile'))]:
        if ref:
            absolute = urljoin(args.base_url, ref)
            if urlsplit(absolute).netloc == origin:
                pending.add(absolute)
    checked, failures = set(), []
    with ThreadPoolExecutor(max_workers=6) as pool:
        while pending:
            batch = sorted(pending - checked)
            pending = set()
            checked.update(batch)
            for url, content_type, body, error in pool.map(fetch, batch):
                if error:
                    failures.append((url, error))
                    print(f'FAIL {url}: {error}', flush=True)
                    continue
                refs = set()
                if content_type == 'text/html':
                    html = References()
                    html.feed(body)
                    refs.update(html.urls)
                    for style in re.findall(r'<style\b[^>]*>(.*?)</style>', body, re.S):
                        refs.update(css_urls(style))
                elif content_type == 'text/css':
                    refs.update(css_urls(body))
                for ref in refs:
                    if not ref or ref.startswith(('#', 'data:', 'mailto:', 'tel:', 'javascript:')):
                        continue
                    absolute = urldefrag(urljoin(url, ref))[0]
                    parsed = urlsplit(absolute)
                    if parsed.scheme in ('http', 'https') and parsed.netloc == origin and absolute not in checked:
                        pending.add(absolute)
            print(f'Checked {len(checked)} URLs; {len(failures)} failures', flush=True)
    print(f'Portfolio cases: {len(cases)}; URLs checked: {len(checked)}; failures: {len(failures)}')
    raise SystemExit(bool(failures))


if __name__ == '__main__':
    main()

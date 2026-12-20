#!/usr/bin/env python3
"""spider: download the images of a website, optionally recursively."""

import argparse
import io
import os
import re
import sys
from collections import deque
from html.parser import HTMLParser
from urllib.parse import unquote, urldefrag, urljoin, urlparse

import requests
from PIL import Image

EXTENSIONS = (".jpg", ".jpeg", ".png", ".gif", ".bmp")
DEFAULT_DEPTH = 5
DEFAULT_PATH = "./data/"
TIMEOUT = 10
FORMATS = ("JPEG", "PNG", "GIF", "BMP")


class PageParser(HTMLParser):
    """Collect the image URLs and the links of one HTML page."""

    def __init__(self):
        super().__init__()
        self.images = []
        self.links = []
        self.base = None

    def handle_starttag(self, tag, attrs):
        attrs = {name: value.strip() for name, value in attrs if value}
        if tag in ("img", "source"):
            for name in ("src", "data-src"):
                if name in attrs:
                    self.images.append(attrs[name])
            # srcset looks like "a.png 1x, b.png 2x"
            self.images += re.findall(r"[\s,]*(\S*[^\s,])(?:\s+[^,]*)?",
                                      attrs.get("srcset", ""))
        elif tag in ("a", "area") and "href" in attrs:
            self.links.append(attrs["href"])
        elif tag == "base" and "href" in attrs and self.base is None:
            self.base = attrs["href"]


def is_image_url(url):
    return urlparse(url).path.lower().endswith(EXTENSIONS)


def absolute_url(base, link):
    """Return an absolute http(s) URL without fragment, or None."""
    try:
        url = urldefrag(urljoin(base, link)).url
        return url if urlparse(url).scheme in ("http", "https") else None
    except ValueError:
        return None


def file_name(url):
    """Build a safe local file name from an image URL."""
    name = os.path.basename(unquote(urlparse(url).path)).replace("\0", "")
    stem, ext = os.path.splitext(name)
    # most file systems limit a name to 255 bytes
    stem = stem.encode()[:200].decode(errors="ignore")
    return (stem or "image") + ext


def is_valid_image(content):
    """Decode the data: the URL and the Content-Type can both be wrong."""
    try:
        with Image.open(io.BytesIO(content), formats=FORMATS) as image:
            image.load()  # fails on truncated or damaged pixel data
        return True
    except Exception:  # decoders raise many different error types
        return False


class Spider:
    def __init__(self, save_path, max_depth):
        self.save_path = save_path
        self.max_depth = max_depth
        self.session = requests.Session()
        self.session.headers["User-Agent"] = "Mozilla/5.0 (42 spider)"
        self.tried_images = set()
        self.saved_urls = set()
        self.failed_urls = set()
        self.count = 0
        os.makedirs(save_path, exist_ok=True)

    def get(self, url):
        response = self.session.get(url, timeout=TIMEOUT, stream=True)
        response.raise_for_status()
        return response

    def save(self, url, content):
        """Write a valid image without overwriting a different file."""
        if not is_valid_image(content):
            self.failed_urls.add(url)
            print(f"Skipped: {url}: not a valid image", file=sys.stderr)
            return
        stem, ext = os.path.splitext(file_name(url))
        path = os.path.join(self.save_path, stem + ext)
        number = 1
        while os.path.exists(path):
            with open(path, "rb") as file:
                if file.read() == content:
                    self.saved_urls.add(url)
                    return
            path = os.path.join(self.save_path, f"{stem}_{number}{ext}")
            number += 1
        with open(path, "wb") as file:
            file.write(content)
        self.saved_urls.add(url)
        self.count += 1
        print(f"Downloaded: {url} -> {path}")

    def download(self, url):
        if url in self.tried_images:
            return
        self.tried_images.add(url)
        try:
            with self.get(url) as response:
                # a URL ending in .jpg can be an HTML page, to be crawled
                kind = response.headers.get("Content-Type", "").lower()
                if "html" not in kind:
                    self.save(url, response.content)
        except (requests.RequestException, OSError, ValueError) as error:
            self.failed_urls.add(url)
            print(f"Error: {url}: {error}", file=sys.stderr)

    def crawl(self, start):
        """Breadth-first walk: each page is reached by its shortest path."""
        queue = deque([(start, 0)])
        seen = {start}
        hosts = {urlparse(start).netloc.lower()}
        success = False

        while queue:
            url, depth = queue.popleft()
            if url in self.saved_urls or url in self.failed_urls:
                continue
            try:
                with self.get(url) as response:
                    final = response.url
                    kind = response.headers.get("Content-Type", "").lower()
                    host = urlparse(final).netloc.lower()
                    if url == start:
                        success = True
                        hosts.add(host)
                    if host not in hosts:
                        continue
                    if is_image_url(final) and "html" not in kind:
                        self.save(final, response.content)
                        continue
                    if "html" not in kind:
                        continue
                    try:
                        page = response.content.decode(
                            response.encoding or "utf-8", errors="replace")
                    except LookupError:
                        page = response.content.decode(errors="replace")
            except (requests.RequestException, OSError, ValueError) as error:
                print(f"Error: {url}: {error}", file=sys.stderr)
                continue

            print(f"Scraping [{depth}/{self.max_depth}]: {url}")
            parser = PageParser()
            parser.feed(page)
            parser.close()
            base = absolute_url(final, parser.base or "") or final
            links = [absolute_url(base, link) for link in parser.links]
            images = [absolute_url(base, src) for src in parser.images]

            for image in images + links:
                if image and is_image_url(image):
                    self.download(image)

            if depth >= self.max_depth:
                continue
            for link in links:
                if (link and link not in seen
                        and urlparse(link).netloc.lower() in hosts):
                    seen.add(link)
                    queue.append((link, depth + 1))
        return success


def depth_value(text):
    value = int(text)
    if value < 0:
        raise argparse.ArgumentTypeError("depth must be 0 or more")
    return value


def main():
    parser = argparse.ArgumentParser(
        prog="spider", description="Download the images of a website.")
    parser.add_argument("-r", action="store_true", dest="recursive",
                        help="download recursively")
    parser.add_argument("-l", type=depth_value, dest="level", metavar="N",
                        help="maximum depth, with -r (default: 5)")
    parser.add_argument("-p", dest="path", default=DEFAULT_PATH,
                        help="folder for the files (default: ./data/)")
    parser.add_argument("url", metavar="URL")
    args = parser.parse_args()

    if args.level is not None and not args.recursive:
        parser.error("-l can only be used with -r")
    depth = 0
    if args.recursive:
        depth = DEFAULT_DEPTH if args.level is None else args.level

    url = args.url if "://" in args.url else "https://" + args.url
    url = absolute_url(url, "")
    if url is None:
        parser.error("URL must be a valid http or https address")

    try:
        spider = Spider(args.path, depth)
        success = spider.crawl(url)
    except OSError as error:
        sys.exit(f"Error: {error}")
    except KeyboardInterrupt:
        sys.exit(130)
    print(f"Done: {spider.count} new file(s) in {args.path}")
    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()

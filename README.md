# Spider

A Python web crawler that downloads valid JPEG, PNG, GIF, and BMP images from a web page, with optional recursive crawling and configurable depth and output directory.

## Requirements

- Python 3
- `requests`
- Pillow

Install dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Usage

```bash
./spider [-r] [-l N] [-p PATH] URL
```

- `-r`: crawl recursively
- `-l N`: maximum crawl depth (default: `5`)
- `-p PATH`: image destination directory (default: `./data/`)

Examples:

```bash
./spider https://example.com
./spider -r -l 2 -p ./images https://example.com
```

The crawler stays on the starting host for pages and validates downloaded image data before saving it.

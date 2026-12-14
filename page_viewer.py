#!/usr/bin/env python3
"""Simple viewer for newspaper OCR XML files with bounding box overlay - Flask version."""

from flask import Flask, render_template, send_file, jsonify, request
from pathlib import Path
from dataclasses import dataclass
from functools import lru_cache
import xml.etree.ElementTree as ET
import io

from PIL import Image

from alto_utils import ALTO_NS, find_newspaper_dirs, find_ocr_pairs

app = Flask(__name__)


@dataclass
class TextBox:
    """A text element with its bounding box."""
    content: str
    x: int
    y: int
    width: int
    height: int


@dataclass
class TextLine:
    """A text line with its bounding box."""
    x: int
    y: int
    width: int
    height: int


@dataclass
class Illustration:
    """An illustration with its bounding box."""
    x: int
    y: int
    width: int
    height: int
    type: str


@dataclass
class ComposedBlock:
    """A composed block (article) with its bounding box."""
    x: int
    y: int
    width: int
    height: int
    id: str


# Longest side of the page image at 100% zoom, and the upscale limit
BASE_DISPLAY_SIZE = 3200
MAX_BASE_SCALE = 4.0

# Global state
_pairs: list[tuple[Path, Path]] = []
_base_dir: Path | None = None


def parse_alto_xml(xml_path: Path) -> tuple[list[TextBox], list[TextLine], list[Illustration], list[ComposedBlock], int, int]:
    """Parse ALTO XML and return text boxes, text lines, illustrations, composed blocks, and page dimensions."""
    tree = ET.parse(xml_path)
    root = tree.getroot()

    page = root.find(".//alto:Page", ALTO_NS)
    page_width = int(page.get("WIDTH", 0))
    page_height = int(page.get("HEIGHT", 0))

    boxes = []
    for string in root.findall(".//alto:String", ALTO_NS):
        boxes.append(TextBox(
            content=string.get("CONTENT", ""),
            x=int(string.get("HPOS", 0)),
            y=int(string.get("VPOS", 0)),
            width=int(string.get("WIDTH", 0)),
            height=int(string.get("HEIGHT", 0))
        ))

    lines = []
    for line in root.findall(".//alto:TextLine", ALTO_NS):
        lines.append(TextLine(
            x=int(line.get("HPOS", 0)),
            y=int(line.get("VPOS", 0)),
            width=int(line.get("WIDTH", 0)),
            height=int(line.get("HEIGHT", 0))
        ))

    illustrations = []
    for ill in root.findall(".//alto:Illustration", ALTO_NS):
        illustrations.append(Illustration(
            x=int(ill.get("HPOS", 0)),
            y=int(ill.get("VPOS", 0)),
            width=int(ill.get("WIDTH", 0)),
            height=int(ill.get("HEIGHT", 0)),
            type=ill.get("TYPE", "")
        ))

    composed_blocks = []
    for block in root.findall(".//alto:ComposedBlock", ALTO_NS):
        composed_blocks.append(ComposedBlock(
            x=int(block.get("HPOS", 0)),
            y=int(block.get("VPOS", 0)),
            width=int(block.get("WIDTH", 0)),
            height=int(block.get("HEIGHT", 0)),
            id=block.get("ID", "")
        ))

    return boxes, lines, illustrations, composed_blocks, page_width, page_height


def init_pairs():
    """Initialize the OCR pairs."""
    global _pairs, _base_dir
    if not _pairs:
        dirs = find_newspaper_dirs()
        if dirs:
            _base_dir = dirs[0]
            _pairs = find_ocr_pairs(_base_dir)


@lru_cache(maxsize=None)
def get_image_dims(image_path: Path) -> tuple[int, int]:
    """Get image dimensions (reads only the header)."""
    with Image.open(image_path) as img:
        return img.width, img.height


def get_base_scale(image_path: Path) -> float:
    """Scale from original image pixels to display pixels at 100% zoom."""
    img_width, img_height = get_image_dims(image_path)
    return min(BASE_DISPLAY_SIZE / img_width, BASE_DISPLAY_SIZE / img_height, MAX_BASE_SCALE)


@lru_cache(maxsize=None)
def get_page_data(index: int) -> dict:
    """Page data with box coordinates in display pixels at 100% zoom.

    The client multiplies by the zoom factor, so zooming needs no new request.
    """
    xml_path, image_path = _pairs[index]
    boxes, lines, illustrations, composed_blocks, page_width, page_height = parse_alto_xml(xml_path)

    img_width, img_height = get_image_dims(image_path)
    base_scale = get_base_scale(image_path)
    scale_x = img_width / page_width * base_scale
    scale_y = img_height / page_height * base_scale

    def scale_box(b):
        return {
            "x": round(b.x * scale_x, 2),
            "y": round(b.y * scale_y, 2),
            "width": round(b.width * scale_x, 2),
            "height": round(b.height * scale_y, 2),
        }

    return {
        "filename": xml_path.stem,
        "total_pages": len(_pairs),
        "display_width": round(img_width * base_scale, 2),
        "display_height": round(img_height * base_scale, 2),
        "boxes": [{**scale_box(b), "content": b.content} for b in boxes],
        "lines": [scale_box(line) for line in lines],
        "illustrations": [{**scale_box(i), "type": i.type} for i in illustrations],
        "composed_blocks": [{**scale_box(c), "id": c.id} for c in composed_blocks],
    }


@lru_cache(maxsize=2)
def load_image(image_path: Path, reduce: int) -> Image.Image:
    """Decode an image; JPEG 2000 is decoded at 1/2**reduce resolution, which is much faster."""
    with Image.open(image_path) as img:
        if reduce and img.format == "JPEG2000":
            img.reduce = reduce
        img.load()
        if img.mode not in ("RGB", "L"):
            return img.convert("RGB")
        return img.copy()


@lru_cache(maxsize=32)
def render_image(image_path: Path, zoom: int) -> bytes:
    """Return the page image as JPEG bytes, scaled for the given zoom."""
    orig_width, orig_height = get_image_dims(image_path)
    img_scale = get_base_scale(image_path) * zoom / 100.0
    display_width = max(1, int(orig_width * img_scale))
    display_height = max(1, int(orig_height * img_scale))

    # Decode at the lowest resolution that is still at least the display size
    reduce = 0
    while (reduce < 5
           and orig_width >> (reduce + 1) >= display_width
           and orig_height >> (reduce + 1) >= display_height):
        reduce += 1

    image = load_image(image_path, reduce)
    image = image.resize((display_width, display_height), Image.Resampling.BILINEAR)

    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=85)
    return buffer.getvalue()


@app.route("/")
def index():
    """Serve the main viewer page."""
    init_pairs()
    return render_template("page_viewer.html")


@app.route("/api/info")
def api_info():
    """Return basic info about available pages."""
    init_pairs()
    return jsonify({
        "total_pages": len(_pairs),
        "base_dir": str(_base_dir) if _base_dir else None
    })


@app.route("/api/page/<int:index>")
def api_page(index: int):
    """Return page data (boxes and dimensions) for a specific page."""
    init_pairs()

    if not _pairs or index < 0 or index >= len(_pairs):
        return jsonify({"error": "Page not found"})

    try:
        return jsonify(get_page_data(index))
    except Exception as e:
        return jsonify({"error": str(e)})


@app.route("/api/image/<int:index>")
def api_image(index: int):
    """Return the base image without bounding boxes (cached)."""
    init_pairs()

    if not _pairs or index < 0 or index >= len(_pairs):
        return "Not found", 404

    _, image_path = _pairs[index]
    zoom = request.args.get("zoom", 100, type=int)
    if not 1 <= zoom <= 400:
        return "Invalid zoom", 400

    try:
        jpeg_bytes = render_image(image_path, zoom)
    except Exception as e:
        return str(e), 500

    response = send_file(io.BytesIO(jpeg_bytes), mimetype="image/jpeg")
    response.cache_control.max_age = 3600
    return response


def main():
    """Main entry point."""
    dirs = find_newspaper_dirs()
    if not dirs:
        print("No unpacked newspaper directories found. Run unpack.py first.")
        return

    print(f"Loading from: {dirs[0]}")
    print("Starting server at http://127.0.0.1:5001/")
    app.run(host="127.0.0.1", port=5001, debug=False)


if __name__ == "__main__":
    main()

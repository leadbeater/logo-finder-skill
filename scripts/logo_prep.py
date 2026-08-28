#!/usr/bin/env python3
"""logo_prep.py — verify, trim, recolor, normalize, and contact-sheet brand logos.

Subcommands:
  rasterize IN.svg OUT.png [--width 2000]  SVG -> PNG using whatever renderer is installed
  verify FILE...                       Report format, alpha, content bbox, quality flags (JSON)
  trim IN OUT [--pad 0.04]             Crop to actual logo content (+ small margin)
  remove-bg IN OUT [--threshold 245]   Make near-white background transparent
  recolor IN OUT --color black|white|#rrggbb   Recolor all visible pixels (keeps alpha)
  normalize FILE... --out DIR [--size 260]     Equalize visual scale across a set
  contact-sheet DIR --out sheet.html [--title T]  Build an approval sheet (light + dark previews)

Requires Python 3 + Pillow. This script installs nothing: `rasterize` uses
whichever SVG renderer is already present (librsvg, ImageMagick, or Chrome).
"""
import argparse, base64, io, json, math, os, re, shutil, subprocess, sys, tempfile
from collections import Counter
from PIL import Image, ImageChops

NEAR_WHITE = 245


def load_rgba(path):
    img = Image.open(path)
    return img.convert("RGBA")


def alpha_is_used(img):
    lo, hi = img.getchannel("A").getextrema()
    return lo < 250


def content_bbox(img):
    """Bounding box of the actual logo, ignoring transparent OR near-solid background."""
    if alpha_is_used(img):
        mask = img.getchannel("A").point(lambda a: 255 if a > 10 else 0)
        return mask.getbbox()
    # No useful alpha: diff against the background colour. Sample the whole
    # border and take the most common value — averaging four corners skews the
    # estimate as soon as the logo reaches one of them, which throws off the
    # bounding box and every size decision downstream.
    rgb = img.convert("RGB")
    w, h = rgb.size
    border = ([rgb.getpixel((x, 0)) for x in range(w)]
              + [rgb.getpixel((x, h - 1)) for x in range(w)]
              + [rgb.getpixel((0, y)) for y in range(h)]
              + [rgb.getpixel((w - 1, y)) for y in range(h)])
    bg = Counter(border).most_common(1)[0][0]
    diff = ImageChops.difference(rgb, Image.new("RGB", rgb.size, bg))
    mask = diff.convert("L").point(lambda v: 255 if v > 12 else 0)
    return mask.getbbox()


def verify_one(path):
    info = {"file": path}
    ext = os.path.splitext(path)[1].lower()
    if ext == ".svg":
        info.update({"format": "SVG", "vector": True,
                     "note": "Vector source — best quality. Rasterize at high density before pixel ops."})
        return info
    try:
        img = Image.open(path)
    except Exception as e:
        info["error"] = str(e)
        return info
    rgba = img.convert("RGBA")
    w, h = rgba.size
    used = alpha_is_used(rgba)
    bbox = content_bbox(rgba)
    info.update({
        "format": img.format, "width": w, "height": h,
        "has_alpha_channel": "A" in img.getbands() or img.mode in ("RGBA", "LA", "P"),
        "alpha_actually_used": used,
        "content_bbox": bbox,
    })
    if bbox:
        cw, ch = bbox[2] - bbox[0], bbox[3] - bbox[1]
        info["content_size"] = [cw, ch]
        info["content_coverage"] = round((cw * ch) / (w * h), 3)
    flags = []
    if not used:
        flags.append("NOT truly transparent — background is baked in (run remove-bg or find a better source)")
    # Judge resolution by visual weight (sqrt of content area), not the short
    # side: a wide wordmark is legitimately short and would always trip a
    # short-side threshold. This is the same measure `normalize` scales by.
    if bbox and math.sqrt((bbox[2] - bbox[0]) * (bbox[3] - bbox[1])) < 150:
        flags.append("Low resolution — logo content is small for its shape; likely to pixelate on a slide")
    # Flag padding only when there is slack on BOTH axes, i.e. the logo could
    # actually be cropped tighter. Slack on one axis alone is what centring a
    # wide mark on a uniform-height canvas is supposed to look like.
    if bbox:
        slack_x = 1 - (bbox[2] - bbox[0]) / w
        slack_y = 1 - (bbox[3] - bbox[1]) / h
        if min(slack_x, slack_y) > 0.2:
            flags.append("Large padding margins — trim before sizing or scale comparisons will be misleading")
    info["flags"] = flags
    return info


def cmd_verify(args):
    print(json.dumps([verify_one(p) for p in args.files], indent=2))


def cmd_trim(args):
    img = load_rgba(args.infile)
    bbox = content_bbox(img)
    if not bbox:
        sys.exit("No content found to trim.")
    cropped = img.crop(bbox)
    pad = round(max(cropped.size) * args.pad)
    canvas = Image.new("RGBA", (cropped.width + 2 * pad, cropped.height + 2 * pad), (0, 0, 0, 0))
    canvas.paste(cropped, (pad, pad), cropped)
    canvas.save(args.outfile)
    print(f"Trimmed {args.infile}: {img.size} -> {canvas.size} (content {cropped.size}, pad {pad}px)")


def cmd_remove_bg(args):
    img = load_rgba(args.infile)
    t, feather = args.threshold, max(1, args.feather)
    solid = t - feather

    def unmix(r, g, b, a, cov):
        """Recover the logo colour from a pixel blended over white, so a
        partially-erased edge does not stay washed out."""
        def pure(c):
            return max(0, min(255, round((c - 255 * (1 - cov)) / cov)))
        return (pure(r), pure(g), pure(b), round(a * cov))

    out = []
    for px in img.getdata():
        r, g, b, a = px
        m = r if r < g else g
        if b < m:
            m = b
        if a == 0 or m <= solid:      # already clear, or solid logo
            out.append(px)
        elif m >= t:                  # background
            out.append((r, g, b, 0))
        else:                         # anti-aliased edge: ramp, don't cut
            out.append(unmix(r, g, b, a, (t - m) / feather))
    img.putdata(out)
    img.save(args.outfile)
    print(f"Removed near-white background (threshold {t}, feather {feather}) -> {args.outfile}. "
          "Edges are ramped rather than cut, so anti-aliasing does not leave a pale rim. "
          "Inspect the result: logos containing white detail on light shapes can still be damaged.")


def parse_color(s):
    named = {"black": (0, 0, 0), "white": (255, 255, 255)}
    if s.lower() in named:
        return named[s.lower()]
    s = s.lstrip("#")
    return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))


def cmd_recolor(args):
    img = load_rgba(args.infile)
    if not alpha_is_used(img):
        sys.exit("Input has no real transparency — recoloring would produce a solid rectangle. "
                 "Run remove-bg first (or source a transparent/SVG version).")
    r, g, b = parse_color(args.color)
    solid = Image.new("RGBA", img.size, (r, g, b, 255))
    solid.putalpha(img.getchannel("A"))
    solid.save(args.outfile)
    print(f"Recolored {args.infile} -> {args.outfile} ({args.color}). "
          "Check the result on the contact sheet: logos that rely on internal color contrast "
          "(e.g., white text on a colored badge) can flatten into a blob.")


def cmd_grayscale(args):
    from PIL import ImageOps
    img = load_rgba(args.infile)
    g = ImageOps.grayscale(img.convert("RGB"))
    if args.lighten:
        g = g.point(lambda v: min(255, v + args.lighten))
    out = Image.merge("RGBA", (g, g, g, img.getchannel("A")))
    out.save(args.outfile)
    print(f"Grayscaled {args.infile} -> {args.outfile}. Tonal detail is preserved "
          "(unlike flat mono recoloring); check contrast against the intended background.")


def cmd_normalize(args):
    os.makedirs(args.out, exist_ok=True)
    size = args.size
    prepped = []
    for path in args.files:
        img = load_rgba(path)
        bbox = content_bbox(img)
        if not bbox:
            print(f"skip (no content): {path}")
            continue
        img = img.crop(bbox)
        cw, ch = img.size
        # Equal visual weight: match sqrt(content area), not raw height/width —
        # a wide wordmark and a square icon then read as the same "amount" of logo.
        s = size / math.sqrt(cw * ch)
        # Caps so extreme aspect ratios stay sane on a slide
        s = min(s, (1.45 * size) / ch, (3.6 * size) / cw)
        nw, nh = max(1, round(cw * s)), max(1, round(ch * s))
        if s > 1.5:
            print(f"note: {os.path.basename(path)} upscaled {s:.1f}x — source is small; "
                  "consider finding a larger original")
        prepped.append((path, img.resize((nw, nh), Image.LANCZOS)))
    if not prepped:
        sys.exit("Nothing to normalize.")
    canvas_h = max(im.height for _, im in prepped) + 2 * round(size * 0.06)
    for path, im in prepped:
        pad_x = round(size * 0.06)
        canvas = Image.new("RGBA", (im.width + 2 * pad_x, canvas_h), (0, 0, 0, 0))
        canvas.paste(im, (pad_x, (canvas_h - im.height) // 2), im)
        name = os.path.splitext(os.path.basename(path))[0] + ".png"
        outp = os.path.join(args.out, name)
        canvas.save(outp)
        print(f"{outp}: canvas {canvas.size}, content {im.size}")


def cmd_contact_sheet(args):
    files = sorted(f for f in os.listdir(args.dir) if f.lower().endswith((".png", ".webp", ".jpg", ".jpeg")))
    if not files:
        sys.exit(f"No images found in {args.dir}")
    cards = []
    for f in files:
        path = os.path.join(args.dir, f)
        info = verify_one(path)
        buf = io.BytesIO()
        Image.open(path).convert("RGBA").save(buf, "PNG")
        uri = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
        alpha_ok = info.get("alpha_actually_used", False)
        badge = ("<span class='ok'>transparent ✓</span>" if alpha_ok
                 else "<span class='warn'>background baked in ✕</span>")
        flags = "".join(f"<div class='flag'>⚠ {fl}</div>" for fl in info.get("flags", []))
        cards.append(f"""
      <div class="card">
        <div class="previews">
          <div class="tile light"><img src="{uri}"></div>
          <div class="tile dark"><img src="{uri}"></div>
        </div>
        <div class="meta"><strong>{f}</strong><br>{info.get('width','?')}×{info.get('height','?')}px · {badge}{flags}</div>
      </div>""")
    html = f"""<!doctype html><html><head><meta charset="utf-8"><title>{args.title}</title><style>
  body{{font-family:-apple-system,Segoe UI,sans-serif;background:#f4f4f6;margin:0;padding:32px;color:#1a1a2e}}
  h1{{font-size:20px;margin:0 0 4px}} p.sub{{color:#666;margin:0 0 24px;font-size:13px}}
  .grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(360px,1fr));gap:16px}}
  .card{{background:#fff;border-radius:10px;padding:14px;box-shadow:0 1px 3px rgba(0,0,0,.08)}}
  .previews{{display:flex;gap:8px}}
  .tile{{flex:1;height:130px;border-radius:6px;display:flex;align-items:center;justify-content:center;border:1px solid #e5e5ea}}
  .tile.light{{background:#fff}} .tile.dark{{background:#1c1c22}}
  .tile img{{max-width:88%;max-height:82%}}
  .meta{{margin-top:10px;font-size:12.5px;line-height:1.5}}
  .ok{{color:#0a7d32;font-weight:600}} .warn{{color:#b3261e;font-weight:600}}
  .flag{{color:#8a5a00;font-size:12px;margin-top:2px}}
</style></head><body>
<h1>{args.title}</h1><p class="sub">Each logo shown on light and dark backgrounds. Approve, or say which ones need alternatives.</p>
<div class="grid">{''.join(cards)}</div></body></html>"""
    with open(args.out, "w") as fh:
        fh.write(html)
    print(f"Contact sheet with {len(files)} logos -> {args.out}")


# --- SVG rasterization ----------------------------------------------------
# Detect only; never install. All three backends are mainstream, actively
# maintained tools, ordered by rendering fidelity:
#   rsvg-convert  librsvg (GNOME, LGPL-2.1). What Wikimedia uses to render
#                 Wikipedia's SVGs, so output matches the source this skill
#                 pulls from most often. Best result, smallest install.
#   magick        ImageMagick (ImageMagick Studio LLC). Its built-in SVG
#                 renderer is weaker than librsvg's, so it ranks second.
#   Chrome        Blink, via --headless. Renders well and is already on most
#                 machines, but it is heavyweight and launching it can trigger
#                 OS permission prompts, so it goes last.

CHROME_APPS = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
]

NO_RASTERIZER = """No SVG rasterizer found. This script never installs anything, so
install whichever you prefer -- or avoid the step entirely:

  librsvg      brew install librsvg   |   apt install librsvg2-bin
               GNOME project, LGPL-2.1. Renders Wikipedia's SVGs.
               Best output, smallest install.
  ImageMagick  brew install imagemagick | apt install imagemagick
               ImageMagick Studio LLC. Weaker SVG rendering than librsvg.
  Chrome       Used automatically if already installed. Not worth
               installing a browser just for this.

Or skip rasterizing altogether: download a pre-rendered PNG instead of the SVG.
Wikimedia serves any Commons SVG as a PNG at any width via its /thumb/ URL."""


def _run(cmd):
    """Run cmd if its executable is present. True on a clean exit."""
    if not os.path.isabs(cmd[0]) and not shutil.which(cmd[0]):
        return False
    try:
        return subprocess.run(cmd, capture_output=True, timeout=120).returncode == 0
    except Exception:
        return False


def _chrome_exe():
    for name in ("google-chrome", "google-chrome-stable", "chromium",
                 "chromium-browser", "microsoft-edge"):
        found = shutil.which(name)
        if found:
            return found
    return next((p for p in CHROME_APPS if os.access(p, os.X_OK)), None)


def svg_aspect(path):
    """Width/height ratio from the SVG's viewBox, falling back to its size attrs."""
    with open(path, encoding="utf-8", errors="replace") as fh:
        head = fh.read(4096)
    box = re.search(r'viewBox\s*=\s*["\']\s*[-\d.eE]+[,\s]+[-\d.eE]+[,\s]+'
                    r'([\d.eE]+)[,\s]+([\d.eE]+)', head)
    if box and float(box.group(2)) > 0:
        return float(box.group(1)) / float(box.group(2))
    w = re.search(r'\bwidth\s*=\s*["\']([\d.]+)', head)
    h = re.search(r'\bheight\s*=\s*["\']([\d.]+)', head)
    if w and h and float(h.group(1)) > 0:
        return float(w.group(1)) / float(h.group(1))
    return 1.0


def _rsvg(src, dst, w, h):
    return _run(["rsvg-convert", "-w", str(w), "-h", str(h), "-o", dst, src])


def _imagemagick(src, dst, w, h):
    return any(_run([exe, "-background", "none", "-density", "1200",
                     src, "-resize", "%dx%d" % (w, h), dst])
               for exe in ("magick", "convert"))


def _chrome(src, dst, w, h):
    exe = _chrome_exe()
    if not exe:
        return False
    with open(src, encoding="utf-8", errors="replace") as fh:
        svg = re.sub(r"<\?xml.*?\?>", "", fh.read(), count=1)
    # Logo SVGs come from the open web, so treat them as untrusted. SVG can
    # carry <script>, and script plus a remote reference is an exfiltration
    # path. A local rasterize needs neither, so a page-level CSP denies both.
    # (Chrome's own --blink-settings=scriptEnabled=false also disables the
    # headless capture path, which is why this is done with CSP instead.)
    page = ("<meta http-equiv=\"Content-Security-Policy\" content=\"default-src "
            "'none'; style-src 'unsafe-inline'; img-src data:\">"
            "<style>html,body{margin:0;padding:0;background:transparent}"
            "svg{display:block;width:%dpx;height:%dpx}</style>%s" % (w, h, svg))
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "page.html")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(page)
        return _run([exe, "--headless", "--disable-gpu", "--hide-scrollbars",
                     "--force-device-scale-factor=1",
                     "--default-background-color=00000000",
                     # Belt and braces with the page CSP above: no name
                     # resolution means no remote reference can leave the box.
                     "--host-resolver-rules=MAP * ~NOTFOUND",
                     "--screenshot=" + dst, "--window-size=%d,%d" % (w, h),
                     "file://" + path])


BACKENDS = [("librsvg", _rsvg), ("ImageMagick", _imagemagick), ("Chrome", _chrome)]


def cmd_rasterize(args):
    src, dst = args.infile, args.outfile
    if not src.lower().endswith(".svg"):
        sys.exit("rasterize expects an SVG input; raster formats need no rasterizing.")
    w = args.width
    h = max(1, round(w / svg_aspect(src)))
    for name, backend in BACKENDS:
        if os.path.exists(dst):
            os.remove(dst)
        if backend(src, dst, w, h) and os.path.exists(dst) and os.path.getsize(dst) > 0:
            print("Rasterized %s -> %s (%dx%d, via %s)" % (src, dst, w, h, name))
            if name == "ImageMagick":
                print("note: ImageMagick's SVG renderer is the weakest of the supported "
                      "backends -- check gradients and text on the contact sheet. "
                      "Installing librsvg gives a cleaner result.")
            return
    sys.exit(NO_RASTERIZER)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("rasterize"); s.add_argument("infile"); s.add_argument("outfile")
    s.add_argument("--width", type=int, default=2000); s.set_defaults(fn=cmd_rasterize)

    s = sub.add_parser("verify"); s.add_argument("files", nargs="+"); s.set_defaults(fn=cmd_verify)

    s = sub.add_parser("trim"); s.add_argument("infile"); s.add_argument("outfile")
    s.add_argument("--pad", type=float, default=0.04); s.set_defaults(fn=cmd_trim)

    s = sub.add_parser("remove-bg"); s.add_argument("infile"); s.add_argument("outfile")
    s.add_argument("--threshold", type=int, default=NEAR_WHITE)
    s.add_argument("--feather", type=int, default=30); s.set_defaults(fn=cmd_remove_bg)

    s = sub.add_parser("recolor"); s.add_argument("infile"); s.add_argument("outfile")
    s.add_argument("--color", required=True); s.set_defaults(fn=cmd_recolor)

    s = sub.add_parser("grayscale"); s.add_argument("infile"); s.add_argument("outfile")
    s.add_argument("--lighten", type=int, default=0); s.set_defaults(fn=cmd_grayscale)

    s = sub.add_parser("normalize"); s.add_argument("files", nargs="+")
    s.add_argument("--out", required=True); s.add_argument("--size", type=int, default=260)
    s.set_defaults(fn=cmd_normalize)

    s = sub.add_parser("contact-sheet"); s.add_argument("dir")
    s.add_argument("--out", required=True); s.add_argument("--title", default="Logo candidates for approval")
    s.set_defaults(fn=cmd_contact_sheet)

    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()

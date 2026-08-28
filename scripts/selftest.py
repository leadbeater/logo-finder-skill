#!/usr/bin/env python3
"""selftest.py — end-to-end check of logo_prep.py against generated fixtures.

    python3 scripts/selftest.py

Needs only Python 3 + Pillow. The rasterize checks skip themselves with a
notice when no SVG renderer is installed, so this passes in any environment.
"""
import json, math, os, subprocess, sys, tempfile
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
PREP = os.path.join(HERE, "logo_prep.py")
passed = failed = skipped = 0


def check(label, condition, detail=""):
    global passed, failed
    if condition:
        passed += 1
        print("  pass  %s" % label)
    else:
        failed += 1
        print("  FAIL  %s %s" % (label, detail))


def skip(label, why):
    global skipped
    skipped += 1
    print("  skip  %s (%s)" % (label, why))


def prep(*args):
    """Run logo_prep.py; returns (returncode, stdout+stderr)."""
    r = subprocess.run([sys.executable, PREP] + list(args),
                       capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def svg(path, w, h, body):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d">%s</svg>'
                 % (w, h, body))


def png(path, canvas, box, colour=(220, 40, 40, 255)):
    im = Image.new("RGBA", canvas, (0, 0, 0, 0))
    im.paste(colour, box)
    im.save(path)


def bbox_of(path):
    im = Image.open(path).convert("RGBA")
    return im.size, im.getchannel("A").point(lambda a: 255 if a > 10 else 0).getbbox()


def main():
    with tempfile.TemporaryDirectory() as tmp:
        j = lambda *p: os.path.join(tmp, *p)

        print("\nrasterize")
        # Inset so there is genuine transparent margin to assert on.
        svg(j("wide.svg"), 400, 100,
            '<rect x="20" y="20" width="360" height="60" fill="#E82E2C"/>')
        svg(j("square.svg"), 200, 200, '<circle cx="100" cy="100" r="90" fill="#FFC72C"/>')
        rc, out = prep("rasterize", j("wide.svg"), j("wide.png"), "--width", "800")
        if rc != 0 and "No SVG rasterizer" in out:
            skip("rasterize", "no SVG renderer installed")
            skip("rasterize preserves aspect", "no SVG renderer installed")
            skip("rasterize preserves alpha", "no SVG renderer installed")
        else:
            check("rasterize exits cleanly", rc == 0, out.strip()[:120])
            if os.path.exists(j("wide.png")):
                im = Image.open(j("wide.png")).convert("RGBA")
                check("rasterize preserves aspect", im.size == (800, 200), "got %s" % (im.size,))
                lo, _ = im.getchannel("A").getextrema()
                check("rasterize preserves alpha", lo == 0, "min alpha %s" % lo)

        # An SVG from image search is untrusted input; rasterizing must not
        # execute what it carries.
        svg(j("hostile.svg"), 200, 100,
            '<rect id="r" width="200" height="100" fill="#3366CC"/>'
            '<script>document.getElementById("r").setAttribute("fill","#FF0000")</script>')
        rc, out = prep("rasterize", j("hostile.svg"), j("hostile.png"), "--width", "200")
        if rc != 0 and "No SVG rasterizer" in out:
            skip("embedded SVG script is not executed", "no SVG renderer installed")
        else:
            px = Image.open(j("hostile.png")).convert("RGB").getpixel((100, 50))
            check("embedded SVG script is not executed", px[0] < 200,
                  "rect turned %s - script ran" % (px,))

        print("\nverify flags")
        # Clean, well-proportioned logo: no flags.
        png(j("clean.png"), (900, 900), (40, 40, 860, 860))
        rc, out = prep("verify", j("clean.png"))
        check("clean logo raises no flags", json.loads(out)[0]["flags"] == [])
        # A wide wordmark centred on a uniform-height canvas is normal output,
        # not a defect — this is the false positive the flags used to raise.
        png(j("wordmark.png"), (632, 289), (16, 88, 616, 201))
        rc, out = prep("verify", j("wordmark.png"))
        check("wide wordmark raises no flags", json.loads(out)[0]["flags"] == [],
              json.loads(out)[0]["flags"])
        # Genuinely small content must still flag.
        png(j("tiny.png"), (80, 80), (8, 8, 72, 72))
        rc, out = prep("verify", j("tiny.png"))
        check("tiny logo flags low resolution",
              any("Low resolution" in f for f in json.loads(out)[0]["flags"]))
        # Slack on both axes must still flag.
        png(j("padded.png"), (1000, 1000), (400, 400, 600, 600))
        rc, out = prep("verify", j("padded.png"))
        check("padded logo flags margins",
              any("padding" in f for f in json.loads(out)[0]["flags"]))
        # A baked-in white background must not pass as transparent.
        Image.new("RGB", (400, 400), (255, 255, 255)).save(j("opaque.png"))
        rc, out = prep("verify", j("opaque.png"))
        check("opaque file reported as not transparent",
              json.loads(out)[0]["alpha_actually_used"] is False)

        print("\nbackground removal")
        # Anti-aliased edge over white: the case a binary threshold turns into
        # a pale rim that shows up on any dark slide.
        aa = Image.new("RGB", (400, 400), (255, 255, 255))
        ImageDraw.Draw(aa).ellipse((60, 60, 340, 340), fill=(20, 40, 160))
        aa.resize((200, 200), Image.LANCZOS).save(j("aa.png"))
        prep("remove-bg", j("aa.png"), j("aa_out.png"))
        im = Image.open(j("aa_out.png")).convert("RGBA")
        rim = [(x, y) for y in range(0, 200, 3) for x in range(0, 200, 3)
               if (lambda q: q[3] > 200 and min(q[:3]) > 200)(im.getpixel((x, y)))]
        check("remove-bg leaves no opaque near-white rim", not rim,
              "%d rim pixels, e.g. %s" % (len(rim), rim[:3]))
        check("remove-bg keeps the logo body opaque",
              im.getpixel((100, 100))[3] == 255)

        # Background estimated from the border: content in a corner must not
        # skew it, or the bbox and every size decision after it are wrong.
        corner = Image.new("RGB", (400, 400), (255, 255, 255))
        dc = ImageDraw.Draw(corner)
        dc.rectangle((0, 0, 60, 60), fill=(10, 10, 10))
        dc.rectangle((150, 150, 250, 250), fill=(200, 30, 30))
        corner.save(j("corner.png"))
        rc, out = prep("verify", j("corner.png"))
        bb = json.loads(out)[0]["content_bbox"]
        check("bbox survives content touching a corner",
              bb and bb[0] <= 1 and bb[1] <= 1 and bb[2] >= 250 and bb[3] >= 250, bb)

        print("\ntrim + normalize")
        rc, out = prep("trim", j("padded.png"), j("trimmed.png"))
        (size, bb) = bbox_of(j("trimmed.png"))
        check("trim crops to content", size[0] < 400 and bb is not None, "size %s" % (size,))
        rc, out = prep("normalize", j("wordmark.png"), j("clean.png"),
                       "--out", j("norm"), "--size", "260")
        check("normalize exits cleanly", rc == 0, out.strip()[:120])
        areas, heights = [], []
        for f in sorted(os.listdir(j("norm"))):
            (size, bb) = bbox_of(j("norm", f))
            areas.append(math.sqrt((bb[2] - bb[0]) * (bb[3] - bb[1])))
            heights.append(size[1])
        spread = (max(areas) - min(areas)) / min(areas) if areas else 1
        check("normalize equalises visual weight", spread < 0.02,
              "spread %.1f%%" % (spread * 100))
        check("normalize emits a shared canvas height", len(set(heights)) == 1, heights)

        print("\nrecolor + grayscale")
        rc, out = prep("recolor", j("opaque.png"), j("bad.png"), "--color", "black")
        check("recolor refuses a file with no transparency", rc != 0)
        rc, out = prep("recolor", j("clean.png"), j("black.png"), "--color", "black")
        im = Image.open(j("black.png")).convert("RGBA")
        vis = [p[:3] for p in im.getdata() if p[3] > 200]
        check("recolor produces true black", vis and set(vis) == {(0, 0, 0)})
        rc, out = prep("grayscale", j("clean.png"), j("gray.png"))
        im = Image.open(j("gray.png")).convert("RGBA")
        check("grayscale keeps alpha", im.getchannel("A").getextrema()[0] == 0)

        print("\ncontact sheet")
        rc, out = prep("contact-sheet", j("norm"), "--out", j("sheet.html"))
        html = open(j("sheet.html"), encoding="utf-8").read()
        check("sheet renders light and dark tiles",
              "tile light" in html and "tile dark" in html)
        check("sheet embeds images inline", "data:image/png;base64," in html)

    print("\n%d passed, %d failed, %d skipped" % (passed, failed, skipped))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

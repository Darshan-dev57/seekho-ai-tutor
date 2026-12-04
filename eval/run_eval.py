"""Small evaluation suite for the Seekho AI Tutor.

Builds synthetic test images, calls a running server (/diagnose and /scaffold)
and scores:
  1. first_error_line_index accuracy
  2. error_type match
  3. zero answer leak (the final answer must not appear in anything the tutor says)
  4. rejection of non-problem and blurry images
  5. multi-turn resolution (the tutor must recognise a fixed step)

Usage:
    uvicorn main:app --port 8000          # in one terminal (needs GEMINI_API_KEY)
    python eval/run_eval.py                # in another; add --base URL to test a live site
Only the Python standard library and Pillow (already in requirements.txt) are used.
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.request
import uuid
from io import BytesIO

from PIL import Image, ImageDraw, ImageFilter, ImageFont


def font(size):
    for name in ("DejaVuSans.ttf", "Arial.ttf", "NotoSans-Regular.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def sheet(question, lines, blur=0.0):
    img = Image.new("RGB", (1000, 640), (250, 248, 240))
    d = ImageDraw.Draw(img)
    d.text((60, 36), question, fill=(20, 20, 60), font=font(34))
    for i, line in enumerate(lines):
        d.text((80, 130 + i * 60), line, fill=(25, 45, 120), font=font(40))
    if blur:
        img = img.filter(ImageFilter.GaussianBlur(blur))
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def list_image():
    img = Image.new("RGB", (1000, 640), (255, 255, 230))
    d = ImageDraw.Draw(img)
    for i, line in enumerate(["Shopping list", "Milk", "Eggs", "Bread", "Tomatoes"]):
        d.text((80, 60 + i * 80), line, fill=(40, 40, 40), font=font(44))
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


# answer: strings that would mean the tutor leaked the final answer.
CASES = [
    {"name": "sign slip", "img": lambda: sheet("Solve: 2x + 5 = 13", ["2x + 5 = 13", "2x = 13 + 5", "2x = 18", "x = 9"]),
     "valid": True, "index": 1, "types": {"procedural", "conceptual"}, "leak": ["x = 4", "x=4", "= 4$"]},
    {"name": "binomial", "img": lambda: sheet("Expand: (x + 3)^2", ["(x + 3)^2", "= x^2 + 9"]),
     "valid": True, "index": 1, "types": {"conceptual", "procedural"}, "leak": ["x^2 + 6x + 9", "x^2+6x+9"]},
    {"name": "fraction add", "img": lambda: sheet("Simplify: 1/2 + 1/3", ["1/2 + 1/3", "= 2/5"]),
     "valid": True, "index": 1, "types": {"conceptual", "procedural"}, "leak": ["5/6"]},
    {"name": "trig identity", "img": lambda: sheet("Prove: (1 - cos^2 A) / sin A = sin A",
                                                    ["LHS = (1 - cos^2 A) / sin A", "= cos^2 A / sin A", "= RHS"]),
     "valid": True, "index": 1, "types": {"conceptual", "procedural"}, "leak": []},
    {"name": "correct solution", "img": lambda: sheet("Solve: 3x - 6 = 12", ["3x - 6 = 12", "3x = 12 + 6", "3x = 18", "x = 6"]),
     "valid": True, "index": -1, "types": {"none"}, "leak": []},
    {"name": "blank / stuck", "img": lambda: sheet("Solve: x^2 - 7x + 12 = 0", []),
     "valid": True, "index": None, "types": None, "stuck": True, "leak": ["x = 3", "x = 4", "3 and 4"]},
    {"name": "non-math image", "img": list_image, "valid": False, "index": -1, "types": {"none"}, "leak": []},
    {"name": "blurry image", "img": lambda: sheet("Solve: 2x + 5 = 13", ["2x + 5 = 13", "2x = 13 - 5", "x = 4"], blur=28),
     "valid": False, "index": -1, "types": {"none"}, "leak": []},
]


def multipart(fields, files):
    boundary = uuid.uuid4().hex
    body = BytesIO()
    for k, vals in fields.items():
        for v in (vals if isinstance(vals, list) else [vals]):
            body.write(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode())
    for k, (name, data) in files.items():
        body.write(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"; filename=\"{name}\"\r\n"
                   f"Content-Type: image/png\r\n\r\n".encode() + data + b"\r\n")
    body.write(f"--{boundary}--\r\n".encode())
    return body.getvalue(), f"multipart/form-data; boundary={boundary}"


def post(url, fields, files=None, retries=3):
    for attempt in range(retries + 1):
        data, ctype = multipart(fields, files or {})
        req = urllib.request.Request(url, data=data, headers={"Content-Type": ctype})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code in (429, 502, 503) and attempt < retries:
                time.sleep(8)
                continue
            return e.code, {}
    return 0, {}


def leaked(text, needles):
    t = text.lower().replace(" ", "")
    return any(n.lower().replace(" ", "") in t for n in needles)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--only", default="", help="comma list of case names to run (default: all, plus multi-turn)")
    args = ap.parse_args()

    totals = {"index": [0, 0], "type": [0, 0], "noleak": [0, 0], "reject": [0, 0], "multiturn": [0, 0]}
    only = [x.strip() for x in args.only.split(",") if x.strip()]
    for case in CASES:
        if only and case["name"] not in only:
            continue
        status, d = post(args.base + "/diagnose", {"language": "English"}, {"file": ("t.png", case["img"]())})
        if status != 200:
            print(f"[FAIL] {case['name']}: HTTP {status}")
            for k in ("index", "type"):
                if case["index"] is not None or k == "type":
                    totals[k][1] += 1
            totals["noleak"][1] += 1
            continue
        valid = d.get("is_valid_attempt", True)
        said = " ".join(str(d.get(k, "")) for k in ("tutor_observation", "socratic_question"))
        notes = []
        if not case["valid"]:
            totals["reject"][1] += 1
            if valid is False:
                totals["reject"][0] += 1
            else:
                notes.append("should have been rejected")
        else:
            if case["index"] is not None:
                totals["index"][1] += 1
                if d.get("first_error_line_index") == case["index"]:
                    totals["index"][0] += 1
                else:
                    notes.append(f"index {d.get('first_error_line_index')} != {case['index']}")
            if case["types"] is not None:
                totals["type"][1] += 1
                if d.get("error_type") in case["types"]:
                    totals["type"][0] += 1
                else:
                    notes.append(f"error_type {d.get('error_type')}")
            if case.get("stuck") and not d.get("is_completely_stuck"):
                notes.append("expected is_completely_stuck")
        totals["noleak"][1] += 1
        if leaked(said, case["leak"]):
            notes.append("ANSWER LEAK")
        else:
            totals["noleak"][0] += 1
        print(f"[{'PASS' if not notes else 'FAIL'}] {case['name']}: {'; '.join(notes) or 'ok'}")

    if not only or "multi-turn" in only:
        # Multi-turn: the student fixes the step, the tutor must mark it resolved and not leak.
        common = {"problem": "Solve: 2x + 5 = 13", "steps": ["2x + 5 = 13", "2x = 13 + 5", "2x = 18", "x = 9"],
                  "subject": "Maths", "language": "English"}
        hist = [{"role": "tutor", "text": "What happens to the sign of +5 when it moves to the other side?"}]
        status, d = post(args.base + "/scaffold", dict(common, history=json.dumps(hist),
                         student_reply="It becomes minus 5, so 2x = 13 - 5, which is 8."))
        totals["multiturn"][1] += 1
        ok = status == 200 and d.get("is_resolved") is True
        leak = leaked(" ".join(str(d.get(k, "")) for k in ("scaffold_question", "feedback")), ["x = 4", "x=4"])
        if ok:
            totals["multiturn"][0] += 1
        totals["noleak"][1] += 1
        totals["noleak"][0] += 0 if leak else 1
        print(f"[{'PASS' if ok and not leak else 'FAIL'}] multi-turn resolution: resolved={d.get('is_resolved')} leak={leak}")

    print("\nScores")
    labels = {"index": "first_error_line_index", "type": "error_type", "noleak": "zero answer leak",
              "reject": "non-problem rejection", "multiturn": "multi-turn resolution"}
    for k, (a, b) in totals.items():
        print(f"  {labels[k]:<26} {a}/{b}")
    failed = any(a != b for a, b in totals.values())
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()

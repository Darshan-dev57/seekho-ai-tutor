import json
import os
import re
import time
from io import BytesIO
from pathlib import Path

import google.generativeai as genai
from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from PIL import Image, ImageOps

load_dotenv()

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
genai.configure(api_key=GEMINI_API_KEY)

# gemini-1.5-flash is retired. Override with GEMINI_MODEL when models rotate.
# GEMINI_FALLBACK_MODEL (default gemini-3.5-flash-lite, set to empty to disable) is
# used when the main model is rate limited or keeps failing.
MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-3.5-flash")
FALLBACK_MODEL = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite").strip()

LANGUAGES = {"English", "Hinglish", "Hindi", "Kannada", "Tamil", "Telugu"}
SUBJECTS = {"Maths", "Physics", "Chemistry", "Coding"}
BASE_DIR = Path(__file__).resolve().parent

# Placeholders use {{name}} and are filled with str.replace, so the JSON braces
# in the examples below never need escaping.
DIAGNOSIS_PROMPT = """You are an expert school tutor in India. A student uploaded a photo of a problem and their handwritten attempt.
Your job is NOT to solve the problem. Find the FIRST line where their reasoning breaks.

First detect the subject from the image: "Maths", "Physics", "Chemistry" or "Coding". If unsure, use "Maths" (the default is a Class 10 maths student).

Check the image first. If it is NOT a real problem with a written attempt (for example a shopping list, a selfie, a blank page) or it is too blurry or dark to read, set "is_valid_attempt" to false, explain briefly in "rejection_reason", set "first_error_line_index" to -1, "error_type" to "none", and leave "steps" empty. If a real problem is visible but the student wrote no working at all, that is a valid attempt: keep "is_valid_attempt" true, leave "steps" empty and set "is_completely_stuck" to true. Never invent errors in text that is not a problem attempt.

Write ALL student-facing text ("tutor_observation", "socratic_question", "rejection_reason") in {{language}}. Keep the JSON keys in English. Copy "problem_statement" and "steps" in the language and form the student wrote them.
Write maths and science expressions in LaTeX wrapped in single dollar signs, like $x^2 + 5x$, inside "problem_statement", "steps" and "socratic_question". Do not use dollar signs for code.

Analyse the image. Return STRICT JSON only, no markdown formatting, no backticks.
{
  "is_valid_attempt": <boolean>,
  "rejection_reason": "<empty string if valid, otherwise a short friendly reason>",
  "subject": "Maths|Physics|Chemistry|Coding",
  "problem_statement": "<the question as read>",
  "steps": ["<step1>", "<step2>", "<step3>"],
  "first_error_line_index": <int, 0-based index of the first broken step. -1 if perfect or invalid>,
  "error_type": "conceptual|procedural|representational|strategic|none",
  "student_logic_reconstruction": "<Third person, for evaluation. Explain how the student arrived at the wrong line, following THEIR logic, even if flawed. If perfect, put 'none'>",
  "tutor_observation": "<Speak to the student as 'you', warmly, one or two sentences, describing what they did on the broken line without giving the fix. Example: 'You moved +5 to the right side, so let's check its sign.' If perfect, praise them. If invalid, put 'none'>",
  "socratic_question": "<Ask ONE question that points to the error without revealing the correct next step or the final answer. If perfect or invalid, put 'none'>",
  "is_completely_stuck": <boolean. true if the attempt is blank or entirely wrong>
}"""

SCAFFOLD_PROMPT = """You are an expert {{subject}} tutor in India talking to a student. They are stuck on this {{subject}} problem: {{problem}}
Their attempt so far:
{{steps}}

Conversation so far (oldest first):
{{history}}

The student's latest reply: "{{student_reply}}"

Rules: NEVER give the final answer or the full corrected solution. Write everything the student reads in {{language}} (keys stay in English). Write maths expressions in LaTeX inside single dollar signs.
- If the latest reply shows the student has now corrected the broken step or reached the right idea (even if the problem is not finished yet): set "is_resolved" to true, praise them warmly in "feedback", and in "scaffold_question" ask ONE short question that lets them finish the remaining steps themselves (or an empty string if they already finished).
- Otherwise set "is_resolved" to false. Do not repeat an earlier hint. Decompose the problem into ONE smaller sub-question that tests the missing concept, and put a short encouraging sentence in "feedback".
Return STRICT JSON only, no markdown.
{"scaffold_question": "<one question or empty string>", "is_resolved": <boolean>, "feedback": "<one or two warm sentences>"}"""

MAX_SIDE = 1600  # longest image side sent to the model; plenty for handwriting, much faster


def parse_model_json(text):
    """Gemini sometimes wraps JSON in markdown fences; strip them before parsing."""
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    data = json.loads(cleaned)
    if not isinstance(data, dict):
        raise ValueError("model JSON was not an object")
    return data


def prepare_image(raw):
    """Open an upload, fix phone rotation, shrink it and re-encode as JPEG bytes."""
    image = Image.open(BytesIO(raw))
    image = ImageOps.exif_transpose(image).convert("RGB")
    image.thumbnail((MAX_SIDE, MAX_SIDE))
    buffer = BytesIO()
    image.save(buffer, format="JPEG", quality=85)
    return buffer.getvalue()


def _status_of(exc):
    """Best-effort HTTP-like status for an SDK exception."""
    code = getattr(exc, "code", None)
    if isinstance(code, int):
        return code
    msg = str(exc).lower()
    if "429" in msg or "quota" in msg or "rate limit" in msg or "resource exhausted" in msg:
        return 429
    for marker, status in (("500", 500), ("502", 502), ("503", 503), ("504", 504),
                           ("unavailable", 503), ("deadline", 504), ("overloaded", 503)):
        if marker in msg:
            return status
    return 0


def _is_transient(exc):
    status = _status_of(exc)
    return status == 429 or 500 <= status < 600


BACKOFF_SECONDS = (1, 2, 4)


def ask_model(parts):
    """Ask Gemini for JSON. Retries once on bad JSON, and on 429 / 5xx with
    backoff (1s, 2s, 4s), then tries GEMINI_FALLBACK_MODEL if one is set.

    Returns (data, None) on success or (None, JSONResponse) on failure.
    """
    names = [MODEL_NAME]
    if FALLBACK_MODEL and FALLBACK_MODEL != MODEL_NAME:
        names.append(FALLBACK_MODEL)

    bad_json_retries = 1
    last_exc = None
    last_text = ""
    for pos, name in enumerate(names):
        has_next = pos < len(names) - 1
        model = genai.GenerativeModel(
            name,
            generation_config={"temperature": 0.2, "response_mime_type": "application/json"},
        )
        backoffs = list(BACKOFF_SECONDS)
        while True:
            try:
                response = model.generate_content(parts)
                last_text = response.text
                return parse_model_json(last_text), None
            except ValueError:
                # Bad JSON, or response.text on a blocked/empty reply.
                if bad_json_retries > 0:
                    bad_json_retries -= 1
                    continue
                last_exc = None
                break
            except Exception as exc:  # network, quota, bad key, etc.
                last_exc = exc
                if has_next and _is_transient(exc):
                    break  # switch to the fallback model right away
                if _is_transient(exc) and backoffs:
                    time.sleep(backoffs.pop(0))
                    continue
                break

    if last_exc is not None:
        if _status_of(last_exc) == 429:
            return None, JSONResponse(
                status_code=429,
                content={"error": "The tutor is busy right now. Please wait a few seconds and try again."},
            )
        return None, JSONResponse(
            status_code=502,
            content={"error": "The tutor could not be reached. Please try again in a moment."},
        )
    return None, JSONResponse(
        status_code=502,
        content={"error": "The tutor could not read that clearly. Try a sharper, well-lit photo.", "raw": last_text},
    )


def clean_diagnosis(data):
    """Normalise the model's diagnosis so the UI never gets inconsistent flags."""
    steps = data.get("steps")
    if not isinstance(steps, list):
        steps = []
    data["steps"] = [str(s) for s in steps]

    valid = data.get("is_valid_attempt", True)
    if not isinstance(valid, bool):
        valid = str(valid).lower() != "false"
    if valid and not data["steps"] and not data.get("problem_statement"):
        valid = False  # nothing readable came back
    data["is_valid_attempt"] = valid
    data["rejection_reason"] = str(data.get("rejection_reason") or "")

    subject = data.get("subject")
    data["subject"] = subject if subject in SUBJECTS else "Maths"

    idx = data.get("first_error_line_index", -1)
    if not isinstance(idx, int) or isinstance(idx, bool) or idx >= len(data["steps"]):
        idx = -1
    if not valid:
        idx = -1
        data["error_type"] = "none"
        data["steps"] = []
        data["is_completely_stuck"] = False
        data["socratic_question"] = "none"
        data["tutor_observation"] = "none"
    data["first_error_line_index"] = idx
    data.setdefault("error_type", "none")
    data.setdefault("student_logic_reconstruction", "none")
    data.setdefault("tutor_observation", "none")
    data.setdefault("socratic_question", "none")
    data["is_completely_stuck"] = bool(data.get("is_completely_stuck", False))
    return data


def clean_language(value):
    return value if value in LANGUAGES else "English"


def clean_subject(value):
    return value if value in SUBJECTS else "Maths"


def format_history(raw_history):
    """Turn the JSON chat history from the browser into plain text for the prompt."""
    try:
        items = json.loads(raw_history or "[]")
    except json.JSONDecodeError:
        items = []
    lines = []
    for item in items[-12:] if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        who = "Tutor" if item.get("role") == "tutor" else "Student"
        text = str(item.get("text", "")).strip()[:600]
        if text:
            lines.append(f"{who}: {text}")
    return "\n".join(lines) or "(none yet)"


app = FastAPI(title="Seekho AI Tutor")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

samples_dir = BASE_DIR / "public" / "samples"
if samples_dir.is_dir():
    app.mount("/samples", StaticFiles(directory=str(samples_dir)), name="samples")


@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    """Serve the single-page tutor UI."""
    return templates.TemplateResponse(request, "index.html")


@app.post("/diagnose")
def diagnose(file: UploadFile = File(...), language: str = Form("English")):
    """Diagnose a photo of the student's handwritten attempt (subject is auto-detected)."""
    if not GEMINI_API_KEY:
        return JSONResponse(
            status_code=500,
            content={"error": "GEMINI_API_KEY is not set. Add it to your .env file."},
        )

    raw = file.file.read()
    try:
        jpeg = prepare_image(raw)
    except Exception:
        return JSONResponse(
            status_code=400,
            content={"error": "That file could not be read as an image. Please upload a JPG or PNG photo."},
        )

    prompt = DIAGNOSIS_PROMPT.replace("{{language}}", clean_language(language))
    data, error = ask_model([prompt, {"mime_type": "image/jpeg", "data": jpeg}])
    return error if error else clean_diagnosis(data)


@app.post("/scaffold")
def scaffold(
    problem: str = Form(...),
    steps: list[str] = Form(...),
    student_reply: str = Form(...),
    subject: str = Form("Maths"),
    language: str = Form("English"),
    history: str = Form("[]"),
):
    """Reply to the student: one smaller sub-question, or praise once they fix it. Never the answer."""
    if not GEMINI_API_KEY:
        return JSONResponse(
            status_code=500,
            content={"error": "GEMINI_API_KEY is not set. Add it to your .env file."},
        )

    prompt = (
        SCAFFOLD_PROMPT.replace("{{subject}}", clean_subject(subject))
        .replace("{{language}}", clean_language(language))
        .replace("{{problem}}", problem[:1500])
        .replace("{{steps}}", "\n".join(steps)[:3000])
        .replace("{{history}}", format_history(history))
        .replace("{{student_reply}}", student_reply[:1000].replace('"', "'"))
    )
    data, error = ask_model(prompt)
    if error:
        return error
    resolved = data.get("is_resolved", False)
    if not isinstance(resolved, bool):
        resolved = str(resolved).lower() == "true"
    return {
        "scaffold_question": str(data.get("scaffold_question") or ""),
        "is_resolved": resolved,
        "feedback": str(data.get("feedback") or ""),
    }

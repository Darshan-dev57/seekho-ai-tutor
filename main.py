import base64
import json
import os
import re
from pathlib import Path
from io import BytesIO

import google.generativeai as genai
from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from PIL import Image, ImageOps

load_dotenv()

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
genai.configure(api_key=GEMINI_API_KEY)

# gemini-1.5-flash is retired; override with the GEMINI_MODEL env var when models rotate.
MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-3.5-flash")

DIAGNOSIS_PROMPT = """You are a Class 10 maths tutor in India. A student uploaded their handwritten attempt.
Your job is NOT to solve the problem. Find the FIRST line where their reasoning breaks.

Analyse the image. Return STRICT JSON only, no markdown formatting, no backticks.
{
  "problem_statement": "<the question as read>",
  "steps": ["<step1>", "<step2>", "<step3>"],
  "first_error_line_index": <int, 0-based index of the first broken step. -1 if perfect>,
  "error_type": "conceptual|procedural|representational|strategic|none",
  "student_logic_reconstruction": "<Explain how the student arrived at the wrong line, following THEIR logic, even if flawed. If perfect, put 'none'>",
  "socratic_question": "<Ask ONE question that points to the error without revealing the correct next step. If perfect, put 'none'>",
  "is_completely_stuck": <boolean. true if the attempt is blank or entirely wrong>
}"""

# The JSON braces in the example answer are doubled so .format() leaves them
# alone; the model receives exactly the single-braced string.
SCAFFOLD_PROMPT = """A Class 10 student is stuck on this problem: {problem}
Their attempt so far: {steps}
They answered your previous hint with: "{student_reply}"

They are still confused. Do NOT give the answer. Decompose the problem into ONE smaller sub-question that tests the missing concept. Return STRICT JSON only, no markdown.
{{"scaffold_question": "<one sub-question>"}}"""


def parse_model_json(text):
    """Gemini sometimes wraps JSON in markdown fences; strip them before parsing."""
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    return json.loads(cleaned)

MAX_SIDE = 1600  # longest image side sent to the model; plenty for handwriting, much faster


def prepare_image(raw):
    """Open an upload, fix phone rotation, shrink it and re-encode as JPEG bytes."""
    image = Image.open(BytesIO(raw))
    image = ImageOps.exif_transpose(image).convert("RGB")
    image.thumbnail((MAX_SIDE, MAX_SIDE))
    buffer = BytesIO()
    image.save(buffer, format="JPEG", quality=85)
    return buffer.getvalue()


def ask_model(parts):
    """Call Gemini asking for JSON; retry once if the reply is empty or not valid JSON.

    Returns (data, None) on success or (None, JSONResponse) on failure.
    """
    model = genai.GenerativeModel(
        MODEL_NAME,
        generation_config={"temperature": 0.2, "response_mime_type": "application/json"},
    )
    last_text = ""
    for _attempt in range(2):
        try:
            response = model.generate_content(parts)
            last_text = response.text
            return parse_model_json(last_text), None
        except json.JSONDecodeError:
            continue
        except ValueError:
            # response.text raises ValueError when the reply was blocked or empty.
            continue
        except Exception as exc:  # network, quota, bad key, etc.
            msg = str(exc).lower()
            if "429" in msg or "quota" in msg or "rate" in msg:
                text = "The tutor is busy right now. Please wait a few seconds and try again."
                code = 429
            else:
                text = "The tutor could not be reached. Please try again in a moment."
                code = 502
            return None, JSONResponse(status_code=code, content={"error": text})
    return None, JSONResponse(
        status_code=502,
        content={"error": "The tutor could not read that clearly. Try a sharper, well-lit photo.", "raw": last_text},
    )


app = FastAPI(title="Seekho AI Maths Tutor")
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parent / "templates"))


@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    """Serve the single-page tutor UI."""
    return templates.TemplateResponse(request, "index.html")


@app.post("/diagnose")
async def diagnose(file: UploadFile = File(...)):
    """Diagnose a photo of the student's handwritten attempt."""
    if not GEMINI_API_KEY:
        return JSONResponse(
            status_code=500,
            content={"error": "GEMINI_API_KEY is not set. Add it to your .env file."},
        )

    # Normalize the upload: fix rotation, shrink, re-encode as JPEG.
    raw = await file.read()
    try:
        jpeg = prepare_image(raw)
    except Exception:
        return JSONResponse(
            status_code=400,
            content={"error": "That file could not be read as an image. Please upload a JPG or PNG photo."},
        )

    image_part = {"mime_type": "image/jpeg", "data": jpeg}
    data, error = ask_model([DIAGNOSIS_PROMPT, image_part])
    return error if error else data


@app.post("/scaffold")
async def scaffold(
    problem: str = Form(...),
    steps: list[str] = Form(...),
    student_reply: str = Form(...),
):
    """Give a stuck student one smaller sub-question, never the answer."""
    if not GEMINI_API_KEY:
        return JSONResponse(
            status_code=500,
            content={"error": "GEMINI_API_KEY is not set. Add it to your .env file."},
        )

    prompt = SCAFFOLD_PROMPT.format(
        problem=problem,
        steps="\n".join(steps),
        student_reply=student_reply,
    )

    data, error = ask_model(prompt)
    return error if error else data

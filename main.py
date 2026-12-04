import os

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

load_dotenv()

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

app = FastAPI(title="Seekho AI Maths Tutor")
templates = Jinja2Templates(directory="templates")


@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    """Serve the single-page tutor UI."""
    return templates.TemplateResponse("index.html", {"request": request})


@app.post("/diagnose")
async def diagnose():
    # TODO: accept the uploaded attempt and diagnose it with Gemini
    return {"status": "not implemented"}


@app.post("/scaffold")
async def scaffold():
    # TODO: one smaller sub-question for a student who is still stuck
    return {"status": "not implemented"}

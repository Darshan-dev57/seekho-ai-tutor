---
title: Seekho AI Tutor
emoji: 🧮
colorFrom: blue
colorTo: indigo
sdk: docker
app_port: 7860
---
# Seekho AI Tutor — Stage 1

Seekho helps learners across India learn in their own languages. This
prototype is an AI tutor built for Class 10 maths and it works for science and
coding too. When a student gets a question wrong, they rarely need the full answer. They need to see where
their own thinking broke, the way a good teacher points at one line in their
notebook.

The student uploads a photo of their handwritten attempt. The tutor finds the
first line where the reasoning broke and asks one guiding question. It never
solves the problem and never reveals the answer.

## Approach

**Simulated-Student Verification.** Before the tutor may ask anything, the AI
is forced to reconstruct the student's flawed logic in the student's own
steps: how did this line follow from the last one, in their head? A diagnosis
that cannot explain the student's thinking is not a diagnosis. This keeps the
tutor honest and stops it from printing a generic perfect solution.

**Socratic Fading.** The first hint only points at the broken line. If the
student answers well, the tutor steps back. If the student stays confused,
the tutor fades toward more help by decomposing the problem into one smaller
sub-question that tests the missing concept. It never lands on the answer.

## Beyond Maths: A Subject-Agnostic Engine

While this prototype is tailored for the Seekho Class 10 Maths brief, the architecture is entirely subject-agnostic. The system does not calculate math; it performs sequential reasoning diagnosis. By dynamically injecting the subject into the system prompt, the exact same engine can catch errors in Physics (e.g., incorrect molar ratios), Chemistry (e.g., unbalanced equations), or even Coding (e.g., off-by-one array indexing errors). The UI defaults to Maths to meet the assignment brief, and the engine detects the subject automatically from the photo, so you can test its generalizability by uploading a Physics, Chemistry or Coding attempt.

## Features

- **Subject auto-detection.** The diagnosis call returns the detected subject
  (Maths, Physics, Chemistry or Coding; Maths when unsure) and the same subject
  is passed to the follow-up chat. No extra request, no dropdown.
- **Not-a-problem guard.** If the upload is not a real problem with an attempt,
  or is too blurry to read, the API returns `is_valid_attempt: false` with a
  `rejection_reason`. The UI asks for a clearer photo and marks no lines red.
- **Multi-turn Socratic chat.** `/scaffold` receives the whole chat history and
  returns `scaffold_question`, `is_resolved` and `feedback`. Once the student
  fixes the step the tutor praises them and helps them finish, instead of
  looping hints.
- **Indian languages.** English, Hinglish, Hindi, Kannada, Tamil and Telugu.
  The student-facing text (`tutor_observation`, questions, feedback) comes back
  in the chosen language. `tutor_observation` speaks to the student as "you";
  `student_logic_reconstruction` stays in the JSON for evaluation.
- **Math rendering** with KaTeX (free CDN), with a plain monospace fallback.
- **Try Sample A / B** buttons on the upload card run the Demo Profiles below
  with bundled images (`public/samples`).
- **Resilient model calls.** Retry once on invalid JSON, retry on 429 / 5xx
  with 1s, 2s, 4s backoff, then fall back to `GEMINI_FALLBACK_MODEL`.
- **Phone-friendly uploads.** Photos are shrunk in the browser (max 1600 px)
  before upload; drag and drop and clipboard paste are supported.

## Demo Profiles

- **Student A (Quick Correct):** a mostly-right attempt with one minor slip.
  The AI points to the exact line, asks one sharp question, and the student
  corrects it themselves.
- **Student B (Persistent Confusion):** a blank or cascading-error attempt.
  The AI triggers scaffold sub-questions, shrinking the problem until the
  student has something they can answer.

## Setup Steps

```bash
python -m venv .venv
source .venv/bin/activate        # .venv\Scripts\activate on Windows
pip install -r requirements.txt
cp .env.example .env             # then add your Gemini API key to .env
uvicorn main:app --reload
```

Then open http://127.0.0.1:8000

Optional environment variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `GEMINI_API_KEY` | none | Required. Your Gemini API key. |
| `GEMINI_MODEL` | `gemini-3.5-flash` | Main model. |
| `GEMINI_FALLBACK_MODEL` | `gemini-3.5-flash-lite` | Used when the main model is rate limited or failing. Set empty to disable. |

Free Gemini keys have small daily request limits per model, so the fallback
keeps the demo working when one model runs out.

## Evaluation

`eval/run_eval.py` builds 8 synthetic test images (sign slip, binomial
expansion, fraction addition, trig identity, a correct solution, a blank
attempt, a non-maths photo, a blurry photo) plus one multi-turn case. It calls a
running server and scores first-error line accuracy, error type, zero answer
leak, rejection of non-problem and blurry images, and multi-turn resolution.

```bash
uvicorn main:app --port 8000        # terminal 1
python eval/run_eval.py             # terminal 2
python eval/run_eval.py --base https://seekho-ai-tutor.vercel.app   # a live site
```

Use `--only "sign slip,binomial"` to run a few cases (each case is one model call).

## Demo Video

[Insert Link Here]

## Libraries Used

- **FastAPI** (with Uvicorn) for the backend and templating.
- **Google Gemini** (`google-generativeai`), `gemini-3.5-flash` by default via the
  `GEMINI_MODEL` environment variable, for reading the handwriting and
  reasoning about the student's steps.
- **KaTeX** (CDN) for rendering maths in the browser.

# Seekho AI Tutor

**Live demo: https://seekho-ai-tutor.vercel.app**

An AI tutor that finds the first line where a student's reasoning broke, and asks one guiding question instead of giving the answer. Built for Seekho's Class 10 Maths brief, and it also works for physics, chemistry and coding.

The student uploads a photo of the question and their handwritten attempt. The tutor reconstructs the student's thinking, points at the broken line, and starts a short Socratic chat. It never solves the problem and never reveals the final answer.

## Demo video

[![Watch the demo](docs/poster.png)](https://github.com/Darshan-dev57/seekho-ai-tutor/blob/main/docs/demo.mp4)

About 3.5 minutes, narrated with a synthetic voice. Click the image to play it (GitHub opens the mp4 player). Everything in the video is recorded from the live site with real model calls. Nothing is mocked. The captions are overlays added for the recording.

## Screenshots

| Diagnosis | Socratic chat |
|---|---|
| ![Diagnosis](docs/screenshots/diagnosis.png) | ![Chat](docs/screenshots/chat.png) |
| Resolved | Hindi |
| ![Resolved](docs/screenshots/resolved.png) | ![Hindi](docs/screenshots/hindi.png) |
| Non-maths rejection | Dark mode |
| ![Rejection](docs/screenshots/rejection.png) | ![Dark](docs/screenshots/dark.png) |

## Features

- **Photo in, diagnosis out.** Upload, drag and drop, or paste a photo. Phone photos are shrunk in the browser before upload.
- **First-error diagnosis.** Each step is shown with the first broken line marked, an error type (conceptual, procedural, representational, strategic) and a progress bar of lines on track.
- **Socratic chat that remembers.** The tutor gets the whole conversation, gives one smaller sub-question at a time, and when the student fixes the step it praises them and helps them finish.
- **Subject auto-detection.** Maths, Physics, Chemistry or Coding is detected from the image in the same request. Maths is the default.
- **Six languages.** English, Hinglish, Hindi, Kannada, Tamil and Telugu.
- **Not-a-problem guard.** A shopping list or a blurry photo gets a friendly "send a clear photo" message, and no lines are marked as errors.
- **Clean maths** rendered with KaTeX, with a plain-text fallback.
- **Try Sample A / B** buttons run the demo profiles below without uploading anything.
- **Dark mode**, mobile layout, keyboard shortcuts (`Ctrl+V` paste, `Enter` send, `Esc` clear).

## How it works

1. **Simulated-Student Verification.** Before the tutor may ask anything, the model must reconstruct the student's flawed logic from their own steps: how did this line follow from the last one, in their head? A diagnosis that cannot explain the student's thinking is not a diagnosis. This keeps the tutor honest and stops it from printing a generic perfect solution.
2. **Socratic Fading.** The first hint only points at the broken line. If the student answers well, the tutor steps back. If the student stays confused, the tutor decomposes the problem into one smaller sub-question that tests the missing concept. It never lands on the answer.
3. **Resolution.** When the student corrects the step, the tutor sets `is_resolved`, praises them, and asks them to finish the rest themselves.

### The no-answer principle

The prompts forbid the final answer and the corrected solution. Hints are questions about the student's own line. The evaluation suite below checks every tutor message for answer leaks.

### Demo profiles

- **Student A (Quick Correct):** a mostly-right attempt with one minor slip. The tutor points to the exact line, asks one sharp question, and the student corrects it themselves.
- **Student B (Persistent Confusion):** a cascading-error attempt. The tutor shrinks the problem with scaffold sub-questions until the student has something they can answer.

## Beyond Maths: A Subject-Agnostic Engine

While this prototype is tailored for the Seekho Class 10 Maths brief, the architecture is entirely subject-agnostic. The system does not calculate math; it performs sequential reasoning diagnosis. By dynamically injecting the subject into the system prompt, the exact same engine can catch errors in Physics (e.g., incorrect molar ratios), Chemistry (e.g., unbalanced equations), or even Coding (e.g., off-by-one array indexing errors). The UI defaults to Maths to meet the assignment brief, and the engine detects the subject automatically from the photo, so you can test its generalizability by uploading a Physics, Chemistry or Coding attempt.

## API

| Endpoint | Input | Output |
| --- | --- | --- |
| `POST /diagnose` | `file` (image), `language` | `is_valid_attempt`, `rejection_reason`, `subject`, `problem_statement`, `steps`, `first_error_line_index`, `error_type`, `student_logic_reconstruction`, `tutor_observation`, `socratic_question`, `is_completely_stuck` |
| `POST /scaffold` | `problem`, `steps`, `student_reply`, `subject`, `language`, `history` (JSON list) | `scaffold_question`, `is_resolved`, `feedback` |

Model calls ask for JSON, retry once on invalid JSON, retry on 429 and 5xx with 1s, 2s, 4s backoff, then fall back to a second model.

## Setup

```bash
python -m venv .venv
source .venv/bin/activate        # .venv\Scripts\activate on Windows
pip install -r requirements.txt
cp .env.example .env             # then add your Gemini API key to .env
uvicorn main:app --reload
```

Open http://127.0.0.1:8000.

### Environment variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `GEMINI_API_KEY` | none | Required. Your Gemini API key. |
| `GEMINI_MODEL` | `gemini-3.5-flash` | Main model. |
| `GEMINI_FALLBACK_MODEL` | `gemini-3.5-flash-lite` | Used when the main model is rate limited or failing. Set empty to disable. |

Free Gemini keys have small daily request limits per model, so the fallback keeps the demo working when one model runs out.

## Evaluation

`eval/run_eval.py` builds 8 synthetic test images (sign slip, binomial expansion, fraction addition, trig identity, a correct solution, a blank attempt, a non-maths photo, a blurry photo) plus one multi-turn case. It calls a running server and scores:

- first-error line accuracy
- error type
- zero answer leak
- rejection of non-problem and blurry images
- multi-turn resolution

```bash
uvicorn main:app --port 8000        # terminal 1
python eval/run_eval.py             # terminal 2
python eval/run_eval.py --base https://seekho-ai-tutor.vercel.app   # test the live site
```

Use `--only "sign slip,binomial"` to run a few cases. Each case is one model call.

## Deployment

The app runs on Vercel's free Hobby plan: Vercel serves `main.py` directly as a FastAPI app, with `GEMINI_API_KEY` set as an environment variable. The repo also includes a `Dockerfile`.

## Libraries used

- **FastAPI** (with Uvicorn) for the backend and templating.
- **Google Gemini** (`google-generativeai`), `gemini-3.5-flash` by default via `GEMINI_MODEL`, for reading handwriting and reasoning about the student's steps.
- **KaTeX** (CDN) for rendering maths in the browser.
- **Pillow** for image handling.

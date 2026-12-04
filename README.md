---
title: Seekho AI Tutor
emoji: 🧮
colorFrom: blue
colorTo: indigo
sdk: docker
app_port: 7860
---
# Seekho AI Maths Tutor — Stage 1

Seekho helps learners across India learn in their own languages. This
prototype is an AI maths tutor for Class 10 students. When a student gets a
question wrong, they rarely need the full answer. They need to see where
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

## Demo Video

[Insert Link Here]

## Libraries Used

- **FastAPI** (with Uvicorn) for the backend and templating.
- **Google Gemini 1.5 Flash** (`google-generativeai`) for reading the
  handwriting and reasoning about the student's steps.

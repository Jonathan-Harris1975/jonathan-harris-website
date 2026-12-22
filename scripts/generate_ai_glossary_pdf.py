#!/usr/bin/env python3
from pathlib import Path

if __package__:
    from .pdf_text import A4, TextPage, text_width, wrap, write_pdf
else:
    from pdf_text import A4, TextPage, text_width, wrap, write_pdf

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "downloads" / "ai-glossary-cheat-sheet" / "ai-glossary-cheat-sheet.pdf"
TERMS = [
    ("Artificial intelligence (AI)", "Software designed to perform tasks that normally require human judgement, pattern recognition or decision-making."),
    ("Machine learning (ML)", "AI systems that learn patterns from data rather than relying only on hand-written rules."),
    ("Large language model (LLM)", "A model trained on large amounts of text to predict and generate language."),
    ("Generative AI", "AI that creates new text, images, audio, video or code from learned patterns."),
    ("Natural language processing (NLP)", "Methods that help computers analyse, understand and generate human language."),
    ("Computer vision", "AI techniques used to interpret images and video."),
    ("Predictive analytics", "Using historical data and models to estimate what is likely to happen next."),
    ("AI agent", "A system that can plan and take a sequence of actions towards a goal, often using tools."),
    ("Human in the loop", "A workflow where a person reviews, approves or corrects important AI decisions."),
    ("Model drift", "A decline in model performance when real-world data or behaviour changes after deployment."),
    ("Explainability", "The ability to give people a useful account of why an AI system produced a result."),
    ("Algorithmic bias", "Systematic unfairness caused by data, design choices, objectives or how a system is used."),
]

def main():
    OUT.parent.mkdir(parents=True, exist_ok=True)
    w, h = A4
    m = 42
    page = TextPage()
    page.rectangle(0, h - 112, w, 112, "#0D1420")
    page.text(m, h - 52, "AI Edge: AI Glossary Cheat Sheet", 20, "#FFFFFF", bold=True)
    page.text(m, h - 73, "12 useful AI terms in plain English - signal, not acronym soup.", 10.5, "#DBEAFE")
    page.text(m, h - 94, "jonathan-harris.online/glossary/", 9.5, "#93C5FD", bold=True)
    y = h - 137
    col_gap = 24
    col_w = (w - 2 * m - col_gap) / 2
    for i, (term, desc) in enumerate(TERMS):
        if i == 6:
            y = h - 137
        x = m if i < 6 else m + col_w + col_gap
        page.text(x, y, term, 9.4, "#111827", bold=True)
        y -= 12
        for line in wrap(desc, 8.5, col_w):
            page.text(x, y, line, 8.5, "#374151")
            y -= 10.2
        y -= 7
        if y <= 98:
            raise ValueError("Glossary text overlaps the footer")
    box_y = 46
    page.rectangle(m, box_y, w - 2 * m, 52, "#EFF6FF", radius=8)
    page.text(m + 12, box_y + 34, "Useful rule of thumb", 9.5, "#1E3A8A", bold=True)
    rule = "Ask what data the system uses, what decision it influences, who checks it, and what happens when it is wrong."
    for n, line in enumerate(wrap(rule, 8.7, w - 2 * m - 24)):
        page.text(m + 12, box_y + 19 - n * 10, line, 8.7, "#1F2937")
    footer = "AI Edge by Jonathan Harris | 2026"
    page.text(w - m - text_width(footer, 7.5), 24, footer, 7.5, "#6B7280")
    write_pdf(OUT, [page], title="AI Edge - Plain-English AI Glossary Cheat Sheet", author="Jonathan Harris")
    print(OUT)


if __name__ == "__main__":
    main()

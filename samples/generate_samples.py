"""Generate PDF versions of the synthetic corpus into samples/*.pdf  (python samples/generate_samples.py)"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer

from eval.dataset.corpus import CORPUS


def build(pages, out):
    styles = getSampleStyleSheet()
    body = styles["BodyText"]
    body.fontSize, body.leading = 10, 14
    head = styles["Heading3"]
    story = []
    for i, text in enumerate(pages):
        lines = text.split("\n")
        story.append(Paragraph(lines[0].replace("&", "&amp;"), head))
        story.append(Spacer(1, 10))
        for ln in lines[1:]:
            story.append(Paragraph(ln.replace("&", "&amp;"), body))
            story.append(Spacer(1, 6))
        if i < len(pages) - 1:
            story.append(PageBreak())
    SimpleDocTemplate(str(out), pagesize=A4, leftMargin=50, rightMargin=50, topMargin=60, bottomMargin=50).build(story)


if __name__ == "__main__":
    for k, v in CORPUS.items():
        out = ROOT / "samples" / f"{k}.pdf"
        build(v["pages"], out)
        print("wrote", out)

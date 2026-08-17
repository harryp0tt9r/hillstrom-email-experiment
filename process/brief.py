"""Generate diagram PNGs, BPMN 2.0 models and a three-slide PDF."""

import argparse
import json
import xml.etree.ElementTree as ET
from pathlib import Path

import matplotlib
from matplotlib.patches import Circle, FancyArrowPatch, FancyBboxPatch, Polygon
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Paragraph

matplotlib.use("Agg")
import matplotlib.pyplot as plt


NAMESPACES = {
    "bpmn": "http://www.omg.org/spec/BPMN/20100524/MODEL",
    "bpmndi": "http://www.omg.org/spec/BPMN/20100524/DI",
    "dc": "http://www.omg.org/spec/DD/20100524/DC",
    "di": "http://www.omg.org/spec/DD/20100524/DI",
}
for prefix, uri in NAMESPACES.items():
    ET.register_namespace(prefix, uri)


def element(parent, tag, **attrs):
    prefix, local = tag.split(":")
    qualified = f"{{{NAMESPACES[prefix]}}}{local}"
    return ET.SubElement(parent, qualified, attrs) if parent is not None else ET.Element(qualified, attrs)


# Coordinates are also used as BPMN Diagram Interchange positions.
BASE_NODES = {
    "start": ("startEvent", "", 25, 82, 36, 36),
    "invoice": ("userTask", "Внести счёт\nв систему", 90, 67, 144, 66),
    "gateway": ("exclusiveGateway", "Приёмка уже есть?", 272, 75, 50, 50),
    "receipt": ("receiveTask", "Дождаться\nприёмки", 371, 175, 158, 66),
    "check": ("userTask", "Сверить позицию\nи сумму", 610, 67, 150, 66),
    "clear": ("task", "Закрыть счёт\nв ERP", 832, 67, 135, 66),
    "end": ("endEvent", "", 1030, 82, 36, 36),
}
BASE_EDGES = [
    ("start", "invoice", "", [(61, 100), (90, 100)]),
    ("invoice", "gateway", "", [(234, 100), (272, 100)]),
    ("gateway", "check", "Да", [(322, 100), (610, 100)]),
    ("gateway", "receipt", "Нет", [(297, 125), (297, 208), (371, 208)]),
    ("clear", "end", "", [(967, 100), (1030, 100)]),
]
MODELS = {
    "as-is": (
        {**BASE_NODES, "release": ("task", "Снять блок, если\nон установлен", 610, 175, 150, 66)},
        [*BASE_EDGES,
         ("receipt", "release", "", [(529, 208), (610, 208)]),
         ("release", "check", "", [(685, 175), (685, 133)]),
         ("check", "clear", "", [(760, 100), (832, 100)])],
    ),
    "to-be": (
        {**BASE_NODES,
         "match": ("exclusiveGateway", "Сверка пройдена?", 780, 75, 50, 50),
         "clear": ("task", "Закрыть счёт\nв ERP", 884, 67, 135, 66),
         "end": ("endEvent", "", 1071, 82, 36, 36),
         "manual": ("userTask", "Ручной разбор\nрасхождения", 884, 175, 135, 66),
         "review_end": ("endEvent", "", 1071, 190, 36, 36),
         "timer": ("boundaryEvent", "72 ч", 435, 225, 30, 30),
         "queue": ("serviceTask", "Создать задачу\nв очереди", 610, 264, 150, 65),
         "handoff": ("endEvent", "", 832, 279, 36, 36)},
        [*BASE_EDGES[:-1],
         ("receipt", "check", "", [(529, 208), (685, 208), (685, 133)]),
         ("timer", "queue", "", [(450, 255), (450, 296), (610, 296)]),
         ("queue", "handoff", "", [(760, 296), (832, 296)]),
         ("check", "match", "", [(760, 100), (780, 100)]),
         ("match", "clear", "Да", [(830, 100), (884, 100)]),
         ("match", "manual", "Нет", [(805, 125), (805, 208), (884, 208)]),
         ("manual", "review_end", "", [(1019, 208), (1071, 208)]),
         ("clear", "end", "", [(1019, 100), (1071, 100)])],
    ),
}


def save_bpmn(name, nodes, edges, path):
    root = element(None, "bpmn:definitions", id="definitions", targetNamespace="urn:analytics-portfolio:bpi2019")
    process = element(root, "bpmn:process", id="invoice_review", name=name, isExecutable="false")
    for key, (kind, label, *_) in nodes.items():
        extra = {"attachedToRef": "receipt", "cancelActivity": "false"} if kind == "boundaryEvent" else {}
        node = element(process, f"bpmn:{kind}", id=key, name=label.replace("\n", " "), **extra)
        if kind == "boundaryEvent":
            definition = element(node, "bpmn:timerEventDefinition")
            element(definition, "bpmn:timeDuration").text = "PT72H"
    diagram = element(root, "bpmndi:BPMNDiagram", id="diagram")
    plane = element(diagram, "bpmndi:BPMNPlane", id="plane", bpmnElement="invoice_review")
    for key, (_, _, x, y, w, h) in nodes.items():
        shape = element(plane, "bpmndi:BPMNShape", id=f"shape_{key}", bpmnElement=key)
        element(shape, "dc:Bounds", x=str(x), y=str(y), width=str(w), height=str(h))
    for index, (source, target, label, steps) in enumerate(edges):
        if source not in nodes or target not in nodes:
            raise ValueError(f"Unknown sequence endpoint: {source}, {target}")
        flow_id = f"flow_{index}"
        element(process, "bpmn:sequenceFlow", id=flow_id, name=label, sourceRef=source, targetRef=target)
        edge = element(plane, "bpmndi:BPMNEdge", id=f"edge_{index}", bpmnElement=flow_id)
        for x, y in steps:
            element(edge, "di:waypoint", x=str(x), y=str(y))
    ET.indent(root)
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)


def draw_diagram(name, nodes, edges, output):
    fig, axis = plt.subplots(figsize=(12, 4))
    fig.patch.set_facecolor("#f8f6f1")
    axis.set_facecolor("#f8f6f1")
    axis.set(xlim=(0, 1130), ylim=(340, 42))
    axis.axis("off")
    for source, _, label, steps in edges:
        xs, ys = zip(*steps)
        ink = "#ac5b2b" if source in ("timer", "queue") else "#38616a"
        axis.plot(xs[:-1], ys[:-1], linewidth=1.5, color=ink)
        axis.add_patch(FancyArrowPatch(steps[-2], steps[-1], color=ink, linewidth=1.5,
                                       arrowstyle="-|>", mutation_scale=11, shrinkA=0, shrinkB=0))
        if label:
            if ys[0] == ys[1]:
                axis.text((xs[0] + xs[1]) / 2, ys[0] - 8, label, color=ink, ha="center", fontsize=9.5)
            else:
                axis.text(xs[0] + 8, (ys[0] + ys[1]) / 2, label, color=ink, fontsize=9.5)
    for kind, label, x, y, w, h in nodes.values():
        color = "#ad5729" if kind == "boundaryEvent" or "очереди" in label else "#12635b"
        if kind.endswith("Event"):
            axis.add_patch(Circle((x + w / 2, y + h / 2), w / 2, facecolor="#f8f6f1",
                                  edgecolor=color, linewidth=2.5 if kind == "endEvent" else 1.5))
            if label:
                axis.text(x - 6, y + h / 2, label, color=color, ha="right", va="center", fontsize=10)
        elif kind == "exclusiveGateway":
            axis.add_patch(Polygon([(x, y + h / 2), (x + w / 2, y), (x + w, y + h / 2),
                                    (x + w / 2, y + h)], facecolor="white", edgecolor=color, linewidth=1.7))
            axis.text(x + w / 2, y - 16, label, color=color, ha="center", va="center", fontsize=9)
        else:
            axis.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=8",
                                          facecolor="white", edgecolor=color, linewidth=1.6))
            axis.text(x + w / 2, y + h / 2, label, ha="center", va="center", color="#142630", fontsize=9.5)
    fig.savefig(output / f"{name}.png", dpi=170, bbox_inches="tight", pad_inches=0.07)
    plt.close(fig)


INK = colors.HexColor("#142630")
TEAL = colors.HexColor("#12635b")
MUTED = colors.HexColor("#4e626a")
PAPER = colors.HexColor("#f8f6f1")


def put_paragraph(canvas, text, x, top, width, size=17):
    style = ParagraphStyle("body", fontName="Report", fontSize=size, leading=size * 1.36, textColor=INK)
    paragraph = Paragraph(text, style)
    _, height = paragraph.wrap(width, 420)
    paragraph.drawOn(canvas, x, top - height)


def page(canvas, number, title):
    canvas.setFillColor(PAPER)
    canvas.rect(0, 0, 960, 540, fill=1, stroke=0)
    canvas.setFillColor(TEAL)
    canvas.setFont("Report", 11)
    canvas.drawString(48, 497, "BPI CHALLENGE 2019 · ЗАКУПКИ")
    canvas.setFillColor(INK)
    canvas.setFont("ReportBold", 30)
    canvas.drawString(48, 446, title)
    canvas.setFillColor(MUTED)
    canvas.setFont("Report", 10)
    canvas.drawString(48, 26, "Источник: Boudewijn van Dongen, BPI Challenge 2019, 4TU.ResearchData, CC BY 4.0")
    canvas.drawRightString(912, 26, str(number))


def build_pdf(output: Path, report: dict) -> None:
    font_dir = Path(matplotlib.get_data_path()) / "fonts" / "ttf"
    pdfmetrics.registerFont(TTFont("Report", str(font_dir / "DejaVuSans.ttf")))
    pdfmetrics.registerFont(TTFont("ReportBold", str(font_dir / "DejaVuSans-Bold.ttf")))
    pdfmetrics.registerFontFamily("Report", normal="Report", bold="ReportBold")
    canvas = Canvas(str(output / "brief.pdf"), pagesize=(960, 540), invariant=1)
    canvas.setTitle("Контроль ожидания приёмки")
    canvas.setAuthor("Александр Добровольский")
    waits = report["receipt_wait_hours"]
    cohort = report["cohort"]
    p50, p90 = (f"{waits[key]:.1f}".replace(".", ",") for key in ("p50", "p90"))
    overdue = f"{100 * waits['over_72_hours'] / waits['n']:.1f}".replace(".", ",")
    count = lambda value: f"{value:,}".replace(",", " ")

    page(canvas, 1, "Сколько счёт ждёт приёмку")
    for x, main, label in ((48, count(waits["n"]), "наблюдаемых ожиданий"),
                           (354, f"{p50} ч", "медиана"),
                           (658, f"{p90} ч", "90-й перцентиль")):
        canvas.setFillColor(TEAL)
        canvas.setFont("ReportBold", 37)
        canvas.drawString(x, 355, main)
        canvas.setFillColor(MUTED)
        canvas.setFont("Report", 14)
        canvas.drawString(x, 319, label)
    put_paragraph(canvas, f"У <b>{overdue}%</b> позиций этой выборки приёмка зафиксирована более чем через 72 часа. "
                  f"Ещё у <b>{count(cohort['receipt_unobserved'])}</b> позиций со счётом приёмка в журнале отсутствует. "
                  "Они показаны отдельно и не входят в распределение времени.", 48, 240, 805, 20)
    canvas.showPage()

    page(canvas, 2, "Где нужен контроль")
    canvas.drawImage(str(output / "as-is.png"), 45, 154, width=870, height=235,
                     preserveAspectRatio=True, anchor="c")
    put_paragraph(canvas, f"У <b>{count(cohort['clearing_before_any_observed_receipt'])}</b> позиций учётное закрытие "
                  "наблюдается раньше приёмки либо приёмка не видна. Начать сверку с "
                  f"<b>{count(cohort['clearing_signal_single_invoice_no_reversal'])}</b> менее неоднозначных случаев. "
                  "Схема обобщает журнал и правило сверки.", 48, 130, 856)
    canvas.showPage()

    page(canvas, 3, "Передавать ожидание в разбор через 72 часа")
    canvas.drawImage(str(output / "to-be.png"), 45, 142, width=870, height=250,
                     preserveAspectRatio=True, anchor="c")
    put_paragraph(canvas, "<b>Критерий пилота.</b> Одно уведомление на открытый счёт, причина и время в журнале. "
                  "Приёмка завершает ожидание, расхождения идут на ручную сверку. "
                  "Сравнить долю ожиданий свыше 72 часов в зрелых когортах пилота и базы.", 48, 125, 856)
    canvas.showPage()
    canvas.save()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path(__file__).with_name("results"))
    args = parser.parse_args()
    output = args.output
    report = json.loads((output / "process.json").read_text())
    for name, (nodes, edges) in MODELS.items():
        save_bpmn(name, nodes, edges, output / f"{name}.bpmn")
        draw_diagram(name, nodes, edges, output)
    build_pdf(output, report)


if __name__ == "__main__":
    main()

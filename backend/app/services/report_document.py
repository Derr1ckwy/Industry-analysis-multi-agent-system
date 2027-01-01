"""Offline report renderers. Never resolve links, images or embedded HTML."""

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path

from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
from markdown_it import MarkdownIt

PARSER = MarkdownIt("commonmark", {"html": False}).enable("table")
INVALID_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


@dataclass(frozen=True)
class ReportDocument:
    topic: str
    version: int
    status: str
    report_id: str
    created_at: datetime
    exported_at: datetime
    content_md: str
    evidence: list[dict] | None
    sales_metrics: list[dict] | None = None
    sales_trend: list[dict] | None = None
    trend_chart_path: Path | None = None
    trend_chart_url: str | None = None

    @property
    def status_label(self) -> str:
        return "已发布" if self.status == "published" else "草稿 待人工审核"

    @property
    def metadata(self) -> list[str]:
        return [
            f"报告版本：V{self.version} · {self.status_label}",
            f"版本编号：{self.report_id}",
            f"版本创建：{timestamp(self.created_at)}",
            f"导出时间：{timestamp(self.exported_at)}",
        ]


def timestamp(value: datetime) -> str:
    # SQLite returns naive datetimes; persisted timestamps in this project are UTC.
    return value.replace(tzinfo=value.tzinfo or UTC).astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")


def clean(value: object) -> str:
    return INVALID_XML.sub("", str(value))


def evidence_lines(evidence: list[dict] | None) -> list[str]:
    if evidence is None:
        return ["此历史版本未保存证据快照。正文引用按原文保留，来源定位信息不可用。"]
    if not evidence:
        return ["此版本未记录证据条目。"]
    lines = ["以下为本版本生成时保存的证据。引用对应关系不等同于事实准确性认证。"]
    for item in evidence:
        lines.append(f"[{item.get('citation_id', '?')}] {item.get('source_title', '未命名来源')}")
        location = (
            f"来源 ID：{item.get('source_id', '未知')}；分块 ID：{item.get('chunk_id', '未知')}"
        )
        location += f"；分块序号：{item.get('ordinal', '未知')}"
        if item.get("page_no") is not None:
            location += f"；第 {item['page_no']} 页"
        lines.append(location)
        url = item.get("source_url") or item.get("url")
        if isinstance(url, str) and url.startswith(("https://", "http://")):
            lines.append(f"来源网址：{url}")
        lines.append(f"证据摘录：{item.get('quote', '')}")
    return lines


def sales_metric_lines(metrics: list[dict], trend: list[dict]) -> list[str]:
    lines = []
    for item in metrics:
        value = item.get("value")
        value_text = "不可计算" if value is None else f"{value}{item.get('unit', '')}"
        line = f"[M:{item.get('metric_type', '?')}] {item.get('period', '未知')}：{value_text}"
        if item.get("base_period"):
            line += f"；基期：{item['base_period']}"
        if item.get("base_value") is not None:
            line += f"；基期值：{item['base_value']}"
        if item.get("reason"):
            line += f"；原因：{item['reason']}"
        lines.append(line)
    for record in trend:
        source_url = record.get("source_url", "未记录")
        published_at = record.get("published_at", "未记录")
        lines.append(
            f"{record.get('month', '未知')}：{record.get('sales_volume', '未知')} 辆；"
            f"来源：{source_url}；发布时间：{published_at}"
        )
    return lines


def render_markdown(report: ReportDocument) -> bytes:
    # Preserve original Markdown verbatim, including raw HTML as plain file content.
    text = "\n".join(report.metadata) + "\n\n---\n\n" + report.content_md
    if report.sales_metrics is not None:
        text += "\n\n---\n\n## 本版本指标快照\n\n"
        for line in sales_metric_lines(report.sales_metrics, report.sales_trend or []):
            text += re.sub(r"([\\`*_{}\[\]()<>#+.!|~])", r"\\\1", line) + "\n\n"
    text += "\n\n---\n\n## 本版本证据来源\n\n"
    # Escape appendix Markdown so untrusted source titles/quotes stay literal.
    for line in evidence_lines(report.evidence):
        escaped = re.sub(r"([\\`*_{}\[\]()<>#+.!|~])", r"\\\1", line)
        escaped = re.sub(r"(?m)^(\s*)-", r"\1\\-", escaped)
        text += escaped + "\n\n"
    if report.trend_chart_url:
        text += f"\n\n## 月度销量趋势图\n\n![月度销量趋势图]({report.trend_chart_url})\n"
    return text.encode("utf-8")


def inline(paragraph, tokens) -> None:
    bold = italic = False
    for token in tokens or []:
        if token.type == "strong_open":
            bold = True
        elif token.type == "strong_close":
            bold = False
        elif token.type == "em_open":
            italic = True
        elif token.type == "em_close":
            italic = False
        elif token.type in {"softbreak", "hardbreak"}:
            paragraph.add_run().add_break()
        elif token.type == "image":
            paragraph.add_run(clean(f"[图片：{token.content}，导出未嵌入]"))
        elif token.type == "link_close":
            continue
        elif token.type == "link_open":
            # Visible destinations preserve provenance without active relationships.
            href = token.attrGet("href") or ""
            if href.startswith(("http://", "https://")):
                paragraph.add_run(clean(f"({href}) "))
        elif token.type in {"text", "code_inline", "html_inline"}:
            run = paragraph.add_run(clean(token.content))
            run.bold, run.italic = bold, italic
            if token.type == "code_inline":
                run.font.name = "Consolas"


def configure(document) -> None:
    section = document.sections[0]
    section.page_width, section.page_height = Inches(8.5), Inches(11)
    section.top_margin = section.bottom_margin = Inches(0.8)
    section.left_margin = section.right_margin = Inches(0.85)
    for name in ["Normal", "Title", "Subtitle", *[f"Heading {n}" for n in range(1, 10)]]:
        style = document.styles[name]
        style.font.name = "Calibri"
        style.font.color.rgb = RGBColor(0, 0, 0)
        style.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), "宋体")
    normal = document.styles["Normal"]
    normal.font.size = Pt(11)
    normal.paragraph_format.line_spacing = 1.25
    normal.paragraph_format.space_after = Pt(7)
    normal.paragraph_format.widow_control = True
    document.styles["Title"].font.size = Pt(24)
    for level, size in [(1, 17), (2, 14), (3, 12)]:
        style = document.styles[f"Heading {level}"]
        style.font.size = Pt(size)
        style.paragraph_format.space_before = Pt(14)
        style.paragraph_format.space_after = Pt(7)
    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    footer.add_run("第 ")
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), "PAGE")
    footer._p.append(field)
    footer.add_run(" 页")


def render_table(document, tokens, start: int) -> int:
    rows: list[list] = []
    row: list = []
    index = start + 1
    while tokens[index].type != "table_close":
        token = tokens[index]
        if token.type == "tr_open":
            row = []
            rows.append(row)
        elif token.type == "inline":
            row.append(token)
        index += 1
    if not rows or not rows[0]:
        return index
    table = document.add_table(rows=0, cols=len(rows[0]))
    table.autofit = False
    # Weight by content, keeping short numeric/status columns compact.
    weights = [min(30, max(6, max(len(r[c].content) for r in rows))) for c in range(len(rows[0]))]
    for column, weight in zip(table.columns, weights, strict=True):
        column.width = Inches(6.8 * weight / sum(weights))
    borders = OxmlElement("w:tblBorders")
    for edge in ["top", "left", "bottom", "right", "insideH", "insideV"]:
        border = OxmlElement(f"w:{edge}")
        for key, value in {"val": "single", "sz": "4", "color": "D9D9D9"}.items():
            border.set(qn(f"w:{key}"), value)
        borders.append(border)
    table._tbl.tblPr.append(borders)
    for number, cells in enumerate(rows):
        table_row = table.add_row()
        if number == 0:
            table_row._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
        for cell, token, weight in zip(table_row.cells, cells, weights, strict=True):
            cell.width = Inches(6.8 * weight / sum(weights))
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            properties = cell._tc.get_or_add_tcPr()
            margins = OxmlElement("w:tcMar")
            for edge in ["top", "left", "bottom", "right"]:
                margin = OxmlElement(f"w:{edge}")
                margin.set(qn("w:w"), "100")
                margin.set(qn("w:type"), "dxa")
                margins.append(margin)
            properties.append(margins)
            if number == 0:
                shading = OxmlElement("w:shd")
                shading.set(qn("w:fill"), "E8EEF4")
                properties.append(shading)
            paragraph = cell.paragraphs[0]
            paragraph.paragraph_format.space_after = Pt(3)
            paragraph.paragraph_format.space_before = Pt(3)
            inline(paragraph, token.children)
            if number == 0:
                for run in paragraph.runs:
                    run.bold = True
    document.add_paragraph().paragraph_format.space_after = Pt(0)
    return index


def render_docx(report: ReportDocument) -> bytes:
    document = Document()
    configure(document)
    tokens = PARSER.parse(clean(report.content_md))
    first_h1 = next(
        (i for i, t in enumerate(tokens) if t.type == "heading_open" and t.tag == "h1"), None
    )
    title = tokens[first_h1 + 1].content if first_h1 is not None else report.topic
    document.add_paragraph(clean(title), "Title")
    for line in report.metadata:
        paragraph = document.add_paragraph(clean(line))
        paragraph.paragraph_format.space_after = Pt(3)
    lists: list[dict] = []
    quote_depth = 0
    index = 0
    while index < len(tokens):
        token = tokens[index]
        kind = token.type
        if index == first_h1:
            index += 3
            continue
        if kind == "table_open":
            index = render_table(document, tokens, index)
        elif kind in {"bullet_list_open", "ordered_list_open"}:
            lists.append(
                {
                    "ordered": kind == "ordered_list_open",
                    "count": int(token.attrGet("start") or 1) - 1,
                    "first": False,
                }
            )
        elif kind in {"bullet_list_close", "ordered_list_close"}:
            lists.pop()
        elif kind == "list_item_open":
            lists[-1]["count"] += 1
            lists[-1]["first"] = True
        elif kind == "blockquote_open":
            quote_depth += 1
        elif kind == "blockquote_close":
            quote_depth -= 1
        elif kind in {"heading_open", "paragraph_open"}:
            heading = kind == "heading_open"
            paragraph = document.add_paragraph(
                style=f"Heading {min(9, int(token.tag[1:]))}" if heading else "Normal"
            )
            if lists:
                paragraph.paragraph_format.left_indent = Inches(0.25 * len(lists))
                if lists[-1]["first"]:
                    paragraph.add_run(f"{lists[-1]['count']}. " if lists[-1]["ordered"] else "• ")
                    lists[-1]["first"] = False
            if quote_depth:
                paragraph.paragraph_format.left_indent = Inches(0.3 * quote_depth)
            inline(paragraph, tokens[index + 1].children)
            index += 2
        elif kind in {"fence", "code_block", "html_block"}:
            paragraph = document.add_paragraph(clean(token.content.rstrip("\n")))
            for run in paragraph.runs:
                run.font.name = "Consolas"
                run.font.size = Pt(10)
        elif kind == "hr":
            document.add_paragraph()
        index += 1
    if report.trend_chart_path:
        document.add_heading("月度销量趋势图", level=1)
        document.add_picture(str(report.trend_chart_path), width=Inches(6.4))
    if report.sales_metrics is not None:
        document.add_heading("本版本指标快照", level=1)
        for line in sales_metric_lines(report.sales_metrics, report.sales_trend or []):
            document.add_paragraph(clean(line))
    document.add_heading("本版本证据来源", level=1)
    for line in evidence_lines(report.evidence):
        document.add_paragraph(clean(line))
    # OOXML core properties are limited to 255 characters; body headings are not.
    document.core_properties.title = clean(title)[:255]
    document.core_properties.subject = f"V{report.version} {report.status_label}"
    document.core_properties.author = "新能源汽车销量分析报告生成系统"
    document.core_properties.created = report.created_at.replace(
        tzinfo=report.created_at.tzinfo or UTC
    ).astimezone(UTC)
    document.core_properties.modified = report.exported_at.replace(
        tzinfo=report.exported_at.tzinfo or UTC
    ).astimezone(UTC)
    output = BytesIO()
    document.save(output)
    return output.getvalue()

"""Render complete Word or PDF bytes without accessing storage or routes."""
from dataclasses import dataclass
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from threading import Lock
from typing import Literal
from xml.sax.saxutils import escape

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.opc.constants import CONTENT_TYPE, RELATIONSHIP_TYPE
from docx.opc.packuri import PackURI
from docx.opc.part import XmlPart
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Pt, RGBColor
from PIL import Image, ImageDraw
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import KeepTogether, Paragraph as PdfParagraph, SimpleDocTemplate

from .brief_export_projection import (
    TITLE, BriefExport, BriefExportError, BulletList, Paragraph, Role, project_brief,
)

__all__ = ['BriefExportError', 'ExportFormat', 'project_brief', 'render_brief']
ExportFormat = Literal['docx', 'pdf']

# Gallup Again palette and mark from frontend/config/theme.ts and frontend/src/BrandMark.tsx.
PRIMARY, SKY, TEXT, MUTED = '#003057', '#92C1E9', '#101820', '#4E606D'
MARGIN = 54
FOOTER_BASELINE = 29
QUOTE_BAR_WIDTH, QUOTE_BAR_GAP = 2, 8
MARK_HEIGHT = 21
MARK_WIDTH = MARK_HEIGHT * 40 / 56
BODY_FONT, HEADING_FONT = 'Inter', 'InterTight-SemiBold'
WORD_FONT = 'Arial'
FONTS = Path(__file__).resolve().parents[3] / 'frontend' / 'public' / 'fonts'
_FONT_LOCK = Lock()


@dataclass(frozen=True)
class _Style:
    word_name: str
    size: float
    leading: float
    before: float
    after: float
    color: str = TEXT
    bold: bool = False
    indent: float = 0


_STYLES: dict[Role | Literal['bullet'], _Style] = {
    'title': _Style('Title', 25, 30, 0, 7, PRIMARY, True),
    'employee': _Style('Review Employee', 14, 18, 0, 3, TEXT, True),
    'metadata': _Style('Review Metadata', 10, 13, 0, 2, MUTED),
    'section': _Style('Heading 1', 14, 20, 13, 5, PRIMARY, True),
    'heading': _Style('Heading 2', 11, 15, 7, 3, PRIMARY, True),
    'body': _Style('Normal', 11, 15, 0, 6),
    'bullet': _Style('List Bullet', 11, 15, 0, 3),
    'context': _Style('Review Context', 9.5, 13, 0, 3, MUTED),
    'quote': _Style('Review Block Quote', 11, 15, 0, 6, indent=18),
    'notes': _Style('Review Notes', 11, 16, 0, 0),
    'disclosure': _Style('Review Disclosure', 9.5, 13, 14, 0, MUTED),
}


@lru_cache(maxsize=1)
def _logo() -> bytes:
    scale = 6
    size = (40 * scale, 56 * scale)
    base = Image.new('RGBA', size)
    overlay = Image.new('RGBA', size)
    ImageDraw.Draw(base).ellipse(tuple(v * scale for v in (2, 2, 38, 38)), fill=PRIMARY)
    ImageDraw.Draw(overlay).ellipse(tuple(v * scale for v in (2, 17, 38, 53)), fill=SKY + 'e0')
    buffer = BytesIO()
    Image.alpha_composite(base, overlay).save(buffer, 'PNG')
    return buffer.getvalue()


def _plain_text(text: str) -> str:
    return text.replace('\r\n', '\n').replace('\r', '\n')


def _word_styles(document):
    for spec in _STYLES.values():
        if spec.word_name not in document.styles:
            document.styles.add_style(spec.word_name, WD_STYLE_TYPE.PARAGRAPH)
        style = document.styles[spec.word_name]
        style.font.name = WORD_FONT
        style.font.size = Pt(spec.size)
        style.font.bold = spec.bold
        style.font.color.rgb = RGBColor.from_string(spec.color[1:])
        # Built-in styles may prefer theme typefaces over the configured face.
        for fonts in style.element.xpath('./w:rPr/w:rFonts'):
            for key in tuple(fonts.attrib):
                if key.rsplit('}', 1)[-1].lower().endswith('theme'):
                    del fonts.attrib[key]
        if spec.word_name == 'Title':
            for border in style.element.xpath('./w:pPr/w:pBdr/w:bottom'):
                border.set(qn('w:val'), 'nil')
        fmt = style.paragraph_format
        fmt.space_before, fmt.space_after = Pt(spec.before), Pt(spec.after)
        fmt.line_spacing = spec.leading / spec.size
        if spec.indent:
            fmt.left_indent = fmt.right_indent = Pt(spec.indent)
        fmt.keep_together = spec.word_name in ('Title', 'Heading 1', 'Review Notes')
        fmt.keep_with_next = False
        fmt.widow_control = True

    quote = document.styles['Review Block Quote']
    border = parse_xml(
        f'<w:pBdr {nsdecls("w")}><w:left w:val="single" w:sz="{QUOTE_BAR_WIDTH * 8}" '
        f'w:space="{QUOTE_BAR_GAP}" w:color="{PRIMARY[1:]}"/></w:pBdr>'
    )
    quote.element.pPr.insert_element_before(border, 'w:spacing')


def _word_disclosure(doc, text: str):
    # Word reserves room for a bottom-of-page footnote during pagination.
    # Use an invisible custom mark to place the disclosure without a citation number.
    anchor = doc.paragraphs[-1].add_run()
    reference = OxmlElement('w:footnoteReference')
    reference.set(qn('w:id'), '1')
    reference.set(qn('w:customMarkFollows'), '1')
    anchor._r.append(reference)
    anchor.add_text('\u200b')

    notes = parse_xml(
        f'<w:footnotes {nsdecls("w")}>'
        '<w:footnote w:type="separator" w:id="-1"><w:p/></w:footnote>'
        '<w:footnote w:type="continuationSeparator" w:id="0"><w:p/></w:footnote>'
        '<w:footnote w:id="1"/>'
        '</w:footnotes>'
    )
    disclosure = doc.add_paragraph(_plain_text(text), style='Review Disclosure')
    disclosure.paragraph_format.keep_together = True
    notes[-1].append(disclosure._p)
    part = XmlPart(PackURI('/word/footnotes.xml'), CONTENT_TYPE.WML_FOOTNOTES, notes, doc.part.package)
    doc.part.relate_to(part, RELATIONSHIP_TYPE.FOOTNOTES)

    settings = doc.settings.element
    footnote_properties = OxmlElement('w:footnotePr')
    position = OxmlElement('w:pos')
    position.set(qn('w:val'), 'pageBottom')
    footnote_properties.append(position)
    for note_id in ('-1', '0'):
        separator = OxmlElement('w:footnote')
        separator.set(qn('w:id'), note_id)
        footnote_properties.append(separator)
    settings.insert_element_before(footnote_properties, 'w:endnotePr', 'w:compat')


def _render_word(projection: BriefExport) -> bytes:
    doc = Document()
    doc.core_properties.title = TITLE
    doc.core_properties.author = 'Gallup Again'
    properties = doc.core_properties._element
    default_revision = properties.find(qn('cp:revision'))
    if default_revision is not None:
        properties.remove(default_revision)
    page = doc.sections[0]
    page.page_width, page.page_height = map(Pt, letter)
    page.left_margin = page.right_margin = page.top_margin = page.bottom_margin = Pt(MARGIN)
    page.footer_distance = Pt(FOOTER_BASELINE)
    _word_styles(doc)
    footer = page.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    footer.style = 'Review Metadata'
    footer.add_run('Page ')
    field = OxmlElement('w:fldSimple')
    field.set(qn('w:instr'), 'PAGE')
    footer._p.append(field)

    numbering = doc.part.numbering_part.element
    bullet_style = doc.styles['List Bullet']
    template_id = bullet_style.element.pPr.numPr.numId.val
    abstract_id = numbering.num_having_numId(template_id).abstractNumId.val
    for block in projection.content:
        if isinstance(block, BulletList):
            num_id = numbering.add_num(abstract_id).numId
            for text in block.items:
                p = doc.add_paragraph(_plain_text(text), style='List Bullet')
                num = p._p.get_or_add_pPr().get_or_add_numPr()
                num.get_or_add_ilvl().val = 0
                num.get_or_add_numId().val = num_id
            continue
        if block.role == 'disclosure':
            _word_disclosure(doc, block.text)
            continue
        p = doc.add_paragraph(style=_STYLES[block.role].word_name)
        p.paragraph_format.keep_with_next = block.keep_with_next
        if block.branded:
            mark = p.add_run().add_picture(BytesIO(_logo()), height=Pt(MARK_HEIGHT))
            mark._inline.docPr.set('descr', 'Gallup Again logo')
            p.add_run('  ')
        p.add_run(_plain_text(block.text))

    buffer = BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


def _register_pdf_fonts():
    with _FONT_LOCK:
        registered = pdfmetrics.getRegisteredFontNames()
        for name, file in ((BODY_FONT, 'Inter.ttf'), (HEADING_FONT, 'InterTight-SemiBold.ttf')):
            if name not in registered:
                pdfmetrics.registerFont(TTFont(name, str(FONTS / file)))


def _pdf_styles() -> dict:
    return {
        role: ParagraphStyle(
            role, fontName=HEADING_FONT if spec.bold else BODY_FONT, fontSize=spec.size,
            leading=spec.leading, spaceBefore=spec.before, spaceAfter=spec.after,
            textColor=HexColor(spec.color), allowOrphans=0, allowWidows=0,
            leftIndent=16 if role == 'bullet' else spec.indent, rightIndent=spec.indent,
            bulletFontName=BODY_FONT, bulletFontSize=spec.size, bulletIndent=4,
        )
        for role, spec in _STYLES.items()
    }


def _pdf_text(text: str, font: str) -> str:
    text = _plain_text(text).expandtabs(4)
    glyphs = pdfmetrics.getFont(font).face.charToGlyph
    if any(c != '\n' and ord(c) not in glyphs for c in text):
        raise BriefExportError('The PDF export font does not cover all characters in this brief.')
    # A blank or whitespace-only saved paragraph still occupies a line.
    return '<br/>'.join(escape(line) if line.strip() else '&#160;' for line in text.split('\n'))


class _EvidenceHeading(PdfParagraph):
    def draw(self):
        self.canv.drawImage(ImageReader(BytesIO(_logo())), 0, 0,
                            width=MARK_WIDTH, height=MARK_HEIGHT, mask='auto')
        super().draw()


class _EvidenceQuote(PdfParagraph):
    def draw(self):
        self.canv.saveState()
        self.canv.setStrokeColor(HexColor(PRIMARY))
        self.canv.setLineWidth(QUOTE_BAR_WIDTH)
        x = self.style.leftIndent - QUOTE_BAR_GAP
        self.canv.line(x, 0, x, self.height)
        self.canv.restoreState()
        super().draw()


class _BottomDisclosure(PdfParagraph):
    def split(self, availWidth, availHeight):
        return []

    def drawOn(self, canvas, x, y, _sW=0):
        # Reserve its normal paragraph height, then align it to the page bottom.
        super().drawOn(canvas, x, MARGIN, _sW)


class _KeepWithFirstContent(KeepTogether):
    def split(self, available_width, available_height):
        # Keep headings with the opening lines of a long paragraph without
        # reserving space for the whole paragraph on the current page.
        required = 0
        for paragraph in self._content[:-1]:
            _, height = paragraph.wrap(available_width, available_height)
            required += paragraph.getSpaceBefore() + height + paragraph.getSpaceAfter()
        last = self._content[-1]
        _, height = last.wrap(available_width, available_height)
        required += last.getSpaceBefore() + min(height, last.style.leading * 3)
        if required <= available_height:
            return self._content[:]
        return super().split(available_width, available_height)


def _page_number(canvas, document):
    canvas.setFont(BODY_FONT, 9)
    canvas.setFillColor(HexColor(MUTED))
    canvas.drawRightString(letter[0] - MARGIN, FOOTER_BASELINE, f'Page {document.page}')


def _render_pdf(projection: BriefExport) -> bytes:
    _register_pdf_fonts()
    styles = _pdf_styles()
    story = []
    for block in projection.content:
        if isinstance(block, BulletList):
            style = styles['bullet']
            story.extend(PdfParagraph(_pdf_text(text, style.fontName), style, bulletText='•')
                         for text in block.items)
            continue
        style = styles[block.role]
        text = _pdf_text(block.text, style.fontName)
        if block.branded:
            style = style.clone('Evidence heading', leftIndent=MARK_WIDTH + 7, leading=MARK_HEIGHT + 1)
            paragraph = _EvidenceHeading(text, style)
        elif block.role == 'quote':
            paragraph = _EvidenceQuote(text, style)
        elif block.role == 'disclosure':
            paragraph = _BottomDisclosure(text, style)
        else:
            paragraph = PdfParagraph(text, style)
        paragraph.keepWithNext = block.keep_with_next
        story.append(paragraph)

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=letter, title=TITLE, author='Gallup Again',
        keepTogetherClass=_KeepWithFirstContent,
        leftMargin=MARGIN, rightMargin=MARGIN, topMargin=MARGIN, bottomMargin=MARGIN,
    )
    doc.build(story, onFirstPage=_page_number, onLaterPages=_page_number)
    return buffer.getvalue()


def render_brief(projection: BriefExport, file_format: ExportFormat) -> bytes:
    """Return complete bytes for an internal caller, or raise a content-free BriefExportError."""
    if file_format not in ('docx', 'pdf'):
        raise BriefExportError('Unsupported brief export format.')
    try:
        return _render_word(projection) if file_format == 'docx' else _render_pdf(projection)
    except BriefExportError:
        raise
    except Exception:
        raise BriefExportError('The brief could not be rendered.') from None

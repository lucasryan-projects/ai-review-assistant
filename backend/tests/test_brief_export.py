"""Check rendered bytes against the printable review brief contract."""
from copy import deepcopy
from datetime import date, datetime, timezone
from io import BytesIO
import re

from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml import parse_xml
from docx.oxml.ns import qn
from pypdf import PdfReader
import pytest

from app.brief_models import Blocks, Candidate, Comparator, Initialize, Period, Selection, Source
from app.services.access import PERSONAS
from app.services.brief_export import BriefExportError, project_brief, render_brief
from app.services.review_brief import BriefStore, Handle, profile_snapshot
from test_review_brief import Reads, SCOPE, api, candidate, open_brief


NOW = datetime(2026, 12, 6, 16, 25, tzinfo=timezone.utc)
DISCLOSURE = ('Gallup Again assisted in preparing this brief. AI-generated observations and recommendations '
              'support managerial judgment. The reviewing manager is responsible for verifying the information '
              'and determining the final performance assessment.')
SECTIONS = (
    'Employee Overview', 'Strengths & Accomplishments', 'Development Opportunities',
    'Engagement & Working Environment', 'Meeting Discussion Guide', 'Goals & Follow-up Actions',
    'Evidence from Gallup Again',
)
REVIEW_SOURCE = 'performance_reviews:17'
PARAGRAPH = 'Detailed review preparation includes agreed milestones and a discussion of support. '
LONG_CITATION = 'Long supporting source label for important project delivery and completion context. '


class ExportReads(Reads):
    def detail(self, actor, employee_id, source, profile):
        if source.locator:
            return {'passage': f'Original passage {source.locator.start}.'}
        if source.record_id in ('performance_reviews:14', 'project_tasks:20'):
            return {}
        return super().detail(actor, employee_id, source, profile)


def _overview(scope, profile, period, observed):
    overview = profile_snapshot(scope, profile, period, observed)
    overview.metrics[0].comparator = Comparator(value=profile, period='2025-Q4', sources=[
        Source(record_id='performance_reviews:14', category='reviews', label='Prior performance review',
               period='2025-Q4', coverage_role='contributing')
    ])
    return overview


def _passage(start):
    return Candidate(
        turn_id='internal-turn', candidate_id=f'internal-passage-{start}', type='supporting_observation',
        original_text=f'Original passage {start}.', result_ids=['internal-result'],
        sources=[dict(record_id=REVIEW_SOURCE, category='reviews', label='Performance Review',
                      period='2026-Q3', coverage_role='contributing',
                      locator=dict(field='manager_comments', start=start, end=start + 20))],
        claim_scope=dict(level='employee', period='2026-Q3', employee_id=SCOPE.employee_id),
    )


def _sample(index):
    return Candidate(
        turn_id='internal-turn', candidate_id=f'internal-sample-{index}', type='performance_finding',
        original_text=f'Original sampled aggregate {index}.', result_ids=['internal-result'],
        sources=[dict(record_id='project_tasks:20', category='tasks', label=LONG_CITATION * 3,
                      period='2026-02-01', coverage_role='sample')],
        claim_scope=dict(level='employee', period='2025-06-01 to 2026-05-31',
                         employee_id=SCOPE.employee_id, coverage_notes='Rows illustrate a larger population.'),
    )


def _add(store, handle, item):
    store.register(handle, item)
    return store.add(handle, Selection(turn_id=item.turn_id, candidate_id=item.candidate_id))


def _fixture():
    reads = ExportReads()
    reads.name = 'Chloé Søren'
    store = BriefStore(reads, _overview, today=lambda: date(2026, 12, 6), now=lambda: NOW)
    initial, _ = store.initialize(SCOPE, Initialize())
    return store, Handle(SCOPE, initial.review_session_id, initial.brief_id), initial


def _populated(store, handle, *, large=False):
    store.edit_overview(handle, 'Selected café overview <review> & growth.\nSecond overview line.')
    text = 'Selected legacy paragraph.\nWith a second line.'
    if large:
        text += '\n' + PARAGRAPH * 70 + '\nEnd of long paragraph.'
    store.blocks(handle, 'strengths', Blocks(blocks=[
        dict(display_text=text),
        dict(type='heading', display_text='Manager subheading'),
        dict(type='bullet', display_text='First bullet\nContinuation of first bullet'),
        dict(type='bullet', display_text='Second bullet · Δ'),
        dict(display_text='List separator [employee_goals:12]'),
        dict(type='bullet', display_text='New list · Кирилл'),
    ]))
    question = Candidate(turn_id='internal-turn', candidate_id='question', type='discussion_question',
                         original_text='Which resources would help?', result_ids=[], sources=[],
                         claim_scope=dict(level='suggestion', period='unspecified'), intended_section='discussion')
    q12 = candidate('q12')
    for item in [_passage(0), _passage(24), _sample(0), question, q12]:
        brief = _add(store, handle, item)
    for index, text in enumerate(('Edited first passage.', 'Edited second passage.',
                                  'Edited sample finding. Recorded on 2026-02-01T23:59:08.123-05:00. Follow-up February 3, 2026.',
                                  'What would make the next cycle easier?',
                                  'Edited group Q12 context. (q12_results:survey=8:group=3:question=Q01)')):
        brief = store.edit_entry(handle, brief.evidence[index].entry_id, text)
    order = [3, 1, 0, 4, 2]
    brief = store.reorder(handle, [brief.evidence[i].entry_id for i in order])
    if large:
        for index in range(1, 25):
            brief = _add(store, handle, _sample(index))
            brief = store.edit_entry(handle, brief.evidence[-1].entry_id,
                                     f'Selected evidence item {index:02d}. ' + PARAGRAPH * 2)
    return brief


def _read_files(projection):
    word = Document(BytesIO(render_brief(projection, 'docx')))
    pdf = PdfReader(BytesIO(render_brief(projection, 'pdf')))
    pdf_text = []
    for i, page in enumerate(pdf.pages, start=1):
        assert (float(page.mediabox.width), float(page.mediabox.height)) == (612, 792)
        extracted = page.extract_text()
        assert f'Page {i}\n' in extracted
        pdf_text.append(extracted.replace(f'Page {i}\n', '', 1))
    return word, pdf, '\n'.join(pdf_text)


def _normalize(text):
    return re.sub(r'\s+', ' ', text).strip()


def _word_disclosure(word):
    part = word.part.part_related_by(RELATIONSHIP_TYPE.FOOTNOTES)
    notes = parse_xml(part.blob)
    reference, = word.element.xpath('.//w:footnoteReference')
    note, = (note for note in notes if note.get(qn('w:id')) == reference.get(qn('w:id')))
    return ''.join(node.text for node in note.iter(qn('w:t')))


def _assert_parity(word, pdf_text):
    # Bullets are native numbering in Word and visible characters in PDF.
    body = [p.text.removesuffix('\u200b') for p in word.paragraphs]
    assert _normalize('\n'.join([*body, _word_disclosure(word)])) == _normalize(pdf_text.replace('•', ''))


def _assert_bottom_disclosure(pdf):
    assert all(DISCLOSURE not in _normalize(page.extract_text()) for page in pdf.pages[:-1])
    positions = {}

    def locate(text, cm, tm, font, size):
        if text.startswith(('Gallup Again assisted', 'Page ')):
            positions[text.split()[0]] = cm[5] + tm[5] * cm[3]

    pdf.pages[-1].extract_text(visitor_text=locate)
    assert positions['Page'] == 29
    assert 54 <= positions['Gallup'] < 100


def test_detached_brief_and_frozen_approval_have_format_parity():
    store, handle, initial = _fixture()
    _populated(store, handle)
    selected = store.fetch(handle)
    store.edit_overview(handle, 'Later unpublished overview.')
    later = store.edit_entry(handle, selected.evidence[0].entry_id, 'Later unpublished evidence.')
    word, pdf, text = _read_files(project_brief(selected))
    _assert_parity(word, text)
    assert store.fetch(handle) == later
    assert tuple(p.text.strip() for p in word.paragraphs if p.style.name == 'Heading 1') == SECTIONS
    assert (word.sections[0].page_width.pt, word.sections[0].page_height.pt) == (612, 792)
    assert word.core_properties._element.find(qn('cp:revision')) is None
    assert 'revision' not in str(pdf.metadata).lower()
    assert 'revision' not in text.lower()
    assert len(word.inline_shapes) == 1
    assert 'Gallup Again logo' == word.inline_shapes[0]._inline.docPr.get('descr')
    assert sum(len(page.images) for page in pdf.pages) == 1

    assert _word_disclosure(word) == DISCLOSURE
    position, = word.settings.element.xpath('./w:footnotePr/w:pos')
    assert position.get(qn('w:val')) == 'pageBottom'
    field, = word.sections[0].footer.paragraphs[0]._p.xpath('./w:fldSimple')
    assert field.get(qn('w:instr')) == 'PAGE'
    _assert_bottom_disclosure(pdf)
    assert DISCLOSURE in _normalize(text)
    assert 'Chloé Søren' in text
    header = 'Review of the period starting January 1, 2026, ending December 31, 2026'
    assert [p.text for p in word.paragraphs[1:4]] == ['Chloé Søren', header, 'Employee Overview']
    assert header in text
    assert 'Selected café overview <review> & growth.\nSecond overview line.' in text
    assert 'Selected legacy paragraph.\nWith a second line.' in text
    assert 'First bullet\nContinuation of first bullet' in text
    assert 'Δ' in text and 'Кирилл' in text
    assert [p.style.name for p in word.paragraphs if p.text == 'Manager subheading'] == ['Heading 2']
    one, two, three = [p._p.pPr.numPr.numId.val for p in word.paragraphs if p.style.name == 'List Bullet']
    assert one == two != three
    assert all(marker not in text for marker in ('Original passage', 'Original sampled', 'Later unpublished',
                                                  'internal-turn', 'internal-passage', 'internal-result'))
    normalized = _normalize(text)
    ordered_fragments = (
        'Evidence from Gallup Again', 'Discussion question (suggestion)', 'What would make the next cycle easier?',
        'Suggested section · Meeting Discussion Guide', 'Edited second passage.', 'Edited first passage.',
        'Q12 group context', 'Wave Q3', 'Coverage 2026-Q3', 'Edited group Q12 context.', 'Edited sample finding.',
    )
    cursor = 0
    for fragment in ordered_fragments:
        cursor = normalized.index(fragment, cursor) + len(fragment)
    assert 'Coverage 06-01-2025 to 05-31-2026' in text
    for marker in ('Display name sources', 'employees:7', 'Prior performance review', 'performance_reviews:',
                   'manager comments', 'Illustrative sample', 'project_tasks:20', 'employee_goals:12',
                   'q12_results:', 'Rows illustrate'):
        assert marker not in normalized
    quotes = [p for p in word.paragraphs if p.style.name == 'Review Block Quote']
    assert [p.text.strip().removesuffix('\u200b') for p in quotes] == [
        'What would make the next cycle easier?', 'Edited second passage.', 'Edited first passage.',
        'Edited group Q12 context.', 'Edited sample finding. Recorded on 02-01-2026. Follow-up 02-03-2026.',
    ]
    assert quotes[0].style.paragraph_format.left_indent.pt == 18
    border, = quotes[0].style.element.xpath('./w:pPr/w:pBdr/w:left')
    assert border.get(qn('w:val')) == 'single'

    approved = store.transition(handle, approver_name='Synthetic Manager')
    frozen = deepcopy(store._sessions[handle.session_id].approved)
    assert 'original_text' not in frozen['overview'] and 'original_text' not in frozen['evidence'][0]
    projection = project_brief(frozen)
    assert projection == project_brief(approved, manager_name='Synthetic Manager')
    approved_word, _, approved_text = _read_files(projection)
    _assert_parity(approved_word, approved_text)
    approved_disclosure = f'{DISCLOSURE} This document was approved by Synthetic Manager on December 6, 2026.'
    assert _word_disclosure(approved_word) == approved_disclosure
    assert _normalize(approved_text).endswith(approved_disclosure)
    assert [p.text for p in approved_word.paragraphs[1:4]] == ['Chloé Søren', header, 'Employee Overview']
    assert 'Later unpublished overview.' in approved_text and 'Later unpublished evidence.' in approved_text
    assert store.fetch(handle) == approved
    assert store._sessions[handle.session_id].approved == frozen
    store.transition(handle, reopen=True)
    store.edit_overview(handle, 'New draft after reopening.')
    assert project_brief(frozen) == projection


def test_sparse_and_multipage_document():
    store, handle, initial = _fixture()
    # Exercise exact dates independent of the default calendar-year fixtures.
    dates = Period(year=2026, start=date(2026, 2, 6), end=date(2026, 9, 29))
    store.blocks(handle, 'strengths', Blocks(blocks=[dict(display_text='  ')]))
    sparse = store.fetch(handle).model_copy(update={'period': dates})
    word, pdf, text = _read_files(project_brief(sparse))
    _assert_parity(word, text)
    assert 'Review of the period starting February 6, 2026, ending September 29, 2026' in text
    assert 'No evidence has been collected.' in text
    assert len(pdf.pages) == 1
    for title in SECTIONS[1:-1]:
        start = [p.text.strip() for p in word.paragraphs].index(title)
        space = word.paragraphs[start + 1]
        assert space.style.name == 'Review Notes' and space.text == '\n\n'

    many = _populated(store, handle, large=True)
    word, pdf, text = _read_files(project_brief(many))
    _assert_parity(word, text)
    assert len(pdf.pages) >= 4
    _assert_bottom_disclosure(pdf)
    first_page = pdf.pages[0].extract_text()
    assert 'Strengths & Accomplishments' in first_page and 'Selected legacy paragraph.' in first_page
    assert 'End of long paragraph.' in text
    assert 'Selected evidence item 24.' in text


def test_renderer_rejects_unsupported_format_or_unrenderable_text():
    _, _, initial = _fixture()
    with pytest.raises(BriefExportError, match='Unsupported brief export format'):
        render_brief(project_brief(initial), 'txt')
    initial.overview.display_text = 'No missing glyphs allowed: 𠮷'
    projection = project_brief(initial)
    with pytest.raises(BriefExportError, match='font does not cover'):
        render_brief(projection, 'pdf')
    word = Document(BytesIO(render_brief(projection, 'docx')))
    assert initial.overview.display_text in [p.text for p in word.paragraphs]


def test_download_requires_approval_and_omits_revision_metadata(api):
    client, store = api
    store.repository = ExportReads()
    path, handle, _ = open_brief(client)
    pdf_path = f'{path}/download/pdf'
    assert client.get(pdf_path).status_code == 409
    _populated(store, handle)
    client.patch(path + '/overview', json={'display_text': 'Saved for attachment.'}).raise_for_status()
    store.now = lambda: NOW
    approved = client.post(path + '/approval').json()
    assert approved['state'] == 'approved' and datetime.fromisoformat(approved['approved_at']) == NOW
    assert client.get(pdf_path, headers={'x-review-workspace': 'tab-b'}).status_code == 404
    assert client.get(pdf_path, headers={'x-demo-employee-id': '69'}).status_code == 403
    assert client.get(f'{path}/download/txt').status_code == 422

    # A later persona name change must not replace the name saved at approval.
    repository = client.app.state.demo_service.repository
    manager = repository.employee(60)
    repository.employee.side_effect = lambda employee_id: (
        dict(manager, display_name='Renamed Manager') if employee_id == 60 else None
    )
    pdf = client.get(pdf_path)
    word = client.get(f'{path}/download/docx')
    for response, suffix, mime in (
        (pdf, 'pdf', 'application/pdf'),
        (word, 'docx', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'),
    ):
        assert response.status_code == 200
        assert response.headers['cache-control'] == 'no-store'
        assert response.headers['content-type'] == mime
        assert response.headers['content-disposition'] == (
            f'attachment; filename="test-person-2026-review-brief.{suffix}"'
        )
    exported_text = '\n'.join(page.extract_text() for page in PdfReader(BytesIO(pdf.content)).pages)
    word_doc = Document(BytesIO(word.content))
    _assert_parity(word_doc, re.sub(r'Page \d+\n', '', exported_text))
    assert 'Saved for attachment.' in exported_text
    approval = 'This document was approved by Synthetic Manager on December 6, 2026.'
    assert approval in _normalize(exported_text)
    paragraphs = [p.text for p in word_doc.paragraphs]
    assert 'Saved for attachment.' in paragraphs and _word_disclosure(word_doc).endswith(approval)
    assert 'Selected legacy paragraph.' in exported_text and DISCLOSURE in _normalize(exported_text)
    assert 'Q12 group context · Team · Team · Wave Q3 · Coverage 2026-Q3' in _normalize(exported_text)
    assert 'Discussion question (suggestion)' in exported_text
    assert exported_text.index('What would make the next cycle easier?') < exported_text.index('Edited second passage.')
    assert client.get(path).json() == approved

    sourced = approved['evidence'][1]
    evidence_path = path + '/evidence/' + sourced['entry_id']
    edit = {'display_text': 'Saved evidence after reopening.'}
    assert client.patch(evidence_path, json=edit).status_code == 409
    assert client.delete(evidence_path).status_code == 409
    assert client.post(path + '/evidence', json={key: sourced[key] for key in ('turn_id', 'candidate_id')}).status_code == 409
    source = sourced['sources'][0]
    inspection = dict(entry_id=sourced['entry_id'], record_id=source['record_id'], locator=source['locator'])
    assert client.post(path + '/source-inspections', json=inspection).json()['detail']['passage'] == sourced['original_text']

    reopened = client.post(path + '/reopen').json()
    assert reopened == dict(approved, state='draft', approved_at=None)
    for suffix in ('pdf', 'docx'):
        rejected = client.get(path + '/download/' + suffix)
        assert rejected.status_code == 409 and 'content-disposition' not in rejected.headers
    client.patch(path + '/overview', json={'display_text': 'Saved after reopening.'}).raise_for_status()
    assert client.patch(evidence_path, json=edit).json()['evidence'][1] == dict(sourced, **edit)
    store.now = lambda: NOW.replace(day=7)
    reapproved = client.post(path + '/approval').json()
    assert datetime.fromisoformat(reapproved['approved_at']) == NOW.replace(day=7)
    assert reapproved['evidence'][1] == dict(sourced, **edit)
    next_pdf = client.get(pdf_path)
    next_word = Document(BytesIO(client.get(path + '/download/docx').content))
    exported = '\n'.join(page.extract_text() for page in PdfReader(BytesIO(next_pdf.content)).pages)
    _assert_parity(next_word, re.sub(r'Page \d+\n', '', exported))
    assert 'Saved after reopening.' in exported and 'Saved evidence after reopening.' in exported
    assert 'Saved for attachment.' not in exported and 'Edited second passage.' not in exported
    assert 'approved by Renamed Manager on December 7, 2026.' in _normalize(exported)
    assert 'Saved for attachment.' in '\n'.join(p.text for p in Document(BytesIO(word.content)).paragraphs)
    assert 'Saved for attachment.' in PdfReader(BytesIO(pdf.content)).pages[0].extract_text()


def test_download_rechecks_sources_and_session_at_request_time(api, monkeypatch):
    client, store = api
    store.repository.name = 'Chloé Søren'
    path, handle, _ = open_brief(client)
    _add(store, handle, candidate('download-q12'))
    assert client.post(path + '/approval').is_success
    pdf_path = f'{path}/download/pdf'
    response = client.get(pdf_path)
    assert response.status_code == 200
    assert response.headers['content-disposition'].endswith("filename*=UTF-8''chlo%C3%A9-s%C3%B8ren-2026-review-brief.pdf")
    def denied(url=pdf_path, **headers):
        reply = client.get(url, headers=headers)
        assert reply.status_code == 404 and 'content-disposition' not in reply.headers
        assert reply.headers['content-type'] == 'application/json'

    monkeypatch.setitem(PERSONAS, 69, 'manager')
    denied(**{'x-demo-employee-id': '69'})
    denied(**{'x-review-workspace': 'other-tab'})
    denied(pdf_path.replace('/7/', '/8/'))
    denied(pdf_path.replace(handle.session_id, 'wrong-session'))
    denied(pdf_path.replace(handle.brief_id, 'wrong-brief'))
    store.repository.group = False
    denied()
    store.repository.group = True
    store.repository.report = False
    denied()
    store.repository.report = True
    expired = store.clock() + 3601
    store.clock = lambda: expired
    denied()

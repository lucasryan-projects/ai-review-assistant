import { fireEvent, render, screen, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import TeamOverview from './TeamOverview'

const item = (question_id: string, mean_score: number | null) => ({
  question_id, mean_score, text: `Recorded ${question_id} statement`, engagement_need: 'Recorded need',
  top_box_pct: mean_score === null ? null : 0, benchmark_pct: 51, response_count: mean_score === null ? null : 1,
  score_1_count: null, score_2_count: 0, score_3_count: 0, score_4_count: 1, score_5_count: 0, is_suppressed: true,
})
const categories = [
  {category_id: 'basic_needs', label: 'Basic Needs', question_ids: ['Q01', 'Q02']},
  {category_id: 'individual', label: 'Individual', question_ids: ['Q03', 'Q04', 'Q05', 'Q06']},
  {category_id: 'teamwork', label: 'Teamwork', question_ids: ['Q07', 'Q08', 'Q09', 'Q10']},
  {category_id: 'growth', label: 'Growth', question_ids: ['Q11', 'Q12']},
]
const aggregates = categories.map(c => ({...c, mean_score: c.category_id === 'basic_needs' ? 4.48 : c.category_id === 'individual' ? 2.34 : null, included_mean_count: ['basic_needs', 'individual'].includes(c.category_id) ? 1 : 0}))
function reveal(label: string) {
  fireEvent.pointerEnter(screen.getByRole('button', {name: new RegExp(label + ' category mean')}).parentElement!)
}
function selectedStatement(id: string) {
  return screen.getByRole('heading', {name: `Recorded ${id} statement`})
}
const bundle = {
  groups: [{ group_id: 1, group_name: 'Team A', group_type: 'Team' }, { group_id: 2, group_name: 'Team B', group_type: 'Team' }, { group_id: 3, group_name: 'Company', group_type: 'Company' }],
  surveys: [{ survey_id: 1, reporting_period: 'Wave A', respondent_count: 2200 as number | null }, { survey_id: 2, reporting_period: 'Wave B', respondent_count: 0 }],
  results: [
    { group_id: 1, survey_id: 1, category_aggregates: aggregates, engagement_mean: 3.41 as number | null, scored_item_count: 2, items: [item('Q01', 4.48), item('Q04', 2.34), item('Q12', null)], strongest: ['Q01'], opportunities: ['Q04'], fours: ['Q01'] },
    { group_id: 2, survey_id: 2, category_aggregates: aggregates.map(c => ({...c, mean_score: c.category_id === 'growth' ? 0 : null, included_mean_count: c.category_id === 'growth' ? 1 : 0})), engagement_mean: 0, scored_item_count: 1, items: [{...item('Q11', 0), response_count: 0}], strongest: ['Q11'], opportunities: ['Q11'], fours: [] },
    { group_id: 3, survey_id: 1, engagement_mean: 3.79, scored_item_count: 1, items: [{...item('Q01', 3.79), response_count: 2200}], strongest: ['Q01'], opportunities: ['Q01'], fours: [] },
    { group_id: 3, survey_id: 2, engagement_mean: 3.5, scored_item_count: 1, items: [item('Q01', 3.5)], strongest: ['Q01'], opportunities: ['Q01'], fours: [] },
  ],
  scope_note: 'Recorded group context, never individual performance.', truncated: false,
}
const finding = {state:'available', item:'Q04', supporting_item:null, value:-0.61, label:'points vs inclusive company',
  metric_id:'company', units:'scale points', reference:'inclusive company',
  narrative:'Recognition scored below the company average. Try acknowledging a specific contribution.', periods:['2026-H1']}
const saved = {group_id:1,survey_id:1,method:'model',focus:finding,
  strengths:{...finding,item:'Q01',value:0.43,metric_id:'department',label:'points vs inclusive department',reference:'inclusive department',narrative:'Expectations scored highly.'},
  watch:{state:'insufficient'}}
const response = (body: unknown) => new Response(JSON.stringify(body), { status: 200 })
function setup(body: unknown = bundle) {
  const fetcher = vi.fn().mockImplementation(async (url: string) => response(url.endsWith('/insights') ? saved : body))
  vi.stubGlobal('fetch', fetcher)
  render(<TeamOverview actorId={60} />)
  return fetcher
}

describe('TASK-207 engagement presentation', () => {
  it('connects bars and summary cards to the selected question without additional requests', async () => {
    const fetcher = setup()
    const mean = within(await screen.findByRole('region', { name: 'Engagement Mean' }))
    expect(mean.getByText('3.41')).toBeVisible()
    expect(mean.getByText('3.79')).toBeVisible()
    expect(mean.getByText('1')).toBeVisible()
    expect(mean.getByText('Team-wide total')).toBeVisible()
    reveal('Individual')
    const bar = screen.getByRole('button', { name: 'Q04 Recognition or praise: 2.34 out of 5' })
    fireEvent.click(bar)
    expect(bar).toHaveAttribute('aria-pressed', 'true')
    expect(mean.getByText('3.41')).toBeVisible()
    expect(selectedStatement('Q04')).toBeVisible()
    expect(screen.queryByRole('region', {name: 'Engagement discussion'})).not.toBeInTheDocument()
    reveal('Basic Needs')
    fireEvent.click(screen.getByRole('button', {name: /^Q01 Know what's expected:/}))
    expect(screen.getByRole('button', { name: /Q01 Know what's expected: 4.48/ })).toHaveAttribute('aria-pressed', 'true')
    fireEvent.click(screen.getByRole('button', { name: 'Explore Q04 Recognition or praise' }))
    expect(selectedStatement('Q04')).toBeVisible()
    fireEvent.click(screen.getByRole('button', { name: /Explore Q01/ }))
    expect(selectedStatement('Q01')).toBeVisible()
    expect(fetcher).toHaveBeenCalledTimes(2)
    expect(fetcher.mock.calls[0][1].headers['X-Demo-Employee-Id']).toBe('60')
    const heading = screen.getByRole('heading', {name: /Main Takeaways/})
    expect(within(heading).getByRole('img', {name: 'Saved AI interpretation'})).toHaveTextContent('✦')
    expect(screen.getByRole('heading', {name: '-0.61 points vs company'}).querySelector('strong')).toHaveTextContent('-0.61')
    expect(screen.getByRole('heading', {name: '+0.43 points vs department'}).querySelector('strong')).toHaveTextContent('+0.43')
  })

  it('preserves missing ratings, recorded distributions, synthetic benchmarks and suppression flags', async () => {
    setup()
    await screen.findByRole('region', { name: 'Engagement Mean' })
    reveal('Growth')
    reveal('Individual')
    fireEvent.click(screen.getByRole('button', { name: 'Q12 Learn and grow: Not recorded' }))
    const mean = within(screen.getByRole('region', { name: 'Engagement Mean' }))
    expect(mean.getByText('3.41')).toBeVisible()
    expect(mean.getByText('3.79')).toBeVisible()
    expect(screen.queryByRole('meter', { name: 'Q12 mean rating' })).not.toBeInTheDocument()
    expect(screen.getByRole('meter', { name: 'Q04 mean rating' })).toHaveAttribute('value', '2.34')
    expect(selectedStatement('Q12')).toBeVisible()
    const summary = screen.getByText('Survey results')
    expect(summary.closest('details')).not.toHaveAttribute('open')
    fireEvent.click(summary)
    const table = within(screen.getByRole('region', { name: 'Q12 survey results' }))
    expect(table.getByText('Synthetic benchmark %')).toBeVisible()
    const row = within(table.getByText('Recorded Q12 statement').closest('tr')!)
    expect(row.getByText('Yes')).toBeVisible()
    expect(row.getByText('Not recorded / 0 / 0 / 1 / 0')).toBeVisible()
    expect(row.getByText('51')).toBeVisible()
    expect(row.getAllByText('Not recorded')).toHaveLength(3)
    const scoredRow = within(table.getByText('Recorded Q04 statement').closest('tr')!)
    expect(scoredRow.getByText('2.34')).toBeVisible()
    expect(scoredRow.getByText('0.00')).toBeVisible()
  })

  it('switches group and wave, handles empty combinations and falls back to an available focus item', async () => {
    setup()
    await screen.findByRole('region', { name: 'Engagement Mean' })
    reveal('Individual')
    fireEvent.click(screen.getByRole('button', {name: /^Q04 Recognition or praise:/}))
    fireEvent.change(screen.getByLabelText('Group'), { target: { value: '2' } })
    expect(screen.getByText('No recorded results for this group and wave.')).toBeVisible()
    expect(screen.queryByRole('region', { name: 'Engagement Mean' })).not.toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Survey wave'), { target: { value: '2' } })
    expect(selectedStatement('Q11')).toBeVisible()
    const mean = within(screen.getByRole('region', { name: 'Engagement Mean' }))
    expect(mean.getByText('0.00')).toBeVisible()
    expect(mean.getByText('3.50')).toBeVisible()
    expect(mean.getByText('0')).toBeVisible()
    expect(mean.getByText('Team B · Wave B')).toBeVisible()
    reveal('Growth')
    expect(screen.getByRole('meter', { name: 'Q11 mean rating' })).toHaveAttribute('value', '0')
    expect(screen.queryByRole('img', {name: 'Saved AI interpretation'})).not.toBeInTheDocument()
    expect(screen.getByText(/at least five valid responses/)).toBeVisible()
  })

  it('keeps loading, errors, retry, no-results and truncation disclosures readable', async () => {
    const fetcher = vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({ detail: { message: 'Unavailable' } }), { status: 503 }))
      .mockResolvedValueOnce(response({ ...bundle, truncated: true, results: [] }))
    vi.stubGlobal('fetch', fetcher)
    render(<TeamOverview actorId={60} />)
    expect(screen.getByRole('status')).toHaveTextContent('Loading group engagement')
    expect(await screen.findByRole('alert')).toHaveTextContent('Unavailable')
    fireEvent.click(screen.getByRole('button', { name: 'Retry engagement' }))
    expect(await screen.findByText(/Showing at most 2,400 result rows/)).toBeVisible()
    expect(screen.getByText('No recorded results for this group and wave.')).toBeVisible()
  })

  it('shows the no-survey state without fabricating chart data', async () => {
    setup({ ...bundle, surveys: [], results: [] })
    expect(await screen.findByText('No accessible survey results are recorded.')).toBeVisible()
    expect(screen.queryByRole('meter')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Group')).not.toBeInTheDocument()
  })

  it('shows an unavailable grand mean when all question means are missing', async () => {
    setup({ ...bundle, results: [{ ...bundle.results[0], engagement_mean: null,
      scored_item_count: 0, items: [item('Q01', null)], strongest: [], opportunities: [], fours: [] }] })
    const mean = within(await screen.findByRole('region', { name: 'Engagement Mean' }))
    expect(mean.getAllByText('Not recorded')).toHaveLength(3)
    expect(mean.queryByText('0.00')).not.toBeInTheDocument()
  })

  it('omits the duplicate company sub-metric in the company view', async () => {
    setup()
    await screen.findByRole('region', { name: 'Engagement Mean' })
    fireEvent.change(screen.getByLabelText('Group'), { target: { value: '3' } })
    const mean = within(screen.getByRole('region', { name: 'Engagement Mean' }))
    expect(mean.getByText('3.79')).toBeVisible()
    expect(mean.queryByText('Company mean')).not.toBeInTheDocument()
    expect(mean.getByText('Survey responses')).toBeVisible()
    expect(mean.getByText('2200')).toBeVisible()
    expect(mean.getByText('Wave-wide total')).toBeVisible()
    expect(mean.queryByText('Question means included')).not.toBeInTheDocument()
    expect(mean.queryByText('Question weighting')).not.toBeInTheDocument()
  })

  it('does not substitute another wave or group when the company mean is missing', async () => {
    setup({ ...bundle, results: bundle.results.filter(r => !(r.group_id === 3 && r.survey_id === 2)),
      surveys: bundle.surveys.map(s => ({ ...s, respondent_count: null })) })
    await screen.findByRole('region', { name: 'Engagement Mean' })
    fireEvent.change(screen.getByLabelText('Group'), { target: { value: '2' } })
    fireEvent.change(screen.getByLabelText('Survey wave'), { target: { value: '2' } })
    const mean = within(screen.getByRole('region', { name: 'Engagement Mean' }))
    expect(mean.getAllByText('Not recorded')).toHaveLength(1)
    expect(mean.queryByText('3.79')).not.toBeInTheDocument()
    expect(mean.getByText('0.00')).toBeVisible()
  })

  it('shows server deltas in points with a historical caption only beside the arc', async () => {
    setup({ ...bundle, surveys: bundle.surveys.map(s => s.survey_id === 2 ? { ...s, reporting_period: '2025-H2' } : s),
      results: bundle.results.map(r => r.group_id === 1 ? { ...r, previous_survey_id: 2,
        previous_mean_delta: 0.00777, company_mean_delta: -0.173513 } : r) })
    const mean = within(await screen.findByRole('region', { name: 'Engagement Mean' }))
    expect(mean.getByRole('img', { name: 'Change since 2025-H2: +0.01 rating points' })).toHaveTextContent('▲ +0.01')
    expect(mean.getByText('since 2025-H2')).toBeVisible()
    expect(mean.getByRole('img', { name: 'Selected group minus company: -0.17 rating points' })).toHaveTextContent('▼ -0.17')
    expect(mean.getAllByText(/since 2025-H2/)).toHaveLength(1)
    reveal('Individual')
    fireEvent.click(screen.getByRole('button', { name: /Q04 Recognition or praise: 2.34/ }))
    expect(mean.getByRole('img', { name: 'Change since 2025-H2: +0.01 rating points' })).toBeVisible()
  })

  it.each([0, 0.004, -0.004])('renders a neutral zero rather than a directional rounded zero (%s)', async delta => {
    setup({ ...bundle, results: bundle.results.map(r => ({ ...r, previous_mean_delta: delta, company_mean_delta: delta })) })
    const mean = within(await screen.findByRole('region', { name: 'Engagement Mean' }))
    const badge = mean.getByRole('img', { name: 'Selected group minus company: 0.00 rating points' })
    expect(badge).toHaveTextContent('0.00')
    expect(badge).not.toHaveTextContent(/[▲▼]/)
    expect(badge).not.toHaveTextContent('-0.00')
  })

  it('keeps missing comparisons unavailable and hides the company bubble in Company view', async () => {
    setup()
    const mean = within(await screen.findByRole('region', { name: 'Engagement Mean' }))
    expect(mean.getByRole('img', { name: 'Change from previous wave: unavailable' })).toHaveTextContent('—')
    expect(mean.getByRole('img', { name: 'Selected group minus company: unavailable' })).toHaveTextContent('—')
    fireEvent.change(screen.getByLabelText('Group'), { target: { value: '3' } })
    expect(mean.queryByRole('img', { name: /Selected group minus company/ })).not.toBeInTheDocument()
  })
})

describe('TASK-208 category drill-down', () => {
  it('keeps all twelve slots and exact membership for unsorted complete records', async () => {
    const records = Array.from({length: 12}, (_, i) => item(`Q${String(i + 1).padStart(2, '0')}`, (i % 5) + 0.125)).reverse()
    const fetcher = setup({...bundle, results: [{...bundle.results[0], items: records}]})
    const chart = within(await screen.findByRole('region', {name: 'Interactive Q12 chart'}))
    expect(chart.getAllByRole('button')).toHaveLength(4)
    expect(chart.queryByRole('meter')).not.toBeInTheDocument()
    let selectedId = 'Q01'
    for (const category of categories) {
      const control = chart.getByRole('button', {name: new RegExp(category.label + ' category mean')})
      const region = control.parentElement!
      expect(region.style.gridColumn).toBe(`span ${category.question_ids.length}`)
      for (const id of category.question_ids) expect(within(region).getByText(id)).toBeVisible()
      fireEvent.pointerEnter(region)
      expect(control).toHaveAttribute('aria-expanded', 'true')
      expect(within(region).getAllByRole('meter').map(m => m.getAttribute('aria-label'))).toEqual(category.question_ids.map(id => `${id} mean rating`))
      const question = within(region).getByRole('button', {name: new RegExp(category.question_ids[0] + ' ')})
      fireEvent.pointerEnter(question)
      expect(control).toHaveAttribute('aria-expanded', 'true')
      expect(selectedStatement(selectedId)).toBeVisible()
      fireEvent.click(question)
      fireEvent.pointerLeave(region)
      expect(control).toHaveAttribute('aria-expanded', 'false')
      for (const id of category.question_ids) expect(within(region).getByText(id)).toBeVisible()
      expect(selectedStatement(category.question_ids[0])).toBeVisible()
      expect(within(region).queryByRole('meter')).not.toBeInTheDocument()
      selectedId = category.question_ids[0]
    }
    expect(fetcher.mock.calls.filter(call => String(call[0]).endsWith('/engagement'))).toHaveLength(1)
  })

  it('keeps focused children revealed on pointer leave and supports category tap toggles', async () => {
    setup()
    const control = await screen.findByRole('button', {name: /Individual category mean/})
    fireEvent.focus(control)
    expect(control).toHaveAttribute('aria-expanded', 'true')
    const question = screen.getByRole('button', {name: /Q04 Recognition or praise:/})
    fireEvent.blur(control, {relatedTarget: question})
    fireEvent.focus(question)
    fireEvent.pointerLeave(control.parentElement!)
    expect(question).toBeVisible()
    fireEvent.click(question)
    expect(selectedStatement('Q04')).toBeVisible()
    fireEvent.blur(question, {relatedTarget: screen.getByLabelText('Survey wave')})
    expect(control).toHaveAttribute('aria-expanded', 'false')
    fireEvent.click(control)
    expect(control).toHaveAttribute('aria-expanded', 'true')
    fireEvent.click(control)
    expect(control).toHaveAttribute('aria-expanded', 'false')
    expect(selectedStatement('Q04')).toBeVisible()
  })

  it('discloses sparse coverage, keeps absent slots unselectable and resets expansion for wave/group/actor', async () => {
    const fetcher = vi.fn().mockImplementation(() => Promise.resolve(response(bundle)))
    vi.stubGlobal('fetch', fetcher)
    const view = render(<TeamOverview actorId={60} />)
    const basic = await screen.findByRole('button', {name: /Basic Needs category mean: 4.48 out of 5. 1 of 2/})
    fireEvent.click(basic)
    expect(screen.queryByRole('button', {name: /^Q02 /})).not.toBeInTheDocument()
    expect(screen.getByLabelText('Q02: no recorded question')).toBeVisible()
    fireEvent.change(screen.getByLabelText('Survey wave'), {target: {value: '2'}})
    fireEvent.change(screen.getByLabelText('Group'), {target: {value: '2'}})
    const growth = screen.getByRole('button', {name: /Growth category mean: 0.00 out of 5. 1 of 2/})
    expect(growth).toHaveAttribute('aria-expanded', 'false')
    fireEvent.click(growth)
    expect(screen.getByRole('meter', {name: 'Q11 mean rating'})).toHaveAttribute('value', '0')
    view.rerender(<TeamOverview actorId={61} />)
    expect(await screen.findByRole('button', {name: /Basic Needs category mean/})).toHaveAttribute('aria-expanded', 'false')
    expect(selectedStatement('Q01')).toBeVisible()
    expect(fetcher.mock.calls.filter(call => String(call[0]).endsWith('/engagement'))).toHaveLength(2)
  })

  it('does not calculate replacement category means when projection is absent', async () => {
    setup({...bundle, results: [{...bundle.results[0], category_aggregates: undefined}]})
    expect(await screen.findByText(/Category aggregates unavailable/)).toBeVisible()
    expect(screen.queryByRole('button', {name: /category mean/})).not.toBeInTheDocument()
    fireEvent.click(await screen.findByRole('button', {name: 'Explore Q04 Recognition or praise'}))
    expect(selectedStatement('Q04')).toBeVisible()
  })
})

const detailedBundle = {
  ...bundle,
  results: [{...bundle.results[0], items: [
    {...item('Q01', 4.48), engagement_need: 'Focus me.', response_count: 186,
      score_1_count: 0, score_2_count: 0, score_3_count: 10, score_4_count: 76, score_5_count: 100,
      response_distribution: {status: 'available', percentages: [0, 0, 10 / 186 * 100, 76 / 186 * 100, 100 / 186 * 100]}},
    {...item('Q04', 2.34), engagement_need: 'Help me see my value.', response_count: 10,
      score_1_count: 2, score_2_count: 3, score_3_count: 4, score_4_count: 1, score_5_count: 0,
      response_distribution: {status: 'available', percentages: [20, 30, 40, 10, 0]}},
  ]}],
}

describe('TASK-208 selected-question response details', () => {
  it('shows the full statement, category, engagement need and server response shares with counts', async () => {
    const fetcher = setup(detailedBundle)
    const details = within(await screen.findByRole('region', {name: 'Selected question details'}))
    expect(details.getByRole('heading', {name: 'Recorded Q01 statement'})).toBeVisible()
    expect(details.getByText('Basic Needs')).toBeVisible()
    expect(details.getByText('Focus me.')).toBeVisible()
    expect(details.getByLabelText('Q01 question mean: 4.48')).toBeVisible()
    expect(details.getByText('186 item responses')).toBeVisible()
    const shares = within(details.getByRole('list', {name: 'Q01 response counts and percentages'})).getAllByRole('listitem')
    expect(shares.map(share => share.textContent)).toEqual([
      '1Score 1, strongly disagree: 0.0%0 responses', '2Score 2: 0.0%0 responses',
      '3Score 3: 5.4%10 responses', '4Score 4: 40.9%76 responses', '5Score 5, strongly agree: 53.8%100 responses',
    ])
    expect(details.getByText('1 · Strongly disagree')).toBeVisible()
    expect(details.getByText('5 · Strongly agree')).toBeVisible()
    expect(fetcher.mock.calls.filter(call => String(call[0]).endsWith('/engagement'))).toHaveLength(1)
  })

  it('keeps distribution and context synchronized with selection, never hover, and retains details on collapse', async () => {
    const fetcher = setup(detailedBundle)
    const details = within(await screen.findByRole('region', {name: 'Selected question details'}))
    const control = screen.getByRole('button', {name: /Individual category mean/})
    fireEvent.pointerEnter(control.parentElement!)
    expect(details.getByText('Focus me.')).toBeVisible()
    fireEvent.click(screen.getByRole('button', {name: /Q04 Recognition or praise:/}))
    fireEvent.pointerLeave(control.parentElement!)
    expect(details.getByText('Individual')).toBeVisible()
    expect(details.getByText('Help me see my value.')).toBeVisible()
    expect(details.getByText('10 item responses')).toBeVisible()
    expect(details.getByText('30.0%')).toBeVisible()
    expect(details.queryByText('186 item responses')).not.toBeInTheDocument()
    expect(selectedStatement('Q04')).toBeVisible()
    fireEvent.click(await screen.findByRole('button', {name: /Explore Q01/}))
    expect(details.getByText('53.8%')).toBeVisible()
    fireEvent.click(screen.getByRole('button', {name: 'Explore Q04 Recognition or praise'}))
    expect(details.getByText('30.0%')).toBeVisible()
    fireEvent.click(screen.getByRole('button', {name: /Explore Q01/}))
    expect(details.getByText('Focus me.')).toBeVisible()
    expect(fetcher.mock.calls.filter(call => String(call[0]).endsWith('/engagement'))).toHaveLength(1)
  })

  it.each([
    ['incomplete', 'Some response counts are not recorded; percentages are unavailable.'],
    ['empty', 'No responses recorded for this question.'],
    ['inconsistent', 'Recorded counts are inconsistent; percentages are unavailable.'],
    [undefined, 'Response percentages are unavailable.'],
  ])('discloses %s distributions without inventing shares or missing context', async (status, message) => {
    setup({...bundle, results: [{...bundle.results[0], category_aggregates: undefined,
      items: [{...item('Q01', null), engagement_need: null, response_count: status === 'empty' ? 0 : null,
        response_distribution: status ? {status, percentages: null} : undefined}]}]})
    const details = within(await screen.findByRole('region', {name: 'Selected question details'}))
    expect(details.getByText(message)).toBeVisible()
    expect(details.getByText('Category unavailable')).toBeVisible()
    expect(details.getByText('Engagement need not recorded.')).toBeVisible()
    expect(details.getByText('Count not recorded')).toBeVisible()
    expect(details.queryByText('0.0%')).not.toBeInTheDocument()
    expect(details.getByLabelText('Q01 question mean: Not recorded')).toBeVisible()
    expect(details.getByText(status === 'empty' ? '0 item responses' : 'Item response total not recorded')).toBeVisible()
  })

  it('replaces question details on group/wave/actor changes without retaining response shares', async () => {
    const fetcher = vi.fn().mockImplementation(() => Promise.resolve(response(detailedBundle)))
    vi.stubGlobal('fetch', fetcher)
    const view = render(<TeamOverview actorId={60} />)
    expect(await screen.findByText('53.8%')).toBeVisible()
    fireEvent.change(screen.getByLabelText('Group'), {target: {value: '2'}})
    expect(screen.queryByRole('region', {name: 'Selected question details'})).not.toBeInTheDocument()
    fetcher.mockImplementation(() => Promise.resolve(response(bundle)))
    view.rerender(<TeamOverview actorId={61} />)
    const details = within(await screen.findByRole('region', {name: 'Selected question details'}))
    expect(details.queryByText('53.8%')).not.toBeInTheDocument()
    expect(details.getByText('Response percentages are unavailable.')).toBeVisible()
    fireEvent.change(screen.getByLabelText('Group'), {target: {value: '2'}})
    fireEvent.change(screen.getByLabelText('Survey wave'), {target: {value: '2'}})
    const changedDetails = within(screen.getByRole('region', {name: 'Selected question details'}))
    expect(changedDetails.getByRole('heading', {name: 'Recorded Q11 statement'})).toBeVisible()
    expect(changedDetails.queryByText('53.8%')).not.toBeInTheDocument()
    expect(fetcher.mock.calls.filter(call => String(call[0]).endsWith('/engagement'))).toHaveLength(2)
  })
})

const comparisonBundle = {...bundle, results: bundle.results.map(result => result.group_id === 1 ? {
  ...result,
  category_aggregates: aggregates.map(category => ({...category, company_comparison:
    category.category_id === 'basic_needs' ? {mean_score: 4, difference_pct: 12, included_mean_count: 2}
    : category.category_id === 'individual' ? {mean_score: 2.6, difference_pct: -10, included_mean_count: 3}
    : {mean_score: null, difference_pct: null, included_mean_count: 0}})),
  items: result.items.map(record => ({...record, company_comparison:
    record.question_id === 'Q01' ? {mean_score: 4, difference_pct: 12, included_mean_count: 1}
    : record.question_id === 'Q04' ? {mean_score: 2.6, difference_pct: -10, included_mean_count: 1}
    : {mean_score: 3, difference_pct: null, included_mean_count: 1}})),
} : result)}

describe('TASK-208 bar company benchmarks', () => {
  it('shows category benchmarks, coverage and server percentage deltas, then matching question comparisons', async () => {
    const fetcher = setup(comparisonBundle)
    const basic = await screen.findByRole('button', {name: /Basic Needs category mean/})
    expect(basic).toHaveAccessibleDescription('Same-wave company mean: 4.00 out of 5; 2 of 2 company question means available. Difference from company: +12.0%')
    const category = basic.parentElement!
    expect(category.querySelector('.q12-category-aggregate .q12-company-marker')).toHaveStyle({bottom: '80%'})
    expect(within(category).getByText('▲ +12.0%', {selector: '.q12-category-comparison .q12-bar-delta'})).toBeVisible()
    const individual = screen.getByRole('button', {name: /Individual category mean/})
    expect(individual).toHaveAccessibleDescription(/3 of 4 company question means available/)
    reveal('Individual')
    const q04 = screen.getByRole('button', {name: /Q04 Recognition or praise:/})
    expect(q04).toHaveAccessibleDescription('Same-wave company mean: 2.60 out of 5. Difference from company: -10.0%')
    expect(q04.querySelector('.q12-company-marker')).toHaveStyle({bottom: '52%'})
    // A below-company bar puts its delta above the company bracket, not through it.
    expect(q04.querySelector('.q12-bar-comparison')).toHaveStyle({bottom: 'max(36px, calc(52% + 12px))'})
    expect([...document.querySelectorAll('.q12-y-axis > span')].map(tick => tick.textContent)).toEqual(['1', '2', '3', '4', '5'])
    expect(within(q04).getByText('▼ -10.0%')).toBeVisible()
    fireEvent.click(q04)
    fireEvent.pointerLeave(individual.parentElement!)
    expect(selectedStatement('Q04')).toBeVisible()
    expect(fetcher.mock.calls.filter(call => String(call[0]).endsWith('/engagement'))).toHaveLength(1)
  })

  it.each([0, 0.004, -0.004])('normalizes a displayed zero without directional badges (%s)', async difference_pct => {
    setup({...comparisonBundle, results: [{...comparisonBundle.results[0],
      category_aggregates: [{...aggregates[0], company_comparison: {mean_score: 4, difference_pct, included_mean_count: 2}}]}]})
    const control = await screen.findByRole('button', {name: /Basic Needs category mean/})
    expect(control).toHaveAccessibleDescription(/Difference from company: 0.0%/)
    expect(within(control.parentElement!).getByText('0.0%', {selector: '.q12-category-comparison .q12-bar-delta'})).toBeVisible()
  })

  it('retains a zero company marker while withholding undefined percentages and handles stale contracts', async () => {
    setup({...comparisonBundle, results: [{...comparisonBundle.results[0], category_aggregates: [
      {...aggregates[0], company_comparison: {mean_score: 0, difference_pct: null, included_mean_count: 2}},
      {...aggregates[1]},
    ]}]})
    const basic = await screen.findByRole('button', {name: /Basic Needs category mean/})
    expect(basic).toHaveAccessibleDescription(/company mean: 0.00 out of 5.*Difference from company: unavailable/)
    expect(basic.parentElement!.querySelector('.q12-company-marker')).toHaveStyle({bottom: '0%'})
    const individual = screen.getByRole('button', {name: /Individual category mean/})
    expect(individual).toHaveAccessibleDescription(/company mean: unavailable/)
    expect(individual.parentElement!.querySelector('.q12-category-aggregate .q12-company-marker')).toBeNull()
  })

  it('replaces benchmarks across group/wave and actor changes without additional selection requests', async () => {
    const fetcher = vi.fn().mockImplementation(() => Promise.resolve(response(comparisonBundle)))
    vi.stubGlobal('fetch', fetcher)
    const view = render(<TeamOverview actorId={60} />)
    expect(await screen.findByRole('button', {name: /Basic Needs category mean/})).toHaveAccessibleDescription(/company mean: 4.00/)
    fireEvent.change(screen.getByLabelText('Group'), {target: {value: '2'}})
    fireEvent.change(screen.getByLabelText('Survey wave'), {target: {value: '2'}})
    expect(screen.getByRole('button', {name: /Basic Needs category mean/})).toHaveAccessibleDescription(/company mean: unavailable/)
    reveal('Growth')
    expect(screen.getByRole('button', {name: /Q11 Talk about progress:/})).toHaveAccessibleDescription(/company mean: unavailable/)
    expect(fetcher.mock.calls.filter(call => String(call[0]).endsWith('/engagement'))).toHaveLength(1)
    fetcher.mockImplementation(() => Promise.resolve(response(bundle)))
    view.rerender(<TeamOverview actorId={61} />)
    expect(await screen.findByRole('button', {name: /Basic Needs category mean/})).toHaveAccessibleDescription(/company mean: unavailable/)
    expect(fetcher.mock.calls.filter(call => String(call[0]).endsWith('/engagement'))).toHaveLength(2)
  })
})

it.each([0, null])('reserves delta clearance above the baseline value for a %s category mean', async mean_score => {
  setup({...comparisonBundle, results: [{...comparisonBundle.results[0], category_aggregates: [
    {...aggregates[0], mean_score, company_comparison: {mean_score: 0, difference_pct: null, included_mean_count: 2}},
  ]}]})
  const control = await screen.findByRole('button', {name: /Basic Needs category mean/})
  expect(control.parentElement!.querySelector('.q12-category-comparison')).toHaveStyle({bottom: 'max(36px, calc(0% + 12px))'})
  expect(control).toHaveAccessibleDescription(/Difference from company: unavailable/)
})

it('discards late interpretations on wave and actor switches and isolates a failed read', async () => {
  let resolveOld!: (response: Response) => void
  vi.stubGlobal('fetch', vi.fn(async (url: string, options: RequestInit) => {
    if (url.endsWith('/engagement')) return response({...bundle, results:[...bundle.results, {...bundle.results[0],survey_id:2}]})
    if ((options.headers as Record<string,string>)['X-Demo-Employee-Id'] === '61') return response(null)
    if (url.endsWith('/1/1/insights')) return new Promise<Response>(resolve => { resolveOld = resolve })
    return new Response('{}', {status:503})
  }))
  const view = render(<TeamOverview actorId={60} />)
  await screen.findByRole('region', {name:'Engagement Mean'})
  expect(screen.getAllByText(/Loading saved/)).toHaveLength(3)
  fireEvent.change(screen.getByLabelText('Survey wave'), {target:{value:'2'}})
  await screen.findAllByText(/could not be loaded/)
  resolveOld(response(saved))
  expect(selectedStatement('Q01')).toBeVisible()
  view.rerender(<TeamOverview actorId={61} />)
  await screen.findAllByText(/No current interpretation/)
  expect(screen.queryByText(finding.narrative)).not.toBeInTheDocument()
  fireEvent.change(screen.getByLabelText('Group'), {target:{value:'3'}})
  expect(screen.getByText('Recorded summaries')).toBeVisible()
  expect(screen.getByText(/at least five valid responses/)).toBeVisible()
})
